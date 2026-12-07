"""Frame 首页与设备管理用例。参照 VisionRay cases/g_series/test_home_device.py。

底部导航栏是 4 个 tab：首页(0) / AI对话记录(1) / 空间(2) / 我的(3)。
Frame 的 tab 文案/页面标题与旧版 G 系列不同，断言按真机实际页面调整。

首页功能卡片统一用用例表中文业务名调用 HomeDevicePage.card()；中文名到
新版 UI 英文文案的映射集中在 studio.home_device.home_card_label：
拍照识图→Visual Search，翻译→Translation，录音机→Recorder，AI设置→Voice Assistant。
"""
import functools
import os
import time
from pathlib import Path

import pytest

from studio.devices import Adb
from studio.errors import TestBlocked, WaitTimeout
from studio.home_device import HomeDevicePage

# dumpsys bluetooth_manager 的经典蓝牙（BR/EDR）连接标记：
# bonded 行带 (Connected)，且联机 UUID 含 AudioSink/Handsfree 即为经典蓝牙已连。
CLASSIC_PROFILE_MARKERS = ('AudioSink', 'Handsfree', '00001101', '0000110e')


def classic_bt_line(dump, name):
    for line in dump.splitlines():
        if name in line and '(Connected)' in line and any(m in line for m in CLASSIC_PROFILE_MARKERS):
            return line.strip()
    return None


def page(android):
    try:
        return HomeDevicePage(android)
    except TestBlocked as exc:
        android.capture('blocked')
        pytest.skip(str(exc))


def reconnect_state(android, p, target):
    """APP 首页同时出现目标眼镜名、电量和功能卡片才算真正回连。"""
    title = android.find('pair.home_title')
    if not title or title.text.strip() != target:
        return None
    batteries = [e for e in android.driver.find_elements('id', p.package + ':id/tv_battery_percent')
                 if e.is_displayed() and e.text.strip() not in ('', '-')]
    if len(batteries) != 1:
        return None
    cards = [e.text.strip() for e in android.driver.find_elements('id', p.package + ':id/tv_grid_title')
             if e.is_displayed() and e.text.strip()]
    if len(cards) < 3:
        return None
    return {'name': title.text.strip(), 'battery': batteries[0].text.strip(), 'cards': cards}


def guarded(android, request, action):
    try:
        action()
    except TestBlocked as exc:
        android.capture('blocked')
        request.node.user_properties.append(('studio_status', 'BLOCKED'))
        pytest.skip(str(exc))


def requires_home(action):
    @functools.wraps(action)
    def run(android, request, *args, **kwargs):
        def inner():
            HomeDevicePage(android).home()
            action(android, *args, request=request, **kwargs)
        guarded(android, request, inner)
    return run


# ---- DPVRFrames_0007 / H-DM_001：底部导航栏切换 ----
@requires_home
def test_bottom_navigation(android, request):
    p = page(android)
    icons = [e for e in android.driver.find_elements('id', p.package + ':id/tabIcon')
             if e.is_displayed()]
    if len(icons) < 4:
        raise AssertionError(f'底部导航入口不足，期望 4 个，实际 {len(icons)} 个。')

    # [1] AI 对话记录：title_tv = Voice Assistant
    icons[1].click()
    p.text('Voice Assistant', 15)
    android.capture('tab-ai-assistant')

    # [2] 空间（媒体）：gallery_title = Gallery
    icons[2].click()
    p.text('Gallery', 15)
    android.capture('tab-gallery')

    # [3] 我的：My + Account
    icons[3].click()
    p.assert_page('My', 'Account')

    # [0] 首页：回到已绑定首页
    icons = [e for e in android.driver.find_elements('id', p.package + ':id/tabIcon')
             if e.is_displayed()]
    icons[0].click()
    p.home()
    android.capture('tab-home')


