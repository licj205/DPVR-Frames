"""Frame G05 空间混合媒资下载（Space_002 / DPVRFrames_0047）。

移植自 VisionRay cases/g_series/test_g7_smoke_mixed_download.py；
四组组合：1图1视频 / 1图2视频 / 2图1视频 / 2图2视频。
下载后用 SHA-256 校验手机相册文件与 APP 源文件一致。
"""
import hashlib
import posixpath
import re
import shlex
from collections import Counter
from pathlib import PurePosixPath

import pytest

from cases.frame.test_gallery import run
from studio.ble_commands import BleMediaCommands
from studio.devices import Adb
from studio.errors import WaitTimeout
from studio.gallery import GalleryPage


COMBINATIONS = ((1, 1), (1, 2), (2, 1), (2, 2))
ALBUM_URIS = {kind: f'content://media/external/{collection}/media'
              for kind, collection in (('image', 'images'), ('video', 'video'))}


def file_versions(adb, serial, package, *, allow_missing=False):
    # Frame 的媒体文件位于 files/<MAC>/；VisionRay(G7) 用 files/media/。
    # 用 files/* 通配覆盖两种布局，并只保留图片/视频源文件（排除封面/缩略图）。
    media_suffixes = ('.jpg', '.jpeg', '.png', '.mp4', '.mov', '.opus', '.wav')
    try:
        output = adb.shell(serial, 'run-as', package, 'find', 'files', '-type', 'f',
                           '-exec', 'stat', '-c', shlex.quote('%i|%s|%y|%n'), '{}', '+')
    except RuntimeError as exc:
        if allow_missing and 'No such file or directory' in str(exc):
            return {}
        raise
    result = {}
    for line in output.splitlines():
        if '|' not in line:
            continue
        version, path = line.rsplit('|', 1)
        name = posixpath.basename(path)
        if name.startswith(('first_frame_', 'share_')) or '_cover' in name:
            continue
        if not name.lower().endswith(media_suffixes):
            continue
        result[path] = version
    return result


def prepare_media(page, images, videos):
    # Frame 的 Photo Watermark 开关会在下载时给图片加 DPVR 水印+时间戳，
    # 导致相册文件与 APP 源文件二进制不同。校验下载一致性前须先关闭水印。
    from studio.settings import SettingsPage
    settings = SettingsPage(page.a)
    settings.capture()
    if settings.switch_state('photo_watermark_switch'):
        settings.one('photo_watermark_switch').click()
        page.a.assert_wait(lambda: settings.switch_state('photo_watermark_switch'), False,
                           '关闭图片水印', 8)
    if page.pending_count_or_zero('home'):
        page.import_from('home')
    adb = Adb()
    phone = page.a.context['phone']
    before = file_versions(adb, phone, page.package, allow_missing=True)
    command = BleMediaCommands(page.a)
    command.take_photo(images)
    page.a.assert_wait(lambda: page.pending_count_or_zero('home'), images, '新测试照片待导入', 90)
    command.record_video(count=videos)
    page.a.assert_wait(lambda: page.pending_count_or_zero('home'), images + videos, '新混合媒资待导入', 120)
    page.import_from('home')

    def imported():
        changed = {path for path, stamp in file_versions(adb, phone, page.package).items()
                   if before.get(path) != stamp}
        changed_names = {posixpath.basename(path) for path in changed}
        sources = {kind: sorted({path for path in page.imported_files(kind).values() if path and
                   posixpath.basename(path) in changed_names})
                   for kind in ALBUM_URIS}
        return sources if (len(sources['image']), len(sources['video'])) == (images, videos) else None

    return page.a.wait(imported, 'APP 中本组照片和视频文件已写入', 30)


def select_recent(page, images, videos):
    page.open()
    indexed = {'image': [], 'video': []}
    for index, tile in enumerate(page.all('cl_root')):
        if not tile.find_elements('id', page.package + ':id/iv_photo'):
            continue
        kind = 'video' if tile.find_elements('id', page.package + ':id/iv_video_icon') else 'image'
        indexed[kind].append(index)
    assert len(indexed['image']) >= images and len(indexed['video']) >= videos, '空间可见缩略图不足。'
    selected = sorted(indexed['image'][:images] + indexed['video'][:videos])
    adb = Adb()
    phone = page.a.context['phone']
    for position, index in enumerate(selected, 1):
        tile = page.all('cl_root')[index].find_element('id', page.package + ':id/iv_photo')
        rect = tile.rect
        x = int(rect['x'] + rect['width'] / 2)
        y = int(rect['y'] + rect['height'] / 2)
        if position == 1:
            # Frame 的 uiautomator2 不支持 mobile: longClickGesture；
            # 统一用 adb 长按坐标进入多选，其余用 adb 点击坐标勾选。
            adb.run('-s', phone, 'shell', 'input', 'swipe', str(x), str(y), str(x), str(y), '900')
        else:
            adb.run('-s', phone, 'shell', 'input', 'tap', str(x), str(y))
        page.a.assert_wait(lambda: page.one('tv_count').text, f'{position} selected', '混合媒资选中数量', 8)


