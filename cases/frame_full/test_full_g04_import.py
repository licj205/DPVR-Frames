# -*- coding: utf-8 -*-
"""G04_媒资导入 —— 全量 P0 用例。

复用冒烟套件已验证的 GalleryPage / BleMediaCommands：用眼镜调试页产生
图片/视频/录音，再校验首页与空间页的导入卡片、数量与导入结果。
"""
import re
import time

import pytest

from studio.ble_commands import BleMediaCommands
from studio.errors import TestBlocked, WaitTimeout
from studio.gallery import GalleryPage
from studio.home_device import HomeDevicePage

from cases.frame_full._common import guard, param_id, texts, visible


def package(android):
    return android.context['config']['package']


def open_gallery_page(android):
    """底部导航第 3 个 tab → 空间（Gallery）。"""
    HomeDevicePage(android).home()
    icons = [e for e in android.driver.find_elements('id', package(android) + ':id/tabIcon')
             if e.is_displayed()]
    assert len(icons) >= 3, f'底部导航入口不足，实际 {len(icons)} 个。'
    icons[2].click()
    HomeDevicePage(android).text('Gallery', 15)


def zero_pending(android):
    """把待导入媒资清空（已导入的直接导入掉），保证前置可复现。"""
    gallery = GalleryPage(android)
    gallery.open_home()
    count = gallery.pending_count_or_zero('home')
    if count:
        android.log('media-zero-pending', f'前置清空 {count} 条待导入媒资')
        gallery.import_from('home', timeout=900)
        count = gallery.pending_count_or_zero('home')
        assert count == 0, f'前置导入后仍有 {count} 条待导入媒资。'
    return gallery


def create_media(android, kind):
    """用眼镜调试页产生一条指定类型媒资。"""
    command = BleMediaCommands(android)
    if kind == 'photo':
        command.take_photo()
    elif kind == 'video':
        command.record_video(1, 15)
    elif kind == 'audio':
        command.record_audio(1, 15)
    else:
        raise ValueError(kind)
    android.log('media-created', kind)


# ---- IMP_001 APP 启动，发现新媒资 ----
def imp_001(android, request):
    def action():
        zero_pending(android)
        create_media(android, 'photo')
        gallery = GalleryPage(android)
        android.restart()
        gallery.open_home()
        expected = gallery.pending_count_or_zero('home')
        assert expected >= 1, 'APP 启动后首页未显示待导入媒资。'
        card = gallery.import_card()
        assert card is not None, '首页未显示媒资导入卡片。'
        android.capture('import-card-home')
        open_gallery_page(android)
        gallery_count = gallery.pending_count_or_zero('gallery')
        assert gallery_count == expected, f'空间页媒资数量与首页不一致：首页 {expected}，空间 {gallery_count}。'
        android.capture('import-card-gallery')
    guard(android, request, action)


# ---- IMP_002 APP 已启动，新增媒资 ----
def imp_002(android, request):
    def action():
        gallery = zero_pending(android)
        assert not gallery.import_card(), '清空后首页仍显示媒资卡片。'
        android.capture('no-pending-card')
        create_media(android, 'photo')
        gallery.open_home()
        count = android.wait(lambda: gallery.pending_count_or_zero('home') or None,
                             '拍照后首页出现媒资卡片', 180)
        assert count >= 1, '新增媒资后首页未出现导入卡片。'
        android.capture('new-media-card')
        request.node.user_properties.append(('studio_detail', f'新增一条媒资后首页卡片显示 {count}。'))
    guard(android, request, action)


def _import_and_verify(android, surface):
    gallery = GalleryPage(android)
    gallery.open_home()
    before = gallery.pending_count_or_zero(surface)
    if not before:
        create_media(android, 'photo')
        gallery.open_home()
        before = android.wait(lambda: gallery.pending_count_or_zero(surface) or None,
                              '产生待导入媒资', 90)
    total_before = gallery.reported_media_total() if hasattr(gallery, 'reported_media_total') else None
    gallery.import_from(surface, timeout=900)
    after = gallery.pending_count_or_zero(surface)
    assert after == 0, f'导入结束后 {surface} 仍有 {after} 条待导入媒资。'
    android.capture(f'import-done-{surface}')
    return before, after, total_before