# ---- DPVRFrames_0012 / H-DM_006：重启 APP 后设备自动回连 ----
@requires_home
def test_restart_reconnect(android, request):
    """关闭 APP → 重新打开 → 观察连接状态：设备自动回连。

    参照 VisionRay 的 test_restart_reconnect，但成功判据按 Frame 约定收紧为
    APP 界面同时显示目标眼镜名、电量和功能卡片（不能只看蓝牙 ACL）。
    同时同步轮询 dumpsys bluetooth_manager，记录经典蓝牙（BR/EDR）回连时刻，
    作为附加观测项写入证据，不覆盖 UI 成功判据。
    """
    p = page(android)
    target = android.context['glasses_name']
    adb = Adb()
    serial = android.context['phone']
    android.log('restart-reconnect-start', target)
    started = time.monotonic()

    # android.restart() = am force-stop + launcher 拉起，并确认真实前台窗口。
    android.restart()
    android.capture('app-restarted')

    classic_at = None
    classic_line = None
    last_dump = ''
    next_poll = 0.0

    def poll_classic():
        nonlocal classic_at, classic_line, last_dump
        try:
            last_dump = adb.shell(serial, 'dumpsys', 'bluetooth_manager')
        except Exception as exc:
            android.log('classic-bt-poll-error', str(exc)[:150])
            return
        line = classic_bt_line(last_dump, target)
        if line and classic_at is None:
            classic_at = round(time.monotonic() - started, 1)
            classic_line = line
            android.log('classic-bluetooth-reconnected', {'elapsed': classic_at, 'line': line})

    def reconnected():
        nonlocal next_poll
        now = time.monotonic()
        if now >= next_poll:
            next_poll = now + 2.0
            poll_classic()
        return reconnect_state(android, p, target)

    state = android.wait(reconnected, f'APP 重启后自动回连 {target}（眼镜名+电量+功能卡片）', 90)
    elapsed = round(time.monotonic() - started, 1)

    # UI 已连但经典蓝牙可能稍晚，最多再给 15 秒同步确认。
    grace_deadline = time.monotonic() + 15
    while classic_at is None and time.monotonic() < grace_deadline:
        poll_classic()
        if classic_at is None:
            time.sleep(1)

    folder = os.environ.get('GLASSES_EVIDENCE_DIR')
    if folder and last_dump:
        (Path(folder) / 'classic-bluetooth-dump.txt').write_text(last_dump, encoding='utf-8')

    android.capture('restart-reconnected')
    android.log('restart-reconnect-done', {
        'elapsed': elapsed,
        'classic_bt_elapsed': classic_at,
        'classic_bt_connected': bool(classic_line),
        'classic_bt_line': classic_line,
        **state,
    })
    assert state['name'] == target, f'重启后首页眼镜名不是目标设备：{state["name"]}'


# ---- DPVRFrames_0016 / H-DM_010：手机开关蓝牙回连 ----
@requires_home
def test_bluetooth_reconnect(android, adb, request):
    """关闭手机蓝牙 3 秒 → 重新打开 → APP 显示断开后自动回连。

    参照 VisionRay 的 test_bluetooth_reconnect；成功判据沿用 Frame 约定：
    APP 首页同时显示目标眼镜名、电量和功能卡片。
    """
    p = page(android)
    serial = android.context['phone']
    target = android.context['glasses_name']

    def bt_on():
        return adb.shell(serial, 'settings', 'get', 'global', 'bluetooth_on') == '1'

    try:
        # 1. 关闭手机蓝牙
        android.log('bluetooth-off-start', '关闭手机蓝牙')
        adb.shell(serial, 'cmd', 'bluetooth_manager', 'disable')
        android.wait(lambda: not bt_on(), '手机蓝牙已关闭', 15, handle_popups=False)

        # APP 显示断开状态：Frame 弹出 Bluetooth is off 提示
        off_prompt = android.wait(
            lambda: next((e for e in android.driver.find_elements(
                'xpath', "//*[@text='Bluetooth is off']") if e.is_displayed()), None),
            'APP 显示蓝牙断开状态（Bluetooth is off）', 15, handle_popups=False)
        android.capture('bluetooth-off')
        android.log('bluetooth-off-state', off_prompt.text)

        # 2. 等待 3 秒
        time.sleep(3)

        # 3. 打开手机蓝牙
        android.log('bluetooth-on-start', '打开手机蓝牙')
        adb.shell(serial, 'cmd', 'bluetooth_manager', 'enable')
        android.wait(bt_on, '手机蓝牙已开启', 15, handle_popups=False)

        # 开启后可能出现 APP 的 Turn on 按钮和系统 Allow 授权弹窗。
        clicked = set()

        def resumed():
            driver = android.driver
            for resource, text, event in (
                ('android:id/button1', 'Allow', 'system-allow'),
                (p.package + ':id/btn_confirm', 'Turn on', 'app-turn-on'),
            ):
                if event == 'system-allow' and 'app-turn-on' not in clicked:
                    continue
                buttons = [e for e in driver.find_elements('id', resource)
                           if e.is_displayed() and e.is_enabled() and e.text == text]
                if buttons:
                    if len(buttons) == 1 and event not in clicked:
                        buttons[0].click()
                        clicked.add(event)
                        android.log('bluetooth-popup', event)
                    return False
            return (driver.current_package == p.package
                    and bt_on()
                    and not any(e.is_displayed() for e in driver.find_elements(
                        'xpath', "//*[@text='Bluetooth is off']")))

        android.wait(resumed, 'APP 蓝牙开启确认或自动重连', 40, handle_popups=False)
        state = android.wait(lambda: reconnect_state(android, p, target),
                             f'蓝牙重新开启后自动回连 {target}（眼镜名+电量+功能卡片）', 90)
        android.capture('bluetooth-reconnected')
        android.log('bluetooth-reconnect-done', {'clicked': sorted(clicked), **state})
        assert state['name'] == target, f'蓝牙回连后首页眼镜名不是目标设备：{state["name"]}'
    finally:
        if not bt_on():
            adb.shell(serial, 'cmd', 'bluetooth_manager', 'enable')


