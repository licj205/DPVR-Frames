# -*- coding: utf-8 -*-
"""G07_拍摄设置 —— 全量 P0 用例（录像时长设置生效验证）。

Cam_038~043 分别验证 15S/30S/1Min/3Min/9Min/12Min：设置时长 → 眼镜录像 →
自动停止 → 导入 → 校验实际视频时长。流程与冒烟套件 Cam_008~012 一致。
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

import pytest

from studio.ble_commands import BleMediaCommands
from studio.devices import Adb
from studio.errors import TestBlocked, WaitTimeout
from studio.gallery import GalleryPage
from studio.settings import SettingsPage

from _common import guard, param_id, review, texts, visible


def package(android):
    return android.context['config']['package']


def set_video_duration(android, expected, attempts=3):
    """把视频时长切到目标档位；系统蓝牙配对弹窗可能打断选择，失败时重开页面重试。"""
    last = None
    for attempt in range(attempts):
        try:
            page = SettingsPage(android)
            # 短视频时长行有稳定 resource-id（video_duration），不依赖页面文案语言。
            page.home.setting('System Settings')
            page.home.text_any('Setting', '设置')
            page.home.text_any('Capture Settings', '拍摄设置')
            hints = [e.text for e in android.driver.find_elements(
                'id', package(android) + ':id/tv_hint') if e.is_displayed()]
            if expected in hints:
                other = next(v for v in ('12Min', '15S', '30S', '1Min', '3Min', '9Min')
                             if v != expected)
                page.set_duration('video_duration', other)
            page.set_duration('video_duration', expected)
            current = page.current_duration('video_duration')
            assert current == expected, f'视频时长未设置为 {expected}，实际 {current!r}。'
            return page
        except TestBlocked:
            # 前置阻塞（进不去设置页、该版本没有该档位）不能当成可重试的 UI 异常吞掉。
            raise
        except Exception as exc:
            last = exc
            android.log('video-duration-retry', {'expected': expected, 'attempt': attempt + 1,
                                                 'error': str(exc)[:120]})
            android.driver.press_keycode(4)
            android.ensure_foreground()
    raise AssertionError(f'视频时长连续 {attempts} 次未能设置为 {expected}：{last}')


AUTO_STOP_MARGIN_SECONDS = 30
AUTO_STOP_POLL_SECONDS = 5


def _wait_new_media(gallery, reported_before, ui_before, seconds,
                    margin=None, poll=None, misses=3):
    """等「结束录制产生的那条新媒资」出现；返回检测到的时间点，超时返回 None。

    优先读 logcat 里眼镜上报的计数（不用切页面）；连续多次读不到上报时才退回首页
    待导入数量，上报恢复后自动切回。基准与判据同源，两种基准在开始录像前各取一次。
    """
    margin = AUTO_STOP_MARGIN_SECONDS if margin is None else margin
    poll = AUTO_STOP_POLL_SECONDS if poll is None else poll
    deadline = time.monotonic() + seconds + margin
    unreadable = 0
    while True:
        total = gallery.reported_media_total() if reported_before is not None else None
        if total is not None:
            unreadable = 0
            appeared = total >= reported_before + 1
        else:
            unreadable += 1
            appeared = (unreadable >= misses
                        and gallery.pending_count_or_zero('home') >= (ui_before or 0) + 1)
        if appeared:
            return time.monotonic()
        if time.monotonic() >= deadline:
            return None
        time.sleep(poll)


def record_and_verify(android, request, label, seconds, duration_label):
    """录像 → 等眼镜按设定时长自动停止 → 导入 → 校验该文件真实时长。

    只点一次「开始录像」，脚本不发停止命令：Cam_038~043 验的是眼镜按「录像时长」
    自动停止，脚本自己停会让设置失效也照样得到≈目标秒数的视频。
    """
    gallery = GalleryPage(android)
    command = BleMediaCommands(android)
    reported_before = gallery.reported_media_total()
    ui_before = gallery.pending_count_or_zero('home')
    started = command.start_video()
    android.log('video-auto-stop-start', {'case': label, 'seconds': seconds,
                                          'reported_baseline': reported_before, 'ui_baseline': ui_before})
    stopped = None
    try:
        stopped = _wait_new_media(gallery, reported_before, ui_before, seconds)
    finally:
        if stopped is None:
            # 没等到自动停止：先停录，别把眼镜留在录制状态影响后续用例。
            # 已经停了的场景按钮会消失，兜底失败只记日志，不能覆盖原本的失败原因。
            try:
                command.stop_video()
            except Exception as exc:
                android.log('video-stop-fallback-failed', str(exc).splitlines()[0][:160])
    assert stopped is not None, (
        f'{seconds} 秒档位下，{seconds + AUTO_STOP_MARGIN_SECONDS} 秒内没有出现新的待导入媒资，'
        '眼镜未按设定时长自动停止（已兜底发送停止命令）。')
    elapsed = stopped - started
    tolerance = max(5, seconds * 0.05)
    assert seconds - tolerance <= elapsed <= seconds + AUTO_STOP_MARGIN_SECONDS, (
        f'{seconds} 秒档位下，新媒资在开始录像后 {elapsed:.1f} 秒才出现'
        f'（允许 {seconds - tolerance:.0f}~{seconds + AUTO_STOP_MARGIN_SECONDS} 秒），'
        '眼镜未按设定时长自动停止。')
    android.log('video-auto-stop', {'case': label, 'seconds': seconds, 'elapsed_seconds': round(elapsed, 1)})
    # 上报有值不代表首页通知已刷新；导入前等卡片出现，避免 import_from 读到空。
    android.assert_wait(lambda: gallery.pending_count_or_zero('home'), ui_before + 1,
                        '录像后首页待导入数量', 60, lambda actual, expected: actual >= expected)
    before_ids = set(gallery.imported_files('video'))
    gallery.import_from('home', timeout=seconds + 180)
    import_seconds = getattr(gallery, 'last_import_seconds', None)
    gallery.assert_new_video_duration(before_ids, seconds, tolerance=tolerance)
    android.capture('video-duration-%s' % label.lower())
    detail = f'视频时长 {duration_label} 下录像自动停止，导入视频时长约 {seconds} 秒'
    if import_seconds:
        android.log('video-import-duration', {'case': label, 'seconds': round(import_seconds, 1)})
        detail += f'，导入耗时 {import_seconds:.0f} 秒'
        if import_seconds > seconds + 120:
            # 慢传输不判失败，但导入速度属于产品体验，留给人工核对。
            review(request, f'视频导入耗时 {import_seconds:.0f} 秒（{duration_label} 视频），'
                            '明显慢于本地预期，需人工核对导入速度与传输方式。')
    request.node.user_properties.append(('studio_detail', detail + '。'))


# ---- Cam_038 设置 15S 后眼镜录像自动停止 ----
def cam_038(android, request):
    def action():
        set_video_duration(android, '15S')
        record_and_verify(android, request, 'Cam_038', 15, '15S')
    guard(android, request, action)


# ---- Cam_039 设置 30S 后眼镜录像自动停止 ----
def cam_039(android, request):
    def action():
        set_video_duration(android, '30S')
        record_and_verify(android, request, 'Cam_039', 30, '30S')
    guard(android, request, action)


# ---- Cam_040 设置 1Min 后眼镜录像自动停止 ----
def cam_040(android, request):
    def action():
        set_video_duration(android, '1Min')
        record_and_verify(android, request, 'Cam_040', 60, '1Min')
    guard(android, request, action)


# ---- Cam_041 设置 3Min 后眼镜录像自动停止 ----
def cam_041(android, request):
    def action():
        set_video_duration(android, '3Min')
        record_and_verify(android, request, 'Cam_041', 180, '3Min')
    guard(android, request, action)


# ---- Cam_042 设置 9Min 后眼镜录像自动停止 ----
def cam_042(android, request):
    def action():
        set_video_duration(android, '9Min')
        record_and_verify(android, request, 'Cam_042', 540, '9Min')
    guard(android, request, action)


# ---- Cam_043 设置 12Min 后眼镜录像自动停止 ----
def cam_043(android, request):
    def action():
        set_video_duration(android, '12Min')
        record_and_verify(android, request, 'Cam_043', 720, '12Min')
    guard(android, request, action)


HANDLERS = {
    'Cam_038': cam_038,
    'Cam_039': cam_039,
    'Cam_040': cam_040,
    'Cam_041': cam_041,
    'Cam_042': cam_042,
    'Cam_043': cam_043,
}


def pytest_generate_tests(metafunc):
    """用例 id 在收集阶段才展开，文件末尾追加的 HANDLERS 也能被收集。

    早先给 test_case 挂 @pytest.mark.parametrize(list(HANDLERS))，会在 import 时
    固定住当时的 id；之后再 HANDLERS.update 的用例注册表显示已实现、pytest 却
    收集不到（报 node 不存在）。
    """
    if 'case_id' not in metafunc.fixturenames:
        return
    ids = list(HANDLERS)
    metafunc.parametrize('case_id', ids, ids=[param_id(k) for k in ids])


def test_case(android, request, case_id):
    HANDLERS[case_id](android, request)

# =========================================================================
# Cam_001~049：拍摄设置页（UI、水印、自动保存到相册、视频时长档位）
#
# 定位依据（真机证据 XML）：
#   work/tmp/batch/cam/evidence/001-test_case_Cam_038/005-capture-settings.xml
#     frames_capture_container / frames_capture_title（标题 Capture Settings）
#     photo_watermark_switch、video_duration（行内值 tv_hint）、
#     video_watermark_switch、auto_save_album_switch
#   runs/manual/autologin_0940/Space_002/009-mixed-download-failed-1-1.xml
#     相册批量态 tv_count / iv_count_close，底部 ll_share / ll_download / ll_delete
#   时长弹窗沿用 SettingsPage 的 tv_label + selected 解析（Cam_038 真机已用）。
# =========================================================================

CAPTURE_DURATIONS = ('15S', '30S', '1Min', '3Min', '9Min', '12Min')
CAPTURE_TITLES = ('Capture Settings', '拍摄设置')
WIN_FLAGS = 0x08000000 if os.name == 'nt' else 0


def capture_page(android):
    """进入 Setting 页的拍摄设置分区；页面打不开按断言失败处理。"""
    page = SettingsPage(android)
    page.capture()
    android.wait(lambda: visible(android, 'id', package(android) + ':id/frames_capture_container'),
                 '拍摄设置页容器 frames_capture_container', 15)
    title = visible(android, 'id', package(android) + ':id/frames_capture_title')
    assert title is not None, '拍摄设置页未显示 frames_capture_title 标题。'
    assert title.text.strip() in CAPTURE_TITLES, '拍摄设置页标题不符：%r。' % title.text
    android.log('capture-page', {'title': title.text.strip()})
    return page


def switch_element(page, resource, label):
    # SettingsPage.one() 只接受 resource-id；label 仅用于断言文案，不能当参数传进去。
    return page.one(resource)


def set_switch(android, resource, label, expected):
    """把开关切到 expected 并读回确认；返回切换前状态。"""
    page = capture_page(android)
    element = switch_element(page, resource, label)
    before = page.is_on(element)
    if before != expected:
        element.click()
        android.assert_wait(lambda: page.is_on(page.one(resource)), expected,
                            '%s 开关状态' % label, 10)
    android.log('capture-switch', {'resource': resource, 'before': before, 'expected': expected})
    return before


def switch_toggle_case(android, request, resource, label, case_id, on_text, off_text):
    def action():
        page = capture_page(android)
        original = page.is_on(switch_element(page, resource, label))
        if page.is_on(switch_element(page, resource, label)):
            switch_element(page, resource, label).click()
        android.assert_wait(lambda: page.is_on(page.one(resource)), False,
                            '%s 关闭后状态' % label, 10)
        android.capture(case_id + '-off')
        page.one(resource).click()
        android.assert_wait(lambda: page.is_on(page.one(resource)), True,
                            '%s 开启后状态' % label, 10)
        android.capture(case_id + '-on')
        if not original:
            # 执行前是关闭状态时恢复关闭，避免影响后续依赖初始状态的用例。
            page.one(resource).click()
            android.assert_wait(lambda: page.is_on(page.one(resource)), False,
                                '%s 恢复关闭' % label, 10)
        request.node.user_properties.append(
            ('studio_detail', '%s：点击后%s，再点击后%s；执行后已恢复为%s。'
             % (case_id, off_text, on_text, '开启' if original else '关闭')))
    return action()


def switch_default_case(android, request, resource, label, expected, case_id, extra=''):
    def action():
        page = capture_page(android)
        state = page.is_on(switch_element(page, resource, label))
        android.capture(case_id + '-default')
        if state != expected:
            raise TestBlocked(
                '「%s」当前为%s，与文档默认值（%s）不同；现场不是首次安装，无法区分'
                '「默认值错误」与「前序用例改过开关」，需清除应用数据后重进拍摄设置页复核。'
                % (label, '开启' if state else '关闭', '开启' if expected else '关闭'))
        request.node.user_properties.append(
            ('studio_detail', '%s：进入拍摄设置页时「%s」为%s，与文档默认值一致。'
             % (case_id, label, '开启' if state else '关闭')))
        review(request, '默认值以当前状态判定：本次未清除应用数据，无法证明是首次进入；'
                        '若前序用例改过该开关，非默认值会被误判成默认值，需在干净安装上复核。' + extra)
    return action()


def screen_image(android):
    from io import BytesIO
    from PIL import Image
    return Image.open(BytesIO(android.driver.get_screenshot_as_png())).convert('RGB')


def yellow_ratio(android, element):
    """统计元素区域内偏黄色像素占比，用于判定弹窗内选中档位的黄色高亮。"""
    image = screen_image(android)
    rect = element.rect
    x0, y0 = max(0, int(rect['x'])), max(0, int(rect['y']))
    x1 = min(image.width, int(rect['x'] + rect['width']))
    y1 = min(image.height, int(rect['y'] + rect['height']))
    pixels = image.load()
    total = yellow = 0
    for y in range(y0, y1, 2):
        for x in range(x0, x1, 2):
            red, green, blue = pixels[x, y]
            total += 1
            if red >= 120 and green >= 70 and blue <= 110 and red - blue >= 40 and green - blue >= 15:
                yellow += 1
    return yellow / total if total else 0.0


def open_duration_dialog(android, page):
    """点开视频时长弹窗，返回弹窗内的档位选项元素。"""
    page._visible_scrolled('video_duration').click()
    return android.wait(lambda: page._duration_options(), '视频时长弹窗档位', 12)


def close_duration_dialog(android, page):
    if page._duration_options():
        android.driver.back()
        android.wait(lambda: not page._duration_options(), '关闭视频时长弹窗', 12)


def choose_duration(android, page, value):
    """点开弹窗并选择 value，返回 (弹窗是否自动关闭, 行内 hint)。

    生效判据与 Cam_038/039 一致：弹窗内 selected 等于目标，或弹窗已关闭且行内
    tv_hint 等于目标，两者任一成立即算设置成功；不把「点完必须关弹窗」写死。
    """
    open_duration_dialog(android, page)
    if page._selected_duration() != value:
        option = android.wait(lambda: next((e for e in page._duration_options()
                                            if e.text.strip() == value), None),
                              '视频时长档位 %s' % value, 10)
        option.click()

    def applied():
        if page._selected_duration() == value:
            return True
        return not page._duration_options() and page.current_duration('video_duration') == value

    android.wait(applied, '视频时长 %s 生效' % value, 12)
    auto_closed = not page._duration_options()
    if not auto_closed:
        close_duration_dialog(android, page)
        # 弹窗关闭后行内 tv_hint 需要一帧刷新，等到与目标一致再返回。
        android.assert_wait(lambda: page.current_duration('video_duration'), value,
                            '弹窗关闭后行内视频时长', 8)
    return auto_closed, page.current_duration('video_duration')


def duration_value_case(android, request, case_id, value):
    def action():
        page = capture_page(android)
        if page.current_duration('video_duration') == value:
            # 已经是目标档位时先切到别的档位，确保完整走一遍选择流程。
            page.set_duration('video_duration', next(item for item in CAPTURE_DURATIONS
                                                     if item != value))
        auto_closed, hint = choose_duration(android, page, value)
        assert hint == value, '拍摄设置页视频时长显示 %r，期望 %s。' % (hint, value)
        android.capture('%s-%s' % (case_id, value))
        request.node.user_properties.append(
            ('studio_detail', '在视频时长弹窗选择 %s，拍摄设置页视频时长显示 %s%s。'
             % (value, hint, '，弹窗自动关闭' if auto_closed else '')))
        if not auto_closed:
            review(request, '点选 %s 后弹窗未自动关闭（用例预期「弹窗关闭」），由脚本返回键关闭；'
                            '真机部分版本点选后保持弹窗，需人工确认该版本交互是否可接受。' % value)
    return action()


def drain_pending(android, gallery):
    """导入前清掉历史遗留待导入媒资，保证随后新增的媒资可唯一对应。"""
    if gallery.stable_media_baseline():
        gallery.import_from('home', timeout=600)
        # 自动保存开启时导入会写系统相册，留出落盘时间再取「导入前」基线。
        time.sleep(5)


def fresh_media(android, gallery, kind, duration=10, surface='home'):
    """当场拍摄并导入一条新媒资，返回 APP 数据库里该文件的相对路径。"""
    drain_pending(android, gallery)
    previous = set(gallery.imported_files(kind).values())
    before = gallery.stable_media_baseline()
    command = BleMediaCommands(android)
    gallery.open_home()
    if kind == 'image':
        command.take_photo()
        wait_seconds = 120
    else:
        command.record_video(duration=duration)
        wait_seconds = duration + 180
    android.assert_wait(lambda: gallery.pending_count_or_zero('home'), before + 1,
                        'BLE %s 后首页待导入媒资数量' % ('录像' if kind == 'video' else '拍照'),
                        wait_seconds, lambda actual, expected: actual >= expected)
    gallery.import_from(surface, timeout=max(300, duration + 180))

    def saved():
        files = set(gallery.imported_files(kind).values()) - previous
        return files or None

    files = android.wait(saved, 'APP 媒资库写入新的 %s' % kind, 60)
    path = max(files, key=lambda value: os.path.basename(value))
    android.log('fresh-media', {'kind': kind, 'path': path, 'seconds': duration, 'surface': surface})
    return path


def album_image(android, media_id):
    from io import BytesIO
    from PIL import Image
    uri = 'content://media/external/images/media/%s' % media_id
    try:
        data = Adb().run('-s', android.context['phone'], 'exec-out', 'content', 'read',
                         '--uri', uri, binary=True, timeout=180)
    except Exception as error:
        raise TestBlocked('无法读取手机相册图片 %s：%s' % (media_id, error)) from error
    if not data:
        raise TestBlocked('手机相册图片 %s 内容为空，无法校验水印。' % media_id)
    try:
        return Image.open(BytesIO(data)).convert('RGB')
    except Exception as error:
        raise TestBlocked('无法解码手机相册图片 %s：%s' % (media_id, error)) from error


def adb_to_file(android, args, target, timeout=600):
    adb = Adb()
    with open(target, 'wb') as stream:
        process = subprocess.Popen([adb.executable, '-s', android.context['phone'], *args],
                                   stdout=stream, stderr=subprocess.PIPE, creationflags=WIN_FLAGS)
        try:
            _, error = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise TestBlocked('adb 拉取文件超时：%s' % args[-1]) from None
    if process.returncode:
        raise TestBlocked('adb 拉取文件失败：%s' % error.decode('utf-8', 'replace').strip()[:160])
    if os.path.getsize(target) == 0:
        raise TestBlocked('adb 拉取的文件为空：%s' % args[-1])
    return target


def album_video(android, media_id, folder):
    return adb_to_file(android, ('exec-out', 'content', 'read', '--uri',
                                 'content://media/external/video/media/%s' % media_id),
                       os.path.join(folder, 'album-%s.mp4' % media_id))


def app_video(android, path, folder):
    return adb_to_file(android, ('exec-out', 'run-as', package(android), 'cat', path),
                       os.path.join(folder, os.path.basename(path)))


def probe_video(local):
    """ffprobe 校验视频可解析、有视频流且时长大于 0（「播放正常」的判据）。"""
    executable = shutil.which('ffprobe')
    if not executable:
        raise TestBlocked('未找到 ffprobe，无法校验视频文件。')
    result = subprocess.run([executable, '-v', 'error', '-show_entries',
                             'format=duration:stream=codec_type', '-of', 'json', local],
                            capture_output=True, text=True, timeout=180, creationflags=WIN_FLAGS)
    if result.returncode:
        raise AssertionError('ffprobe 无法解析拉回的视频（文件可能损坏）：%s'
                             % result.stderr.strip()[:200])
    try:
        duration = float(json.loads(result.stdout or '{}').get('format', {}).get('duration'))
    except (TypeError, ValueError):
        raise AssertionError('ffprobe 未返回视频时长，无法确认视频可播放。') from None
    streams = json.loads(result.stdout or '{}').get('streams', [])
    assert any(item.get('codec_type') == 'video' for item in streams) and duration > 0, \
        '视频文件异常：时长 %r，流信息 %s。' % (duration, streams)
    return duration


def frame_image(local_video, at):
    from PIL import Image
    executable = shutil.which('ffmpeg')
    if not executable:
        raise TestBlocked('未找到 ffmpeg，无法抽取视频帧校验水印。')
    target = '%s-%s.png' % (local_video, str(at).replace('.', '_'))
    result = subprocess.run([executable, '-y', '-v', 'error', '-ss', str(at), '-i', local_video,
                             '-frames:v', '1', target],
                            capture_output=True, text=True, timeout=180, creationflags=WIN_FLAGS)
    if result.returncode or not os.path.exists(target):
        raise TestBlocked('ffmpeg 抽帧失败：%s' % result.stderr.strip()[:200])
    # Windows 上临时目录删除前必须释放文件句柄，convert 后再由 with 关闭。
    with Image.open(target) as image:
        return image.convert('RGB')


def watermark_present(gallery, image, label, video=False):
    """复用 studio.gallery 的水印 OCR：检出返回 True；缺 OCR 依赖仍按 BLOCKED 抛出。"""
    try:
        gallery._watermark_text(image, label, video=video)
        return True
    except AssertionError as error:
        gallery.a.log('watermark-absent', {'label': label, 'ocr': str(error)[:200]})
        return False


def require_watermark(android, gallery, image, label, expected, media_desc, video=False):
    present = watermark_present(gallery, image, label, video=video)
    android.log('watermark-check', {'label': label, 'expected': expected, 'present': present})
    if expected and not present:
        raise AssertionError('%s未检出 DPVR 水印，期望已添加水印。' % media_desc)
    if not expected and present:
        raise AssertionError('%s检出了 DPVR 水印，期望不添加水印。' % media_desc)


def check_video_watermark(android, gallery, local_video, expected, media_desc, label):
    duration = probe_video(local_video)
    frames = (1.0, round(max(1.0, duration / 2), 2), round(max(1.0, duration - 1), 2))
    found = None
    for index, at in enumerate(frames):
        if watermark_present(gallery, frame_image(local_video, at), '%s-frame%d' % (label, index),
                             video=True):
            found = at
            break
    android.log('video-watermark-scan', {'label': label, 'duration': duration, 'frames': frames,
                                         'found_at': found, 'expected': expected})
    if expected and found is None:
        raise AssertionError('%s（%.1f 秒）抽帧未检出 DPVR 水印，期望已添加水印。'
                             % (media_desc, duration))
    if not expected and found is not None:
        raise AssertionError('%s第 %s 秒画面检出 DPVR 水印，期望不添加水印。' % (media_desc, found))
    return duration


def wait_album_added(gallery, kind, before, minimum=1, timeout=180):
    def added():
        new = gallery.phone_album_rows(kind) - before
        return new if len(new) >= minimum else None
    return gallery.a.wait(added, '系统相册新增 %d 个 %s' % (minimum, kind), timeout)


def batch_selected_count(android):
    node = visible(android, 'id', package(android) + ':id/tv_count')
    match = re.match(r'(\d+)', (node.text or '').strip()) if node else None
    return int(match.group(1)) if match else 0


def long_press(android, element):
    """Frame 的 uiautomator2 不支持 longClickGesture，用 adb 长按坐标进入多选。"""
    rect = element.rect
    x = int(rect['x'] + rect['width'] / 2)
    y = int(rect['y'] + rect['height'] / 2)
    Adb().shell(android.context['phone'], 'input', 'swipe', str(x), str(y), str(x), str(y), '900')
    android.wait(lambda: visible(android, 'id', package(android) + ':id/tv_count'),
                 '相册批量选择态', 12)


def select_tiles(android, gallery, images=0, videos=0):
    """在相册网格里选中指定数量的图片/视频（首项长按进入多选，其余点按）。"""
    found = {'image': [], 'video': []}
    for index, tile in enumerate(gallery.all('cl_root')):
        if not tile.find_elements('id', gallery.package + ':id/iv_photo'):
            continue
        kind = 'video' if tile.find_elements('id', gallery.package + ':id/iv_video_icon') else 'image'
        found[kind].append(index)
    if len(found['image']) < images or len(found['video']) < videos:
        raise TestBlocked('相册可见图片 %d 个、视频 %d 个，不足 %d 图 %d 视频。'
                          % (len(found['image']), len(found['video']), images, videos))
    chosen = sorted(found['image'][:images] + found['video'][:videos])
    for position, index in enumerate(chosen, 1):
        tile = gallery.all('cl_root')[index].find_element('id', gallery.package + ':id/iv_photo')
        rect = tile.rect
        if position == 1:
            long_press(android, tile)
        else:
            Adb().shell(android.context['phone'], 'input', 'tap',
                        str(int(rect['x'] + rect['width'] / 2)),
                        str(int(rect['y'] + rect['height'] / 2)))
        android.assert_wait(lambda: batch_selected_count(android), position, '批量选中数量', 10)
    return chosen


def exit_batch(android):
    close = visible(android, 'id', package(android) + ':id/iv_count_close')
    if close is not None:
        close.click()
        android.wait(lambda: visible(android, 'id', package(android) + ':id/tv_count') is None,
                     '退出相册批量选择态', 10)


def download_image_case(android, request, case_id, watermark):
    """详情页下载照片：校验手机相册新增图片与是否有水印。"""
    def action():
        gallery = GalleryPage(android)
        # 自动保存会先于手动下载写入手机相册，这里关闭以保证「下载新增」可判定。
        set_switch(android, 'auto_save_album_switch', '自动保存到相册', False)
        set_switch(android, 'photo_watermark_switch', '照片水印', watermark)
        path = fresh_media(android, gallery, 'image')
        gallery.download_source = path
        gallery.require_unsaved_files([path])
        gallery.preview_latest('image')
        media_id = gallery.download_and_assert_phone_added('image')
        require_watermark(android, gallery, album_image(android, media_id),
                          'downloaded-phone-album-image', watermark,
                          '下载到手机相册的照片（ID %s）' % media_id)
        android.capture(case_id + '-downloaded')
        request.node.user_properties.append(
            ('studio_detail', '%s：照片水印%s时在详情页下载，手机相册新增图片 %s，%s DPVR 水印。'
             % (case_id, '开启' if watermark else '关闭', media_id,
                '检出' if watermark else '未检出')))
        if not watermark:
            review(request, '「未添加水印」以 OCR 未检出 DPVR 水印文字为准，OCR 漏检会造成假通过，'
                            '建议人工抽查这张下载后的照片。')
    return action()


def share_image_case(android, request, case_id, watermark):
    """图片详情页分享：校验系统分享面板预览图是否有水印。"""
    def action():
        gallery = GalleryPage(android)
        set_switch(android, 'photo_watermark_switch', '照片水印', watermark)
        gallery.preview_latest('image')
        gallery.share()
        android.capture(case_id + '-share-sheet')
        require_watermark(android, gallery, screen_image(android), 'system-share-sheet', watermark,
                          '系统分享面板的图片预览')
        android.driver.press_keycode(4)
        android.ensure_foreground()
        request.node.user_properties.append(
            ('studio_detail', '%s：照片水印%s时从详情页分享，系统分享面板预览图%s DPVR 水印。'
             % (case_id, '开启' if watermark else '关闭', '检出' if watermark else '未检出')))
        review(request, '未选择具体分享目标完成投递（需要已登录的第三方 App），'
                        '「分享成功」与目标 App 中照片的水印未覆盖；分享面板预览图就是待分享图片，'
                        '水印判定以它为准。')
        if not watermark:
            review(request, '「未添加水印」以分享面板截图 OCR 未检出 DPVR 为准；'
                            '若分享面板标题或目标列表出现 DPVR 字样会被误判成有水印，建议人工抽查。')
    return action()


def batch_download_image_case(android, request, case_id):
    """相册列表页批量选一张照片并下载：关闭水印后下载件不应带水印。"""
    def action():
        gallery = GalleryPage(android)
        set_switch(android, 'auto_save_album_switch', '自动保存到相册', False)
        set_switch(android, 'photo_watermark_switch', '照片水印', False)
        gallery.open()
        gallery.media()
        select_tiles(android, gallery, images=1)
        assert batch_selected_count(android) == 1, \
            '列表页长按后选中数量应为 1，实际 %d。' % batch_selected_count(android)
        android.capture(case_id + '-batch-selected')
        media_id = gallery.download_and_assert_phone_added('image')
        require_watermark(android, gallery, album_image(android, media_id),
                          'downloaded-phone-album-image', False,
                          '列表页批量下载到手机相册的照片（ID %s）' % media_id)
        exit_batch(android)
        android.capture(case_id + '-downloaded')
        request.node.user_properties.append(
            ('studio_detail', '%s：相册列表页选中 1 张照片后点底部 Download，手机相册新增图片 %s，未检出 DPVR 水印。'
             % (case_id, media_id)))
        review(request, '「未添加水印」以 OCR 未检出 DPVR 水印文字为准（OCR 漏检会假通过）；'
                        '批量下载用的是列表首张图片，未固定到指定文件，建议人工抽查。')
    return action()


def batch_share_image_case(android, request, case_id):
    """相册列表页批量选一张照片分享：关闭水印后分享面板预览不应带水印。"""
    def action():
        gallery = GalleryPage(android)
        set_switch(android, 'photo_watermark_switch', '照片水印', False)
        gallery.open()
        gallery.media()
        select_tiles(android, gallery, images=1)
        gallery.share()
        android.capture(case_id + '-share-sheet')
        require_watermark(android, gallery, screen_image(android), 'system-share-sheet', False,
                          '列表页批量分享的系统分享面板预览图')
        android.driver.press_keycode(4)
        android.ensure_foreground()
        exit_batch(android)
        request.node.user_properties.append(
            ('studio_detail', '%s：相册列表页选中 1 张照片分享，系统分享面板预览图未检出 DPVR 水印。' % case_id))
        review(request, '未选择分享目标完成投递（需要已登录的第三方 App）；「未添加水印」为 OCR 负向判定，'
                        '漏检会假通过；分享面板标题或目标列表若出现 DPVR 字样也会被误判，建议人工抽查。')
    return action()


def import_video_watermark_case(android, request, case_id, watermark):
    """导入视频后校验 APP 私有目录里视频文件的水印。"""
    def action():
        gallery = GalleryPage(android)
        set_switch(android, 'video_watermark_switch', '视频水印', watermark)
        path = fresh_media(android, gallery, 'video', duration=10)
        with tempfile.TemporaryDirectory() as folder:
            local = app_video(android, path, folder)
            check_video_watermark(android, gallery, local, watermark,
                                  'APP 导入的视频 %s' % os.path.basename(path), case_id)
        android.capture(case_id + '-video')
        request.node.user_properties.append(
            ('studio_detail', '%s：视频水印%s时导入 10 秒视频 %s，抽帧%s DPVR 水印。'
             % (case_id, '开启' if watermark else '关闭', os.path.basename(path),
                '检出' if watermark else '未检出')))
        if not watermark:
            review(request, '「视频未添加水印」为抽帧 OCR 负向判定，漏检会假通过，建议人工抽查该视频。')
    return action()


def import_photo_autosave_case(android, request, case_id, watermark):
    """自动保存开启 + 导入照片：系统相册新增该照片，水印状态符合开关。"""
    def action():
        gallery = GalleryPage(android)
        set_switch(android, 'auto_save_album_switch', '自动保存到相册', True)
        set_switch(android, 'photo_watermark_switch', '照片水印', watermark)
        drain_pending(android, gallery)
        before = gallery.phone_album_rows('image')
        path = fresh_media(android, gallery, 'image')
        added = wait_album_added(gallery, 'image', before, 1)
        assert len(added) == 1, '导入一张照片后系统相册新增 %d 个图片，期望 1 个（ID %s）。' \
            % (len(added), sorted(added))
        media_id = sorted(added)[0]
        require_watermark(android, gallery, album_image(android, media_id),
                          'auto-saved-phone-album-image', watermark,
                          '自动保存到系统相册的照片（ID %s）' % media_id)
        android.capture(case_id + '-auto-saved')
        request.node.user_properties.append(
            ('studio_detail', '%s：自动保存开启时导入照片 %s，APP 相册可见且系统相册新增图片 %s，%s DPVR 水印。'
             % (case_id, os.path.basename(path), media_id,
                '检出' if watermark else '未检出')))
        review(request, '预期「APP 相册可以看到该照片」以导入后 APP 数据库新增记录为准，'
                        '没有在相册网格里逐条定位这张图片，肉眼可见性建议人工抽查。')
        if not watermark:
            review(request, '「照片没有水印」为 OCR 负向判定，漏检会假通过；建议人工抽查系统相册中的该照片。')
    return action()


def import_video_autosave_case(android, request, case_id, watermark):
    """自动保存开启 + 导入视频：APP 视频水印符合开关，系统相册新增该视频。"""
    def action():
        gallery = GalleryPage(android)
        set_switch(android, 'auto_save_album_switch', '自动保存到相册', True)
        set_switch(android, 'video_watermark_switch', '视频水印', watermark)
        drain_pending(android, gallery)
        before = gallery.phone_album_rows('video')
        path = fresh_media(android, gallery, 'video', duration=10, surface='gallery')
        with tempfile.TemporaryDirectory() as folder:
            # 2.1/2.2：APP 相册里的这条视频可播放且水印状态符合开关。
            app_local = app_video(android, path, folder)
            check_video_watermark(android, gallery, app_local, watermark,
                                  'APP 相册的视频 %s' % os.path.basename(path), case_id + '-app')
            # 3：自动保存到系统相册的视频同样可播放且水印一致。
            added = wait_album_added(gallery, 'video', before, 1)
            assert len(added) == 1, '导入一段视频后系统相册新增 %d 个视频，期望 1 个（ID %s）。' \
                % (len(added), sorted(added))
            media_id = sorted(added)[0]
            album_local = album_video(android, media_id, folder)
            check_video_watermark(android, gallery, album_local, watermark,
                                  '系统相册的视频（ID %s）' % media_id, case_id + '-album')
        android.capture(case_id + '-video')
        request.node.user_properties.append(
            ('studio_detail', '%s：自动保存开启时导入 10 秒视频 %s，APP 相册与系统相册（ID %s）均可播放，'
                              '两处均%s DPVR 水印。'
             % (case_id, os.path.basename(path), media_id, '检出' if watermark else '未检出')))
        review(request, '预期「APP 相册可以看到该视频」以导入后 APP 数据库新增记录为准，'
                        '没有在相册网格里逐条定位该视频；「播放正常」以 ffprobe 能解析出时长与视频流为准，'
                        '未走播放器界面，建议人工抽查一次。')
        if not watermark:
            review(request, '「视频没有水印」为抽帧 OCR 负向判定，漏检会假通过；建议人工抽查该视频。')
    return action()


# ---- Cam_001 拍摄设置页 UI ----
def cam_001(android, request):
    def action():
        page = capture_page(android)
        for resource, label in (('photo_watermark_switch', '照片水印开关'),
                                ('video_duration', '视频时长'),
                                ('video_watermark_switch', '视频水印开关'),
                                ('auto_save_album_switch', '自动保存到相册开关')):
            assert visible(android, 'id', package(android) + ':id/' + resource) is not None, \
                '拍摄设置页缺少「%s」（%s）。' % (label, resource)
        body = texts(android)
        for copy in ('Photo Watermark', 'Video Duration', 'Video Watermark', 'Auto-save to Gallery'):
            assert copy in body, '拍摄设置页缺少分区文案「%s」；页面文案：%s。' % (copy, body[:12])
        hint = page.current_duration('video_duration')
        assert hint in CAPTURE_DURATIONS, \
            '视频时长行显示 %r，不在 %s 中。' % (hint, list(CAPTURE_DURATIONS))
        android.capture('capture-settings-ui')
        request.node.user_properties.append(
            ('studio_detail', '拍摄设置页标题 Capture Settings；照片水印、视频时长（当前 %s）、视频水印、'
                              '自动保存到相册四个模块均显示正常。' % hint))
        review(request, '「显示效果与 UI 设计一致」需人工比对设计稿；脚本只校验标题、四个分区文案'
                        '与四个控件在页面上可见。')
    guard(android, request, action)


# ---- Cam_002 照片水印默认开启 ----
def cam_002(android, request):
    guard(android, request, lambda: switch_default_case(
        android, request, 'photo_watermark_switch', '照片水印', True, 'Cam_002'))


# ---- Cam_003 照片水印开关切换 ----
def cam_003(android, request):
    guard(android, request, lambda: switch_toggle_case(
        android, request, 'photo_watermark_switch', '照片水印', 'Cam_003',
        '开关切换为开启状态', '开关切换为关闭状态'))


# ---- Cam_005 开启水印后详情页下载照片添加水印 ----
def cam_005(android, request):
    guard(android, request, lambda: download_image_case(android, request, 'Cam_005', True))


# ---- Cam_006 开启水印后分享照片添加水印 ----
def cam_006(android, request):
    guard(android, request, lambda: share_image_case(android, request, 'Cam_006', True))


# ---- Cam_007 关闭水印后详情页下载照片不添加水印 ----
def cam_007(android, request):
    guard(android, request, lambda: download_image_case(android, request, 'Cam_007', False))


# ---- Cam_008 关闭水印后列表页下载照片不添加水印 ----
def cam_008(android, request):
    guard(android, request, lambda: batch_download_image_case(android, request, 'Cam_008'))


# ---- Cam_009 关闭水印后详情页分享照片不添加水印 ----
def cam_009(android, request):
    guard(android, request, lambda: share_image_case(android, request, 'Cam_009', False))


# ---- Cam_010 关闭水印后列表页分享照片不添加水印 ----
def cam_010(android, request):
    guard(android, request, lambda: batch_share_image_case(android, request, 'Cam_010'))


# ---- Cam_013 视频时长设置显示当前值 ----
def cam_013(android, request):
    def action():
        page = capture_page(android)
        hint = page.current_duration('video_duration')
        assert hint in CAPTURE_DURATIONS, \
            '视频时长行显示 %r，不在 %s 中。' % (hint, list(CAPTURE_DURATIONS))
        android.capture('video-duration-current')
        # 「当前设置的时长值」不能只靠行内 tv_hint：显示任一档位都算通过等于没判定。
        # 打开弹窗读当前选中项交叉验证，确认行内值就是 APP 里真正生效的设置值。
        open_duration_dialog(android, page)
        selected = page._selected_duration()
        close_duration_dialog(android, page)
        assert selected is not None, \
            '视频时长弹窗未暴露当前选中档位，无法确认行内显示的是「当前设置值」。'
        assert selected == hint, \
            '行内视频时长 %r 与弹窗当前选中项 %r 不一致。' % (hint, selected)
        request.node.user_properties.append(
            ('studio_detail', '拍摄设置页视频时长行显示当前值 %s，与弹窗内选中档位一致（档位集合 %s）。'
             % (hint, '/'.join(CAPTURE_DURATIONS))))
    guard(android, request, action)


# ---- Cam_014 弹出视频时长设置弹窗 ----
def cam_014(android, request):
    def action():
        page = capture_page(android)
        shown = [element.text.strip() for element in open_duration_dialog(android, page)]
        missing = [value for value in CAPTURE_DURATIONS if value not in shown]
        assert not missing, '点击视频时长区域后弹窗缺少档位 %s（实际 %s）。' % (missing, shown)
        android.capture('video-duration-dialog-opened')
        close_duration_dialog(android, page)
        request.node.user_properties.append(
            ('studio_detail', '点击视频时长区域弹出设置弹窗，档位 %s 全部显示。' % '/'.join(CAPTURE_DURATIONS)))
    guard(android, request, action)


# ---- Cam_015 视频水印默认开启 ----
def cam_015(android, request):
    guard(android, request, lambda: switch_default_case(
        android, request, 'video_watermark_switch', '视频水印', True, 'Cam_015'))


# ---- Cam_016 视频水印开关切换 ----
def cam_016(android, request):
    guard(android, request, lambda: switch_toggle_case(
        android, request, 'video_watermark_switch', '视频水印', 'Cam_016',
        '开关切换为开启状态', '开关切换为关闭状态'))


# ---- Cam_018 开启水印后导入视频添加水印 ----
def cam_018(android, request):
    guard(android, request, lambda: import_video_watermark_case(android, request, 'Cam_018', True))


# ---- Cam_019 关闭水印后导入视频不添加水印 ----
def cam_019(android, request):
    guard(android, request, lambda: import_video_watermark_case(android, request, 'Cam_019', False))


# ---- Cam_022 自动保存到相册默认关闭 ----
def cam_022(android, request):
    guard(android, request, lambda: switch_default_case(
        android, request, 'auto_save_album_switch', '自动保存到相册', False, 'Cam_022',
        '另外：用例标题为「自动保存到相册默认开启」，预期步骤写「默认为关闭状态」，'
        '两者矛盾，这里按预期步骤（关闭）判定。'))


# ---- Cam_023 自动保存到相册开关切换 ----
def cam_023(android, request):
    guard(android, request, lambda: switch_toggle_case(
        android, request, 'auto_save_album_switch', '自动保存到相册', 'Cam_023',
        '开关切换为开启状态', '开关切换为关闭状态'))


# ---- Cam_025 开启后导入图片自动保存到相册 ----
def cam_025(android, request):
    def action():
        gallery = GalleryPage(android)
        set_switch(android, 'auto_save_album_switch', '自动保存到相册', True)
        set_switch(android, 'photo_watermark_switch', '照片水印', True)
        drain_pending(android, gallery)
        before = gallery.phone_album_rows('image')
        path = fresh_media(android, gallery, 'image')
        added = wait_album_added(gallery, 'image', before, 1)
        assert len(added) == 1, '开启自动保存后导入照片，系统相册新增 %d 个图片，期望 1 个（ID %s）。' \
            % (len(added), sorted(added))
        media_id = sorted(added)[0]
        require_watermark(android, gallery, album_image(android, media_id),
                          'auto-saved-phone-album-image', True,
                          '自动保存到系统相册的照片（ID %s）' % media_id)
        android.capture('Cam_025-auto-saved')
        request.node.user_properties.append(
            ('studio_detail', '自动保存与照片水印均开启时导入照片 %s，系统相册新增图片 %s 且检出 DPVR 水印。'
             % (os.path.basename(path), media_id)))
        review(request, '用例标题是「导入图片自动保存到相册」，步骤却写「点击下载按钮」；'
                        '自动保存由导入触发，已保存的媒资再次下载会被 require_unsaved_files 拦住，'
                        '因此按标题以导入后的系统相册新增图片校验，未重复点下载。')
    guard(android, request, action)


# ---- Cam_026 开启后导入视频自动保存到相册 ----
def cam_026(android, request):
    guard(android, request, lambda: import_video_autosave_case(android, request, 'Cam_026', True))


# ---- Cam_027 开启后导入图片+视频自动保存到相册 ----
def cam_027(android, request):
    def action():
        gallery = GalleryPage(android)
        set_switch(android, 'auto_save_album_switch', '自动保存到相册', True)
        set_switch(android, 'photo_watermark_switch', '照片水印', True)
        set_switch(android, 'video_watermark_switch', '视频水印', True)
        drain_pending(android, gallery)
        before = {kind: gallery.phone_album_rows(kind) for kind in ('image', 'video')}
        base = gallery.stable_media_baseline()
        command = BleMediaCommands(android)
        gallery.open_home()
        command.take_photo(2)
        android.assert_wait(lambda: gallery.pending_count_or_zero('home'), base + 2,
                            '2 张照片待导入媒资数量', 180, lambda actual, expected: actual >= expected)
        command.record_video(count=2, duration=10)
        android.assert_wait(lambda: gallery.pending_count_or_zero('home'), base + 4,
                            '2 段视频待导入媒资数量', 300, lambda actual, expected: actual >= expected)
        gallery.import_from('home', timeout=600)
        images = wait_album_added(gallery, 'image', before['image'], 2)
        videos = wait_album_added(gallery, 'video', before['video'], 2)
        assert len(images) == 2, '系统相册新增图片 %d 个，期望 2 个（ID %s）。' % (len(images), sorted(images))
        assert len(videos) == 2, '系统相册新增视频 %d 个，期望 2 个（ID %s）。' % (len(videos), sorted(videos))
        for media_id in sorted(images):
            require_watermark(android, gallery, album_image(android, media_id),
                              'auto-saved-phone-album-image', True,
                              '自动保存到系统相册的照片（ID %s）' % media_id)
        with tempfile.TemporaryDirectory() as folder:
            for media_id in sorted(videos):
                check_video_watermark(android, gallery, album_video(android, media_id, folder), True,
                                      '自动保存到系统相册的视频（ID %s）' % media_id,
                                      'Cam_027-%s' % media_id)
        android.capture('Cam_027-auto-saved')
        request.node.user_properties.append(
            ('studio_detail', '自动保存与照片/视频水印均开启时导入 2 张照片 + 2 段视频，系统相册新增图片 %s、'
                              '视频 %s，全部检出 DPVR 水印。' % (sorted(images), sorted(videos))))
        review(request, '混合媒资通过首页「导入」触发自动保存完成，未在相册批量态再次点 Download'
                        '（已自动保存的媒资重复下载会被 require_unsaved_files 拦住）；'
                        '「选择多张照片和多个视频」这一步以导入整批媒资等价覆盖，需人工确认批量下载路径。')
    guard(android, request, action)


# ---- Cam_028 关闭后导入资源不保存到相册 ----
def cam_028(android, request):
    def action():
        gallery = GalleryPage(android)
        set_switch(android, 'auto_save_album_switch', '自动保存到相册', False)
        drain_pending(android, gallery)
        before = {kind: gallery.phone_album_rows(kind) for kind in ('image', 'video')}
        base = gallery.stable_media_baseline()
        command = BleMediaCommands(android)
        gallery.open_home()
        command.take_photo()
        android.assert_wait(lambda: gallery.pending_count_or_zero('home'), base + 1,
                            '照片待导入媒资数量', 180, lambda actual, expected: actual >= expected)
        command.record_video(duration=10)
        android.assert_wait(lambda: gallery.pending_count_or_zero('home'), base + 2,
                            '视频待导入媒资数量', 300, lambda actual, expected: actual >= expected)
        gallery.import_from('home', timeout=600)
        # 负向判定：两次间隔复查，避免自动保存延迟写入被漏判。
        for delay in (10, 10):
            time.sleep(delay)
            actual = {kind: gallery.phone_album_rows(kind) for kind in ('image', 'video')}
            assert actual['image'] == before['image'], \
                '自动保存关闭时导入照片仍写入系统相册：%s' % sorted(actual['image'] - before['image'])
            assert actual['video'] == before['video'], \
                '自动保存关闭时导入视频仍写入系统相册：%s' % sorted(actual['video'] - before['video'])
        android.capture('Cam_028-no-album-write')
        request.node.user_properties.append(
            ('studio_detail', '自动保存关闭时导入 1 张照片 + 1 段视频，系统相册图片（%d）与视频（%d）数量不变，'
                              '导入后 10 秒、20 秒各复查一次。' % (len(before['image']), len(before['video']))))
        review(request, '「系统相册没有新增」是负向判定：若 APP 延迟写入超过 20 秒会被误判为通过，'
                        '已做两次间隔复查，建议人工再确认一次系统相册。')
    guard(android, request, action)


# ---- Cam_029 视频时长弹窗 UI ----
def cam_029(android, request):
    def action():
        page = capture_page(android)
        shown = [element.text.strip() for element in open_duration_dialog(android, page)]
        missing = [value for value in CAPTURE_DURATIONS if value not in shown]
        assert not missing, '视频时长弹窗缺少档位 %s（实际 %s）。' % (missing, shown)
        body = texts(android)
        assert 'Video Duration' in body, '弹窗未显示标题 Video Duration；页面文案：%s。' % body[:12]
        assert any('Recording ends automatically' in value for value in body), \
            '弹窗缺少顶部说明文案「Recording ends automatically at the set duration.」；页面文案：%s。' % body[:12]
        # 用例文案是「Device may warm up during extended」，1.0.3 的字符串资源实际是
        # 「Device may heat up while recording.」；两者都认，差异记 review 交人工确认。
        assert any(word in value.lower() for value in body for word in ('warm up', 'heat up')), \
            '弹窗缺少 9Min/12Min 下方的高温提示（warm up / heat up）；页面文案：%s。' % body[:12]
        hint = page.current_duration('video_duration')
        selected = page._selected_duration()
        assert selected == hint, '弹窗内选中档位 %r 与行内现值 %r 不一致。' % (selected, hint)
        ratios = {element.text.strip(): yellow_ratio(android, element)
                  for element in page._duration_options()}
        assert hint in ratios, '弹窗内未找到当前档位 %r 的选项。' % hint
        others = max([value for key, value in ratios.items() if key != hint] or [0.0])
        assert ratios[hint] > 0, \
            '当前选中项 %s 未显示黄色高亮；各项黄色像素占比 %s。' % (hint, ratios)
        assert ratios[hint] > others, \
            '当前选中项 %s 的黄色高亮不突出：选中项 %.4f，其它项最高 %.4f。' % (hint, ratios[hint], others)
        android.capture('video-duration-dialog')
        close_duration_dialog(android, page)
        request.node.user_properties.append(
            ('studio_detail', '视频时长弹窗标题 Video Duration、顶部说明与 6 个档位齐全；当前档位 %s 黄色高亮'
                              '且与行内值一致（黄色像素占比 %.4f，其它项最高 %.4f）。' % (hint, ratios[hint], others)))
        review(request, '弹窗标题/说明按整页可见文案匹配，无法与背后同名行标题区分；'
                        '「勾选标记」未单独断言，黄色高亮按选中项与其它项的截图像素占比对比判定，'
                        '阈值基于经验，建议人工核对一次截图；'
                        '用例 1.5 文案「Device may warm up during extended」与 1.0.3 字符串资源'
                        '「Device may heat up while recording.」不一致，已放宽为匹配 warm up/heat up，'
                        '且未验证该提示只出现在 9Min/12Min 下方；'
                        '1.3「显示效果与 UI 设计一致」无设计稿基线，只校验六个档位齐全。')
    guard(android, request, action)


# ---- Cam_030 选择 15S ----
def cam_030(android, request):
    guard(android, request, lambda: duration_value_case(android, request, 'Cam_030', '15S'))


# ---- Cam_031 选择 30S ----
def cam_031(android, request):
    guard(android, request, lambda: duration_value_case(android, request, 'Cam_031', '30S'))


# ---- Cam_032 选择 1Min ----
def cam_032(android, request):
    guard(android, request, lambda: duration_value_case(android, request, 'Cam_032', '1Min'))


# ---- Cam_033 选择 3Min ----
def cam_033(android, request):
    guard(android, request, lambda: duration_value_case(android, request, 'Cam_033', '3Min'))


# ---- Cam_034 选择 9Min ----
def cam_034(android, request):
    guard(android, request, lambda: duration_value_case(android, request, 'Cam_034', '9Min'))


# ---- Cam_035 选择 12Min ----
def cam_035(android, request):
    guard(android, request, lambda: duration_value_case(android, request, 'Cam_035', '12Min'))


# ---- Cam_046 照片水印开启 + 自动保存开启 ----
def cam_046(android, request):
    guard(android, request, lambda: import_photo_autosave_case(android, request, 'Cam_046', True))


# ---- Cam_047 照片水印关闭 + 自动保存开启 ----
def cam_047(android, request):
    guard(android, request, lambda: import_photo_autosave_case(android, request, 'Cam_047', False))


# ---- Cam_048 视频水印开启 + 自动保存开启 ----
def cam_048(android, request):
    guard(android, request, lambda: import_video_autosave_case(android, request, 'Cam_048', True))


# ---- Cam_049 视频水印关闭 + 自动保存开启 ----
def cam_049(android, request):
    guard(android, request, lambda: import_video_autosave_case(android, request, 'Cam_049', False))


HANDLERS.update({
    'Cam_001': cam_001,
    'Cam_002': cam_002,
    'Cam_003': cam_003,
    'Cam_005': cam_005,
    'Cam_006': cam_006,
    'Cam_007': cam_007,
    'Cam_008': cam_008,
    'Cam_009': cam_009,
    'Cam_010': cam_010,
    'Cam_013': cam_013,
    'Cam_014': cam_014,
    'Cam_015': cam_015,
    'Cam_016': cam_016,
    'Cam_018': cam_018,
    'Cam_019': cam_019,
    'Cam_022': cam_022,
    'Cam_023': cam_023,
    'Cam_025': cam_025,
    'Cam_026': cam_026,
    'Cam_027': cam_027,
    'Cam_028': cam_028,
    'Cam_029': cam_029,
    'Cam_030': cam_030,
    'Cam_031': cam_031,
    'Cam_032': cam_032,
    'Cam_033': cam_033,
    'Cam_034': cam_034,
    'Cam_035': cam_035,
    'Cam_046': cam_046,
    'Cam_047': cam_047,
    'Cam_048': cam_048,
    'Cam_049': cam_049,
})



