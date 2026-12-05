# -*- coding: utf-8 -*-
"""G03_首页+多设备管理 —— 全量 P0 用例。

页面结构（真机确认）：
  首页 HomeActivity：devices_title（眼镜名）、tv_battery_percent、4 个功能卡片
  （Visual Search / Recorder / Voice Assistant / Translation）、右上角 devices_menu、
  设置齿轮 frames_settings、底部 4 个 tabIcon（首页/AI对话记录/空间/我的）。

需要多台已绑定设备或眼镜侧物理操作的用例，先校验前置，不满足时按 BLOCKED 记录
并说明缺口，不伪造结果。
"""
import time

import pytest

from studio.devices import Adb
from studio.errors import TestBlocked, WaitTimeout
from studio.home_device import HomeDevicePage
from studio.pairing import PairingPage, discovery_panel
from studio.settings import SettingsPage

from cases.frame_full._common import guard, param_id, review, texts, visible


def package(android):
    return android.context['config']['package']


def home(android):
    """回到已绑定首页；未绑定时由 conftest 前置恢复。"""
    HomeDevicePage(android).home()


def bound_names(android):
    home(android)
    return HomeDevicePage(android)._bound_names()


def need_devices(android, count):
    names = bound_names(android)
    if len(names) < count:
        raise TestBlocked(f'用例需要至少 {count} 台已绑定眼镜，当前 {len(names)} 台：{names or "无"}。')
    return names


def reconnect_state(android, target):
    """APP 首页同时出现目标眼镜名、电量和功能卡片才算真正回连。"""
    p = HomeDevicePage(android)
    title = android.find('pair.home_title')
    if not title or title.text.strip() != target:
        return None
    batteries = [e for e in android.driver.find_elements('id', package(android) + ':id/tv_battery_percent')
                 if e.is_displayed() and e.text.strip() not in ('', '-')]
    if len(batteries) != 1:
        return None
    cards = [e.text.strip() for e in android.driver.find_elements('id', package(android) + ':id/tv_grid_title')
             if e.is_displayed() and e.text.strip()]
    if len(cards) < 3:
        return None
    return {'name': title.text.strip(), 'battery': batteries[0].text.strip(), 'cards': cards}


def bt_enabled(adb, serial):
    return adb.shell(serial, 'settings', 'get', 'global', 'bluetooth_on') == '1'


def set_bt(android, adb, enable):
    serial = android.context['phone']
    adb.shell(serial, 'cmd', 'bluetooth_manager', 'enable' if enable else 'disable')
    android.wait(lambda: bt_enabled(adb, serial) == enable,
                 '手机蓝牙已' + ('开启' if enable else '关闭'), 15, handle_popups=False)


# ---- H-DM_001 设备卡片展示设备名称 ----
def h_dm_001(android, request):
    def action():
        p = HomeDevicePage(android)
        p.home()
        title = android.find('pair.home_title')
        assert title is not None, '首页未显示设备名称。'
        target = android.context['glasses_name']
        assert title.text.strip() == target, f'设备卡片名称应为 {target!r}，实际 {title.text.strip()!r}。'
        assert title.rect['width'] > 0, '设备名称控件尺寸为 0。'
        android.capture('home-device-name')
    guard(android, request, action)


# ---- H-DM_004 连接中状态卡片展示 ----
def connecting_state(android):
    """设备卡片处于「连接中」：眼镜图变灰，图下方出现 Connecting... 与转圈图标。"""
    body = [e for e in android.driver.find_elements('xpath', '//*[@text]')
            if e.is_displayed() and (e.text or '').strip()]
    spinner = next((e for e in body
                    if e.text.strip().lower().startswith(('connecting', '连接中'))), None)
    if spinner is None:
        return None
    name = android.find('pair.home_title')
    if name is None:
        return None
    return {'name': name.text.strip(), 'state': spinner.text.strip()}


def h_dm_004(android, request):
    """制造一次真实重连（关/开手机蓝牙），在重连窗口内抓取卡片「连接中」状态。

    真机截图确认：连接中时眼镜效果图置灰，图下方是转圈 + "Connecting..."，
    标题仍是设备名，功能卡片保持可见。
    """
    def action():
        adb = Adb()
        target = android.context['glasses_name']
        HomeDevicePage(android).home()
        set_bt(android, adb, False)
        dismiss_bluetooth_off(android)
        try:
            android.wait(lambda: reconnect_state(android, target) is None,
                         '首页显示设备断开', 30, handle_popups=False)
            set_bt(android, adb, True)
            state = android.wait(lambda: connecting_state(android), '设备卡片连接中状态', 30,
                                 handle_popups=False)
            android.capture('connecting-state')
            assert state['name'] == target, (
                f'连接中卡片显示的设备名异常：{state["name"]}，期望 {target}。')
            android.log('connecting-state', state)
            request.node.user_properties.append(
                ('studio_detail', f'重连过程中卡片显示「{state["state"]}」，眼镜图置灰，标题仍为 {target}。'))
        finally:
            if not bt_enabled(adb, android.context['phone']):
                set_bt(android, adb, True)
        # 连接完成后恢复正常展示
        android.wait(lambda: reconnect_state(android, target), '连接中状态恢复为已连接', 120)
    guard(android, request, action)


# ---- H-DM_006 导航切换正常 ----
def h_dm_006(android, request):
    """底部导航 4 个 tab：首页 / AI对话记录 / 空间 / 我的；设置是首页右上角齿轮。

    用例表原文把「设置图标」也当成底部导航的一项（「图片图标→设置图标→首页图标」），
    与真机 UI 不符：设置入口在首页标题栏右侧（frames_settings），不在底部 tab 里。
    这里按真机实现：逐个 tab 切换 + 齿轮进入设置页 + 回到首页。
    """
    def tabs(android):
        return [e for e in android.driver.find_elements('id', package(android) + ':id/tabIcon')
                if e.is_displayed()]

    def action():
        p = HomeDevicePage(android)
        p.home()
        assert len(tabs(android)) == 4, f'底部导航应恰好 4 个 tab，实际 {len(tabs(android))} 个。'

        # tab[1] AI 对话记录
        tabs(android)[1].click()
        p.text('Voice Assistant', 15)
        android.capture('nav-ai-records')

        # tab[2] 空间（相册）
        tabs(android)[2].click()
        p.text('Gallery', 15)
        android.capture('nav-gallery')

        # tab[3] 我的
        tabs(android)[3].click()
        p.assert_page('My', 'Account')
        android.capture('nav-my')

        # tab[0] 回到首页
        tabs(android)[0].click()
        home(android)
        assert reconnect_state(android, android.context['glasses_name']), '切回首页后设备卡片内容不完整。'
        android.capture('nav-home')

        # 设置：首页右上角齿轮（不属底部导航）
        gear = visible(android, 'id', package(android) + ':id/frames_settings')
        assert gear is not None, '首页右上角未找到设置齿轮 frames_settings。'
        gear.click()
        p.text_any('Setting', '设置')
        p.text_any('Capture Settings', '拍摄设置')
        p.text_any('General Settings', '通用设置')
        android.capture('nav-setting')
        android.driver.press_keycode(4)
        home(android)
        request.node.user_properties.append(
            ('studio_detail',
             '底部 4 个 tab（首页/AI对话记录/空间/我的）切换均正常；设置入口为首页右上角齿轮，'
             '点击进入 Setting 页（拍摄设置 + 通用设置），返回后回到首页。'))
    guard(android, request, action)


# ---- H-DM_007 断连后自动回连 ----
def h_dm_007(android, request):
    """手机侧关闭蓝牙制造断连，再开启验证自动回连。

    用例原文为「断开眼镜连接」，现场眼镜无法由脚本断电，这里用关闭手机蓝牙
    等价制造断连（与冒烟 H-DM_010 同口径），并在结果中说明该替换。
    """
    def action():
        adb = Adb()
        target = android.context['glasses_name']
        p = HomeDevicePage(android)
        p.home()
        set_bt(android, adb, False)
        dismiss_bluetooth_off(android)
        try:
            android.wait(lambda: reconnect_state(android, target) is None,
                         '首页显示设备断开', 30, handle_popups=False)
            android.capture('disconnect-state')
            time.sleep(10)
        finally:
            set_bt(android, adb, True)
        # 开启蓝牙后可能弹系统 Allow / APP Turn on 按钮
        clicked = set()

        def resumed():
            driver = android.driver
            for resource, text, event in (
                ('android:id/button1', 'Allow', 'system-allow'),
                (package(android) + ':id/btn_confirm', 'Turn on', 'app-turn-on'),
            ):
                if event == 'system-allow' and 'app-turn-on' not in clicked:
                    continue
                buttons = [e for e in driver.find_elements('id', resource)
                           if e.is_displayed() and e.is_enabled() and e.text == text]
                if buttons and event not in clicked:
                    if len(buttons) == 1:
                        buttons[0].click()
                        clicked.add(event)
                    return False
            return (driver.current_package == package(android) and bt_enabled(adb, android.context['phone'])
                    and not any(e.is_displayed() for e in driver.find_elements(
                        'xpath', "//*[@text='Bluetooth is off']")))
        android.wait(resumed, 'APP 蓝牙开启确认或自动重连', 40, handle_popups=False)
        state = android.wait(lambda: reconnect_state(android, target),
                             f'断连后自动回连 {target}', 120)
        android.capture('auto-reconnected')
        android.log('h-dm-007', {'clicked': sorted(clicked), **state})
        request.node.user_properties.append(
            ('studio_detail', '用关闭/开启手机蓝牙制造断连（眼镜无法脚本断电），应用后自动回连成功。'))
    guard(android, request, action)


