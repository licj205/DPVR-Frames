"""Frame G04 媒资导入、G05 空间（IMP_001~004 / Space_001）。

移植自 VisionRay cases/g_series/test_gallery.py；
Frame 的 BleMediaCommands 已支持 G1/G3/G6，GalleryPage 按 Frame 包名配置。
缺少原表指定媒资时明确 BLOCKED。
"""
import pytest

from studio.errors import TestBlocked, WaitTimeout
from studio.gallery import GalleryPage
from studio.ble_commands import BleMediaCommands


@pytest.fixture
def gallery(android):
    return GalleryPage(android)


def run(page, action):
    try:
        action()
        page.a.capture('gallery-passed')
    except TestBlocked as exc:
        page.a.capture('gallery-blocked')
        pytest.skip(str(exc))


def prepare_three_pending_media(page):
    """每种媒体各产生一条，并在每一步校验首页与空间页卡片的累加数量。"""
    media = BleMediaCommands(page.a)
    # 基线取眼镜上报的真实计数：UI 首页通知会滞后上报，历史遗留媒资时 UI
    # 可能仍显示 0，直接读 UI 会让后续 baseline+1 判定全部超时。
    baseline = page.stable_media_baseline()
    page.a.log('pending-media-baseline', baseline)
    kinds = (('拍照', media.take_photo), ('录像', media.record_video), ('录音', media.record_audio))
    for expected, (kind, action) in enumerate(kinds, baseline + 1):
        action()
        try:
            page.a.wait(lambda: page.pending_count_or_zero('home') == expected,
                        '首页待导入媒资数量更新', 60)
        except WaitTimeout:
            home = page.pending_count_or_zero('home')
            gallery = page.pending_count_or_zero('gallery')
            raise AssertionError(f'{kind}后待导入媒资数量未按预期增加：期望 {expected}，'
                                 f'首页实际 {home}、空间页实际 {gallery}。') from None
        page.assert_pending_counts(expected)
    return baseline + 3


def restart_app(page):
    page.a.restart()


# ---- DPVRFrames_0042 / IMP_001：APP启动，发现新媒资 ----
def test_import_card_on_home_and_gallery(gallery):
    def action():
        expected = prepare_three_pending_media(gallery)
        restart_app(gallery)
        counts = {'home': 0, 'gallery': 0}

        def restored():
            counts['home'] = gallery.pending_count_or_zero('home')
            if counts['home'] == expected:
                counts['gallery'] = gallery.pending_count_or_zero('gallery')
            return counts == {'home': expected, 'gallery': expected}

        try:
            gallery.a.wait(restored, 'APP 重启后首页与空间页媒资数量恢复', 30)
        except WaitTimeout:
            counts = {surface: gallery.pending_count_or_zero(surface) for surface in ('home', 'gallery')}
            raise AssertionError(f'APP 重启后 30 秒媒资数量未恢复：期望首页和空间页各 {expected}，'
                                 f'实际首页 {counts["home"]}、空间页 {counts["gallery"]}。') from None
        gallery.a.log('pending-media-count', counts)
    run(gallery, action)


# ---- DPVRFrames_0043 / IMP_002：APP已启动，新增媒资 ----
def test_each_media_updates_import_count(gallery):
    def action():
        prepare_three_pending_media(gallery)
    run(gallery, action)


def assert_import_increment(page, surface):
    # 模块单独执行时没有上一条用例留下待导入媒资，先生成可导入的三类测试数据。
    if page.stable_media_baseline() == 0:
        prepare_three_pending_media(page)
    before = page.imported_totals()
    imported = page.import_from(surface)
    after = page.imported_totals()
    assert after['total'] == before['total'] + imported, (
        f'导入总数增量不符：导入前 {before["total"]}，卡片待导入 {imported}，导入后 {after["total"]}。')
    assert after['image'] + after['video'] + after['recorder'] == after['total']