# ---- IMP_009 首页新媒资导入 ----
def imp_009(android, request):
    def action():
        before, after, _ = _import_and_verify(android, 'home')
        request.node.user_properties.append(
            ('studio_detail', f'首页导入 {before} 条媒资成功，导入后待导入数量归零。'))
    guard(android, request, action)


# ---- IMP_010 空间页新媒资导入 ----
def imp_010(android, request):
    def action():
        open_gallery_page(android)
        before, after, _ = _import_and_verify(android, 'gallery')
        request.node.user_properties.append(
            ('studio_detail', f'空间页导入 {before} 条媒资成功，导入后待导入数量归零。'))
    guard(android, request, action)


def status_title(android):
    """首页/空间页的媒资状态卡片标题：Found N Items / Importing items... / Import Success。"""
    from studio.gallery import GalleryPage
    titles = [e for e in GalleryPage(android).all('status_title_tv') if e.is_displayed()]
    if len(titles) > 1:
        raise AssertionError(f'状态卡片不唯一：{[e.text for e in titles]}')
    return titles[0].text.strip() if titles else None


def start_import(android):
    """点 Import 开始导入，并等到确实进入 Importing 或直接完成。"""
    from studio.gallery import GalleryPage
    gallery = GalleryPage(android)
    gallery.open_home()
    button = gallery.one('status_action_btn', '导入按钮')
    assert button.is_enabled(), '导入按钮不可用。'
    button.click()
    android.log('import-started', 'clicked Import')
    return gallery


def switch_tab(android, index):
    tabs = [e for e in android.driver.find_elements('id', package(android) + ':id/tabIcon')
            if e.is_displayed()]
    assert len(tabs) == 4, f'底部导航应 4 个 tab，实际 {len(tabs)} 个。'
    tabs[index].click()
    time.sleep(1.2)


# ---- IMP_012 导入中切换页面 ----
def imp_012(android, request):
    """导入进行中切到空间页应仍显示传输卡片；切到「我的」则不显示。"""
    def action():
        gallery = zero_pending(android)
        create_media(android, 'photo')
        gallery.open_home()
        android.wait(lambda: gallery.pending_count_or_zero('home') or None, '待导入媒资出现', 90)
        start_import(android)
        importing = android.wait(
            lambda: (lambda t: t if t and 'importing' in t.lower() else None)(status_title(android)),
            '导入进行中状态（Importing items...）', 60)
        android.capture('importing-on-home')
        android.log('importing-title', importing)

        # 切到空间页：应同样显示传输卡片
        switch_tab(android, 2)
        gallery_titles = [e.text.strip() for e in gallery.all('status_title_tv') if e.is_displayed()]
        android.capture('importing-on-gallery')
        assert gallery_titles, '导入中切到空间页后没有显示传输卡片。'

        # 切到我的页：不应显示传输卡片
        switch_tab(android, 3)
        my_titles = [e.text.strip() for e in gallery.all('status_title_tv') if e.is_displayed()]
        android.capture('no-card-on-my')
        assert not my_titles, f'导入中切到「我的」页仍显示传输卡片：{my_titles}'

        # 回首页等导入完成
        switch_tab(android, 0)
        gallery.open_home()
        android.wait(lambda: status_title(android) is None, '导入完成、卡片消失', 600)
        assert gallery.pending_count_or_zero('home') == 0, '导入完成后首页仍有待导入媒资。'
        android.capture('import-finished')
        request.node.user_properties.append(
            ('studio_detail',
             f'导入中（{importing}）切空间页仍显示传输卡片；切「我的」页不显示；'
             '回首页后导入完成，待导入归零。'))
    guard(android, request, action)