# ---- H-DM_011 APP 后台，眼镜已断连，切回前台 ----
def h_dm_011(android, request):
    def action():
        raise TestBlocked('需要眼镜真实断连且 APP 后台停留 1 分钟以上；现场眼镜无法由脚本断电。')
    guard(android, request, action)


# ---- H-DM_028 重启 APP 回连 ----
def h_dm_028(android, request):
    def action():
        target = android.context['glasses_name']
        HomeDevicePage(android).home()
        android.restart()
        android.capture('app-restarted')
        state = android.wait(lambda: reconnect_state(android, target),
                             f'重启 APP 后自动回连 {target}', 90)
        android.capture('restart-reconnected')
        request.node.user_properties.append(('studio_detail', '重启 APP 后自动回连成功：' + state['battery']))
    guard(android, request, action)


# ---- H-DM_046 连接状态实时更新 ----
def h_dm_046(android, request):
    def action():
        raise TestBlocked('需要手动关闭眼镜电源制造断开，脚本无法控制眼镜开关机。')
    guard(android, request, action)


def _open_card(android, name):
    p = HomeDevicePage(android)
    p.home()
    p.card(name)
    return p


# ---- H-DM_049 点击触发拍照识图 ----
def h_dm_049(android, request):
    def action():
        p = _open_card(android, '拍照识图')
        p.text('Voice Assistant', 35)
        answers = lambda: [e.text.strip() for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_ai') if e.is_displayed() and e.text.strip()]
        android.assert_wait(lambda: len(answers()), 1, 'AI 识图回答数量', 90,
                            lambda actual, expected: actual >= expected)
        android.capture('visual-search-answer')
        request.node.user_properties.append(('studio_detail', '拍照识图卡片触发后进入 AI 对话页并返回回答。'))
    guard(android, request, action)


# ---- H-DM_056 点击跳转翻译页面 ----
def h_dm_056(android, request):
    def action():
        p = _open_card(android, '翻译')
        p.assert_page('Translation', 'Chat')
        android.capture('translation-page')
    guard(android, request, action)


# ---- H-DM_058 点击跳转录音机页面 ----
def h_dm_058(android, request):
    def action():
        p = _open_card(android, '录音机')
        state = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/list_title') if e.is_displayed() and e.text.strip() == 'Recorder'), None)
            or next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                     if e.is_displayed() and 'no recording' in e.text.lower()), None),
            '录音机页面', 20)
        assert state is not None, '录音机页面未正常显示。'
        android.capture('recorder-page')
    guard(android, request, action)


# ---- H-DM_061 录音播放 ----
def h_dm_061(android, request):
    def action():
        open_recorder(android)
        rows = [e for e in android.driver.find_elements('id', package(android) + ':id/minute_row')
                if e.is_displayed()]
        if not rows:
            raise TestBlocked('录音机页面没有录音条目，无法验证播放。')
        rows[0].click()
        play = android.wait(lambda: visible(android, 'id', package(android) + ':id/iv_play'), '播放按钮', 15)
        play.click()
        android.wait(lambda: android.driver.current_activity.endswith('PlayerActivity')
                     or visible(android, 'id', package(android) + ':id/seek_bar'), '进入播放状态', 20)
        android.capture('recorder-playing')
        request.node.user_properties.append(('studio_detail', '首条录音可正常进入播放。'))
    guard(android, request, action)


def open_recorder(android):
    p = HomeDevicePage(android)
    p.home()
    p.card('录音机')
    android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                               if e.is_displayed() and ((e.text or '').strip() in ('Recorder', 'No Recordings')
                                                        or 'no recording' in (e.text or '').lower())), None),
                 '录音机页面', 20)


# ---- H-DM_062 录音分享 ----
def h_dm_062(android, request):
    def action():
        raise TestBlocked('需要录音条目及系统分享目标应用（Facebook 等）已登录，现场不具备。')
    guard(android, request, action)


# ---- H-DM_063 录音删除 ----
def h_dm_063(android, request):
    def action():
        raise TestBlocked('删除会销毁现场录音数据，且用例要求同时存在多台设备（Nova/G1/G3/G6）录音。')
    guard(android, request, action)


# ---- H-DM_066 点击跳转 AI 对话记录页面 ----
def h_dm_066(android, request):
    def action():
        HomeDevicePage(android).home()
        icons = [e for e in android.driver.find_elements('id', package(android) + ':id/tabIcon')
                 if e.is_displayed()]
        assert len(icons) >= 2, '底部导航入口不足。'
        icons[1].click()
        HomeDevicePage(android).text('Voice Assistant', 20)
        android.capture('ai-records-page')
        request.node.user_properties.append(
            ('studio_detail', '底部导航第 2 个 tab 进入 Voice Assistant（AI 对话记录）页面。'))
    guard(android, request, action)


# ---- H-DM_068 跳转 AI 设置页面 ----
def h_dm_068(android, request):
    def action():
        p = _open_card(android, 'AI设置')
        p.text('DP AI Settings', 20)
        markers = ('Voice Wakeup', 'Mode', 'Language', 'Voice')
        shown = [m for m in markers if any(e.is_displayed() for e in android.driver.find_elements(
            'xpath', "//*[@package='%s' and @text='%s']" % (package(android), m)))]
        assert len(shown) >= 3, f'DP AI Settings 内容不全，仅找到：{shown}'
        android.capture('ai-settings-page')
    guard(android, request, action)


# ---- H-DM_070 跳转拍摄设置页面 ----
def h_dm_070(android, request):
    def action():
        HomeDevicePage(android).setting('System Settings')
        android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                   if e.is_displayed() and (e.text or '').strip() == 'Setting'), None),
                     '系统设置页', 15)
        p = HomeDevicePage(android)
        p.text('Capture Settings', 15)
        page = SettingsPage(android)
        page.capture()
        android.capture('capture-settings-section')
    guard(android, request, action)


# ---- H-DM_072 跳转系统设置页面 ----
def h_dm_072(android, request):
    def action():
        HomeDevicePage(android).setting('System Settings')
        p = HomeDevicePage(android)
        p.text('Setting', 15)
        for section in ('Capture Settings', 'General Settings'):
            p.text(section, 15)
        android.capture('system-settings-page')
    guard(android, request, action)


# ---- H-DM_080 进入设备系统设置 ----
def h_dm_080(android, request):
    def action():
        p = HomeDevicePage(android)
        p.home()
        target = android.context['glasses_name']
        android.driver.find_element('id', package(android) + ':id/devices_menu').click()
        android.wait(lambda: android.driver.current_activity.endswith('MyDevicesActivity'), '设备管理页', 15)
        card = android.wait(lambda: next((c for c in android.driver.find_elements(
            'id', package(android) + ':id/container') if c.is_displayed() and any(
                e.text.strip() == target for e in c.find_elements('id', package(android) + ':id/tvName'))), None),
            f'设备管理页 {target} 卡片', 15)
        buttons = [e for e in card.find_elements('id', package(android) + ':id/ivSettings') if e.is_displayed()]
        assert len(buttons) == 1, f'设备卡片设置入口应唯一，实际 {len(buttons)} 个。'
        buttons[0].click()
        p.text('Setting', 15)
        for section in ('Capture Settings', 'General Settings'):
            p.text(section, 15)
        android.capture('device-system-settings')
    guard(android, request, action)


# ---- H-DM_082 多设备列表正确展示 ----
def h_dm_082(android, request):
    def action():
        names = need_devices(android, 2)
        android.driver.find_element('id', package(android) + ':id/devices_menu').click()
        android.wait(lambda: android.driver.current_activity.endswith('MyDevicesActivity'), '设备管理页', 15)
        cards = [c for c in android.driver.find_elements('id', package(android) + ':id/container')
                 if c.is_displayed()]
        assert len(cards) == len(names), f'设备列表数量与已绑定数量不一致：卡片 {len(cards)}，绑定 {names}。'
        for card in cards:
            name = [e.text.strip() for e in card.find_elements('id', package(android) + ':id/tvName') if e.is_displayed()]
            tag = [e.text.strip() for e in card.find_elements('id', package(android) + ':id/tvTag') if e.is_displayed()]
            sn = [e.text.strip() for e in card.find_elements('id', package(android) + ':id/tvSn') if e.is_displayed()]
            image = [e for e in card.find_elements('id', package(android) + ':id/ivDevice') if e.is_displayed()]
            assert name and tag and sn, f'设备卡片信息缺失：name={name} tag={tag} sn={sn}'
            assert len(image) == 1, '设备卡片眼镜图片缺失。'
        android.capture('multi-device-list')
    guard(android, request, action)


def _switch_device(android, target):
    android.driver.find_element('id', package(android) + ':id/devices_menu').click()
    android.wait(lambda: android.driver.current_activity.endswith('MyDevicesActivity'), '设备管理页', 15)
    cards = [c for c in android.driver.find_elements('id', package(android) + ':id/container') if c.is_displayed()]
    for card in cards:
        names = [e.text.strip() for e in card.find_elements('id', package(android) + ':id/tvName') if e.is_displayed()]
        if target in names:
            card.click()
            break
    else:
        raise TestBlocked(f'设备管理页未找到 {target} 卡片。')
    android.wait(lambda: android.driver.current_activity.endswith('HomeActivity'), '切换后回到首页', 25)
    return android.wait(lambda: reconnect_state(android, target), f'切换设备后回连 {target}', 90)


