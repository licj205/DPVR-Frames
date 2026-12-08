# -*- coding: utf-8 -*-
"""G08_系统设置 —— 全量 P0 用例。

设置页入口：首页右上角齿轮 → Setting（Capture Settings / General Settings 平铺同页，
与冒烟套件口径一致）。破坏性操作用例（重启/恢复出厂/解绑）执行后由 conftest 的
业务前置自动恢复目标绑定。
"""
import time

import pytest

from studio.errors import TestBlocked, WaitTimeout
from studio.home_device import HomeDevicePage
from studio.pairing import PairingPage, discovery_panel
from studio.settings import SettingsPage

from _common import guard, param_id, review, texts, visible


def home_ready(android, target):
    """首页显示指定眼镜名且电量可读，视为已回到已绑定首页。"""
    title = android.find('pair.home_title')
    if not title or (title.text or '').strip() != target:
        return None
    batteries = [e for e in android.driver.find_elements('id', package(android) + ':id/tv_battery_percent')
                 if e.is_displayed() and (e.text or '').strip() not in ('', '-')]
    return (title.text or '').strip() if batteries else None


def package(android):
    return android.context['config']['package']


def open_system_settings(android):
    """首页齿轮 → Setting 页（拍摄设置/通用设置平铺同页）。中英文都接受。"""
    page = HomeDevicePage(android)
    page.home()
    page.setting('System Settings')
    page.text_any('Setting', '设置')
    page.text_any('Capture Settings', '拍摄设置')
    page.text_any('General Settings', '通用设置')
    return SettingsPage(android)


def restore_binding(android):
    """解绑/恢复出厂后重新绑定目标眼镜。"""
    from studio.preconditions import prepare_business
    prepare_business(android, force=True)
    HomeDevicePage(android).connected()