# ---- DPVRFrames_0018 / H-DM_012：点击拍照识图卡片 ----
@requires_home
def test_visual_search(android, request):
    """点击用例表「拍照识图」卡片（新版 UI：Visual Search）→ 拍照 → AI 识别。

    参照 VisionRay 非 G7 分支：Frame 不需要 SDK 连接稳定性等待。
    成功判据为进入 Voice Assistant 会话页且出现非空 tv_ai 回答。
    """
    p = page(android)
    p.card('拍照识图')
    p.text('Voice Assistant', 35)

    def answers():
        return [e.text.strip() for e in android.driver.find_elements(
            'id', p.package + ':id/tv_ai') if e.is_displayed() and e.text.strip()]

    android.assert_wait(lambda: len(answers()), 1, 'AI 识图回答数量', 50,
                        lambda actual, expected: actual >= expected)
    result = answers()
    android.capture('visual-search-result')
    android.log('visual-search-result', {'count': len(result), 'first': result[0][:120]})


# ---- DPVRFrames_0019 / H-DM_013：点击翻译卡片 ----
@requires_home
def test_translation(android, request):
    """点击用例表「翻译」卡片（新版 UI：Translation）→ 进入翻译页。"""
    p = page(android)
    p.card('翻译')
    p.assert_page('Translation', 'Chat')


# ---- DPVRFrames_0020 / H-DM_014：点击录音机卡片 ----
@requires_home
def test_recorder(android, request):
    """点击用例表「录音机」卡片（新版 UI：Recorder）→ 进入录音列表页。

    新版有录音时列表容器是 recording_list_root + minute_row（不再有
    list_filter_all 筛选栏）；空列表显示 No Recordings。两种状态都算页面
    正常显示。
    """
    p = page(android)
    p.card('录音机')
    try:
        p.text('Recorder', 15)
    except WaitTimeout:
        # 新版空态可能不渲染标题，后续用 No Recordings 判定页面到达。
        android.log('recorder-title-absent', '新版录音机空态未显示 Recorder 标题')
    package = p.package
    titles = [e for e in android.driver.find_elements('id', package + ':id/list_title')
              if e.is_displayed() and e.text.strip() == 'Recorder']
    if len(titles) > 1:
        raise AssertionError(f'录音列表标题不唯一：找到 {len(titles)} 个 Recorder。')

    def page_state():
        visible = [e.text.strip() for e in android.driver.find_elements(
            'xpath', f"//*[@package='{package}' and @text]")
            if e.is_displayed() and e.text.strip()]
        has_filter = any(e.is_displayed() for e in android.driver.find_elements(
            'id', package + ':id/list_filter_all'))
        has_records = any(e.is_displayed() for e in android.driver.find_elements(
            'id', package + ':id/recording_list_root'))
        empty = any('no recording' in text.lower() for text in visible)
        if has_records or has_filter or empty:
            return 'empty' if empty and not has_records and not has_filter else 'list'
        return None

    state = android.wait(page_state, '录音机列表容器或空列表提示', 15)
    android.capture('recorder')
    android.log('recorder-page-state', state)