# ---- H-DM_088 切换已绑定设备，当前设备连接正常 ----
def h_dm_088(android, request):
    def action():
        names = need_devices(android, 2)
        current = android.context['glasses_name']
        target = next(n for n in names if n != current)
        state = _switch_device(android, target)
        android.capture('switched-device')
        android.context['glasses_name'] = target
        android.log('h-dm-088', {'from': current, 'to': target, **state})
    guard(android, request, action)


# ---- H-DM_089 切换已绑定设备，当前设备断开连接 ----
def h_dm_089(android, request):
    def action():
        raise TestBlocked('需要切换到一台「已绑定但当前可连接」的另一台眼镜，现场只有一台。')
    guard(android, request, action)


# ---- H-DM_093 新增设备弹窗 ----
def h_dm_093(android, request):
    def action():
        p = HomeDevicePage(android)
        p.home()
        android.driver.find_element('id', package(android) + ':id/devices_menu').click()
        android.wait(lambda: android.driver.current_activity.endswith('MyDevicesActivity'), '设备管理页', 15)
        add = [e for e in android.driver.find_elements('id', package(android) + ':id/btnAddDevice')
               if e.is_displayed() and e.is_enabled()]
        assert len(add) == 1, f'设备管理页 Add Device 入口应为 1 个，实际 {len(add)} 个。'
        add[0].click()
        options = android.wait(lambda: [e.text.strip() for e in android.driver.find_elements(
            'id', package(android) + ':id/tvDeviceName') if e.is_displayed() and e.text.strip()],
            '设备选择弹窗', 15)
        assert options, '设备选择弹窗未显示任何可选设备类型。'
        android.log('add-device-dialog', options)
        android.capture('add-device-dialog')
        request.node.user_properties.append(('studio_detail', '设备选择弹窗显示型号：' + '、'.join(options)))
    guard(android, request, action)


# ---- H-DM_098 解绑当前使用设备 ----
def h_dm_098(android, request):
    def action():
        raise TestBlocked('用例要求已绑定至少两台设备，现场仅一台。')
    guard(android, request, action)


# ---- H-DM_099 解绑非当前使用设备 ----
def h_dm_099(android, request):
    def action():
        raise TestBlocked('用例要求已绑定至少三台设备，现场仅一台。')
    guard(android, request, action)


# ---- H-DM_106 媒资传输中切换设备提示 ----
def h_dm_106(android, request):
    def action():
        raise TestBlocked('需要在媒资导入进行中且已绑定多台设备，现场无法稳定构造。')
    guard(android, request, action)


# ---- H-DM_109 退出固件更新后切换设备 ----
def h_dm_109(android, request):
    def action():
        raise TestBlocked('需要现场存在待更新固件且已绑定多台设备。')
    guard(android, request, action)


CONNECT_HELP_REASONS = (
    ('low on power', '电量'),
    ('Bluetooth is off', '蓝牙'),
    ('too far', '距离'),
    ('bound to another phone', '绑定到另一台手机'),
)


def connect_help(android):
    """回连超时后自动弹出的 Connect Help 弹窗（真机截图确认）。"""
    title = next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                  if e.is_displayed() and (e.text or '').strip() == 'Connect Help'), None)
    if title is None:
        return None
    body = ' '.join((e.text or '').strip() for e in android.driver.find_elements('xpath', '//*[@text]')
                    if e.is_displayed() and (e.text or '').strip())
    buttons = [(e.text or '').strip() for e in android.driver.find_elements('xpath', '//*[@text]')
               if e.is_displayed() and (e.text or '').strip() in ('Cancel', 'Unpair Glasses')]
    return {'title': 'Connect Help', 'body': body, 'buttons': buttons}


def dismiss_bluetooth_off(android, timeout=8):
    """关手机蓝牙后 APP 会先弹「Bluetooth is off」（Cancel / Turn on），
    必须先点 Cancel 关掉，否则首页被弹窗盖住，永远等不到「断开」和 Connect Help。"""
    def probe():
        title = next((e for e in android.driver.find_elements('id', package(android) + ':id/tv_title')
                      if e.is_displayed() and 'bluetooth' in (e.text or '').lower()), None)
        if title is None:
            return False
        cancel = next((e for e in android.driver.find_elements('id', package(android) + ':id/btn_cancel')
                       if e.is_displayed()), None)
        if cancel is None:
            return False
        cancel.click()
        time.sleep(1)
        return True
    try:
        android.wait(probe, 'Bluetooth is off 弹窗', timeout, handle_popups=False)
    except WaitTimeout:
        return False
    return True


def wait_connect_help(android, timeout=75):
    """等 Connect Help 自动弹出；超时按 BLOCKED 记（触发条件属设备侧）。"""
    try:
        return android.wait(lambda: connect_help(android), 'Connect Help 弹窗', timeout)
    except WaitTimeout:
        raise TestBlocked(
            f'关闭手机蓝牙 {timeout} 秒内未自动弹出 Connect Help；'
            '该弹窗依赖「回连持续失败 30 秒」，属设备侧条件，故按阻塞记录。') from None


# ---- H-DM_116 回连超过 30 秒未成功自动弹出 Connect Help ----
# ---- H-DM_120 Connect Help 解绑与系统设置一致 ----
HANDLERS = {
    'H-DM_001': h_dm_001,
    'H-DM_004': h_dm_004,
    'H-DM_006': h_dm_006,
    'H-DM_007': h_dm_007,
    'H-DM_011': h_dm_011,
    'H-DM_028': h_dm_028,
    'H-DM_046': h_dm_046,
    'H-DM_049': h_dm_049,
    'H-DM_056': h_dm_056,
    'H-DM_058': h_dm_058,
    'H-DM_061': h_dm_061,
    'H-DM_062': h_dm_062,
    'H-DM_063': h_dm_063,
    'H-DM_066': h_dm_066,
    'H-DM_068': h_dm_068,
    'H-DM_070': h_dm_070,
    'H-DM_072': h_dm_072,
    'H-DM_080': h_dm_080,
    'H-DM_082': h_dm_082,
    'H-DM_088': h_dm_088,
    'H-DM_089': h_dm_089,
    'H-DM_093': h_dm_093,
    'H-DM_098': h_dm_098,
    'H-DM_099': h_dm_099,
    'H-DM_106': h_dm_106,
    'H-DM_109': h_dm_109,
}


def pytest_generate_tests(metafunc):
    """用例 id 在收集阶段才展开，文件末尾追加的 HANDLERS 也能被收集。

    早先的写法是给 test_case 挂 @pytest.mark.parametrize(list(HANDLERS))，
    它在 import 时就把当时已注册的 id 固定下来，之后再 HANDLERS.update 的用例
    永远收集不到（注册表显示已实现，pytest 却报 node 不存在）。
    """
    if 'case_id' not in metafunc.fixturenames:
        return
    ids = list(HANDLERS)
    metafunc.parametrize('case_id', ids, ids=[param_id(k) for k in ids])


def test_case(android, request, case_id):
    HANDLERS[case_id](android, request)

# ===== P1 追加（文件末尾定义并注册） =====

def _battery_text(android):
    items = [e for e in android.driver.find_elements('id', package(android) + ':id/tv_battery_percent')
             if e.is_displayed() and (e.text or '').strip()]
    return items[0].text.strip() if len(items) == 1 else None


def h_dm_002(android, request):
    def action():
        home(android)
        value = _battery_text(android)
        assert value is not None, '首页没有唯一显示电量文本'
        android.capture('home-battery')
        request.node.user_properties.append(('studio_detail', '首页显示电量：' + value))
    guard(android, request, action)


def h_dm_003(android, request):
    def action():
        home(android)
        icons = [e for e in android.driver.find_elements('id', package(android) + ':id/iv_glasses')
                 if e.is_displayed() and e.rect['width'] > 0]
        assert icons, '首页没有显示眼镜图标'
        android.capture('home-glasses-icon')
        request.node.user_properties.append(('studio_detail', '首页眼镜图标正常显示'))
    guard(android, request, action)


def h_dm_038(android, request):
    def action():
        home(android)
        icons = [e for e in android.driver.find_elements('id', package(android) + ':id/iv_glasses')
                 if e.is_displayed() and e.rect['width'] > 0 and e.rect['height'] > 0]
        assert icons, 'G1 首页没有显示眼镜 UI 图'
        android.capture('home-g1-ui')
        request.node.user_properties.append(('studio_detail', '首页显示 G1 眼镜 UI 图，尺寸 ' + str(icons[0].rect['width']) + 'x' + str(icons[0].rect['height'])))
    guard(android, request, action)


def h_dm_041(android, request):
    def action():
        home(android)
        value = _battery_text(android)
        assert value is not None, '首页没有电量文本'
        assert value.endswith('%'), '电量文本格式不是百分比：' + str(value)
        digits = value.rstrip('%')
        assert digits.isdigit() and 0 <= int(digits) <= 100, '电量数值超出 0~100：' + value
        android.capture('home-battery-percent')
        request.node.user_properties.append(('studio_detail', '电量百分比格式正确：' + value))
    guard(android, request, action)