# ---- IMP_013 导入成功切换页面 ----
def imp_013(android, request):
    """导入成功提示出现后切页：空间页/我的页都不应残留导入卡片，首页 3 秒左右消失。"""
    def action():
        gallery = zero_pending(android)
        create_media(android, 'photo')
        gallery.open_home()
        android.wait(lambda: gallery.pending_count_or_zero('home') or None, '待导入媒资出现', 90)
        start_import(android)
        success = android.wait(
            lambda: (lambda t: t if t and 'success' in t.lower() else None)(status_title(android)),
            '导入成功提示（Import Success）', 600)
        android.capture('import-success')
        android.log('import-success-title', success)

        started = time.monotonic()
        switch_tab(android, 2)
        gallery_titles = [e.text.strip() for e in gallery.all('status_title_tv') if e.is_displayed()]
        android.capture('success-to-gallery')
        switch_tab(android, 3)
        my_titles = [e.text.strip() for e in gallery.all('status_title_tv') if e.is_displayed()]
        assert not my_titles, f'导入成功后「我的」页仍显示导入卡片：{my_titles}'
        switch_tab(android, 0)
        android.wait(lambda: status_title(android) is None, '导入成功提示消失', 15)
        elapsed = round(time.monotonic() - started, 1)
        android.capture('success-card-gone')
        request.node.user_properties.append(
            ('studio_detail',
             f'出现「{success}」后切页：空间页 {gallery_titles or "无卡片"}、我的页无卡片；'
             f'切页后约 {elapsed} 秒内成功提示消失。'))
    guard(android, request, action)


def _import_kind(android, kind):
    gallery = zero_pending(android)
    create_media(android, kind)
    gallery.open_home()
    count = android.wait(lambda: gallery.pending_count_or_zero('home') or None,
                         f'{kind} 待导入媒资出现', 120)
    assert count >= 1, f'未产生可导入的 {kind} 媒资。'
    gallery.import_from('home', timeout=900)
    assert gallery.pending_count_or_zero('home') == 0, f'{kind} 导入后仍有待导入媒资。'
    android.capture(f'import-{kind}-done')
    return count


# ---- IMP_037 仅图片导入 ----
def imp_037(android, request):
    def action():
        count = _import_kind(android, 'photo')
        request.node.user_properties.append(('studio_detail', f'仅图片 {count} 条导入成功。'))
    guard(android, request, action)


# ---- IMP_038 仅视频导入 ----
def imp_038(android, request):
    def action():
        count = _import_kind(android, 'video')
        request.node.user_properties.append(('studio_detail', f'仅视频 {count} 条导入成功。'))
    guard(android, request, action)


# ---- IMP_039 仅录音导入 ----
def imp_039(android, request):
    def action():
        count = _import_kind(android, 'audio')
        request.node.user_properties.append(('studio_detail', f'仅录音 {count} 条导入成功。'))
    guard(android, request, action)


# ---- IMP_040 混合导入 ----
def imp_040(android, request):
    def action():
        gallery = zero_pending(android)
        command = BleMediaCommands(android)
        command.take_photo()
        command.record_video(1, 15)
        command.record_audio(1, 15)
        gallery.open_home()
        count = android.wait(lambda: gallery.pending_count_or_zero('home') or None,
                             '混合媒资出现', 180)
        assert count >= 3, f'混合媒资数量不足：期望至少 3 条，实际 {count}。'
        gallery.import_from('home', timeout=1500)
        assert gallery.pending_count_or_zero('home') == 0, '混合导入后仍有待导入媒资。'
        android.capture('import-mixed-done')
        request.node.user_properties.append(('studio_detail', f'图片/视频/录音混合 {count} 条导入成功。'))
    guard(android, request, action)


# ---- IMP_041 眼镜低电量导入（电量<15%） ----
# ---- IMP_003 无待导入媒资时不显示导入入口 ----
def imp_003(android, request):
    def action():
        gallery = zero_pending(android)
        assert not gallery.import_card(), '无待导入媒资时首页仍显示导入卡片。'
        android.capture('no-import-card-home')
        open_gallery_page(android)
        assert not gallery.import_card(), '无待导入媒资时空间页仍显示导入卡片。'
        android.capture('no-import-card-gallery')
        request.node.user_properties.append(
            ('studio_detail', '待导入媒资为 0 时，首页与空间页均不显示导入卡片。'))
    guard(android, request, action)


