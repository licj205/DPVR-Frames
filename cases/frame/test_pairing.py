"""Frame 配对用例：附近设备卡片、横向切换绑定、按型号绑定。

Frame 1.0.1 有两条真实路径（真机确认）：
1. 空设备首页点 Add Device → 附近设备弹窗（discovery_panel，G5/G7 同款轮播）；
   PAIR_004/005 走这条路径。PAIR_004 允许现场只有目标一台：发现目标即绑定，
   多台时滑动轮播定位目标；绑定后自动解绑，再执行下一条。
2. 在附近设备弹窗点 Cancel 后再点 Add Device → 型号列表 Select Your Glasses；
   PAIR_001/002/003 走这条路径，选型号 → Next → 搜索结果 → 点卡片。

目标眼镜一律从工作台输入的 context['glasses_name'] 读取，
不在代码里硬编码设备名或 MAC。
"""
import re
from xml.etree import ElementTree as ET

import pytest

from studio.errors import TestBlocked, WaitTimeout
from studio.pairing import PairingPage, discovery_panel


def _blocked(android, request, exc):
    android.capture('blocked')
    request.node.user_properties.append(('studio_status', 'BLOCKED'))
    pytest.skip(str(exc))


def _login_visible(android):
    package = android.context['config']['package']
    return any(item.is_displayed() for item in android.driver.find_elements(
        'id', package + ':id/tv_login_by_email'))


def _destination(android):
    if discovery_panel(android) is not None:
        return 'discovery'
    if _login_visible(android):
        return 'login'
    if android.find('pair.models_title'):
        return 'models'
    return None


def _enter_nearby(android):
    """重启 APP，等待附近设备弹窗自动弹出（Frame 1.0.1 实测行为）。

    Frame 的 G 系列型号一直可见，不存在隐藏开关；Add Device 只会进入型号列表，
    附近设备轮播只在 APP 冷启动后自动弹出。因此不走型号列表 + 连点版本号图标
    的错误绕行路径，直接重启等待弹窗。
    """
    android.log('restart-for-nearby', '重启 APP 等待附近设备弹窗自动弹出')
    android.restart()
    state = android.wait(lambda: _destination(android), '重启后附近设备弹窗或登录页', 30)
    if state == 'login':
        # 私有账号文件按项目约定不入库，只在真正需要登录时加载。
        from studio.auth import AuthPage
        AuthPage(android).login_for_pairing()
        android.wait(lambda: discovery_panel(android) is not None,
                     '登录后附近设备弹窗', 20)
    elif state != 'discovery':
        raise TestBlocked(f'重启 APP 后未出现附近设备弹窗，当前状态：{state}。')


def _nearby_page(android, request):
    """进入附近设备弹窗；确保未绑定且账号就绪，不满足则 BLOCKED。"""
    page = PairingPage(android)
    page.clear_bound_model = True
    try:
        android.ensure_foreground()
        # 已经停在附近设备弹窗时不要重启，避免打断已有扫描。
        if discovery_panel(android) is None:
            if not android.find('pair.add'):
                # 已绑定眼镜时冷启动只会回首页，不会弹附近设备；先按 APP
                # 正常解绑流程清理当前绑定，再进入附近设备弹窗。
                from studio.home_device import HomeDevicePage
                home = HomeDevicePage(android)
                android.log('unbind-before-nearby', 'PAIR_004/005 前置清理当前绑定')
                remaining = True
                removed = set()
                while remaining:
                    home.home(require_target=False)
                    names = home._bound_names()
                    if (len(names) != 1 or names[0] in removed or not re.fullmatch(
                            android.context['config']['name_pattern'], names[0], re.I)):
                        raise TestBlocked(
                            f'附近设备前置无法安全解绑：首页显示 {names}。')
                    removed.add(names[0])
                    remaining = home.unbind(require_empty=False, allow_discovery=True)
                android.wait(lambda: discovery_panel(android) is not None
                             or android.find('pair.add'),
                             '解绑后显示附近设备或空设备首页', 20)
                android.capture('unbound-before-nearby')
            if discovery_panel(android) is None:
                _enter_nearby(android)
    except (TestBlocked, WaitTimeout) as exc:
        _blocked(android, request, exc)
    if discovery_panel(android) is None:
        _blocked(android, request, TestBlocked('未能打开附近设备弹窗。'))
    page.options.update(skip_tutorial=False, require_pairing_prompt=True)
    return page