# ---- DPVRFrames_0027 / H-DM_021：点击 Voice Assistant 卡片跳转 AI 设置页 ----
@requires_home
def test_dp_ai_settings(android, request):
    """点击用例表「AI设置」卡片（新版 UI：Voice Assistant）→ DP AI Settings。

    Frame 没有旧版 G 系列的 tv_list_title「DP AI」入口，新版首页的
    Voice Assistant 卡片本身就是 AI 设置页入口（Activity=AiAssistActivity）。
    成功判据：标题 DP AI Settings + 页面至少出现 3 个设置项（Voice Wakeup /
    Mode / Language / Voice），确认页面内容正常显示。
    """
    p = page(android)
    p.card('AI设置')
    p.text('DP AI Settings', 15)

    markers = ('Voice Wakeup', 'Mode', 'Language', 'Voice')
    shown = [m for m in markers
             if any(e.is_displayed() for e in android.driver.find_elements(
                 'xpath', f"//*[@package='{p.package}' and @text='{m}']"))]
    if len(shown) < 3:
        raise AssertionError(f'DP AI Settings 页面内容显示不全，仅找到：{shown}')
    android.capture('dp-ai-settings')
    android.log('dp-ai-settings', {'markers': shown})


# ---- DPVRFrames_0029 / H-DM_023：点击齿轮跳转系统设置页 ----
@requires_home
def test_system_settings(android, request):
    """点击首页右上角 Setting 齿轮 → 进入系统 Setting 页。

    Frame 的齿轮页标题为 Setting，包含 Capture Settings（拍摄设置）与
    General Settings（通用设置），沿用 H-DM_024 (Cam_000) 的同一入口。
    成功判据：标题 Setting + 同时出现拍摄设置与通用设置分区。
    """
    p = page(android)
    p.setting('System Settings')
    p.text('Setting', 15)
    for section in ('Capture Settings', 'General Settings'):
        p.text(section, 15)
    android.capture('system-settings')
    android.log('system-settings', {'sections': ['Capture Settings', 'General Settings']})


# ---- DPVRFrames_0091 / Cam_000：拍摄设置入口（系统设置内含拍摄/通用设置）----
@requires_home
def test_capture_settings_entry(android, request):
    """点击首页右上角 Setting 齿轮进入系统设置页。

    Cam_000 验收点：系统设置里同时包含 Capture Settings（拍摄设置）与
    General Settings（通用设置）两个分区。与 H-DM_023 同一入口，独立编号。
    """
    p = page(android)
    p.setting('System Settings')
    p.text('Setting', 15)
    for section in ('Capture Settings', 'General Settings'):
        p.text(section, 15)
    android.capture('cam-000-capture-settings-entry')
    android.log('cam-000', {'sections': ['Capture Settings', 'General Settings']})


# ---- DPVRFrames_0030 / H-DM_024：设备管理页进入设备系统设置 ----
@requires_home
def test_device_system_settings(android, request):
    """首页右上角汉堡菜单(☰) → 设备管理页 → 目标眼镜卡片设置图标 → 系统设置页。

    Frame 的设备管理页(MyDevicesActivity)中每台设备卡片含 tvName/tvSn/tvTag，
    设置入口是 ivSettings(content-desc="System")。点进后与 H-DM_023 一样落在
    Setting 页(Capture Settings + General Settings)，而不是参考框架的 System Settings。
    成功判据：设备管理页显示目标眼镜 → 点 ivSettings → Setting 页两个分区齐全。
    """
    p = page(android)
    target = android.context['glasses_name']

    android.driver.find_element('id', p.package + ':id/devices_menu').click()
    android.wait(lambda: android.driver.current_activity.endswith('MyDevicesActivity'),
                 '设备管理页 MyDevicesActivity', 12)
    android.log('devices-menu-opened', {'activity': android.driver.current_activity})
    p.text('My Devices', 12)

    def card_with_target():
        for card in android.driver.find_elements('id', p.package + ':id/container'):
            if not card.is_displayed():
                continue
            names = [e.text.strip() for e in card.find_elements('id', p.package + ':id/tvName')
                     if e.is_displayed() and e.text.strip()]
            if target in names:
                return card
        return None

    card = android.wait(card_with_target, f'设备管理页 {target} 卡片', 12)
    android.log('device-card-found', {'name': target})

    def settings_button():
        controls = [e for e in card.find_elements('id', p.package + ':id/ivSettings')
                    if e.is_displayed() and e.is_enabled()]
        return controls[0] if len(controls) == 1 else None

    button = android.wait(settings_button, '设备卡片设置入口 ivSettings', 12)
    button.click()
    p.text('Setting', 15)
    for section in ('Capture Settings', 'General Settings'):
        p.text(section, 15)
    android.log('device-settings-opened', {'sections': ['Capture Settings', 'General Settings']})
    android.capture('device-system-settings')