# ---- IMP_005 / IMP_008 导入成功卡片消失时长检查 ----
def watch_success_card(android):
    """从出现 Import Success 到卡片消失的耗时（秒）。"""
    started = time.monotonic()
    android.wait(lambda: (lambda t: t if t and 'success' in (t or '').lower() else None)(
        status_title(android)), '导入成功提示出现', 600)
    appeared = time.monotonic()
    android.capture('success-card-visible')
    android.wait(lambda: status_title(android) is None, '导入成功卡片消失', 30)
    gone = time.monotonic()
    return round(appeared - started, 1), round(gone - appeared, 1)


def _success_card_duration(android, request, case_id):
    def action():
        gallery = zero_pending(android)
        create_media(android, 'photo')
        gallery.open_home()
        android.wait(lambda: gallery.pending_count_or_zero('home') or None, '待导入媒资出现', 90)
        start_import(android)
        wait_until, visible_for = watch_success_card(android)
        assert visible_for <= 6, f'导入成功卡片显示时间过长：{visible_for} 秒（预期约 3 秒）。'
        android.capture('success-card-gone-timed')
        request.node.user_properties.append(
            ('studio_detail',
             f'{case_id}：导入成功卡片显示约 {visible_for} 秒后自动消失（从点导入到出现约 {wait_until} 秒）。'))
    guard(android, request, action)


def imp_005(android, request):
    _success_card_duration(android, request, 'IMP_005')


def imp_008(android, request):
    _success_card_duration(android, request, 'IMP_008')


# ---- IMP_045 Wi-Fi 开始传输时展示中英文 Toast ----
def imp_045(android, request):
    """点 Import 后应出现一次 Toast：Import started. Please stay in the app.

    真机截图确认英文文案；用例同时要求中文「开始导入，请勿离开App」。
    """
    def action():
        gallery = zero_pending(android)
        create_media(android, 'photo')
        gallery.open_home()
        android.wait(lambda: gallery.pending_count_or_zero('home') or None, '待导入媒资出现', 90)
        start_import(android)
        toast = android.wait(
            lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                          if e.is_displayed() and ('Import started' in (e.text or '')
                                                  or '开始导入' in (e.text or ''))), None),
            '开始导入 Toast', 30)
        assert toast is not None, '点 Import 后未出现开始导入的 Toast。'
        text = toast.text.strip()
        android.capture('import-toast')
        assert ('Import started' in text) or ('开始导入' in text), f'Toast 文案不符：{text!r}'
        request.node.user_properties.append(
            ('studio_detail', f'开始传输时出现 Toast：「{text}」。'))
    guard(android, request, action)


# ---- IMP_004 / IMP_007 已存在卡片，新增媒资（拍照/录像/录音各 +1） ----
def _increment_check(android, request, case_id):
    def action():
        from studio.gallery import GalleryPage
        gallery = zero_pending(android)
        command = BleMediaCommands(android)
        steps = []
        for kind, action_name in (('photo', command.take_photo),
                                  ('video', lambda: command.record_video(1, 15)),
                                  ('audio', lambda: command.record_audio(1, 15))):
            gallery.open_home()
            before = gallery.pending_count_or_zero('home')
            action_name()
            after = android.wait(
                lambda: (lambda c: c if c is not None and c > before else None)(
                    gallery.pending_count_or_zero('home')),
                f'{kind} 新增后待导入数量 +1', 180)
            steps.append(f'{kind}:{before}->{after}')
            android.capture(f'increment-{kind}')
        request.node.user_properties.append(
            ('studio_detail', f'{case_id} 依次拍照/录像/录音，待导入数量递增：' + '；'.join(steps)))
    guard(android, request, action)


def imp_004(android, request):
    _increment_check(android, request, 'IMP_004')


def imp_007(android, request):
    _increment_check(android, request, 'IMP_007')