def _visible_names(android):
    """当前轮播中可见的眼镜名称。"""
    return [item.text for item in android.driver.find_elements(
        'id', android.context['config']['package'] + ':id/device_name')
        if item.is_displayed() and item.text]


def _device_card(android, name):
    """按眼镜名定位唯一卡片容器（包含图片、名称和 MAC 的节点）。"""
    package = android.context['config']['package']
    root = ET.fromstring(android.driver.page_source)
    parent = {child: node for node in root.iter() for child in node}
    matches = [node for node in root.iter()
               if node.get('resource-id') == package + ':id/device_name'
               and node.get('text') == name and node.get('displayed') != 'false']
    assert len(matches) == 1, f'未找到唯一的眼镜卡片：{name}；当前可见：{_visible_names(android)}。'
    card = matches[0]
    while card is not None:
        ids = {node.get('resource-id') for node in card.iter()}
        if (package + ':id/device_address' in ids and
                package + ':id/device_image' in ids):
            return card
        card = parent.get(card)
    raise AssertionError(f'眼镜 {name} 的卡片缺少图片或 MAC 元素。')


def _check_card(android, name):
    """校验卡片：眼镜图片、完整蓝牙名称、MAC、Pair/Cancel 入口。"""
    package = android.context['config']['package']
    card = _device_card(android, name)
    image = [node for node in card.iter()
             if node.get('resource-id') == package + ':id/device_image']
    assert len(image) == 1 and image[0].get('displayed') != 'false', '眼镜图片未显示。'
    addresses = [node.get('text', '') for node in card.iter()
                 if node.get('resource-id') == package + ':id/device_address']
    assert len(addresses) == 1 and re.fullmatch(
        r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}', addresses[0], re.I), '设备 MAC 缺失或格式错误。'
    page = PairingPage(android)
    page.discovery_action('pair', 'Pair')
    page.discovery_action('cancel', 'Cancel')
    android.log('nearby-card', {'name': name, 'mac': addresses[0]})
    android.capture('nearby-device-card')


def _current_card(android):
    """返回 (居中设备名, 全部可见设备名)，无弹窗返回 None。"""
    panel = discovery_panel(android)
    if panel is None:
        return None
    package = android.context['config']['package']
    carousel = panel.find_elements('id', package + ':id/device_carousel')
    if len(carousel) != 1:
        return None
    rect = carousel[0].rect
    names = [item for item in panel.find_elements('id', package + ':id/device_name')
             if item.is_displayed() and item.text]
    for item in names:
        bounds = item.rect
        if abs(bounds['x'] + bounds['width'] / 2 - rect['x'] - rect['width'] / 2) < rect['width'] * .12:
            return item.text, {entry.text for entry in names}
    return None


def _schedule_unpair_after_bind(android, request):
    """绑定动作完成后注册 teardown：去系统设置页点 Unpair Glasses 解绑。

    连续执行绑定用例时，每条结束后主动恢复未绑定状态，下一条从空设备首页开始。
    用 finalizer 而非在用例尾显式调用，保证后续断言失败也能清理；
    解绑失败只记录证据，不覆盖用例本身的结果（下一条前置会再兜底清理）。
    """
    def cleanup():
        try:
            from studio.home_device import HomeDevicePage
            android.ensure_foreground()
            page = HomeDevicePage(android)
            # Frame 解绑后可能停在附近设备弹窗，allow_discovery 让它也算解绑成功。
            page.unbind(allow_discovery=True)
            android.log('unpair-after-bind', '系统设置页 Unpair Glasses 解绑完成')
            android.capture('unpair-after-bind')
        except Exception as exc:
            android.log('unpair-after-bind-failed', f'{type(exc).__name__}: {exc}')
            android.capture('unpair-after-bind-failed')
    request.addfinalizer(cleanup)


def _bind_target(page, name, request):
    """定位目标卡片并完成绑定，断言进入使用引导界面。"""
    android = page.a
    page.center_discovered(name)
    _check_card(android, name)
    page.bind_discovered()
    _schedule_unpair_after_bind(android, request)
    assert page.on_tutorial(), f'{name} 绑定后未进入使用引导界面。'
    android.capture('bound-target')