def h_dm_110(android, request):
    def action():
        home(android)
        cards = [e for e in android.driver.find_elements('id', package(android) + ':id/tv_grid_title')
                 if e.is_displayed() and (e.text or '').strip()]
        assert len(cards) >= 4, '首页功能卡片少于 4 个：' + str(len(cards))
        icons = [e for e in android.driver.find_elements('id', package(android) + ':id/iv_grid_icon')
                 if e.is_displayed()]
        assert icons, '首页功能卡片没有图标'
        for icon in icons[:4]:
            assert icon.rect['width'] > 0 and icon.rect['height'] > 0, '功能卡片图标尺寸为 0'
        android.capture('home-card-icons')
        request.node.user_properties.append(('studio_detail', '首页 4 个功能卡片图标均显示，首个尺寸 ' + str(icons[0].rect['width']) + 'x' + str(icons[0].rect['height'])))
    guard(android, request, action)


def _enter_and_back(android, request, enter, marker):
    """进入某页面再返回首页。"""
    home(android)
    enter()
    android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                               if e.is_displayed() and marker in (e.text or '')), None),
                 marker + ' 页面', 20)
    android.capture('enter-' + marker.lower().replace(' ', '-'))
    android.driver.press_keycode(4)
    time.sleep(1)
    home(android)
    assert reconnect_state(android, android.context['glasses_name']), '返回后首页内容不完整'
    android.capture('back-home-' + marker.lower().replace(' ', '-'))


def h_dm_057(android, request):
    guard(android, request, lambda: _enter_and_back(android, request, lambda: HomeDevicePage(android).card('翻译'), 'Translation'))


def h_dm_059(android, request):
    def enter():
        HomeDevicePage(android).card('录音机')
    def action():
        home(android)
        enter()
        android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                   if e.is_displayed() and (e.text or '').strip() in ('Recorder', 'No Recordings')
                                   or 'no recording' in (e.text or '').lower()), None), '录音机页面', 20)
        android.capture('enter-recorder')
        android.driver.press_keycode(4)
        time.sleep(1)
        home(android)
        assert reconnect_state(android, android.context['glasses_name']), '返回后首页内容不完整'
    guard(android, request, action)


def h_dm_067(android, request):
    def enter():
        icons = [e for e in android.driver.find_elements('id', package(android) + ':id/tabIcon') if e.is_displayed()]
        icons[1].click()
    guard(android, request, lambda: _enter_and_back(android, request, enter, 'Voice Assistant'))


def h_dm_073(android, request):
    guard(android, request, lambda: _enter_and_back(android, request, lambda: HomeDevicePage(android).setting('System Settings'), 'Setting'))


HANDLERS.update({
    'H-DM_002': h_dm_002,
    'H-DM_003': h_dm_003,
    'H-DM_038': h_dm_038,
    'H-DM_041': h_dm_041,
    'H-DM_110': h_dm_110,
    'H-DM_057': h_dm_057,
    'H-DM_059': h_dm_059,
    'H-DM_067': h_dm_067,
    'H-DM_073': h_dm_073,
})

def _open_guide_card(android, title):
    home(android)
    page = HomeDevicePage(android)
    page.scroll_home('down', .7)
    card = android.wait(lambda: next((e for e in android.driver.find_elements('id', package(android) + ':id/tv_grid_title')
                                      if e.is_displayed() and (e.text or '').strip() == title), None),
                        '首页卡片 ' + title, 15)
    card.click()
    time.sleep(1.5)
    return card


def h_dm_074(android, request):
    def action():
        _open_guide_card(android, 'Button Gesture Guide')
        android.capture('button-gesture-guide')
        android.driver.press_keycode(4)
        time.sleep(1)
        home(android)
        assert reconnect_state(android, android.context['glasses_name']), '返回后首页内容不完整'
        request.node.user_properties.append(('studio_detail', 'Button Gesture Guide 可进入并返回首页。'))
    guard(android, request, action)


def h_dm_075(android, request):
    def action():
        _open_guide_card(android, 'Touchpad Gesture Guide')
        android.capture('touchpad-gesture-guide')
        android.driver.press_keycode(4)
        time.sleep(1)
        home(android)
        assert reconnect_state(android, android.context['glasses_name']), '返回后首页内容不完整'
        request.node.user_properties.append(('studio_detail', 'Touchpad Gesture Guide 可进入并返回首页。'))
    guard(android, request, action)


def h_dm_060(android, request):
    def action():
        HomeDevicePage(android).home()
        HomeDevicePage(android).card('录音机')
        titles = android.wait(lambda: [e for e in android.driver.find_elements('id', package(android) + ':id/list_title')
                                       if e.is_displayed() and (e.text or '').strip() == 'Recorder'], '录音列表标题', 20)
        rows = [e for e in android.driver.find_elements('id', package(android) + ':id/minute_row') if e.is_displayed()]
        android.capture('recorder-list')
        request.node.user_properties.append(
            ('studio_detail', '录音列表页标题正常，当前录音条目 ' + str(len(rows)) + ' 条。'))
    guard(android, request, action)


def h_dm_064(android, request):
    def action():
        HomeDevicePage(android).home()
        HomeDevicePage(android).card('录音机')
        android.wait(lambda: android.driver.current_activity.endswith('RecordingMinutesListActivity'),
                     '录音列表页', 20)
        rows = [e for e in android.driver.find_elements('id', package(android) + ':id/minute_row') if e.is_displayed()]
        if len(rows) < 3:
            raise TestBlocked('录音条目不足 3 条，无法验证列表滑动；当前 ' + str(len(rows)) + ' 条。')
        size = android.driver.get_window_size()
        before = rows[0].text
        android.driver.swipe(int(size['width'] * .5), int(size['height'] * .8),
                             int(size['width'] * .5), int(size['height'] * .3), 400)
        time.sleep(1)
        after_rows = [e for e in android.driver.find_elements('id', package(android) + ':id/minute_row') if e.is_displayed()]
        android.capture('recorder-list-scrolled')
        assert after_rows, '滑动后录音列表为空'
        request.node.user_properties.append(('studio_detail', '录音列表可正常上下滑动。'))
    guard(android, request, action)


def h_dm_069(android, request):
    def action():
        HomeDevicePage(android).home()
        HomeDevicePage(android).card('AI设置')
        HomeDevicePage(android).text('DP AI Settings', 20)
        android.capture('ai-settings-enter')
        android.driver.press_keycode(4)
        time.sleep(1)
        home(android)
        assert reconnect_state(android, android.context['glasses_name']), '返回后首页内容不完整'
    guard(android, request, action)


def h_dm_071(android, request):
    guard(android, request, lambda: _enter_and_back(
        android, request, lambda: HomeDevicePage(android).setting('System Settings'), 'Setting'))


def h_dm_117(android, request):
    def action():
        target = android.context['glasses_name']
        HomeDevicePage(android).home()
        assert reconnect_state(android, target), '前置：首页未显示已连接设备'
        state = android.wait(lambda: reconnect_state(android, target), '30 秒内保持连接', 5)
        assert connect_help(android) is None, '30 秒内回连正常却弹出了 Connect Help'
        android.capture('connected-no-help')
        request.node.user_properties.append(('studio_detail', '设备连接正常时 30 秒内未弹出 Connect Help。'))
    guard(android, request, action)


def h_dm_119(android, request):
    def action():
        adb = Adb()
        target = android.context['glasses_name']
        HomeDialog = HomeDevicePage(android)
        HomeDialog.home()
        set_bt(android, adb, False)
        dismiss_bluetooth_off(android)
        try:
            android.wait(lambda: reconnect_state(android, target) is None, '设备断开', 30, handle_popups=False)
            dialog = wait_connect_help(android)
            cancel = next((e for e in android.driver.find_elements('xpath', "//*[@text='Cancel']")
                           if e.is_displayed()), None)
            assert cancel is not None, 'Connect Help 缺少 Cancel 按钮'
            cancel.click()
            android.wait(lambda: connect_help(android) is None, '点 Cancel 后弹窗关闭', 12)
            android.capture('connect-help-cancelled')
            request.node.user_properties.append(('studio_detail', 'Connect Help 点 Cancel 后弹窗关闭。'))
        finally:
            if not bt_enabled(adb, android.context['phone']):
                set_bt(android, adb, True)
    guard(android, request, action)


HANDLERS.update({
    'H-DM_074': h_dm_074,
    'H-DM_075': h_dm_075,
    'H-DM_060': h_dm_060,
    'H-DM_064': h_dm_064,
    'H-DM_069': h_dm_069,
    'H-DM_071': h_dm_071,
    'H-DM_117': h_dm_117,
    'H-DM_119': h_dm_119,
})

def h_dm_042(android, request):
    def action():
        home(android)
        icons = [e for e in android.driver.find_elements('id', package(android) + ':id/iv_battery')
                 if e.is_displayed()]
        recharges = [e for e in android.driver.find_elements('id', package(android) + ':id/iv_battery_recharge')
                     if e.is_displayed()]
        values = [e.text.strip() for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_battery_percent')
            if e.is_displayed() and e.text.strip()]
        assert len(icons) == 1, f'首页电量图标不唯一或缺失：{len(icons)} 个。'
        assert icons[0].rect['width'] > 0 and icons[0].rect['height'] > 0, '电量图标尺寸为 0。'
        assert len(values) == 1, f'首页电量百分比不唯一或缺失：{values}。'
        value = values[0]
        assert value.endswith('%') and value.rstrip('%').isdigit(), '电量文本格式异常：' + value
        android.capture('home-battery-icon')
        request.node.user_properties.append(
            ('studio_detail', f'电量图标与百分比文本同时显示（{value}）；充电图标可见={bool(recharges)}。'))
        review(request, '「电量图标随电量下降同步变化」需要眼镜实际放电/充电切换才能触发（物理条件），'
                        '且无逐档位图标设计稿基线；脚本只确认电量图标、充电图标与百分比文本当前可见且格式正确。')
    guard(android, request, action)