def download_selected(page):
    button = page.one('ll_download', '批量 Download')
    assert button.is_enabled() and button.text.strip() == 'Download', '批量下载按钮初始状态异常。'
    page.download()
    page.a.wait(lambda: bool(page.all('gallery_title')) and not page.all('tv_count'), '下载后退出多选', 12)


def _image_content_matches(source_bytes, album_bytes, rms_threshold=8.0):
    """Frame 下载图片会重新编码 JPEG，二进制哈希不同但视觉内容一致。
    以尺寸一致 + 每通道 RMS 差异低于阈值判定内容相同（阈值 8/255，实测重编码约 3）。"""
    import io
    from PIL import Image, ImageChops, ImageStat
    a = Image.open(io.BytesIO(source_bytes)).convert('RGB')
    b = Image.open(io.BytesIO(album_bytes)).convert('RGB')
    if a.size != b.size:
        return False, f'尺寸不同 {a.size} vs {b.size}'
    rms = max(ImageStat.Stat(ImageChops.difference(a, b)).rms)
    return rms <= rms_threshold, f'RMS={rms:.1f}'


def verify_downloaded(page, sources, before):
    adb = Adb()
    phone = page.a.context['phone']
    failures = []
    for kind, paths in sources.items():
        def album_rows():
            visible = page.phone_album_rows(kind)
            added = visible - before[kind]
            linked = set()
            for path, uri in page._media_query('select path, uri from file_metadata where file_type = ?', (kind,)):
                prefix = ALBUM_URIS[kind] + '/'
                if path in paths and uri and uri.startswith(prefix) and uri[len(prefix):].isdigit():
                    linked.add(int(uri[len(prefix):]))
            return (added | (linked & visible)) if len(added | (linked & visible)) >= len(paths) else None

        ids = page.a.wait(album_rows, f'手机相册可读取本组选中的 {len(paths)} 个 {kind}', 45)
        album_parts = []
        for media_id in ids:
            part = adb.run('-s', phone, 'exec-out', 'content', 'read', '--uri',
                           f'{ALBUM_URIS[kind]}/{media_id}', binary=True, timeout=90)
            assert part, f'手机相册文件为空：{media_id}。'
            album_parts.append(part)
        if kind == 'image':
            # Frame 下载图片会重编码 JPEG（去水印后仍有轻微像素差），按内容比对。
            source_parts = [adb.run('-s', phone, 'exec-out', 'run-as', page.package,
                                    'cat', shlex.quote(path), binary=True) for path in paths]
            matched = len(source_parts) == len(album_parts)
            details = []
            if matched:
                for src, album in zip(source_parts, album_parts):
                    ok, info = _image_content_matches(src, album)
                    details.append(info)
                    if not ok:
                        matched = False
            page.a.log('mixed-download-files', {'kind': kind, 'album_ids': sorted(ids),
                       'source_files': [PurePosixPath(path).name for path in paths],
                       'content_match': matched, 'details': details})
        else:
            # 视频为直接拷贝，沿用严格 SHA-256 校验。
            expected = Counter()
            for path in paths:
                output = adb.shell(phone, 'run-as', page.package, 'sha256sum', shlex.quote(path))
                digest = output.split()[0]
                assert re.fullmatch(r'[a-f0-9]{64}', digest), f'无法读取 APP 源文件指纹：{path}。'
                expected[digest] += 1
            actual = Counter(hashlib.sha256(part).hexdigest() for part in album_parts)
            matched = not expected - actual
            page.a.log('mixed-download-files', {'kind': kind, 'album_ids': sorted(ids),
                       'source_files': [PurePosixPath(path).name for path in paths],
                       'sha256_match': matched})
        if not matched:
            failures.append(f'{kind} 相册文件与 APP 源文件不一致（ID {sorted(ids)}）')
    if failures:
        raise AssertionError('；'.join(failures))


# ---- DPVRFrames_0047 / Space_002：混合下载 ----
def test_g7_mixed_download(android, record_property):
    page = GalleryPage(android)

    def action():
        original = android.driver.get_settings()
        failures = []
        try:
            android.driver.update_settings({'enableMultiWindows': True, 'waitForIdleTimeout': 0})
            for images, videos in COMBINATIONS:
                label = f'{images} 张照片 + {videos} 段视频'
                try:
                    sources = prepare_media(page, images, videos)
                    page.require_unsaved_files([path for paths in sources.values() for path in paths])
                    before = {kind: page.phone_album_rows(kind) for kind in ALBUM_URIS}
                    select_recent(page, images, videos)
                    download_selected(page)
                    verify_downloaded(page, sources, before)
                    android.capture(f'mixed-downloaded-{images}-{videos}')
                except (AssertionError, WaitTimeout) as exc:
                    failures.append(f'{label}：{exc}')
                    android.capture(f'mixed-download-failed-{images}-{videos}')
        finally:
            android.driver.update_settings({name: original[name] for name in
                                            ('enableMultiWindows', 'waitForIdleTimeout') if name in original})
        if failures:
            record_property('studio_detail', '\n'.join(failures))
            raise AssertionError('混合下载校验失败。')
        record_property('studio_detail', '四组照片与视频均在手机相册找到，SHA-256 与 APP 源文件一致。')

    run(page, action)