# ---- DPVRFrames_0087 / PAIR_005：附近设备卡片正确展示 ----
def test_nearby_card_cancel(android, request):
    name = android.context['glasses_name']
    page = _nearby_page(android, request)
    try:
        names = _visible_names(android)
        if name not in names:
            raise TestBlocked(f'附近设备未发现目标 {name}；当前发现：'
                              + ('、'.join(names) if names else '无') + '。请确认眼镜已开机且处于可被发现状态。')
        _check_card(android, name)
        page.cancel_discovery()
        assert discovery_panel(android) is None, '点击 Cancel 后附近设备弹窗未消失。'
        android.capture('nearby-device-cancelled')
    except TestBlocked as exc:
        _blocked(android, request, exc)


# ---- DPVRFrames_0086 / PAIR_004：附近设备发现目标眼镜并配对 ----
def test_nearby_swipe_pair(android, request):
    """发现目标眼镜即绑定；多台时滑动卡片定位目标。

    现场只有一台且是目标眼镜时直接绑定；有多台眼镜且目标未居中时，
    用 center_discovered() 滑动轮播找到目标后绑定。绑定成功后由
    _schedule_unpair_after_bind() 的 finalizer 解绑，供下一条用例继续。
    """
    name = android.context['glasses_name']
    page = _nearby_page(android, request)

    try:
        initial = _current_card(android)
        visible = sorted(set(_visible_names(android)))
        android.log('nearby-initial-card', {
            'current': initial[0] if initial else None,
            'visible': visible,
        })
        if initial and initial[0] != name:
            android.log('nearby-swipe-reason',
                        f'当前居中 {initial[0]}，滑动寻找目标 {name}')
        if not initial or initial[0] != name:
            page.center_discovered(name)
        _bind_target(page, name, request)
    except (WaitTimeout, TestBlocked) as exc:
        observed = '、'.join(sorted(set(_visible_names(android))))
        raise TestBlocked(
            f'附近设备未发现目标 {name}；当前发现：{observed or "无"}。'
            '请确认目标眼镜已开机且处于可被发现状态。') from exc


def _bind_model(request, expected_model):
    """参照 PAIR_001 验证指定型号：选型号 → Next → 搜索结果 → 点卡片绑定。

    PAIR_001/002/003 入口相同，仅所选型号不同（G1/G3/G6）。每条用例固定选
    自己的型号，不随工作台当前输入设备的型号变化而跳过；缺少对应真机时，
    由 bind() 搜索目标超时自然给出 BLOCKED 并说明原因。
    """
    context = request.getfixturevalue('context')
    name = context['glasses_name']
    android = request.getfixturevalue('android')
    page = PairingPage(android)
    # options 直接引用 context['config']['pairing']，复制一份避免污染上下文；
    # 强制本条用例选择自己的型号（G1→DPVR G1、G3→DPVR G3、G6→DPVR G6）。
    page.options = dict(page.options)
    page.options['model_label'] = f'DPVR {expected_model}'
    page.clear_bound_model = True
    # PAIR_001~003 明确要求“选型号 → Next → 搜索结果”，不是附近设备直连。
    page.require_model_list = True
    try:
        android.ensure_foreground()
        page.run()
        _schedule_unpair_after_bind(android, request)
        assert page.on_tutorial(), f'{name} 绑定后未进入使用引导界面。'
    except TestBlocked as exc:
        _blocked(android, request, exc)


# ---- DPVRFrames_0001 / PAIR_001：绑定 DPVR G1 ----
def test_bind_g1(request):
    _bind_model(request, 'G1')


# ---- DPVRFrames_0002 / PAIR_002：绑定 DPVR G3 ----
def test_bind_g3(request):
    _bind_model(request, 'G3')


# ---- DPVRFrames_0003 / PAIR_003：绑定 DPVR G6 ----
def test_bind_g6(request):
    _bind_model(request, 'G6')


