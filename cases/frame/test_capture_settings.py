"""Frame 拍摄设置类用例（Cam_001~005 / Cam_008~012）。

入口与 VisionRay 的差异：Frame 首页右上角 Setting 齿轮进 Setting 页，
拍摄开关与时长都平铺在该页（HomeDevicePage.setting() 已兼容），
其余逻辑（水印、自动保存、时长）直接参照 VisionRay cases/g_series/test_settings.py。
"""
import sys
import time
import pytest

from studio.errors import TestBlocked, WaitTimeout
from studio.ble_commands import BleMediaCommands
from studio.gallery import GalleryPage
from studio.home_device import HomeDevicePage
from studio.settings import SettingsPage


def run(android, action):
    try:
        action()
    except TestBlocked as exc:
        android.capture('capture-settings-blocked')
        pytest.skip(str(exc))


def _prepare_watermarked_photo(android):
    page = SettingsPage(android)
    page.capture()
    page.toggle_round_trip('photo_watermark_switch')
    page.on('photo_watermark_switch')
    from cases.frame.test_gallery import prepare_new_imported_media
    gallery = GalleryPage(android)
    prepare_new_imported_media(gallery, 'image')
    return gallery


# ---- DPVRFrames_0060 / Cam_001：开启水印后下载照片添加水印 ----
def test_photo_watermark_download(android):
    def action():
        gallery = _prepare_watermarked_photo(android)
        gallery.assert_downloaded_image_watermark(gallery.download_and_assert_phone_added('image'))
    run(android, action)


# ---- DPVRFrames_0061 / Cam_002：开启水印后分享照片添加水印 ----
def test_photo_watermark_share(android):
    def action():
        gallery = _prepare_watermarked_photo(android)
        gallery.share()
        gallery.assert_share_sheet_watermark()
        android.driver.press_keycode(4)
        android.ensure_foreground()
    run(android, action)


# ---- DPVRFrames_0062 / Cam_003：开启水印后导入视频添加水印 ----
def test_video_watermark(android, record_property):
    def check_watermark():
        page = SettingsPage(android)
        page.capture()
        page.toggle_round_trip('video_watermark_switch')
        page.on('video_watermark_switch')
        gallery = GalleryPage(android)
        before, videos = gallery.pending_count_or_zero('home'), gallery.gallery_media_count()['video']
        duration = 10
        BleMediaCommands(android).record_video(duration=duration)
        try:
            android.assert_wait(lambda: gallery.pending_count_or_zero('home'), before + 1,
                                '录像后首页待导入媒资数量', duration + 180,
                                lambda actual, expected: actual >= expected)
            gallery.import_from('home', timeout=max(300, duration + 180))
            imported_at = time.monotonic()
            android.assert_wait(lambda: gallery.gallery_media_count()['video'], videos + 1,
                                'APP 媒资库视频数量', duration + 180,
                                lambda actual, expected: actual >= expected)
        except WaitTimeout:
            raise AssertionError(f'录像 {duration} 秒后未在预留时间内完成导入；'
                                 f'导入前视频 {videos} 个，当前 {gallery.gallery_media_count()["video"]} 个。') from None
        # Frame 的 BLE 导入与详情页刷新明显慢于参考框架：水印本身能检出，
        # 但 VisionRay 的 120 秒时限在这里偏紧，放宽到 300 秒（用例只要求加水印，无时限要求）。
        limit = 300
        deadline = imported_at + limit
        timings = []
        gallery.preview_latest('video')
        gallery.play_pause()
        while True:
            try:
                gallery.assert_visionray_watermark(video=True)
                elapsed = time.monotonic() - imported_at
                timings.append(f'播放后暂停帧水印首次检出耗时 {elapsed:.2f} 秒')
                detail = f'录制 {duration} 秒视频；自导入成功起计时，限时 {limit} 秒；' + '；'.join(timings)
                record_property('studio_detail', detail)
                android.log('video-watermark-timing', {'stage': '播放后暂停帧', 'seconds_since_import': elapsed,
                                                       'recording_seconds': duration, 'limit_seconds': limit})
                break
            except AssertionError as error:
                if time.monotonic() >= deadline:
                    record_property('studio_detail', f'录制 {duration} 秒视频；导入成功后水印检查超时；'
                                    + '；'.join(timings))
                    raise AssertionError(f'视频已导入，但播放后暂停帧在导入成功后 {limit} 秒内'
                                         f'仍未识别到水印：{error}') from None
                time.sleep(min(5, max(0, deadline - time.monotonic())))
                android.driver.press_keycode(4)
                gallery.preview_latest('video')
                gallery.play_pause()

    def action():
        try:
            check_watermark()
        finally:
            original_error = sys.exc_info()[1]
            try:
                page = SettingsPage(android)
                page.capture()
                page.off('video_watermark_switch')
            except Exception as error:
                if original_error is None:
                    raise
                android.log('video-watermark-cleanup-failed', str(error))
    run(android, action)