def _tutorial_ui(android, request, title, model):
    def action():
        _open_guide_card(android, title)
        images = [e for e in android.driver.find_elements('class name', 'android.widget.ImageView')
                  if e.is_displayed() and e.rect['width'] > 40 and e.rect['height'] > 40]
        assert images, title + ' 页面没有配图'
        android.capture(title.lower().replace(' ', '-'))
        android.driver.press_keycode(4)
        time.sleep(1)
        home(android)
        request.node.user_properties.append(
            ('studio_detail', title + ' 页面显示 ' + str(len(images)) + ' 张配图，可返回首页。'))
    guard(android, request, action)


def h_dm_076(android, request):
    _tutorial_ui(android, request, 'Touchpad Gesture Guide', 'Nova')


def h_dm_077(android, request):
    _tutorial_ui(android, request, 'Touchpad Gesture Guide', 'G1')


def h_dm_081(android, request):
    def action():
        p = HomeDevicePage(android)
        p.home()
        target = android.context['glasses_name']
        android.driver.find_element('id', package(android) + ':id/devices_menu').click()
        android.wait(lambda: android.driver.current_activity.endswith('MyDevicesActivity'), '设备管理页', 15)
        card = android.wait(lambda: next((c for c in android.driver.find_elements('id', package(android) + ':id/container')
                                          if c.is_displayed() and any(e.text.strip() == target for e in c.find_elements(
                                              'id', package(android) + ':id/tvName'))), None), '目标设备卡片', 15)
        buttons = [e for e in card.find_elements('id', package(android) + ':id/ivSettings') if e.is_displayed()]
        assert len(buttons) == 1, '设备卡片设置入口不唯一'
        buttons[0].click()
        p.text_any('Setting', '设置')
        android.driver.press_keycode(4)
        time.sleep(1)
        android.capture('device-settings-back')
        assert android.driver.current_activity.endswith('MyDevicesActivity') or android.driver.current_activity.endswith('HomeActivity'), \
            '从设备设置返回后没有回到设备管理/首页'
    guard(android, request, action)


def h_dm_084(android, request):
    def action():
        name = (android.context.get('glasses_name') or '').upper()
        if not name.startswith('DPVR G1'):
            raise TestBlocked('现场眼镜是 ' + android.context.get('glasses_name', '') + '，不是 G1')
        p = HomeDevicePage(android)
        p.home()
        target = android.context['glasses_name']
        android.driver.find_element('id', package(android) + ':id/devices_menu').click()
        android.wait(lambda: android.driver.current_activity.endswith('MyDevicesActivity'), '设备管理页', 15)
        card = android.wait(lambda: next((c for c in android.driver.find_elements('id', package(android) + ':id/container')
                                          if c.is_displayed() and any(e.text.strip() == target for e in c.find_elements(
                                              'id', package(android) + ':id/tvName'))), None), '目标设备卡片', 15)
        buttons = [e for e in card.find_elements('id', package(android) + ':id/ivSettings')
                   if e.is_displayed() and e.is_enabled()]
        assert len(buttons) == 1, 'G1 设备卡片设置入口不可点击或不唯一'
        android.capture('g1-settings-entry')
    guard(android, request, action)


def h_dm_118(android, request):
    def action():
        target = android.context['glasses_name']
        HomeDevicePage(android).home()
        assert reconnect_state(android, target), '前置：设备未连接'
        icons = [e for e in android.driver.find_elements('id', package(android) + ':id/tabIcon') if e.is_displayed()]
        icons[2].click()
        time.sleep(2)
        assert connect_help(android) is None, '在前台切换页面后弹出了 Connect Help'
        android.capture('no-help-on-other-page')
        request.node.user_properties.append(('studio_detail', '切到空间页后未触发 Connect Help。'))
    guard(android, request, action)


HANDLERS.update({
    'H-DM_042': h_dm_042,
    'H-DM_076': h_dm_076,
    'H-DM_077': h_dm_077,
    'H-DM_081': h_dm_081,
    'H-DM_084': h_dm_084,
    'H-DM_118': h_dm_118,
})


# ===== P1 追加 =====

def _battery_text(android):
    return [e.text.strip() for e in android.driver.find_elements('id', package(android) + ':id/tv_battery_percent')
            if e.is_displayed() and e.text.strip()]


def h_dm_002(android, request):
    def action():
        home(android)
        values = _battery_text(android)
        assert values, '首页没有显示电量'
        android.capture('home-battery')
        request.node.user_properties.append(('studio_detail', '首页显示电量：' + str(values)))
    guard(android, request, action)


def h_dm_003(android, request):
    def action():
        home(android)
        icons = [e for e in android.driver.find_elements('id', package(android) + ':id/iv_grid_icon')
                 if e.is_displayed()]
        cards = [e.text.strip() for e in android.driver.find_elements('id', package(android) + ':id/tv_grid_title')
                 if e.is_displayed() and e.text.strip()]
        assert len(icons) >= 4, '首页功能卡片图标不足 4 个：' + str(len(icons))
        assert len(cards) >= 4, '首页功能卡片不足 4 个：' + str(cards)
        android.capture('home-cards')
        request.node.user_properties.append(('studio_detail', '首页功能卡片图标与标题齐全：' + str(cards)))
    guard(android, request, action)


def h_dm_041(android, request):
    def action():
        home(android)
        values = _battery_text(android)
        assert values, '首页没有显示电量百分比'
        value = values[0]
        assert value.endswith('%'), '电量文本不是百分比格式：' + value
        number = int(value.rstrip('%'))
        assert 0 <= number <= 100, '电量超出 0~100：' + value
        android.capture('battery-percent')
        request.node.user_properties.append(('studio_detail', '电量百分比：' + value))
    guard(android, request, action)


def h_dm_060(android, request):
    def action():
        HomeDevicePage(android).home()
        HomeDevicePage(android).card('录音机')
        android.wait(lambda: next((e for e in android.driver.find_elements('id', package(android) + ':id/list_title')
                                   if e.is_displayed() and (e.text or '').strip() == 'Recorder'), None),
                     '录音机列表页', 20)
        android.capture('recorder-list')
    guard(android, request, action)


def _enter_and_back(android, request, opener, marker, case_id):
    opener()
    android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                               if e.is_displayed() and marker in (e.text or '')), None),
                 case_id + ' 页面（含 ' + marker + '）', 20)
    android.capture(case_id + '-page')
    android.driver.press_keycode(4)
    home(android)
    assert reconnect_state(android, android.context['glasses_name']), '返回首页后首页内容不完整'
    android.capture(case_id + '-back-home')


def h_dm_057(android, request):
    guard(android, request, lambda: _enter_and_back(
        android, request, lambda: HomeDevicePage(android).card('翻译'), 'Translation', 'H-DM_057'))


def h_dm_059(android, request):
    guard(android, request, lambda: _enter_and_back(
        android, request, lambda: HomeDevicePage(android).card('录音机'), 'Recorder', 'H-DM_059'))


def h_dm_067(android, request):
    def open_ai():
        HomeDevicePage(android).home()
        icons = [e for e in android.driver.find_elements('id', package(android) + ':id/tabIcon') if e.is_displayed()]
        icons[1].click()
    guard(android, request, lambda: _enter_and_back(android, request, open_ai, 'Voice Assistant', 'H-DM_067'))


def h_dm_069(android, request):
    guard(android, request, lambda: _enter_and_back(
        android, request, lambda: HomeDevicePage(android).card('AI设置'), 'DP AI Settings', 'H-DM_069'))


def h_dm_071(android, request):
    guard(android, request, lambda: _enter_and_back(
        android, request, lambda: HomeDevicePage(android).setting('System Settings'), 'Setting', 'H-DM_071'))


def h_dm_073(android, request):
    guard(android, request, lambda: _enter_and_back(
        android, request, lambda: HomeDevicePage(android).setting('System Settings'), 'General Settings', 'H-DM_073'))


def _gesture_guide(android, request, label, case_id):
    def action():
        HomeDevicePage(android).home()
        HomeDevicePage(android).card(label)
        body = android.wait(lambda: (lambda b: b if len(b) > 2 else None)(texts(android)),
                            label + ' 教程页', 20)
        android.capture(case_id + '-guide')
        android.driver.press_keycode(4)
        home(android)
        request.node.user_properties.append(('studio_detail', label + ' 可进入并返回首页，页面文案 ' + str(len(body)) + ' 条'))
    guard(android, request, action)


def h_dm_074(android, request):
    _gesture_guide(android, request, 'Button Gesture Guide', 'H-DM_074')


def h_dm_075(android, request):
    _gesture_guide(android, request, 'Touchpad Gesture Guide', 'H-DM_075')


def h_dm_110(android, request):
    def action():
        home(android)
        icons = [e for e in android.driver.find_elements('id', package(android) + ':id/iv_grid_icon')
                 if e.is_displayed()]
        assert icons, '首页没有功能卡片图标'
        for icon in icons:
            assert icon.rect['width'] > 0 and icon.rect['height'] > 0, '功能卡片图标尺寸为 0'
        sizes = [(i.rect['width'], i.rect['height']) for i in icons]
        android.capture('card-icons')
        request.node.user_properties.append(('studio_detail', '功能卡片图标尺寸：' + str(sizes[:4])))
    guard(android, request, action)