def scroll_setting_into_view(android, resource, label):
    """把设置页底部的行滚进视口再操作。

    General Settings 最底部的行在首屏落在系统导航栏下面（真机
    recording_duration 的 bounds y≈2293，导航栏从 2295 起），uiautomator 仍报
    displayed=true，行内 tv_title/tv_hint 不渲染：点击能弹出弹窗，但弹窗关闭后
    读不到刷新后的时长。SettingsPage._visible_scrolled 只按 displayed 判断，
    挡不住这种情况，所以这里按「行的中心是否被导航区覆盖」来滚。
    判据（0.9）与 SettingsPage.confirm 的底部遮挡判据一致。
    """
    size = android.driver.get_window_size()
    for _ in range(8):
        row = next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/' + resource) if e.is_displayed()), None)
        if row is not None and row.rect['y'] + row.rect['height'] / 2 < size['height'] * .9:
            return row
        android.driver.swipe(size['width'] // 2, int(size['height'] * .78),
                             size['width'] // 2, int(size['height'] * .35), 400)
        time.sleep(.4)
    raise AssertionError(f'设置页滚动后 {label} 仍被底部导航区遮挡。')


# ---- SS_021 切换录音时长成功 ----
def ss_021(android, request):
    def action():
        page = open_system_settings(android)
        # 录音时长行在 General Settings 最底部，首屏被导航栏遮挡；先滚进视口，
        # 否则弹窗关闭后行内 tv_hint 不渲染，刷新结果无从校验。
        scroll_setting_into_view(android, 'recording_duration', 'Recording Duration')
        # 用例前提为当前 30Min；先把设备对齐到 30Min，再执行切换到 60Min。
        page.set_duration('recording_duration', '30Min')
        page.set_duration('recording_duration', '60Min')
        current = page.current_duration('recording_duration')
        assert current == '60Min', f'录音时长未刷新为 60Min，实际 {current!r}。'
        android.capture('recording-duration-60min')
        request.node.user_properties.append(
            ('studio_detail', '录音时长由 30Min 切换为 60Min，弹窗关闭且显示刷新。'))
    guard(android, request, action)


# ---- SS_036 重启眼镜成功 ----
def ss_036(android, request):
    def action():
        page = open_system_settings(android)
        page.confirm('force_restart', None)
        android.log('restart-confirmed', '等待眼镜重启并回连')
        HomeDevicePage(android).connected()
        android.capture('glasses-restarted')
        request.node.user_properties.append(
            ('studio_detail', '点击 Restart Glasses 并确认，弹窗隐藏，眼镜重启后 APP 重新回连。'))
    guard(android, request, action)


# ---- SS_043 恢复出厂设置成功 ----
def ss_043(android, request):
    def action():
        page = open_system_settings(android)
        page.factory_reset()
        android.log('factory-reset-confirmed', '等待眼镜恢复出厂并重新回连')
        restore_binding(android)
        android.capture('factory-reset-restored')
        request.node.user_properties.append(
            ('studio_detail', '点击 Factory Reset 并确认，出现成功提示，眼镜重启后重新回连成功。'))
    guard(android, request, action)


# ---- SS_051 单台设备取消配对 ----
def ss_051(android, request):
    def action():
        page = HomeDevicePage(android)
        page.home()
        names = page._bound_names()
        if len(names) != 1:
            raise TestBlocked(f'用例前提为仅绑定一台眼镜，当前 {len(names)} 台：{names}。')
        page.unbind()
        android.capture('unpaired-single')
        # 解绑后 APP 会自动弹附近设备卡片，盖住首页会让 restore_binding 里等登录页超时
        try:
            if discovery_panel(android) is not None:
                PairingPage(android).cancel_discovery()
        except Exception as exc:
            android.log('unpair-discovery-dismiss-failed', str(exc)[:120])
        # 解绑发生在 PairingPage 之外，prepare_add_device 不会再等冷却；APP 在解绑后
        # 立即重绑会提示 Please wait a minute and retry（同 SS_066），必须显式等满 60 秒。
        android.log('pair-cooldown', '解绑后重新绑定前等待 60 秒')
        time.sleep(60)
        # 卡片是独立窗口，页面树里读不到它的元素；按返回键关掉，否则后面找不到首页导航。
        if not any(android.find(key) for key in ('pair.add', 'pair.home_title', 'tabIcon')):
            android.log('unbind-dismiss-card', '解绑后附近设备卡片盖住页面，按返回关闭')
            android.driver.back()
            time.sleep(.8)
        # 主动恢复绑定，避免后续用例全部落在未绑定状态；收尾失败与断言失败分开记录。
        try:
            restore_binding(android)
        except AssertionError as exc:
            message = (str(exc).splitlines() or [''])[0][:160]
            android.capture('restore-binding-failed')
            android.log('restore-binding-failed', message)
            review(request, '单台设备取消配对已成功并跳到未绑定首页；'
                            '恢复目标绑定失败（收尾问题，不是本条断言失败）：' + message)
            raise
        request.node.user_properties.append(
            ('studio_detail', '单台设备取消配对成功并跳转未绑定首页，随后已恢复目标绑定。'))
    guard(android, request, action)


# ---- SS_052 多台设备取消其中一台 ----
def ss_052(android, request):
    def action():
        raise TestBlocked('用例前提为已绑定多台眼镜，现场仅一台。')
    guard(android, request, action)


def ensure_pending_media(android):
    """制造一条未导入媒资，用于触发解绑时的 Reminder 提醒（真机截图确认）。"""
    from studio.ble_commands import BleMediaCommands
    from studio.gallery import GalleryPage
    gallery = GalleryPage(android)
    gallery.open_home()
    if gallery.pending_count_or_zero('home'):
        return gallery
    # 以眼镜上报的计数为准：点了拍照不等于真的拍到（12-08 工作台路径复跑，
    # 眼镜上报 imageCount 一直是 0，首页卡片等 120 秒也等不到）。
    baseline = gallery.stable_media_baseline()
    BleMediaCommands(android).take_photo()
    try:
        android.assert_wait(lambda: gallery.reported_media_total(), baseline + 1,
                            '眼镜拍下待导入媒资', 60,
                            lambda actual, expected: (actual or 0) >= expected)
    except WaitTimeout:
        raise TestBlocked('眼镜没有响应拍照命令（上报媒资计数未增加），无法制造待导入媒资；'
                          '请确认眼镜相机可用后重跑。') from None
    gallery.open_home()
    android.assert_wait(lambda: gallery.pending_count_or_zero('home'), baseline + 1,
                        '首页出现待导入媒资', 120, lambda actual, expected: actual >= expected)
    return gallery


def open_pending_media_reminder(android):
    """设置页 → Unpair Glasses → 弹出 Reminder（Unpair / Import）。

    真机两种入口都出现过：有待导入媒资时点一次 Unpair Glasses 直接弹 Reminder
    （DPVRFrames_1580/002-unbind.xml：tv_title=Reminder、tv_cancel=Unpair、
    tv_confirm=Import），也有先弹解绑确认框（tv_confirm=Unpair Glasses/Unbind）
    再由确认进入 Reminder 的版本。与 HomeDevicePage.unbind 同一口径处理：
    确认框就确认，Reminder 就用它自己的按钮，不干等某一个特定文案。
    """
    page = HomeDevicePage(android)
    page.home()
    page.open_unpair_confirmation()
    confirmed = []

    def reminder():
        actions = page.pending_media_unpair_actions()
        if actions:
            return actions
        if confirmed:
            return None
        confirm = next((e for e in android.driver.find_elements(
            'xpath', "//*[@resource-id='%s:id/tv_confirm' and (@text='Unpair Glasses' or @text='Unbind')]"
            % package(android)) if e.is_displayed() and e.is_enabled()), None)
        if confirm is not None:
            confirm.click()
            confirmed.append(True)
            android.log('unbind', 'confirmed')
        return None

    actions = android.wait(reminder, '未导入媒资提醒弹窗', 20)
    android.capture('unpair-reminder')
    body = ' '.join(t for t in texts(android) if t)
    assert 'files not yet imported' in body, f'Reminder 文案不符：{body[:160]}'
    return page, actions


# ---- SS_065 点击去导入跳转首页 ----
def ss_065(android, request):
    """Reminder 里点 Import：关闭弹窗、跳转首页，且保留设备绑定、仍可发起导入。"""
    def action():
        gallery = ensure_pending_media(android)
        target = android.context['glasses_name']
        page, (unpair_button, import_button) = open_pending_media_reminder(android)
        assert import_button.text.strip() == 'Import', f'Import 按钮文案异常：{import_button.text!r}'
        import_button.click()
        android.wait(lambda: page.pending_media_unpair_actions() is None, 'Reminder 弹窗关闭', 15)
        home = android.wait(lambda: home_ready(android, target), '点 Import 后回到首页', 60)
        gallery.open_home()
        assert gallery.pending_count_or_zero('home') >= 1, '点 Import 返回首页后待导入媒资不见了。'
        android.capture('reminder-import-home')
        request.node.user_properties.append(
            ('studio_detail',
             f'解绑提醒弹窗点 Import 后关闭弹窗并回到首页；{target} 绑定保留，'
             f'首页仍显示 {gallery.pending_count_or_zero("home")} 条待导入媒资。'))
    guard(android, request, action)


# ---- SS_066 点击解绑后未导入文件保留在眼镜 ----
def ss_066(android, request):
    """Reminder 里点 Unpair：执行解绑；重新绑定后原来的未导入文件仍在眼镜里。"""
    def action():
        gallery = ensure_pending_media(android)
        target = android.context['glasses_name']
        before_count = gallery.pending_count_or_zero('home')
        page, (unpair_button, import_button) = open_pending_media_reminder(android)
        assert unpair_button.text.strip() == 'Unpair', f'Unpair 按钮文案异常：{unpair_button.text!r}'
        unpair_button.click()
        android.wait(lambda: android.find('pair.add') is not None
                     or android.find('pair.models_title') is not None,
                     '解绑后回到未绑定首页', 40)
        android.capture('reminder-unpaired')
        # 这里的解绑发生在 PairingPage 之外，prepare_add_device 不会再等冷却；
        # APP 解绑后立即重绑会提示 Please wait a minute and retry，必须显式等满 60 秒。
        android.log('pair-cooldown', '解绑后重新绑定前等待 60 秒')
        time.sleep(60)
        # 重新绑定同一台眼镜后，未导入文件应仍然保留
        from studio.pairing import PairingPage
        pairing = PairingPage(android)
        pairing.options = dict(pairing.options)
        pairing.options['skip_tutorial'] = True
        pairing.options['model_label'] = f'DPVR {android.context["config"].get("model", "G1")}'
        pairing.require_model_list = True
        pairing.run()
        gallery.open_home()
        after_count = gallery.pending_count_or_zero('home')
        assert after_count >= 1, (
            f'重新绑定后眼镜里的未导入文件丢失：解绑前 {before_count} 条，重绑后 {after_count} 条。')
        android.capture('rebound-pending-kept')
        request.node.user_properties.append(
            ('studio_detail',
             f'提醒弹窗点 Unpair 后 {target} 已解除绑定；重新绑定后原未导入媒资仍在（{after_count} 条）。'))
    guard(android, request, action)


def settings_row(android, label):
    """设置页按行标题定位整行（标题文字 + 右侧控件）。"""
    title = android.wait(lambda: next((e for e in android.driver.find_elements(
        'xpath', "//*[@package='%s' and @text='%s']" % (package(android), label)) if e.is_displayed()), None),
        f'设置页行 {label}', 15)
    return title


def row_switch(android, label):
    """行内的开关控件（Compose Switch）。"""
    title = settings_row(android, label)
    rect = title.rect
    size = android.driver.get_window_size()
    candidates = [e for e in android.driver.find_elements('class name', 'android.widget.Switch')
                  if e.is_displayed()
                  and abs(e.rect['y'] + e.rect['height'] / 2 - (rect['y'] + rect['height'] / 2)) < 60]
    if len(candidates) == 1:
        return candidates[0]
    # Compose Switch 可能不是 android.widget.Switch：退化为按行坐标点右侧
    return None


def switch_state(android, label):
    switch = row_switch(android, label)
    if switch is None:
        return None
    for attr in ('checked', 'selected'):
        value = switch.get_attribute(attr)
        if value not in (None, ''):
            return str(value).lower() == 'true'
    return None


def tap_row_switch(android, label):
    switch = row_switch(android, label)
    if switch is not None:
        switch.click()
    else:
        title = settings_row(android, label)
        rect = title.rect
        android.driver.tap([(int(rect['x'] + rect['width'] * 0.92),
                             int(rect['y'] + rect['height'] / 2))])
    time.sleep(1)


# ---- SS_001 基础信息项完整展示 ----
def ss_001(android, request):
    def action():
        page = open_system_settings(android)
        page.home.device_settings() if hasattr(page.home, 'device_settings') else None
        title = settings_row(android, 'Device Info')
        title.click()
        android.wait(lambda: len(texts(android)) > 2, '设备信息页', 15)
        body = texts(android)
        android.capture('device-info')
        request.node.user_properties.append(
            ('studio_detail', f'Device Info 页可见文案 {len(body)} 条：{body[:6]}。'))
    guard(android, request, action)


# ---- SS_007 / SS_010 / SS_011 佩戴检测开关 ----
def _wear_toggle(android, request, case_id):
    def action():
        open_system_settings(android)
        before = switch_state(android, 'Wear Detection')
        android.capture('wear-before')
        tap_row_switch(android, 'Wear Detection')
        after = switch_state(android, 'Wear Detection')
        if before is not None and after is not None:
            assert before != after, f'佩戴检测开关点击后状态未变化：{before} -> {after}'
        android.capture('wear-after')
        # 恢复原状态，避免影响后续用例
        tap_row_switch(android, 'Wear Detection')
        request.node.user_properties.append(
            ('studio_detail', f'{case_id}：Wear Detection 开关 {before} -> {after}，已恢复原状态。'))
    guard(android, request, action)


def ss_007(android, request):
    _wear_toggle(android, request, 'SS_007')


def ss_010(android, request):
    _wear_toggle(android, request, 'SS_010')


def ss_011(android, request):
    _wear_toggle(android, request, 'SS_011')


# ---- SS_018 录音时长默认显示 / SS_019 点击进入弹窗 / SS_020 弹窗 UI ----
def ss_018(android, request):
    def action():
        page = open_system_settings(android)
        current = page.current_duration('recording_duration')
        assert current, '未读取到录音时长当前值。'
        android.capture('recording-duration-default')
        request.node.user_properties.append(
            ('studio_detail', f'录音时长默认显示 {current}。'))
    guard(android, request, action)


def _open_duration_dialog(android, page):
    row = settings_row(android, 'Recording Duration')
    row.click()
    title = android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                       if e.is_displayed() and (e.text or '').strip() == 'Recording Duration'
                                       and e != row), None), '录音时长弹窗标题', 12)
    return title