# ---- DPVRFrames_0044 / IMP_003：混合导入-首页 ----
def test_import_from_home(gallery):
    def action():
        assert_import_increment(gallery, 'home')
    run(gallery, action)


# ---- DPVRFrames_0045 / IMP_004：混合导入-空间 ----
def test_import_from_gallery(gallery):
    def action():
        assert_import_increment(gallery, 'gallery')
    run(gallery, action)


def prepare_new_imported_media(gallery, kind, duration=15):
    """下载/删除验证只使用本用例新建媒资，避免历史文件已存在于手机相册。"""
    from studio.settings import SettingsPage
    settings = SettingsPage(gallery.a)
    settings.capture()
    if settings.switch_state('auto_save_album_switch'):
        settings.one('auto_save_album_switch').click()
        gallery.a.assert_wait(lambda: settings.switch_state('auto_save_album_switch'), False,
                              '手动下载前关闭自动保存', 8)
    # 基线统一取眼镜上报的真实计数，避免首页通知滞后导致 before+1 判定失真。
    if gallery.stable_media_baseline():
        gallery.import_from('home')
    previous = set(gallery.imported_files(kind).values())
    command = BleMediaCommands(gallery.a)
    before = gallery.stable_media_baseline()
    if kind == 'image':
        command.take_photo()
    else:
        command.record_video(duration=duration)
    gallery.a.assert_wait(lambda: gallery.pending_count_or_zero('home'), before + 1,
                          f'BLE {"录像" if kind == "video" else "拍照"}后首页待导入媒资数量',
                          120 if kind == 'video' else 60, lambda actual, expected: actual >= expected)
    gallery.import_from('home')
    files = set(gallery.imported_files(kind).values()) - previous
    if len(files) != 1:
        raise TestBlocked('本轮未生成唯一的新媒资，无法保证后续校验不重复。')
    gallery.download_source = next(iter(files))
    gallery.require_unsaved_files(files)
    gallery.preview_latest(kind)


# ---- DPVRFrames_0046 / Space_001：同时删除手机相册内容（部分下载场景）----
def test_delete_image_and_video_from_app_and_phone(gallery):
    def action():
        for kind in ('image', 'video'):
            prepare_new_imported_media(gallery, kind)
            gallery.delete_current_and_assert_absent(True)
    run(gallery, action)


# ---- DPVRFrames_0048 / Space_003：仅删除APP相册 ----
def test_delete_image_from_app(gallery):
    def action():
        prepare_new_imported_media(gallery, 'image')
        gallery.delete_current_and_assert_absent(False)
    run(gallery, action)


# ---- DPVRFrames_0049 / Space_004：同时删除手机相册内容（图片）----
def test_delete_image_from_app_and_phone(gallery):
    def action():
        prepare_new_imported_media(gallery, 'image')
        gallery.delete_current_and_assert_absent(True)
    run(gallery, action)


# ---- DPVRFrames_0050 / Space_005：G系列下载验证（图片）----
def test_download_image(gallery):
    def action():
        prepare_new_imported_media(gallery, 'image')
        gallery.download_and_assert_phone_added('image')
    run(gallery, action)


# ---- DPVRFrames_0051 / Space_006：视频播放/暂停 ----
def test_video_playback(gallery):
    def action():
        prepare_new_imported_media(gallery, 'video', duration=60)
        gallery.play_pause()
    run(gallery, action)


# ---- DPVRFrames_0052 / Space_007：G系列下载验证（视频）----
def test_download_video(gallery):
    def action():
        prepare_new_imported_media(gallery, 'video')
        gallery.download_and_assert_phone_added('video')
    run(gallery, action)


# ---- DPVRFrames_0053 / Space_008：同时删除手机相册内容（视频）----
def test_delete_video_from_app_and_phone(gallery):
    def action():
        prepare_new_imported_media(gallery, 'video')
        gallery.delete_current_and_assert_absent(True)
    run(gallery, action)