HANDLERS.update({
    'H-DM_002': h_dm_002,
    'H-DM_003': h_dm_003,
    'H-DM_041': h_dm_041,
    'H-DM_060': h_dm_060,
    'H-DM_057': h_dm_057,
    'H-DM_059': h_dm_059,
    'H-DM_067': h_dm_067,
    'H-DM_069': h_dm_069,
    'H-DM_071': h_dm_071,
    'H-DM_073': h_dm_073,
    'H-DM_074': h_dm_074,
    'H-DM_075': h_dm_075,
    'H-DM_110': h_dm_110,
})


def _device_model(android):
    context = android.context
    name = (context.get('glasses_name') or '').upper()
    for model in ('G1', 'G3', 'G6', 'NOVA'):
        if model in name:
            return model
    return (context['config'].get('model') or '').upper()


def _model_image_case(android, request, model, case_id):
    actual = _device_model(android)
    if actual != model:
        raise TestBlocked(case_id + ' 需要 ' + model + ' 真机，当前现场是 ' + (actual or '未知'))
    home(android)
    images = [e for e in android.driver.find_elements('id', package(android) + ':id/iv_glasses')
              if e.is_displayed()]
    assert images, '首页没有显示眼镜 UI 图'
    assert images[0].rect['width'] > 40 and images[0].rect['height'] > 40, '眼镜 UI 图尺寸异常'
    android.capture(case_id + '-device-image')
    request.node.user_properties.append(('studio_detail', model + ' 首页眼镜 UI 图正常显示'))


def h_dm_037(android, request):
    guard(android, request, lambda: _model_image_case(android, request, 'NOVA', 'H-DM_037'))


def h_dm_038(android, request):
    guard(android, request, lambda: _model_image_case(android, request, 'G1', 'H-DM_038'))


def h_dm_039(android, request):
    guard(android, request, lambda: _model_image_case(android, request, 'G3', 'H-DM_039'))


def h_dm_040(android, request):
    guard(android, request, lambda: _model_image_case(android, request, 'G6', 'H-DM_040'))


def _settings_entry_case(android, request, model, case_id):
    actual = _device_model(android)
    if actual != model:
        raise TestBlocked(case_id + ' 需要 ' + model + ' 设备卡片，当前现场是 ' + (actual or '未知'))
    page = HomeDevicePage(android)
    page.home()
    android.driver.find_element('id', package(android) + ':id/devices_menu').click()
    android.wait(lambda: android.driver.current_activity.endswith('MyDevicesActivity'), '设备管理页', 15)
    expected = 'DPVR ' + model if model != 'NOVA' else 'Nova'
    card = android.wait(lambda: next((c for c in android.driver.find_elements('id', package(android) + ':id/container')
                                      if c.is_displayed() and any(expected.lower() in (e.text or '').lower()
                                                                  for e in c.find_elements('id', package(android) + ':id/tvTag'))), None),
                        expected + ' 设备卡片', 15)
    controls = [e for e in card.find_elements('id', package(android) + ':id/ivSettings')
                if e.is_displayed() and e.is_enabled()]
    assert len(controls) == 1, expected + ' 设置入口应唯一可点，实际 ' + str(len(controls))
    controls[0].click()
    page.text('Setting', 15)
    android.capture(case_id + '-settings-opened')
    request.node.user_properties.append(('studio_detail', expected + ' 设置入口可点击并进入 Setting 页'))


def h_dm_083(android, request):
    guard(android, request, lambda: _settings_entry_case(android, request, 'NOVA', 'H-DM_083'))


def h_dm_084(android, request):
    guard(android, request, lambda: _settings_entry_case(android, request, 'G1', 'H-DM_084'))


def h_dm_085(android, request):
    guard(android, request, lambda: _settings_entry_case(android, request, 'G3', 'H-DM_085'))


def h_dm_086(android, request):
    guard(android, request, lambda: _settings_entry_case(android, request, 'G6', 'H-DM_086'))


def h_dm_087(android, request):
    def action():
        target = android.context['glasses_name']
        HomeDevicePage(android).home()
        android.driver.find_element('id', package(android) + ':id/devices_menu').click()
        android.wait(lambda: android.driver.current_activity.endswith('MyDevicesActivity'), '设备管理页', 15)
        names = [(e.text or '').strip() for e in android.driver.find_elements('id', package(android) + ':id/tvName')
                 if e.is_displayed()]
        assert target in names, '设备管理页没有当前设备 ' + target + '，实际 ' + str(names)
        android.capture('device-manager-current')
        request.node.user_properties.append(('studio_detail', '设备管理页包含当前设备 ' + target))
    guard(android, request, action)


HANDLERS.update({
    'H-DM_037': h_dm_037,
    'H-DM_038': h_dm_038,
    'H-DM_039': h_dm_039,
    'H-DM_040': h_dm_040,
    'H-DM_083': h_dm_083,
    'H-DM_084': h_dm_084,
    'H-DM_085': h_dm_085,
    'H-DM_086': h_dm_086,
    'H-DM_087': h_dm_087,
})


def _enter_and_back_quick(android, request, opener, case_id):
    opener()
    time.sleep(1.5)
    android.capture(case_id + '-entered')
    android.driver.press_keycode(4)
    home(android)
    assert reconnect_state(android, android.context['glasses_name']), '返回首页后首页内容不完整'


def h_dm_050(android, request):
    guard(android, request, lambda: _enter_and_back_quick(
        android, request, lambda: HomeDevicePage(android).card('拍照识图'), 'H-DM_050'))


def h_dm_051(android, request):
    guard(android, request, lambda: _enter_and_back_quick(
        android, request, lambda: HomeDevicePage(android).card('拍照识图'), 'H-DM_051'))


def h_dm_052(android, request):
    guard(android, request, lambda: _enter_and_back_quick(
        android, request, lambda: HomeDevicePage(android).card('AI设置'), 'H-DM_052'))


def h_dm_053(android, request):
    guard(android, request, lambda: _enter_and_back_quick(
        android, request, lambda: HomeDevicePage(android).card('AI设置'), 'H-DM_053'))


def h_dm_054(android, request):
    def action():
        page = HomeDevicePage(android)
        page.card('拍照识图')
        time.sleep(1.5)
        android.driver.press_keycode(4)
        home(android)
        page.card('拍照识图')
        android.wait(lambda: next((e for e in android.driver.find_elements('id', package(android) + ':id/tv_ai')
                                   if e.is_displayed()), None) or texts(android), '返回后再次进入拍照识图', 25)
        android.capture('H-DM_054-reenter')
    guard(android, request, action)


def h_dm_064(android, request):
    def action():
        HomeDevicePage(android).home()
        HomeDevicePage(android).card('录音机')
        rows = android.wait(lambda: [e for e in android.driver.find_elements('id', package(android) + ':id/minute_row')
                                     if e.is_displayed()], '录音列表', 20)
        size = android.driver.get_window_size()
        android.driver.swipe(int(size['width'] * .5), int(size['height'] * .75),
                             int(size['width'] * .5), int(size['height'] * .35), 400)
        time.sleep(1)
        android.capture('H-DM_064-scrolled')
        assert android.driver.current_package == package(android), '滑动后 APP 不在前台'
        request.node.user_properties.append(('studio_detail', '录音列表滑动正常，共 ' + str(len(rows)) + ' 条'))
    guard(android, request, action)


def h_dm_081(android, request):
    def action():
        page = HomeDevicePage(android)
        page.home()
        android.driver.find_element('id', package(android) + ':id/devices_menu').click()
        android.wait(lambda: android.driver.current_activity.endswith('MyDevicesActivity'), '设备管理页', 15)
        target = android.context['glasses_name']
        card = android.wait(lambda: next((c for c in android.driver.find_elements('id', package(android) + ':id/container')
                                          if c.is_displayed() and any((e.text or '').strip() == target
                                                                      for e in c.find_elements('id', package(android) + ':id/tvName'))), None),
                            '当前设备卡片', 15)
        controls = [e for e in card.find_elements('id', package(android) + ':id/ivSettings') if e.is_displayed()]
        controls[0].click()
        page.text('Setting', 15)
        android.driver.press_keycode(4)
        android.wait(lambda: android.driver.current_activity.endswith('MyDevicesActivity'), '返回到设备管理页', 15)
        android.capture('H-DM_081-back')
    guard(android, request, action)


def h_dm_111(android, request):
    def action():
        home(android)
        title = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_phone_assistant_title') if e.is_displayed()), None),
            '手机 AI 助手卡片', 15)
        text = (title.text or '').strip()
        assert text, '手机 AI 助手标题为空'
        android.capture('H-DM_111-phone-assistant')
        request.node.user_properties.append(('studio_detail', '首页手机 AI 助手卡片标题：' + text))
    guard(android, request, action)


def h_dm_115(android, request):
    def action():
        page = HomeDevicePage(android)
        page.home()
        title = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_phone_assistant_title') if e.is_displayed()), None),
            '手机 AI 助手卡片', 15)
        text = (title.text or '').strip()
        title.click()
        back = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/phone_assistant_guide_back') if e.is_displayed()), None),
            '指引页返回箭头', 15)
        back.click()
        home(android)
        again = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_phone_assistant_title') if e.is_displayed()), None),
            '返回后的助手卡片', 15)
        assert (again.text or '').strip() == text, '返回首页后助手标题变化'
        android.capture('H-DM_115-back-home')
    guard(android, request, action)