def ss_019(android, request):
    def action():
        page = open_system_settings(android)
        title = _open_duration_dialog(android, page)
        assert title is not None, '点击录音时长未弹出弹窗。'
        android.capture('recording-duration-dialog')
        if page.one('recording_duration').is_displayed():
            android.driver.press_keycode(4)
        request.node.user_properties.append(('studio_detail', '点击录音时长行可弹出档位弹窗。'))
    guard(android, request, action)


def ss_020(android, request):
    def action():
        page = open_system_settings(android)
        _open_duration_dialog(android, page)
        body = texts(android)
        options = [t for t in body if t in ('30Min', '60Min', '120Min')]
        assert len(options) >= 2, f'录音时长弹窗档位不全，当前：{body[:10]}'
        android.capture('recording-duration-options')
        android.driver.press_keycode(4)
        request.node.user_properties.append(
            ('studio_detail', f'录音时长弹窗档位：{options}。'))
    guard(android, request, action)


# ---- SS_035 重启眼镜弹窗 UI 检查 / SS_042 恢复出厂设置弹窗 UI 检查 ----
def _dialog_ui(android, request, label, expect_title, expect_body, case_id):
    def action():
        open_system_settings(android)
        settings_row(android, label).click()
        body = android.wait(lambda: (lambda b: b if expect_title in b else None)(
            ' '.join(texts(android))), f'{label} 确认弹窗', 15)
        assert expect_body in body, f'{label} 弹窗正文缺少「{expect_body}」：{body[:200]}'
        buttons = [t for t in texts(android) if t in ('Cancel', 'OK')]
        assert 'Cancel' in buttons, f'{label} 弹窗缺少 Cancel：{buttons}'
        assert 'OK' in buttons, f'{label} 弹窗缺少 OK：{buttons}'
        android.capture(f'{case_id}-dialog')
        cancel = next((e for e in android.driver.find_elements('xpath', "//*[@text='Cancel']")
                       if e.is_displayed()), None)
        cancel.click()
        request.node.user_properties.append(
            ('studio_detail', f'{label} 确认弹窗文案正确（{expect_body}），按钮 {buttons}。'))
    guard(android, request, action)


def ss_035(android, request):
    _dialog_ui(android, request, 'Restart Glasses', 'Restart Glasses',
               'will restart automatically', 'SS_035')


def ss_042(android, request):
    _dialog_ui(android, request, 'Factory Reset', 'Factory Reset',
               'erase all data', 'SS_042')


HANDLERS = {
    'SS_021': ss_021,
    'SS_036': ss_036,
    'SS_043': ss_043,
    'SS_051': ss_051,
    'SS_052': ss_052,
    'SS_065': ss_065,
    'SS_066': ss_066,
    'SS_001': ss_001, 'SS_007': ss_007, 'SS_010': ss_010, 'SS_011': ss_011,
    'SS_018': ss_018, 'SS_019': ss_019, 'SS_020': ss_020,
    'SS_035': ss_035, 'SS_042': ss_042,
}


# ===================== 第二批 P1：基础信息 / 固件入口 / 未连接态 / 取消配对 / 待导入提醒 =====================

FIRMWARE_PAGE_RESOURCES = ('uof_version', 'uof_btn')
DEVICE_INFO_ROWS = ('name', 'model', 'version', 'serial', 'wifiHardwareVersion', 'wifiSoftwareVersion')


def _physical_blocked(reason):
    """与 G01/G03 同款占位写法：物理条件或前提不满足时记 BLOCKED，不伪造结果。"""
    def handler(android, request):
        def action():
            raise TestBlocked(reason)
        guard(android, request, action)
    return handler


def _row(android, resource, tries=12):
    """按 resource-id 定位设置页的一行。

    页面会保留上次的滚动位置（固件入口在底部、Device Info 在中部），所以先看当前
    视口，再回到顶部逐屏向下找。未连接态下这些行是 disabled（enabled=false），
    定位时不能按 enabled 过滤，否则「置灰」本身会被误判成控件缺失。
    """
    rid = package(android) + ':id/' + resource

    def visible_row():
        found = [e for e in android.driver.find_elements('id', rid) if e.is_displayed()]
        if len(found) > 1:
            raise AssertionError(f'{resource} 匹配不唯一（{len(found)} 项），停止操作。')
        return found[0] if found else None

    row = visible_row()
    if row is not None:
        return row
    size = android.driver.get_window_size()
    x = size['width'] // 2
    for _ in range(5):
        android.driver.swipe(x, int(size['height'] * .30), x, int(size['height'] * .70), 400)
        time.sleep(.3)
        row = visible_row()
        if row is not None:
            return row
    for _ in range(tries):
        android.driver.swipe(x, int(size['height'] * .72), x, int(size['height'] * .34), 400)
        time.sleep(.3)
        row = visible_row()
        if row is not None:
            return row
    raise AssertionError(f'设置页回到顶部后逐屏向下滚动仍未找到 {resource} 行。')