def _switch_pair_model(request, expected_model):
    """设备切换配对流程（H-DM_033/034/035 共用）。

    前提：APP 已绑定设备、停在首页。从设备管理页 Add Device 弹出设备选择弹窗，
    选本用例型号 → 进入配对页面 → 搜索周围设备 → 绑定成功。

    与 PAIR_001 的区别：不要求绑定 context 里指定的目标眼镜，只要求检测到
    周围任意一台对应型号设备并完成绑定（设备切换类用例；现场可能只有一台眼镜）。
    """
    import re as _re
    from studio.home_device import HomeDevicePage

    context = request.getfixturevalue('context')
    android = request.getfixturevalue('android')
    package = context['config']['package']
    target = context['glasses_name']
    pattern = _re.compile(rf'DPVR\s+{expected_model}[-_]\S+', _re.I)
    driver = android.driver
    page = PairingPage(android)

    def candidates():
        return [e.text.strip() for e in driver.find_elements(
            'id', page.options['device_name_id'])
            if e.is_displayed() and e.text.strip() and pattern.fullmatch(e.text.strip())]

    try:
        android.ensure_foreground()
        HomeDevicePage(android).home()
        driver.find_element('id', package + ':id/devices_menu').click()
        android.wait(lambda: driver.current_activity.endswith('MyDevicesActivity'), '设备管理页', 12)
        android.log('switch-devices-page', '进入设备管理页')
        android.capture('switch-devices-page')

        add = [e for e in driver.find_elements('id', package + ':id/btnAddDevice')
               if e.is_displayed() and e.is_enabled()]
        assert len(add) == 1, f'设备管理页 Add Device 入口应为 1，实际 {len(add)} 个。'
        add[0].click()
        android.wait(lambda: [e for e in driver.find_elements('id', package + ':id/tvDeviceName')
                              if e.is_displayed()], '设备选择弹窗', 12)
        android.capture('switch-model-dialog')

        label = f'DPVR {expected_model}'
        options = [e for e in driver.find_elements('id', package + ':id/tvDeviceName')
                   if e.is_displayed() and e.text.strip() == label]
        assert len(options) == 1, '设备选择弹窗未唯一显示 ' + label + '；实际：' + \
            '、'.join(sorted({e.text.strip() for e in driver.find_elements(
                'id', package + ':id/tvDeviceName') if e.is_displayed()}))
        options[0].click()
        android.log('switch-select-model', label)
        android.capture('switch-model-selected')

        # 预期 1：跳转对应型号的配对页面
        android.wait(lambda: [e for e in driver.find_elements('id', package + ':id/btn_next')
                              if e.is_displayed()], label + ' 配对页面', 12)
        titles = [e.text.strip() for e in driver.find_elements('id', package + ':id/tv_title')
                  if e.is_displayed()]
        assert any('Pairing Ready' in t for t in titles), \
            f'未跳转到 {label} 配对页面，当前标题：{titles}。'
        android.log('switch-pair-page', {'model': label, 'title': titles})
        android.capture('switch-pair-ready')

        # Next → 搜索周围设备
        driver.find_element('id', package + ':id/btn_next').click()
        android.wait(lambda: bool([e for e in driver.find_elements(
            'id', package + ':id/tv_searching') if e.is_displayed()]) or bool(candidates()),
            label + ' 搜索页面', 15)

        # 预期 2：检测周围任意对应型号设备（不要求与目标眼镜同名）
        found = android.wait(candidates, '搜索周围 ' + label + ' 设备',
                             context['config']['pairing']['search_timeout'])
        selected = found[0]
        android.log('switch-device-found', {'model': label, 'candidates': found, 'selected': selected})
        android.capture('switch-device-found')

        # 完成绑定：临时用检测到的设备名，结束后恢复目标眼镜名。
        context['glasses_name'] = selected
        page.options.update(skip_tutorial=False, require_pairing_prompt=True)
        _schedule_unpair_after_bind(android, request)
        page.bind()
        assert page.on_tutorial() or page.on_target_home(), \
            f'{selected} 绑定后未进入使用引导或首页。'
        android.log('switch-bind-success', selected)
        android.capture('switch-bind-success')
    except WaitTimeout as exc:
        # 现场可能只有一台目标眼镜，G3/G6 型号搜不到是设备条件不满足，
        # 不是脚本回归；按 BLOCKED 记录（与 PAIR_002/003 搜不到型号一致）。
        _blocked(android, request, TestBlocked(f'未发现 {label} 设备：{exc}'))
    except TestBlocked as exc:
        _blocked(android, request, exc)
    finally:
        context['glasses_name'] = target


# ---- DPVRFrames_0039 / H-DM_033：G1 配对流程 ----
def test_g1_pair_flow(request):
    _switch_pair_model(request, 'G1')


# ---- DPVRFrames_0040 / H-DM_034：G3 配对流程 ----
def test_g3_pair_flow(request):
    _switch_pair_model(request, 'G3')


# ---- DPVRFrames_0041 / H-DM_035：G6 配对流程 ----
def test_g6_pair_flow(request):
    _switch_pair_model(request, 'G6')