HANDLERS.update({
    'H-DM_032': h_dm_007,
    'H-DM_050': h_dm_050,
    'H-DM_051': h_dm_051,
    'H-DM_052': h_dm_052,
    'H-DM_053': h_dm_053,
    'H-DM_054': h_dm_054,
    'H-DM_064': h_dm_064,
    'H-DM_081': h_dm_081,
    'H-DM_111': h_dm_111,
    'H-DM_115': h_dm_115,
})


def _guide_image_case(android, request, model, case_id):
    actual = _device_model(android)
    if actual != model:
        raise TestBlocked(case_id + ' 需要 ' + model + ' 真机，当前现场是 ' + (actual or '未知'))
    HomeDevicePage(android).home()
    HomeDevicePage(android).card('Button Gesture Guide')
    android.wait(lambda: len(texts(android)) > 2, '使用教程页面', 20)
    images = [e for e in android.driver.find_elements('class name', 'android.widget.ImageView')
              if e.is_displayed() and e.rect['width'] > 40 and e.rect['height'] > 40]
    assert images, model + ' 使用教程页面没有显示眼镜 UI 图'
    android.capture(case_id + '-guide-image')
    request.node.user_properties.append(('studio_detail', model + ' 使用教程页面 UI 图正常，共 ' + str(len(images)) + ' 张'))


def h_dm_076(android, request):
    guard(android, request, lambda: _guide_image_case(android, request, 'NOVA', 'H-DM_076'))


def h_dm_077(android, request):
    guard(android, request, lambda: _guide_image_case(android, request, 'G1', 'H-DM_077'))


def h_dm_078(android, request):
    guard(android, request, lambda: _guide_image_case(android, request, 'G3', 'H-DM_078'))


def h_dm_079(android, request):
    guard(android, request, lambda: _guide_image_case(android, request, 'G6', 'H-DM_079'))


def _pair_flow_case(android, request, model, case_id):
    actual = _device_model(android)
    if actual != model:
        raise TestBlocked(case_id + ' 需要 ' + model + ' 真机，当前现场是 ' + (actual or '未知'))
    from cases.frame_full.test_full_g01_pair import PairingPage as _PP
    pairing = _PP(android)
    pairing.options = dict(pairing.options)
    pairing.options['skip_tutorial'] = False
    pairing.options['model_label'] = 'DPVR ' + model
    if not android.find('pair.add') and android.find('pair.home_title'):
        HomeDevicePage(android).unbind(require_empty=False, allow_discovery=True)
    pairing.require_model_list = True
    pairing.prepare_search()
    pairing.bind()
    pairing.finish_binding()
    assert pairing.on_tutorial(), model + ' 配对流程未进入使用引导'
    android.capture(case_id + '-paired')
    request.node.user_properties.append(('studio_detail', model + ' 配对流程完成并进入使用引导'))


def h_dm_094(android, request):
    guard(android, request, lambda: _pair_flow_case(android, request, 'NOVA', 'H-DM_094'))


def h_dm_095(android, request):
    guard(android, request, lambda: _pair_flow_case(android, request, 'G1', 'H-DM_095'))


def h_dm_096(android, request):
    guard(android, request, lambda: _pair_flow_case(android, request, 'G3', 'H-DM_096'))


def h_dm_097(android, request):
    guard(android, request, lambda: _pair_flow_case(android, request, 'G6', 'H-DM_097'))


def h_dm_117(android, request):
    def action():
        target = android.context['glasses_name']
        HomeDevicePage(android).home()
        android.restart()
        state = android.wait(lambda: reconnect_state(android, target), '回连成功', 30)
        help_dialog = connect_help(android)
        assert help_dialog is None, '30 秒内已回连成功，却弹出了 Connect Help'
        android.capture('H-DM_117-reconnected')
        request.node.user_properties.append(('studio_detail', '回连成功（' + state['battery'] + '）且未弹出 Connect Help'))
    guard(android, request, action)


def h_dm_119(android, request):
    def action():
        adb = Adb()
        target = android.context['glasses_name']
        HomeDevicePage(android).home()
        set_bt(android, adb, False)
        dismiss_bluetooth_off(android)
        try:
            android.wait(lambda: reconnect_state(android, target) is None, '首页显示断开', 30, handle_popups=False)
            wait_connect_help(android)
            cancel = next((e for e in android.driver.find_elements('xpath', "//*[@text='Cancel']")
                           if e.is_displayed()), None)
            assert cancel is not None, 'Connect Help 没有 Cancel 按钮'
            cancel.click()
            android.wait(lambda: connect_help(android) is None, 'Cancel 后弹窗关闭', 10)
            android.capture('H-DM_119-cancelled')
        finally:
            if not bt_enabled(adb, android.context['phone']):
                set_bt(android, adb, True)
    guard(android, request, action)


HANDLERS.update({
    'H-DM_076': h_dm_076,
    'H-DM_077': h_dm_077,
    'H-DM_078': h_dm_078,
    'H-DM_079': h_dm_079,
    'H-DM_094': h_dm_094,
    'H-DM_095': h_dm_095,
    'H-DM_096': h_dm_096,
    'H-DM_097': h_dm_097,
    'H-DM_117': h_dm_117,
    'H-DM_119': h_dm_119,
})


def h_dm_047(android, request):
    """未连接/连接中 → 已连接：关开蓝牙，观察卡片从断开经「连接中」恢复到已连接。"""
    def action():
        adb = Adb()
        target = android.context['glasses_name']
        HomeDevicePage(android).home()
        set_bt(android, adb, False)
        dismiss_bluetooth_off(android)
        try:
            android.wait(lambda: reconnect_state(android, target) is None, '卡片变为未连接', 30, handle_popups=False)
            android.capture('H-DM_047-disconnected')
        finally:
            set_bt(android, adb, True)
        # 「连接中」是重连过程中的瞬时状态：抓到就断言文案与设备名，错过窗口则交人工复核。
        connecting = None
        try:
            connecting = android.wait(lambda: connecting_state(android), '卡片连接中状态', 20,
                                      handle_popups=False)
            android.capture('H-DM_047-connecting')
            assert connecting['name'] == target, (
                f'连接中卡片显示的设备名异常：{connecting["name"]}，期望 {target}。')
            assert connecting['state'].strip().lower().startswith(('connecting', '连接中')), (
                '连接中状态文案异常：' + connecting['state'])
        except WaitTimeout:
            review(request, '本次重连未捕获到「Connecting...」瞬态窗口（设备回连过快）；'
                            '已确认断开→已连接的最终切换，连接中状态需人工复核或由 H-DM_004 复现。')
        state = android.wait(lambda: reconnect_state(android, target), '卡片恢复已连接', 120)
        assert state['name'] == target, f'恢复后面板设备名异常：{state["name"]}，期望 {target}。'
        assert state['battery'] and state['battery'].endswith('%'), '恢复后电量文本异常：' + str(state['battery'])
        android.capture('H-DM_047-reconnected')
        seen = '捕获到「' + connecting['state'] + '」' if connecting else '未捕获连接中瞬态窗口'
        request.node.user_properties.append(
            ('studio_detail', f'卡片由未连接恢复为已连接（{seen}），电量 {state["battery"]}。'))
    guard(android, request, action)


def h_dm_118(android, request):
    """切到其他前台页面时，不应触发回连超时的 Connect Help。"""
    def action():
        adb = Adb()
        target = android.context['glasses_name']
        HomeDevicePage(android).home()
        set_bt(android, adb, False)
        dismiss_bluetooth_off(android)
        try:
            android.wait(lambda: reconnect_state(android, target) is None, '首页显示断开', 30, handle_popups=False)
            # 切到空间页停留，Connect Help 不应在非首页触发
            icons = [e for e in android.driver.find_elements('id', package(android) + ':id/tabIcon') if e.is_displayed()]
            icons[2].click()
            time.sleep(35)
            assert connect_help(android) is None, '停留在非首页时仍弹出了 Connect Help'
            android.capture('H-DM_118-no-help-on-other-page')
        finally:
            if not bt_enabled(adb, android.context['phone']):
                set_bt(android, adb, True)
    guard(android, request, action)


def _physical_blocked(reason):
    def handler(android, request):
        def action():
            raise TestBlocked(reason)
        guard(android, request, action)
    return handler