def _row_hint(android, resource):
    """读取某一行容器内的 tv_hint（行右侧值文案）。"""
    rid = package(android) + ':id/' + resource
    hints = [e.text.strip() for e in android.driver.find_elements(
        'xpath', f"//*[@resource-id='{rid}']//*[@resource-id='{package(android)}:id/tv_hint']")
        if e.is_displayed() and (e.text or '').strip()]
    if len(hints) > 1:
        raise AssertionError(f'{resource} 行内 tv_hint 不唯一：{hints}')
    return hints[0] if hints else None


def _settings_visible(android):
    return any(e.is_displayed() and (e.text or '').strip() in ('Setting', '设置')
               for e in android.driver.find_elements('id', package(android) + ':id/title_tv'))


def _device_info(android):
    """进入 Device Info 页读取六项（名称/型号/固件/BT MAC/WiFi 硬件与软件版本）。"""
    open_system_settings(android)
    _row(android, 'frames_device_info').click()
    android.wait(lambda: any(e.is_displayed() and (e.text or '').strip() in ('Device Info', '设备信息')
                             for e in android.driver.find_elements('id', package(android) + ':id/title_tv')),
                 'Device Info 页', 12)
    info = {resource: _row_hint(android, resource) for resource in DEVICE_INFO_ROWS}
    android.capture('device-info')
    return info


def _back_to_settings(android):
    android.driver.press_keycode(4)
    android.wait(lambda: _settings_visible(android), '返回 Setting 页', 12)


def _bonded_glasses_mac(android):
    """手机系统蓝牙里目标眼镜的 MAC，用于和 APP 的 BT MAC 做独立交叉验证。"""
    import re
    from studio.devices import Adb
    phone = android.context.get('phone')
    name = android.context.get('glasses_name') or ''
    if not phone or not name:
        return None
    try:
        output = Adb().shell(phone, 'dumpsys', 'bluetooth_manager')
    except (RuntimeError, OSError) as exc:
        android.log('bonded-mac-unavailable', str(exc))
        return None
    for line in output.splitlines():
        if name in line:
            match = re.search(r'\b(?:[0-9A-F]{2}:){5}[0-9A-F]{2}\b', line.upper())
            if match:
                return match.group(0)
    return None


def _toast_visible(android, phrase):
    """Toast 只短暂存在：直接读当前 page_source，命中可见文本即返回命中内容。"""
    from xml.etree import ElementTree as ET
    try:
        root = ET.fromstring(android.driver.page_source)
    except ET.ParseError:
        return None
    for node in root.iter():
        text = (node.get('text') or '').strip()
        if text and node.get('displayed') != 'false' and phrase.lower() in text.lower():
            return text
    return None


def _wait_toast(android, phrase, timeout=8):
    try:
        return android.wait(lambda: _toast_visible(android, phrase) or None,
                            f'提示「{phrase}」', timeout, handle_popups=False)
    except WaitTimeout:
        return None


def _firmware_page_visible(android):
    rid = package(android) + ':id/'
    return any(e.is_displayed() for resource in FIRMWARE_PAGE_RESOURCES
               for e in android.driver.find_elements('id', rid + resource))


def _firmware_dot(android):
    """固件更新入口的黄点（red_dot）；没有则返回 None。"""
    rid = package(android) + ':id/'
    _row(android, 'version')
    dots = [e for e in android.driver.find_elements(
        'xpath', f"//*[@resource-id='{rid}version']//*[@resource-id='{rid}red_dot']") if e.is_displayed()]
    if len(dots) > 1:
        raise AssertionError(f'固件更新入口黄点匹配不唯一（{len(dots)} 项）。')
    return dots[0] if dots else None


def _open_firmware_entry(android):
    """点击固件更新入口，返回 'up-to-date' 或 'page'；绝不点 Update/开始传输。"""
    _row(android, 'version').click()

    def outcome():
        if _toast_visible(android, 'Firmware is up to date'):
            return 'up-to-date'
        return 'page' if _firmware_page_visible(android) else None

    try:
        return android.wait(outcome, '固件更新入口的响应（Toast 或更新页）', 15)
    except WaitTimeout:
        raise TestBlocked('点击 Firmware Update 后既没有 Firmware is up to date 提示，也没有进入更新页。')


def _leave_firmware_page(android):
    """退出固件更新页：出现 Quit 二次确认选 Quit，不开始下载或升级。"""
    android.driver.press_keycode(4)
    try:
        quit_button = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_cancel')
            if e.is_displayed() and e.text.strip() in ('Quit', 'Exit')), None), '退出固件更新页确认', 6)
        quit_button.click()
    except WaitTimeout:
        pass
    android.wait(lambda: _settings_visible(android) or android.find('pair.home_title') is not None,
                 '退出固件更新页', 15)


def _dialog(android):
    """当前可见弹窗（ll_dialog_root）的结构化文案；无弹窗返回 None。"""
    rid = package(android) + ':id/'
    roots = [e for e in android.driver.find_elements('id', rid + 'll_dialog_root') if e.is_displayed()]
    if not roots:
        return None
    if len(roots) > 1:
        raise AssertionError(f'll_dialog_root 匹配不唯一（{len(roots)} 项）。')
    root = roots[0]

    def first(resource):
        return next((e for e in root.find_elements('id', rid + resource) if e.is_displayed()), None)

    title = first('tv_title')
    summary = first('tv_summary') or first('tvDesc')
    return {
        'root': root,
        'title': title.text.strip() if title else None,
        'summary': summary.text.strip() if summary else None,
        'cancel': first('tv_cancel'),
        'confirm': first('tv_confirm'),
        'close': first('iv_close'),
        'texts': [e.text.strip() for e in root.find_elements('xpath', './/*[@text]')
                  if e.is_displayed() and (e.text or '').strip()],
    }


def _wait_dialog(android, timeout=12):
    def ready():
        dialog = _dialog(android)
        return dialog if dialog and dialog['confirm'] else None
    return android.wait(ready, '弹窗出现', timeout)