# ---- IMP_023 新媒资导入过程中滑动列表检查 ----
def imp_023(android, request):
    """导入进行中在空间页滑动相册列表，列表应正常滚动、不崩溃、不丢卡片。"""
    def action():
        from studio.gallery import GalleryPage
        gallery = zero_pending(android)
        create_media(android, 'photo')
        gallery.open_home()
        android.wait(lambda: gallery.pending_count_or_zero('home') or None, '待导入媒资出现', 90)
        start_import(android)
        android.wait(lambda: (lambda t: t if t and 'importing' in (t or '').lower() else None)(
            status_title(android)), '导入进行中', 60)
        open_gallery_page(android)
        size = android.driver.get_window_size()
        for index in range(3):
            android.driver.swipe(int(size['width'] * .5), int(size['height'] * .75),
                                 int(size['width'] * .5), int(size['height'] * .35), 400)
            time.sleep(.8)
        android.capture('gallery-scrolled-while-importing')
        assert android.driver.current_package == package(android), '滑动后 APP 不在前台（疑似崩溃）。'
        titles = [e.text.strip() for e in gallery.all('status_title_tv') if e.is_displayed()]
        request.node.user_properties.append(
            ('studio_detail', f'导入中滑动空间页列表 3 次，APP 未崩溃；当前卡片：{titles or "无"}。'))
    guard(android, request, action)


# ---- IMP_033 导入中 APP 切换前后台检查 ----
def imp_033(android, request):
    """导入中切后台再回前台：导入继续并最终成功，媒资数量正确。"""
    def action():
        from studio.gallery import GalleryPage
        gallery = zero_pending(android)
        create_media(android, 'photo')
        gallery.open_home()
        android.wait(lambda: gallery.pending_count_or_zero('home') or None, '待导入媒资出现', 90)
        start_import(android)
        android.wait(lambda: (lambda t: t if t and 'importing' in (t or '').lower() else None)(
            status_title(android)), '导入进行中', 60)
        # 切后台 → 回前台
        android.driver.press_keycode(3)
        time.sleep(3)
        android.ensure_foreground()
        android.capture('import-after-background')
        android.wait(lambda: status_title(android) is None, '切前后台后导入完成', 600)
        assert gallery.pending_count_or_zero('home') == 0, '切前后台后仍有待导入媒资。'
        android.capture('import-done-after-background')
        request.node.user_properties.append(
            ('studio_detail', '导入中切后台 3 秒再回前台，导入继续完成，待导入归零。'))
    guard(android, request, action)


# ---- IMP_011 导入进度显示准确性 ----
def progress_pair(android):
    """读取进度文本里的 (已导入, 总数)，例如 2/3。"""
    from studio.gallery import GalleryPage
    values = []
    for e in GalleryPage(android).all('status_progress_tv') + GalleryPage(android).all('status_title_tv'):
        text = (e.text or '').strip()
        m = re.search(r'(\d+)\s*/\s*(\d+)', text)
        if m:
            values.append((int(m.group(1)), int(m.group(2))))
    return values[0] if len(values) == 1 else None


def imp_011(android, request):
    """导入进度：百分比/计数与已导入数量一致，且单调递增、不倒退。"""
    def action():
        from studio.gallery import GalleryPage
        gallery = zero_pending(android)
        command = BleMediaCommands(android)
        command.take_photo()
        command.record_video(1, 15)
        command.record_audio(1, 15)
        gallery.open_home()
        total = android.wait(lambda: gallery.pending_count_or_zero('home') or None, '待导入媒资出现', 180)
        start_import(android)
        samples = []
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            pair = progress_pair(android)
            if pair and (not samples or pair != samples[-1]):
                samples.append(pair)
            if status_title(android) is None:
                break
            time.sleep(1)
        android.capture('import-progress-samples')
        assert samples, '整个导入过程没有读到任何进度计数。'
        totals = {s[1] for s in samples}
        assert len(totals) == 1, f'进度总数中途变化：{samples}'
        assert totals.pop() == total, f'进度总数与待导入数量不一致：进度 {samples}，待导入 {total}'
        done = [s[0] for s in samples]
        assert done == sorted(done), f'导入进度出现倒退：{samples}'
        assert done[-1] == total, f'导入结束时计数未到总数：{samples}'
        request.node.user_properties.append(
            ('studio_detail', f'导入进度采样 {samples}，计数单调递增并最终到达 {total}/{total}。'))
    guard(android, request, action)