# ---- DPVRFrames_0063 / Cam_004：自动保存相册，导入图片+视频自动保存 ----
def test_auto_save_album(android):
    def action():
        page = SettingsPage(android)
        page.capture()
        page.toggle_round_trip('auto_save_album_switch')
        page.on('auto_save_album_switch')
        # 验证自动保存本身，先关水印避免混入水印用例判断。
        page.off('photo_watermark_switch')
        page.off('video_watermark_switch')
        gallery = GalleryPage(android)
        images = gallery.phone_album_count('image')
        videos = gallery.phone_album_count('video')
        command = BleMediaCommands(android)
        before = gallery.stable_media_baseline()
        command.take_photo()
        android.assert_wait(lambda: gallery.pending_count_or_zero('home'), before + 1,
                            '拍照后首页待导入媒资数量', 300, lambda actual, expected: actual >= expected)
        gallery.import_from('home')
        android.assert_wait(lambda: gallery.phone_album_count('image'), images + 1,
                            '导入后手机相册图片数量', 300, lambda actual, expected: actual >= expected)
        before = gallery.stable_media_baseline()
        command.record_video()
        android.assert_wait(lambda: gallery.pending_count_or_zero('home'), before + 1,
                            '录像后首页待导入媒资数量', 300, lambda actual, expected: actual >= expected)
        gallery.import_from('home')
        android.assert_wait(lambda: gallery.phone_album_count('video'), videos + 1,
                            '导入后手机相册视频数量', 300, lambda actual, expected: actual >= expected)
    run(android, action)


# 时长用例：Cam_005=12min、Cam_008=15s、Cam_009=30s、Cam_010=1min、Cam_011=3min、Cam_012=9min
# 弹窗选项文案为 15S/30S/1Min/3Min/9Min/12Min。
DURATION_CASES = [
    ('Cam_005', '12Min', 720),
    ('Cam_008', '15S', 15),
    ('Cam_009', '30S', 30),
    ('Cam_010', '1Min', 60),
    ('Cam_011', '3Min', 180),
    ('Cam_012', '9Min', 540),
]


def _capture_video_duration(android, label, expected, seconds):
    def action():
        page = SettingsPage(android)
        page.capture()
        # 用例要求走弹窗选择；若当前已是目标值，先切到另一档再切回，确保完整验证。
        hints = [e.text for e in android.driver.find_elements('id', page.package + ':id/tv_hint') if e.is_displayed()]
        if expected in hints:
            other = next(v for v in ('12Min', '15S', '30S', '1Min', '3Min', '9Min') if v != expected)
            page.set_duration('video_duration', other)
        page.set_duration('video_duration', expected)
        android.log('capture-duration-selected', {'case': label, 'label': expected, 'seconds': seconds})
        gallery = GalleryPage(android)
        before = gallery.stable_media_baseline()
        BleMediaCommands(android).record_video(duration=seconds)
        # 长录像同步和导入各按录像时长加 3 分钟等待；每 5 分钟检查一次。
        for i in range(4):
            if gallery.pending_count_or_zero('home') >= before + 1:
                break
            if i < 3:
                BleMediaCommands(android)._hold(300)
        else:
            raise AssertionError('录像结束后 15 分钟内未出现新增媒资。')
        gallery.import_from('home', timeout=seconds + 180)
        gallery.assert_latest_video_duration(seconds, 5)
    run(android, action)


@pytest.mark.parametrize('label,expected,seconds', DURATION_CASES,
                         ids=[c[0] for c in DURATION_CASES])
def test_capture_video_duration(android, label, expected, seconds):
    _capture_video_duration(android, label, expected, seconds)