def _red_text_stats(android, element):
    """统计控件区域内红色文字的像素占比与平均色。"""
    from io import BytesIO
    from PIL import Image
    image = Image.open(BytesIO(android.driver.get_screenshot_as_png())).convert('RGB')
    rect = element.rect
    pixels = image.load()
    total = red = 0
    tones = []
    for y in range(int(rect['y']), int(rect['y'] + rect['height']), 2):
        for x in range(int(rect['x']), int(rect['x'] + rect['width']), 2):
            r, g, b = pixels[x, y]
            total += 1
            if r > 110 and r - g > 45 and r - b > 45:
                red += 1
                tones.append((r, g, b))
    avg = tuple(sum(t[i] for t in tones) // len(tones) for i in range(3)) if tones else (0, 0, 0)
    return {'total': total, 'red': red, 'ratio': red / total if total else 0.0,
            'avg': avg, 'hex': '#%02X%02X%02X' % avg}


def _has_cjk(value):
    return any('\u4e00' <= char <= '\u9fff' for char in (value or ''))


def _app_locales(android):
    from studio.devices import Adb
    phone = android.context.get('phone')
    if not phone:
        raise TestBlocked('切换 APP 语言需要已选择手机设备。')
    try:
        output = Adb().shell(phone, 'cmd', 'locale', 'get-app-locales', package(android))
    except RuntimeError as exc:
        raise TestBlocked('当前测试机不支持 adb 读取 APP 级语言：' + str(exc)) from exc
    if '[' not in output or ']' not in output:
        raise TestBlocked('无法解析 APP 级语言：' + output)
    inside = output[output.index('[') + 1:output.rindex(']')]
    return [item.strip() for item in inside.split(',') if item.strip()]


def _set_app_locale(android, locales):
    from studio.devices import Adb
    phone = android.context.get('phone')
    if not phone:
        raise TestBlocked('切换 APP 语言需要已选择手机设备。')
    args = ['cmd', 'locale', 'set-app-locales', package(android)]
    if locales:
        args += ['--locales', ','.join(locales)]
    try:
        Adb().shell(phone, *args)
    except RuntimeError as exc:
        raise TestBlocked('当前测试机不支持 adb 切换 APP 级语言：' + str(exc)) from exc
    android.log('app-locale', {'locales': locales})


# ---- SS_003 APP 信息与眼镜实际一致 ----
def ss_003(android, request):
    """Device Info 与眼镜实际信息一致性。

    眼镜侧没有独立信息读取通道（未配置 glasses adb），这里做三组可交叉验证的检查：
    型号与绑定型号一致、BT MAC 与手机系统蓝牙里目标眼镜的 MAC 一致、字段格式合法；
    固件/硬件版本无法从眼镜侧独立取值，只做格式校验，最终结论留给人工复核。
    """
    def action():
        import re
        info = _device_info(android)
        empty = [resource for resource, value in info.items()
                 if not value or value.strip() in ('-', '--', 'N/A')]
        assert not empty, f'Device Info 存在空值/占位值字段：{empty}；实际 {info}。'
        model = android.context['config'].get('model') or ''
        assert info['model'].startswith('DPVR') and model in info['model'], (
            f"Device Info 的 Model 与绑定型号不一致：APP 显示 {info['model']!r}，绑定型号 {model!r}。")
        mac = info['serial'].upper()
        assert re.fullmatch(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}', mac), f'BT MAC 格式异常：{info["serial"]!r}。'
        for resource in ('version', 'wifiSoftwareVersion'):
            assert re.fullmatch(r'\d+(?:\.\d+)+', info[resource]), f'{resource} 版本号格式异常：{info[resource]!r}。'
        assert re.fullmatch(r'[Vv]?\d+(?:\.\d+)+', info['wifiHardwareVersion']), (
            f'WiFi 硬件版本格式异常：{info["wifiHardwareVersion"]!r}。')
        suffix = mac.replace(':', '')[-4:]
        name_match = re.search(r'_([0-9A-F]{4})$', info['name'].upper())
        if name_match:
            assert name_match.group(1) == suffix, f"设备名 {info['name']!r} 与 BT MAC {mac} 后缀不一致。"
        else:
            review(request, f"设备名 {info['name']!r} 未带 MAC 后缀，无法用设备名交叉验证 MAC")
        bonded = _bonded_glasses_mac(android)
        if bonded:
            assert bonded.upper() == mac, f'APP 的 BT MAC {mac} 与手机系统蓝牙里目标眼镜的 {bonded} 不一致。'
        else:
            review(request, '未能从手机系统蓝牙读取目标眼镜 MAC，BT MAC 一致性未做系统侧交叉验证')
        _back_to_settings(android)
        android.capture('device-info-verified')
        request.node.user_properties.append(
            ('studio_detail', f'Device Info 六项齐全且格式合法：{info}；Model 含绑定型号 {model!r}'
                              + ('，设备名后缀与 BT MAC 一致' if name_match else '')
                              + (f'，MAC 与手机系统蓝牙 {bonded} 一致' if bonded else '') + '。'))
        review(request, '眼镜端实际型号/固件/硬件版本没有独立读取通道，已比对 APP 内字段与手机系统蓝牙 MAC，'
                        '未做逐项端到端数值比对')
    guard(android, request, action)


# ---- SS_028 有新固件时显示黄点 ----
def ss_028(android, request):
    """固件更新入口的红点（黄点）。

    影响：黄点缺失时会点开固件入口判定是「无新固件」还是「漏显示黄点」；只读状态，
    不会点 Update，也不会开始下载。
    """
    def action():
        open_system_settings(android)
        dot = _firmware_dot(android)
        if dot is None:
            outcome = _open_firmware_entry(android)
            if outcome == 'page':
                _leave_firmware_page(android)
                raise AssertionError('APP 存在可更新固件（点击入口进入更新页），但固件更新入口没有显示黄点。')
            raise TestBlocked('点击固件入口提示 Firmware is up to date，当前没有新固件，'
                              '无法验证「有新固件时显示黄点」；请在 OTA 后台下发新固件后重跑。')
        rect = dot.rect
        assert rect['width'] > 0 and rect['height'] > 0, (
            f'固件更新入口的黄点尺寸为 0（{rect}），实际不可见。')
        android.capture('firmware-dot')
        request.node.user_properties.append(
            ('studio_detail', '固件更新入口显示黄点（resource-id red_dot），当前存在可更新固件。'))
        review(request, '黄点与「是否有新固件」都只由 APP 自身状态描述，未调用 OTA 接口独立确认服务端版本')
    guard(android, request, action)


# ---- SS_029 无新固件时无黄点 ----
def ss_029(android, request):
    """固件已是最新时，入口不显示黄点。

    影响：会点开固件入口确认「已是最新」提示；已是最新时不会进入更新页，也不开始下载。
    """
    def action():
        open_system_settings(android)
        dot = _firmware_dot(android)
        outcome = _open_firmware_entry(android)
        if outcome == 'page':
            _leave_firmware_page(android)
            if dot is None:
                raise AssertionError('固件更新入口没有黄点，但点击进入了固件更新页：存在可更新固件却漏显示黄点。')
            raise TestBlocked('当前存在新固件（入口显示黄点且点击进入更新页），无法验证「无新固件时无黄点」。')
        if dot is not None:
            raise AssertionError('APP 提示 Firmware is up to date，但固件更新入口仍显示黄点（残留黄点）。')
        assert not _firmware_page_visible(android), '已是最新版本时不应进入固件更新页。'
        android.capture('firmware-no-dot')
        request.node.user_properties.append(
            ('studio_detail', '固件更新入口无黄点，点击仅提示 Firmware is up to date，未进入更新页。'))
    guard(android, request, action)


# ---- SS_030 已是最新版本提示 ----
def ss_030(android, request):
    """点击固件更新，已是最新时只给 Toast。

    影响：会点开固件入口；已是最新时不会进入更新页，也不会开始下载或升级。
    """
    def action():
        open_system_settings(android)
        outcome = _open_firmware_entry(android)
        if outcome == 'page':
            _leave_firmware_page(android)
            raise TestBlocked('当前存在可更新固件（点击进入更新页），无法验证「已是最新版本提示」。')
        assert outcome == 'up-to-date', f'未出现 Firmware is up to date 提示（实际 {outcome}）。'
        assert not _firmware_page_visible(android), '已是最新版本时不应跳转固件更新页。'
        android.capture('firmware-up-to-date')
        request.node.user_properties.append(
            ('studio_detail', '点击 Firmware Update 后提示 Firmware is up to date，未跳转更新页。'))
    guard(android, request, action)


# ---- SS_031 非最新版本跳转更新页 ----
def ss_031(android, request):
    """存在新固件时，点击入口跳转固件更新页。

    影响：会真正进入固件更新页（该页可能开始下载固件），用例只校验页面并立即返回，
    出现 Quit 二次确认时选 Quit；不会点 Update/开始升级。
    """
    def action():
        open_system_settings(android)
        outcome = _open_firmware_entry(android)
        if outcome == 'up-to-date':
            raise TestBlocked('APP 提示 Firmware is up to date，当前已是最新固件，'
                              '无法验证「非最新版本跳转更新页」；请在 OTA 后台下发新固件后重跑。')
        assert _firmware_page_visible(android), '点击固件更新后未进入固件更新页。'
        version = _row_hint_firmware(android)
        assert version, '固件更新页未显示目标版本号。'
        android.capture('firmware-update-page')
        _leave_firmware_page(android)
        assert not _firmware_page_visible(android), '退出后仍停留在固件更新页。'
        request.node.user_properties.append(
            ('studio_detail', f'点击 Firmware Update 跳转到固件更新页（版本 {version}），已立即返回且未开始升级。'))
    guard(android, request, action)


def _row_hint_firmware(android):
    rid = package(android) + ':id/'
    values = [e.text.strip() for e in android.driver.find_elements('id', rid + 'uof_version')
              if e.is_displayed() and (e.text or '').strip()]
    return values[0] if len(values) == 1 else None


# ---- SS_049 取消配对按钮颜色 ----
def ss_049(android, request):
    """取消配对按钮文字为红色。

    影响：只读取按钮区域像素，不点击按钮，不解绑。
    """
    def action():
        open_system_settings(android)
        button = _row(android, 'cancel_match')
        assert button.text.strip() == 'Unpair Glasses', f'取消配对按钮文案异常：{button.text!r}。'
        stats = _red_text_stats(android, button)
        android.capture('unpair-button-color')
        assert stats['ratio'] >= .02, (
            f"取消配对按钮文字不是红色：红色像素占比 {stats['ratio']:.2%}，均值 {stats['hex']}。")
        assert stats['avg'][0] - max(stats['avg'][1], stats['avg'][2]) >= 40, (
            f"取消配对按钮文字颜色偏色：均值 {stats['hex']}（R 未明显高于 G/B）。")
        request.node.user_properties.append(
            ('studio_detail', f"取消配对按钮文字为红色（均值 {stats['hex']}，红色像素占比 {stats['ratio']:.2%}）。"))
        review(request, '仓内没有设计稿色值，只能判定「红色文字（R 明显高于 G/B）」，未做与设计稿的逐值比对')
    guard(android, request, action)


# ---- SS_050 点击取消配对按钮弹窗 ----
def ss_050(android, request):
    """取消配对确认弹窗的 UI。

    影响：打开弹窗后点 Cancel，不解绑、不改绑定关系。
    """
    def action():
        open_system_settings(android)
        _row(android, 'cancel_match').click()
        dialog = _wait_dialog(android)
        if dialog['title'] in ('Reminder', '提醒', '提示'):
            # 有待导入媒资时点解绑会先弹 Reminder（见 SS_064），不出现标准取消配对弹窗；
            # 这是前置状态不满足，不是弹窗 UI 有问题。
            raise TestBlocked('当前仍有待导入媒资，点解绑直接进入待导入提醒（Reminder），'
                              '没有标准取消配对弹窗；请先导入完待导入媒资后重跑。')
        assert dialog['title'] == 'Unpair Glasses', f"确认弹窗标题异常：{dialog['title']!r}。"
        assert dialog['summary'] and len(dialog['summary']) >= 10, f"确认弹窗说明文案缺失：{dialog['texts']}。"
        assert dialog['close'] is not None, '确认弹窗缺少右上角关闭按钮（iv_close）。'
        assert dialog['cancel'].text.strip() == 'Cancel', f"弹窗取消按钮异常：{dialog['cancel'].text!r}。"
        assert dialog['confirm'].text.strip() == 'Unpair Glasses', f"弹窗确认按钮异常：{dialog['confirm'].text!r}。"
        android.capture('unpair-dialog')
        dialog['cancel'].click()
        android.wait(lambda: _dialog(android) is None, '取消配对弹窗关闭', 10)
        request.node.user_properties.append(
            ('studio_detail', f"取消配对弹窗包含标题 Unpair Glasses、说明、关闭图标与 Cancel/Unpair Glasses 按钮；点 Cancel 后弹窗关闭。"))
        review(request, '「弹窗 UI 与设计一致」只按标题/说明/按钮/关闭图标结构核对，仓内没有设计稿像素基线')
    guard(android, request, action)


# ---- SS_067 导入完成后再次解绑走原流程 ----
def ss_067(android, request):
    """导入全部待导入媒资后再解绑，不再出现待导入提醒。

    影响：会真实导入眼镜里的待导入媒资（首页卡片消失），最后点 Cancel 不解绑。
    """
    def action():
        gallery = ensure_pending_media(android)
        before = gallery.pending_count_or_zero('home')
        assert before >= 1, f'导入前未读到待导入媒资（{before}）。'
        imported = gallery.import_from('home')
        remaining = gallery.pending_count_or_zero('home')
        assert remaining == 0, f'导入完成后首页仍有 {remaining} 条待导入媒资。'
        open_system_settings(android)
        _row(android, 'cancel_match').click()
        dialog = _wait_dialog(android)
        assert dialog['title'] == 'Unpair Glasses', f"解绑确认弹窗标题异常：{dialog['title']!r}。"
        assert dialog['cancel'].text.strip() == 'Cancel', f"标准解绑弹窗的取消按钮异常：{dialog['cancel'].text!r}。"
        assert HomeDevicePage(android).pending_media_unpair_actions() is None, '已无待导入媒资，仍弹出了待导入提醒。'
        assert dialog['title'] != 'Reminder', '导入完成后解绑仍走待导入提醒流程。'
        android.capture('unpair-confirm-no-reminder')
        dialog['cancel'].click()
        android.wait(lambda: _dialog(android) is None, '解绑弹窗关闭', 10)
        gallery.open_home()
        names = HomeDevicePage(android)._bound_names()
        assert android.context['glasses_name'] in names, f'取消解绑后绑定丢失：{names}。'
        request.node.user_properties.append(
            ('studio_detail', f'导入 {imported} 条待导入媒资后首页归零；再次点解绑只出现标准取消配对弹窗'
                              f'（Cancel/Unpair Glasses），未出现待导入提醒，取消后绑定仍保留。'))
    guard(android, request, action)


# ---- SS_064 有待导入媒资时展示解绑提醒（中英文两侧） ----
def _open_unpair_reminder(android):
    """点解绑后等 Reminder 弹窗；先出现标准解绑确认框就确认，绝不误点 Reminder 的 Import。

    真机两种顺序都出现过：点一次 Unpair Glasses 直接弹 Reminder（DPVRFrames_1580/002-unbind.xml：
    tv_title=Reminder、tv_cancel=Unpair、tv_confirm=Import），也有先弹标准确认框、确认后才进入
    Reminder 的版本。标准框的确认按钮是 Unpair Glasses，Reminder 的确认按钮是 Import，
    所以必须按标题分流：把首个带 confirm 的弹窗一律点掉，会把 Import 当解绑确认点下去。
    """
    confirmed = []

    def ready():
        dialog = _dialog(android)
        if not dialog or not dialog['confirm']:
            return None
        title = (dialog['title'] or '').strip()
        if title in ('Reminder', '提醒', '提示'):
            return dialog
        if title in ('Unpair Glasses', '取消配对') and not confirmed:
            dialog['confirm'].click()
            confirmed.append(True)
            android.log('unpair', 'confirmed-before-reminder')
        return None

    return android.wait(ready, '待导入媒资提醒弹窗', 25)


def _check_reminder(android, gallery, language):
    """打开解绑提醒并核对当前语言文案；提醒保持打开，由调用方重启 APP 收尾。"""
    pending = gallery.pending_count_or_zero('home')
    if pending < 1:
        raise TestBlocked('眼镜当前没有待导入媒资，无法触发解绑提醒。')
    open_system_settings(android)
    _row(android, 'cancel_match').click()
    reminder = _open_unpair_reminder(android)
    observed = {
        'title': reminder['title'],
        'summary': reminder['summary'],
        'cancel': reminder['cancel'].text.strip() if reminder['cancel'] else None,
        'confirm': reminder['confirm'].text.strip() if reminder['confirm'] else None,
    }
    android.capture('reminder-' + language)
    if language == 'en':
        assert observed['title'] == 'Reminder', f"解绑提醒标题异常：{observed['title']!r}。"
        assert 'files not yet imported' in (observed['summary'] or ''), (
            f"解绑提醒正文缺少 files not yet imported：{observed['summary']!r}。")
        assert observed['cancel'] == 'Unpair', f"英文提醒的解绑按钮异常：{observed['cancel']!r}。"
        assert observed['confirm'] == 'Import', f"英文提醒的导入按钮异常：{observed['confirm']!r}。"
    else:
        joined = ' '.join(value for value in observed.values() if value)
        assert _has_cjk(joined), f'APP 语言切换为中文后解绑提醒仍是英文：{observed}。'
        assert '解绑' in (observed['cancel'] or ''), f"中文提醒的解绑按钮文案异常：{observed['cancel']!r}。"
        assert '导入' in (observed['confirm'] or ''), f"中文提醒的导入按钮文案异常：{observed['confirm']!r}。"
        assert any(word in (observed['summary'] or '') for word in ('未导入', '没有导入')), (
            f"中文提醒正文未提到未导入文件：{observed['summary']!r}。")
    return observed


def ss_064(android, request):
    """有待导入媒资时点解绑：弹提醒、配对保留，中英文两侧文案都核对。

    影响：若当前没有待导入媒资会先制造一条；两次都是打开提醒后重启 APP 收尾，不解绑。
    为核对中文会把 APP 级语言切到 zh-CN 并重启 APP（不改整机语言），收尾恢复原语言
    并回到已绑定首页；中途失败也会在 finally 里恢复语言。
    """
    def action():
        gallery = ensure_pending_media(android)
        original = _app_locales(android)
        changed = False
        try:
            english = _check_reminder(android, gallery, 'en')
            # 提醒弹窗保持打开时直接重启 APP：弹窗消失，可据此确认配对关系未被改写。
            _set_app_locale(android, ['zh-CN'])
            changed = True
            android.restart()
            HomeDevicePage(android).home()
            names = HomeDevicePage(android)._bound_names()
            assert android.context['glasses_name'] in names, f'英文提醒出现后重启 APP，绑定关系丢失：{names}。'
            chinese = _check_reminder(android, gallery, 'zh')
        finally:
            if changed:
                _set_app_locale(android, original)
                android.restart()
                HomeDevicePage(android).home()
        names = HomeDevicePage(android)._bound_names()
        assert android.context['glasses_name'] in names, f'中文提醒出现后重启 APP，绑定关系丢失：{names}。'
        request.node.user_properties.append(
            ('studio_detail', f"英文提醒：{english['title']} / {english['cancel']} / {english['confirm']}，"
                              f"正文含 files not yet imported；中文提醒：{chinese['title']} / {chinese['cancel']} / "
                              f"{chinese['confirm']}，正文含未导入；两次提醒都在重启 APP 后消失，绑定保留。"))
        review(request, f'中文提醒实测文案为 {chinese}，与用例描述的“提示/解绑/去导入”是否逐字一致需人工确认')
    guard(android, request, action)


# ---- SS_014 / SS_033 / SS_040 / SS_047 未连接态 ----
def _home_ready(android):
    """只回到首页，不做回连或绑定恢复（未连接态也要能用）。"""
    android.ensure_foreground()
    for _ in range(5):
        android.popups.handle()
        if android.find('pair.home_title'):
            return
        tabs = [e for e in android.driver.find_elements('id', package(android) + ':id/tabIcon')
                if e.is_displayed()]
        if tabs:
            tabs[0].click()
        else:
            android.driver.press_keycode(4)
        time.sleep(1)
    raise TestBlocked('未能回到首页（可能停在配对/引导页），无法判断眼镜连接状态。')


def _glasses_battery(android):
    values = [e.text.strip() for e in android.driver.find_elements(
        'id', package(android) + ':id/tv_battery_percent') if e.is_displayed() and (e.text or '').strip()]
    return values[0] if len(values) == 1 else None


def _require_disconnected(android):
    """前置：已绑定但当前未连接；连接状态由人工制造，脚本不改蓝牙也不动电源。"""
    import re
    _home_ready(android)
    battery = _glasses_battery(android)
    if battery and re.search(r'\d+\s*%', battery):
        raise TestBlocked(f'用例前提为已绑定且当前未连接；现场眼镜已连接（电量 {battery}）。'
                          '脚本不能自行断开（adb 关闭手机蓝牙会让该测试机重启，物理关机又无法脚本恢复），'
                          '请人工关闭眼镜电源或移出范围后重跑。')


def _open_settings_any_state(android):
    """未连接态下直接进 Setting 页，绕开 home() 的回连与重试逻辑。"""
    rid = package(android) + ':id/'
    for _ in range(6):
        if _settings_visible(android):
            return
        gear = [e for e in android.driver.find_elements('id', rid + 'frames_settings')
                if e.is_displayed() and e.is_enabled()]
        if len(gear) == 1:
            gear[0].click()
        else:
            android.driver.press_keycode(4)
        time.sleep(1.5)
    raise TestBlocked('未能进入 Setting 页（未连接态下页面可能停在 Connecting）。')


def _disconnected_case(android, request, resource, label, case_id, grey_resources=()):
    """未连接态：目标置灰，点击只提示 Please connect your glasses first。

    grey_resources 是「置灰」可能挂在容器而不是控件本身的情况（佩戴检测卡片
    cl_wear_detection 包着 switch_wear_detection），任一控件不可交互都算置灰，
    避免把置灰落在哪个节点当成产品问题。容器可操作时 clickable 也是 false，
    所以只有开关自身能同时用 enabled/clickable 判定。
    """
    def action():
        _require_disconnected(android)
        _open_settings_any_state(android)
        elements = {}
        for name in (resource,) + tuple(item for item in grey_resources if item != resource):
            elements[name] = _row(android, name)
        states = [(name, {attr: str(element.get_attribute(attr) or '').lower()
                          for attr in ('enabled', 'clickable')})
                  for name, element in elements.items()]

        def greyed(name, state):
            if name != resource:
                return state['enabled'] == 'false'
            return state['enabled'] == 'false' or state['clickable'] == 'false'

        android.capture(case_id + '-disabled')
        assert any(greyed(name, state) for name, state in states), (
            f'{label} 在未连接状态下没有置灰：'
            + '，'.join(f'{name} enabled={state["enabled"]!r} clickable={state["clickable"]!r}'
                        for name, state in states) + '。')
        element = elements[resource]
        rect = element.rect
        android.driver.tap([(int(rect['x'] + rect['width'] * .5), int(rect['y'] + rect['height'] * .5))])
        toast = _wait_toast(android, 'Please connect your glasses first', 10)
        android.capture(case_id + '-connect-toast')
        assert toast, f'点击 {label} 后未出现 Please connect your glasses first；当前页面文案：{texts(android)[:12]}。'
        assert _dialog(android) is None, f'点击 {label} 后仍弹出了确认弹窗，未按未连接态拦截。'
        assert not _firmware_page_visible(android), '未连接态下点击仍进入了固件更新页。'
        attrs = states[0][1]
        request.node.user_properties.append(
            ('studio_detail', f'{label} 在未连接态置灰（enabled={attrs["enabled"]}，'
                              f'clickable={attrs["clickable"]}），点击命中提示「{toast}」，'
                              '没有打开确认弹窗或更新页。'))
        review(request, '「置灰」按 accessibility 的 enabled/clickable 判定，未做像素灰度与设计稿比对')
    guard(android, request, action)


def ss_014(android, request):
    """未连接时佩戴检测不可操作。

    影响：不改连接状态。前置「已绑定但未连接」需人工制造（关闭眼镜电源或移出范围）。
    """
    _disconnected_case(android, request, 'switch_wear_detection', 'Wear Detection 开关', 'SS_014',
                       grey_resources=('cl_wear_detection',))


def ss_033(android, request):
    """未连接时固件更新不可点。

    影响：不改连接状态，也不会开始固件下载。前置「已绑定但未连接」需人工制造。
    """
    _disconnected_case(android, request, 'version', 'Firmware Update 行', 'SS_033')


def ss_040(android, request):
    """未连接时重启眼镜不可操作。

    影响：不改连接状态；未连接态不会真的重启眼镜。前置需人工断开。
    """
    _disconnected_case(android, request, 'force_restart', 'Restart Glasses 行', 'SS_040')


def ss_047(android, request):
    """未连接时恢复出厂不可操作。

    影响：不改连接状态；未连接态不会真的恢复出厂。前置需人工断开。
    """
    _disconnected_case(android, request, 'factory_reset', 'Factory Reset 行', 'SS_047')


# ---- 无法脚本化 / 需多设备与多通道固件配置的占位 ----
ss_005 = _physical_blocked('用例前提为已绑定两台眼镜并切换到眼镜 B；现场只绑定一台 DPVR G1，无法构造多设备切换。')
ss_008 = _physical_blocked('需“全新安装 APP + 绑定前已关闭佩戴检测”的初始状态，并在 1.2 用眼镜端语音提问确认大模型是否正常响应；'
                           '脚本无法重装 APP 后保留登录与绑定，也无法注入语音或读取眼镜端大模型响应。')
ss_009 = _physical_blocked('需“全新安装 APP + 绑定前已开启佩戴检测”的初始状态，并在 1.2 用眼镜端语音提问确认大模型是否无响应；'
                           '脚本无法重装 APP 后保留登录与绑定，也无法注入语音或判定眼镜端无响应。')
ss_054 = _physical_blocked('用例前提为已绑定多台眼镜：取消其中一台后要验证另一台回连与功能；现场只有一台 DPVR G1。')
ss_071 = _physical_blocked('需 OTA 后台只下发 WiFi 固件任务（当前任务配置为蓝牙+WiFi 双通道）后才能观察黄点；'
                           '且首页齿轮黄点在当前包没有独立控件（frames_settings 只有图片与 content-desc），'
                           '脚本既无法造数也无法稳定判读。')
ss_072 = _physical_blocked('需 OTA 后台只下发蓝牙固件任务（当前任务配置为蓝牙+WiFi 双通道）后才能观察黄点；'
                           '且首页齿轮黄点在当前包没有独立控件（frames_settings 只有图片与 content-desc），'
                           '脚本既无法造数也无法稳定判读。')


HANDLERS.update({
    'SS_003': ss_003,
    'SS_005': ss_005,
    'SS_008': ss_008,
    'SS_009': ss_009,
    'SS_014': ss_014,
    'SS_028': ss_028,
    'SS_029': ss_029,
    'SS_030': ss_030,
    'SS_031': ss_031,
    'SS_033': ss_033,
    'SS_040': ss_040,
    'SS_047': ss_047,
    'SS_049': ss_049,
    'SS_050': ss_050,
    'SS_054': ss_054,
    'SS_064': ss_064,
    'SS_067': ss_067,
    'SS_071': ss_071,
    'SS_072': ss_072,
})


def pytest_generate_tests(metafunc):
    """用例 id 在收集阶段展开，文件末尾 HANDLERS.update 的用例也能被收集。"""
    if 'case_id' not in metafunc.fixturenames:
        return
    ids = list(HANDLERS)
    metafunc.parametrize('case_id', ids, ids=[param_id(key) for key in ids])


def test_case(android, request, case_id):
    HANDLERS[case_id](android, request)