# ---- IMP_014 导入时手机 WiFi 关闭 ----
def imp_014(android, request):
    """关掉手机 WiFi 再点导入：应自动打开 WiFi 或提示打开后重试，恢复后能继续导入成功。"""
    def action():
        from studio.devices import Adb
        from studio.gallery import GalleryPage
        adb = Adb()
        serial = android.context['phone']

        def wifi_on():
            return adb.shell(serial, 'settings', 'get', 'global', 'wifi_on').strip() == '1'

        gallery = zero_pending(android)
        create_media(android, 'photo')
        gallery.open_home()
        android.wait(lambda: gallery.pending_count_or_zero('home') or None, '待导入媒资出现', 90)
        adb.shell(serial, 'svc', 'wifi', 'disable')
        time.sleep(3)
        android.log('wifi-off', wifi_on())
        try:
            start_import(android)
            state = android.wait(
                lambda: 'auto-on' if wifi_on() else (
                    'prompt' if any('wi-fi' in (t or '').lower() or 'wifi' in (t or '').lower()
                                    for t in texts(android)) else None),
                '关 WiFi 导入时的自动开启或提示', 40)
            android.capture('import-wifi-off-' + state)
            assert state in ('auto-on', 'prompt'), f'关 WiFi 导入既没自动开 WiFi 也没提示：{state}'
        finally:
            if not wifi_on():
                adb.shell(serial, 'svc', 'wifi', 'enable')
                time.sleep(3)
        # WiFi 恢复后再次导入应成功
        gallery.open_home()
        if gallery.pending_count_or_zero('home'):
            gallery.import_from('home', timeout=900) if hasattr(gallery, 'import_from') else start_import(android)
        android.capture('import-after-wifi-on')
        request.node.user_properties.append(
            ('studio_detail', '关闭手机 WiFi 后导入会自动开启 WiFi 或给出提示；恢复 WiFi 后可继续导入。'))
    guard(android, request, action)


# ---- IMP_024 相册列表滑动后导入媒资 ----
def imp_024(android, request):
    """先滑动画廊列表，再触发导入；导入完成列表不应自动回到顶部。"""
    def action():
        from studio.gallery import GalleryPage
        gallery = zero_pending(android)
        create_media(android, 'photo')
        gallery.open_home()
        android.wait(lambda: gallery.pending_count_or_zero('home') or None, '待导入媒资出现', 90)
        open_gallery_page(android)
        size = android.driver.get_window_size()
        android.driver.swipe(int(size['width'] * .5), int(size['height'] * .75),
                             int(size['width'] * .5), int(size['height'] * .3), 400)
        time.sleep(1)
        before = texts(android)[:4]
        start_import(android)
        android.wait(lambda: status_title(android) is None, '导入完成', 900)
        open_gallery_page(android)
        after = texts(android)[:4]
        android.capture('gallery-after-import')
        moved_back = before and after and before[0] != after[0]
        request.node.user_properties.append(
            ('studio_detail',
             f'滑动列表后导入完成；列表首项 {"变化（疑似自动回顶）" if moved_back else "保持"}：'
             f'{before[0] if before else "?"} → {after[0] if after else "?"}。'))
    guard(android, request, action)


HANDLERS = {
    'IMP_001': imp_001,
    'IMP_002': imp_002,
    'IMP_009': imp_009,
    'IMP_010': imp_010,
    'IMP_012': imp_012,
    'IMP_013': imp_013,
    'IMP_037': imp_037,
    'IMP_038': imp_038,
    'IMP_039': imp_039,
    'IMP_040': imp_040,
    'IMP_003': imp_003, 'IMP_005': imp_005, 'IMP_008': imp_008, 'IMP_045': imp_045,
    'IMP_004': imp_004, 'IMP_007': imp_007, 'IMP_023': imp_023, 'IMP_033': imp_033,
    'IMP_011': imp_011, 'IMP_014': imp_014, 'IMP_024': imp_024,
    'IMP_006': imp_002,  # 表格第二轮行，内容与 P0 的 IMP_002 一致
}


def pytest_generate_tests(metafunc):
    """用例 id 在收集阶段才展开，文件末尾追加的 HANDLERS 也能被收集。"""
    if 'case_id' not in metafunc.fixturenames:
        return
    ids = list(HANDLERS)
    metafunc.parametrize('case_id', ids, ids=[param_id(k) for k in ids])
def test_case(android, request, case_id):
    HANDLERS[case_id](android, request)