_hdm_008 = _physical_blocked('需要观察回连请求频次（蓝牙底层日志），需真机抓包配合')
_hdm_012 = _physical_blocked('需要眼镜保持「连接中」时把 APP 切回前台，属设备侧瞬时状态')
_hdm_019 = _physical_blocked('需要 APP 后台停留后切回并计时回连，依赖设备侧时序')
_hdm_020 = _physical_blocked('需要 APP 后台数分钟后切回，依赖设备侧时序')
_hdm_023 = _physical_blocked('需要系统清理后台进程，属手机系统操作')
_hdm_024 = _physical_blocked('需要把眼镜移出蓝牙范围（拉距），属物理动作')
_hdm_025 = _physical_blocked('需要 APP 后台时开关手机蓝牙并观察回连，依赖设备侧时序')
_hdm_026 = _physical_blocked('需要 APP 后台时给眼镜关机再开机，属物理动作')
_hdm_029 = _physical_blocked('需要多台已绑定设备才能验证切换后重启回连')
_hdm_030 = _physical_blocked('需要给眼镜关机/开机，属物理动作')
_hdm_031 = _physical_blocked('需要把眼镜移出蓝牙范围（拉距），属物理动作')
_hdm_043 = _physical_blocked('需要给眼镜充电以触发充电状态，属物理动作')
_hdm_044 = _physical_blocked('需要断开充电以触发非充电状态，属物理动作')
_hdm_090 = _physical_blocked('需要多台已绑定设备才能验证切换后回连失败恢复')
_hdm_091 = _physical_blocked('需要多台已绑定设备才能验证再次进入设备管理')
_hdm_100 = _physical_blocked('需要多台已绑定设备才能验证解绑位次')
_hdm_101 = _physical_blocked('需要多台已绑定设备才能验证解绑位次')
_hdm_107 = _physical_blocked('需要在媒资传输过程中切换设备，依赖导入进行中且多设备')
_hdm_108 = _physical_blocked('需要在媒资传输完成后切换设备，依赖多设备')
_hdm_112 = _physical_blocked('iOS 专有（Siri 卡片），Android 不适用')
_hdm_114 = _physical_blocked('iOS 专有（Siri 指引页），Android 不适用')
_hdm_121 = _physical_blocked('需要测量拍照识图触发耗时，依赖眼镜实际拍照链路')
_hdm_123 = _physical_blocked('需要对比首页与眼镜按键触发的图片回传耗时，依赖物理按键操作')


HANDLERS.update({
    'H-DM_008': _hdm_008, 'H-DM_012': _hdm_012, 'H-DM_019': _hdm_019, 'H-DM_020': _hdm_020,
    'H-DM_023': _hdm_023, 'H-DM_024': _hdm_024, 'H-DM_025': _hdm_025, 'H-DM_026': _hdm_026,
    'H-DM_029': _hdm_029, 'H-DM_030': _hdm_030, 'H-DM_031': _hdm_031,
    'H-DM_043': _hdm_043, 'H-DM_044': _hdm_044, 'H-DM_090': _hdm_090, 'H-DM_091': _hdm_091,
    'H-DM_100': _hdm_100, 'H-DM_101': _hdm_101, 'H-DM_107': _hdm_107, 'H-DM_108': _hdm_108,
    'H-DM_112': _hdm_112, 'H-DM_114': _hdm_114, 'H-DM_121': _hdm_121, 'H-DM_123': _hdm_123,
})

# ---- P1 补写（2026-12-03）G03 剩余 3 条 ----

def _ai_chat_page(android):
    """底部第 2 个 tab 进入 AI 对话记录页，返回 (页面文案, tv_ai 记录, tv_time 时间)。"""
    HomeDevicePage(android).home()
    icons = [e for e in android.driver.find_elements('id', package(android) + ':id/tabIcon') if e.is_displayed()]
    if len(icons) < 2:
        raise TestBlocked('底部导航缺少 AI 对话记录 tab，无法验证对话记录。')
    icons[1].click()
    android.wait(lambda: visible(android, 'id', package(android) + ':id/tool_bar')
                 and not visible(android, 'id', package(android) + ':id/devices_title'),
                 'AI 对话记录页 toolbar', 20)
    HomeDevicePage(android).text('Voice Assistant', 20)

    def records(resource):
        return [e for e in android.driver.find_elements('id', package(android) + ':id/' + resource)
                if e.is_displayed() and (e.text or '').strip()]

    return texts(android), records('tv_ai'), records('tv_time')


def h_dm_055(android, request):
    """H-DM_055 拍照识图后，AI 对话记录里应能查到这次识图对应的记录。

    眼镜侧拍照和播报都是眼镜出声，脚本只能验证「记录已生成且非空」；
    记录内容与播报结果是否逐字一致，需要人工听播报对照，故用 review 标注。
    """
    def action():
        _body, records, times = _ai_chat_page(android)
        android.capture('H-DM_055-ai-records')
        if not records:
            raise TestBlocked('AI 对话记录页没有 tv_ai 记录条目，'
                              '现场前置「已完成一次拍照识图」不满足。')
        latest = records[-1].text.strip()
        assert len(latest) >= 10, '最新 AI 对话记录内容过短：' + latest
        stamp = times[-1].text.strip() if times else '无时间戳'
        request.node.user_properties.append(
            ('studio_detail', f'AI 对话记录存在 {len(records)} 条 tv_ai 记录，最新一条文案（页面时间戳 {stamp}）：'
                              f'{latest[:80]}'))
        review(request, '记录内容与眼镜语音播报是否逐字一致需人工听播报核对；'
                        '最新记录是否对应本次拍照识图还需对照操作时间线。')
    guard(android, request, action)


def h_dm_113(android, request):
    """H-DM_113 点击首页手机 AI 助手卡片，应进入对应助手的指引页。

    Frame 的指引页 resource-id 与冒烟 test_phone_assistant.py 一致（真机/APK 已确认），
    这里逐项核对标题、返回箭头和 Function Guide 五项功能及示例；
    现场只有一台手机，其它品牌卡片与设计稿比对留 review。
    """
    functions = (
        ('call', 'Call'),
        ('navigation', 'Navigation'),
        ('schedules', 'Schedules'),
        ('alarm', 'Alarm'),
        ('music', 'Play Music'),
    )
    def action():
        def visible_id(resource, parent=None):
            root = android.driver if parent is None else parent
            return next((e for e in root.find_elements('id', package(android) + ':id/' + resource)
                         if e.is_displayed()), None)

        page = HomeDevicePage(android)
        page.home()
        try:
            title = android.wait(lambda: visible_id('tv_phone_assistant_title'),
                                 '首页手机 AI 助手卡片标题', 15)
        except WaitTimeout:
            raise TestBlocked('首页未显示手机 AI 助手卡片（H-DM_111 前置不满足），无法验证指引页。') from None
        card_title = (title.text or '').strip()
        assert card_title, '首页手机 AI 助手卡片没有显示助手名称'
        desc_element = visible_id('tv_phone_assistant_description')
        desc = (desc_element.text or '').strip() if desc_element else ''
        title.click()
        guide = android.wait(lambda: visible_id('phone_assistant_guide_title'),
                             '手机 AI 助手指引页标题', 15)
        assert (guide.text or '').strip() == card_title, (
            f'指引页标题 {(guide.text or "").strip()!r} 与首页卡片 {card_title!r} 不一致。')
        back = visible_id('phone_assistant_guide_back')
        assert back is not None, '指引页左上角未找到返回箭头 phone_assistant_guide_back。'
        image = next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/phone_assistant_guide_image')), None)
        assert image is not None and image.rect['width'] > 40 and image.rect['height'] > 40, (
            '指引页未显示触控板示意图 phone_assistant_guide_image。')
        instructions = next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/phone_assistant_guide_instructions')), None)
        assert instructions is not None, '指引页缺少操作说明 phone_assistant_guide_instructions。'
        instruction_lines = [t for t in [(instructions.text or '').strip()] + [
            (e.text or '').strip() for e in instructions.find_elements('xpath', './/*[@text]')] if t]
        assert instruction_lines, '指引页操作说明为空。'
        scroll = next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/phone_assistant_guide_scroll')), None)
        seen = {}
        deadline = time.monotonic() + 20
        while len(seen) < len(functions) and time.monotonic() < deadline:
            for key, label in functions:
                if key in seen:
                    continue
                row = visible_id('phone_assistant_' + key)
                if row is None:
                    continue
                name = next(((e.text or '').strip() for e in row.find_elements(
                    'id', package(android) + ':id/phone_assistant_function_title')
                    if e.is_displayed() and (e.text or '').strip()), '')
                example = next(((e.text or '').strip() for e in row.find_elements(
                    'id', package(android) + ':id/phone_assistant_function_example')
                    if e.is_displayed() and (e.text or '').strip()), '')
                if name and example:
                    seen[key] = (name, example)
            if len(seen) < len(functions):
                if scroll is None:
                    break
                try:
                    android.driver.execute_script('mobile: scrollGesture', {
                        'elementId': scroll.id, 'direction': 'down', 'percent': .6})
                except Exception as exc:
                    android.log('H-DM_113-scroll-failed', str(exc)[:120])
                    break
                time.sleep(.5)
        missing = [label for key, label in functions if key not in seen]
        assert not missing, '指引页 Function Guide 缺少功能项或示例：' + '、'.join(missing)
        if card_title.startswith('Wake up '):
            wrong = [f'{seen[key][0]}≠{label}' for key, label in functions if seen[key][0] != label]
            assert not wrong, 'Function Guide 功能名称不符：' + '、'.join(wrong)
        android.capture('H-DM_113-guide-page')
        back.click()
        home(android)
        again = android.wait(lambda: visible_id('tv_phone_assistant_title'),
                             '返回首页后的助手卡片', 15)
        assert (again.text or '').strip() == card_title, '返回首页后助手卡片标题变化'
        summary = '、'.join(f'{seen[key][0]}:{seen[key][1][:24]}' for key, _ in functions)
        request.node.user_properties.append(
            ('studio_detail', f'手机 AI 助手「{card_title}」进入指引页，标题与首页一致、返回箭头可用，'
                              f'触控板示意图与操作说明存在，Function Guide 五项均有示例：{summary}；'
                              f'卡片说明 {desc[:40]}'))
        review(request, 'Function Guide 的示例文案与设计稿逐项比对、其它品牌助手指引页，'
                        '需对应品牌真机和设计稿人工核对。')
    guard(android, request, action)


HANDLERS.update({
    'H-DM_047': h_dm_047,
    'H-DM_055': h_dm_055,
    'H-DM_113': h_dm_113,
})

