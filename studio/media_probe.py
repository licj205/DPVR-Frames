"""导入后媒资实物校验。

从 APP 的 file_metadata 定位本批次新增的真实文件，用 adb run-as 读取文件大小，
拉取到临时目录后用 ffprobe / Pillow 解析视频时长、分辨率和图片分辨率。
校验结果写回每条拍摄记录，不打断批次执行。
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .devices import Adb

VIDEO_SUFFIXES = ('.mp4', '.mov', '.m4v', '.3gp')
IMAGE_SUFFIXES = ('.jpg', '.jpeg', '.png', '.webp', '.heic')
# 原始拍摄文件是纯时间戳文件名；封面 *_cover.jpg 和首帧 first_frame_*.png 不算媒资。
RAW_MEDIA_NAME = re.compile(r'^\d{15,20}\.(mp4|mov|m4v|3gp|jpg|jpeg|png|webp|heic)$', re.I)
TOLERANCE_SECONDS = 5
PULL_TIMEOUT = 900


class MediaInspector:
    """读取并核对导入后的媒资文件。"""

    def __init__(self, gallery, phone, folder):
        self.gallery = gallery
        self.phone = phone
        self.package = gallery.package
        self.adb = Adb()
        self.folder = Path(folder)

    def snapshot(self):
        """返回 APP 媒资库中现有文件的 rowid -> path 映射。"""
        rows = self.gallery._media_query(
            'select rowid, file_type, path from file_metadata where file_type in (?, ?)',
            ('image', 'video'))
        result = {'image': {}, 'video': {}}
        for rowid, kind, path in rows:
            if kind in result and path:
                result[kind][int(rowid)] = path
        return result

    def raw_media_files(self):
        """列出 APP 私有目录里真实拍摄的原始文件（相对路径，排除封面/首帧）。"""
        output = self.adb.shell(self.phone, 'run-as', self.package,
                                'find', 'files', '-type', 'f')
        return {line.strip() for line in output.splitlines()
                if RAW_MEDIA_NAME.match(Path(line.strip()).name)}

    def _raw_size(self, path):
        output = self.adb.shell(self.phone, 'run-as', self.package,
                                'stat', '-c%s', shlex.quote(path))
        values = [line.strip() for line in output.splitlines() if line.strip().isdigit()]
        return int(values[-1]) if values else None

    def wait_new_media(self, seen, kind, timeout, interval=2, stable_seconds=4,
                       refresh=None, refresh_interval=30):
        """等待本条拍摄生成的新文件落盘且大小稳定，返回 APP 内相对路径。

        眼镜录完不会主动把文件推到手机；调用方需要先切到首页/空间页触发同步。
        这里只读 APP 私有目录确认结果，refresh 只在长时间没落盘时低频重试同步，
        不会像原实现那样每 0.3 秒导航一次把 UiAutomator2 拖崩。
        """
        suffix = VIDEO_SUFFIXES if kind == 'video' else IMAGE_SUFFIXES
        deadline = time.monotonic() + timeout
        sizes = {}
        stable_since = None
        next_refresh = time.monotonic() + refresh_interval
        while True:
            if refresh and time.monotonic() >= next_refresh:
                try:
                    refresh()
                except Exception:
                    pass
                next_refresh = time.monotonic() + refresh_interval
            fresh = [path for path in self.raw_media_files()
                     if path not in seen and Path(path).suffix.lower() in suffix]
            if fresh:
                path = max(fresh, key=lambda value: Path(value).name)
                size = self._raw_size(path)
                if size is not None:
                    if sizes.get(path) == size:
                        if stable_since is None:
                            stable_since = time.monotonic()
                        if time.monotonic() - stable_since >= stable_seconds:
                            return path
                    else:
                        sizes[path] = size
                        stable_since = None
            if time.monotonic() >= deadline:
                raise RuntimeError(f'等待 {timeout} 秒后未检测到新的{kind}文件落盘并稳定。')
            time.sleep(interval)

    def _size(self, path):
        output = self.adb.shell(self.phone, 'run-as', self.package,
                                'stat', '-c', '%s', shlex.quote(path))
        values = [line.strip() for line in output.splitlines() if line.strip().isdigit()]
        if not values:
            raise RuntimeError('无法读取文件大小：' + path)
        return int(values[-1])

    def _pull(self, path, target, timeout=PULL_TIMEOUT):
        command = [self.adb.executable, '-s', self.phone, 'exec-out',
                   'run-as', self.package, 'cat', shlex.quote(path)]
        flags = 0x08000000 if os.name == 'nt' else 0
        with open(target, 'wb') as stream:
            process = subprocess.Popen(command, stdout=stream, stderr=subprocess.PIPE,
                                       creationflags=flags)
            try:
                _, error = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise RuntimeError(f'拉取文件超时（{timeout} 秒）：{path}') from None
        if process.returncode:
            raise RuntimeError(error.decode('utf-8', 'replace').strip() or 'adb 拉取文件失败：' + path)

    @staticmethod
    def _ffprobe(local):
        executable = shutil.which('ffprobe')
        if not executable:
            raise RuntimeError('未找到 ffprobe；无法读取视频真实时长与分辨率。')
        result = subprocess.run(
            [executable, '-v', 'error', '-show_entries',
             'format=duration:stream=codec_type,width,height', '-of', 'json', str(local)],
            capture_output=True, text=True, timeout=180,
            creationflags=0x08000000 if os.name == 'nt' else 0)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or 'ffprobe 解析视频失败')
        data = json.loads(result.stdout or '{}')
        duration = None
        try:
            duration = float(data.get('format', {}).get('duration'))
        except (TypeError, ValueError):
            pass
        stream = next((item for item in data.get('streams', [])
                       if item.get('codec_type') == 'video'), {})
        width, height = int(stream.get('width') or 0), int(stream.get('height') or 0)
        return duration, width, height

    @staticmethod
    def _pillow(local):
        from PIL import Image
        with Image.open(local) as image:
            return image.width, image.height, image.format or ''

    def _probe(self, path, kind, expected_seconds=None, tolerance=TOLERANCE_SECONDS):
        size = self._size(path)
        info = {'path': path, 'name': Path(path).name, 'size_bytes': size,
                'size_mb': round(size / 1024 / 1024, 2)}
        with tempfile.TemporaryDirectory() as directory:
            local = Path(directory) / Path(path).name
            self._pull(path, local, timeout=max(PULL_TIMEOUT, size // (1024 * 1024)))
            pulled = local.stat().st_size
            if pulled != size:
                raise RuntimeError(f'拉取文件不完整：APP 记录 {size} 字节，实际 {pulled} 字节。')
            if kind == 'video':
                duration, width, height = self._ffprobe(local)
                info.update({'duration_seconds': round(duration, 2) if duration is not None else None,
                             'width': width, 'height': height,
                             'resolution': f'{width}x{height}' if width and height else '',
                             'format': 'video'})
                if duration is None:
                    raise RuntimeError('ffprobe 未返回视频时长。')
                delta = round(abs(duration - expected_seconds), 2) if expected_seconds else None
                info['duration_delta_seconds'] = delta
                info['duration_check'] = 'PASS' if delta is not None and delta <= tolerance else 'MISMATCH'
            else:
                width, height, image_format = self._pillow(local)
                info.update({'width': width, 'height': height,
                             'resolution': f'{width}x{height}' if width and height else '',
                             'format': image_format})
        return info

    def verify(self, before, steps, tolerance=TOLERANCE_SECONDS, emit=None, recorded_names=None):
        """核对新增文件与拍摄条目，并把 media 字段写回 steps。"""
        after = self.snapshot()
        queues = {}
        for kind in ('image', 'video'):
            queues[kind] = sorted((path for rowid, path in after[kind].items()
                                   if rowid not in before[kind]
                                   and (recorded_names is None
                                        or Path(path).name in recorded_names)),
                                  key=lambda value: Path(value).name)
        results = []
        for step in steps:
            kind = 'video' if step.get('kind') == 'video' else 'image'
            entry = {'index': step['index'], 'label': step['label'], 'kind': kind,
                     'expected_seconds': step.get('seconds') if kind == 'video' else None}
            # 优先用拍摄时记录的新文件名对应，避免把上次失败批次遗留的
            # 待导入文件错认成本批次的视频。
            path = None
            recorded = step.get('media_file')
            if recorded:
                path = next((candidate for candidate in queues[kind]
                             if Path(candidate).name == recorded), None)
            if path is None and step.get('media_path') in queues[kind]:
                path = step.get('media_path')
            if path is not None:
                queues[kind].remove(path)
            elif queues[kind]:
                # 批次模式不逐条记录文件名，按文件名时间戳顺序对应本批新增文件。
                path = queues[kind].pop(0)
            if path is None:
                entry.update({'status': 'UNVERIFIED',
                              'error': '导入后未在 APP 媒资库找到对应的新增文件'
                                       + (f'（本条文件 {recorded}）' if recorded else '') + '。'})
            else:
                if emit:
                    emit('status', f'正在校验第 {step["index"]} 条导入文件：{Path(path).name}')
                try:
                    info = self._probe(path, kind, step.get('seconds') if kind == 'video' else None,
                                       tolerance)
                    entry.update(info)
                    entry['status'] = info.get('duration_check', 'RECORDED')
                except Exception as exc:
                    entry.update({'path': path, 'status': 'UNVERIFIED',
                                  'error': f'{type(exc).__name__}: {exc}'})
            step['media'] = {key: value for key, value in entry.items()
                             if key not in ('index', 'label', 'kind')}
            results.append(entry)
        videos = [item for item in results if item['kind'] == 'video']
        mismatches = [item for item in videos if item['status'] == 'MISMATCH']
        unverified = [item for item in results if item['status'] == 'UNVERIFIED']
        if mismatches:
            state = 'FAIL'
        elif unverified:
            state = 'PARTIAL'
        else:
            state = 'PASS'
        return {'state': state, 'tolerance_seconds': tolerance, 'items': results,
                'checked_videos': len(videos), 'checked_photos': len(results) - len(videos),
                'mismatch_count': len(mismatches), 'unverified_count': len(unverified),
                'extra_files': {kind: len(paths) for kind, paths in queues.items()}}