def _device_card_settings(android, model):
    """按型号在设备管理页找到眼镜卡片，校验 UI 图后点设置入口进入 Setting 页。

    H-DM_027/028/029 共用：G1/G3/G6 的设备卡片结构一致，只是 tvTag 型号不同。
    """
    p = page(android)
    expected_tag = f'DPVR {model}'

    android.driver.find_element('id', p.package + ':id/devices_menu').click()
    android.wait(lambda: android.driver.current_activity.endswith('MyDevicesActivity'),
                 '设备管理页 MyDevicesActivity', 12)
    p.text('My Devices', 12)

    def card_with_model():
        for card in android.driver.find_elements('id', p.package + ':id/container'):
            if not card.is_displayed():
                continue
            tags = [e.text.strip() for e in card.find_elements('id', p.package + ':id/tvTag')
                    if e.is_displayed() and e.text.strip()]
            if expected_tag in tags:
                return card
        return None

    try:
        card = android.wait(card_with_model, f'设备管理页 {model} 设备卡片', 12)
    except WaitTimeout:
        # 现场只绑定了部分型号眼镜时，G3/G6 卡片不存在属于设备条件不满足，
        # 不是脚本回归；按 BLOCKED/SKIP 记录，避免全量时被误判为 FAIL。
        android.capture('blocked')
        pytest.skip(f'设备管理页未发现 {expected_tag} 设备卡片（当前仅部分型号已绑定）。')
    name = next((e.text.strip() for e in card.find_elements('id', p.package + ':id/tvName')
                 if e.is_displayed() and e.text.strip()), '')
    tag = next((e.text.strip() for e in card.find_elements('id', p.package + ':id/tvTag')
                if e.is_displayed() and e.text.strip()), '')
    assert tag == expected_tag, f'{model} 卡片型号应为 {expected_tag!r}，实际 {tag!r}。'

    # 眼镜 UI 图（ivDevice）必须唯一显示，且是有实际尺寸的 ImageView。
    images = [e for e in card.find_elements('id', p.package + ':id/ivDevice') if e.is_displayed()]
    assert len(images) == 1, f'{model} 眼镜 UI 图应唯一显示，实际 {len(images)} 个。'
    assert images[0].rect['width'] > 0 and images[0].rect['height'] > 0, f'{model} 眼镜 UI 图尺寸为空。'
    android.log(f'{model.lower()}-card-found', {'name': name, 'model': tag, 'image': True})

    controls = [e for e in card.find_elements('id', p.package + ':id/ivSettings')
                if e.is_displayed() and e.is_enabled()]
    assert len(controls) == 1, f'{model} 设置入口应唯一显示，实际 {len(controls)} 个。'
    controls[0].click()
    p.text('Setting', 15)
    for section in ('Capture Settings', 'General Settings'):
        p.text(section, 15)
    android.log(f'{model.lower()}-settings-opened', {'name': name, 'model': tag})
    android.capture(f'{model.lower()}-card-settings')


# ---- DPVRFrames_0033 / H-DM_027：G1 设置入口可点击 ----
@requires_home
def test_g1_device_settings(android, request):
    """设备管理页找到 G1 设备卡片 → 校验眼镜 UI 图 → 点设置入口进 Setting 页。"""
    _device_card_settings(android, 'G1')


# ---- DPVRFrames_0034 / H-DM_028：G3 设置入口可点击 ----
@requires_home
def test_g3_device_settings(android, request):
    """设备管理页找到 G3 设备卡片 → 校验眼镜 UI 图 → 点设置入口进 Setting 页。"""
    _device_card_settings(android, 'G3')


# ---- DPVRFrames_0035 / H-DM_029：G6 设置入口可点击 ----
@requires_home
def test_g6_device_settings(android, request):
    """设备管理页找到 G6 设备卡片 → 校验眼镜 UI 图 → 点设置入口进 Setting 页。"""
    _device_card_settings(android, 'G6')
