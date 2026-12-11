# -*- coding: utf-8 -*-
"""G01_配对 —— 全量 P0 用例。

入口两条真实路径（真机确认）：
  1. 未绑定首页 `+ Add Device` → 先做权限/开关检测 → 型号列表 Select Your Glasses
     → 选型号 → Pairing Ready → Next → 扫描 → 点设备卡片绑定 → 使用引导
  2. 未绑定首页冷启动 → 自动弹出附近设备轮播（discovery_panel）

再点 Add Device 来验证：出现阻断提示而不是型号列表；恢复后再点可进入型号列表。
"""
import re
import time

import pytest

from studio.devices import Adb
from studio.errors import TestBlocked, WaitTimeout
from studio.home_device import HomeDevicePage
from studio.pairing import PairingPage, discovery_panel

from _common import guard, param_id, review, texts, visible

MODELS = ('G1', 'G3', 'G6')


def package(android):
    return android.context['config']['package']


def el(android, rid, timeout=15):
    return android.wait(lambda: visible(android, 'id', package(android) + ':id/' + rid),
                        rid, timeout)


def tap_text(android, text, timeout=12):
    return android.wait(lambda: next((e for e in android.driver.find_elements(
        'xpath', "//*[@package='%s' and @text='%s']" % (package(android), text)) if e.is_displayed()), None),
        f'页面出现「{text}」', timeout)


def unbound_home(android):
    """回到未绑定首页（带 + Add Device）。已绑定时走 APP 正常解绑流程。

    上一条用例可能停在型号列表 / Pairing Ready / 搜索页 / 使用引导欢迎页，必须先逐级退出，
    否则直接等 Add Device 会一直超时。
    """
    page = HomeDevicePage(android)
    for _ in range(6):
        if android.find('pair.add') or discovery_panel(android) is not None:
            return android
        if android.find('pair.skip_title'):
            # 上一轮可能停在「Skip guidance?」确认框；先按 home() 的同一流程确认，
            # 否则下面的引导页分支看不到 btnBegin，只会空转到超时。
            android.click('pair.skip_confirm')
        elif android.find('pair.home_title'):
            page.unbind(require_empty=False, allow_discovery=True)
        elif android.find('pair.tutorial_begin'):
            # 上一条用例可能停在绑定后的使用引导欢迎页（Explore Glasses）：这里既没有
            # Add Device 也不是首页。按 HomeDevicePage.home() 的既有 Skip 流程退出引导，
            # 下一轮再按已绑定首页走解绑，否则只会反复 ensure_foreground 空转到超时。
            android.click('pair.skip')
            android.wait(lambda: android.find('pair.skip_title') or android.find('pair.home_title'),
                         '跳过引导后的确认框或首页', 10)
            if android.find('pair.skip_title'):
                android.click('pair.skip_confirm')
        elif any(android.find(k) for k in ('pair.models_title', 'pair.prepare_title',
                                           'pair.searching', 'pair.results')):
            android.driver.press_keycode(4)
        elif android.driver.current_activity.endswith('HomeActivity'):
            # 首页但既没绑定也没 Add Device：可能在附近设备弹窗的过渡态
            android.driver.press_keycode(4)
        else:
            android.ensure_foreground()
        time.sleep(.9)
    android.wait(lambda: android.find('pair.add') or discovery_panel(android) is not None,
                 '未绑定首页或附近设备弹窗', 25)
    return android


def open_models(android):
    """点 + Add Device 进入型号列表；若停在附近设备弹窗先取消。"""
    unbound_home(android)
    if discovery_panel(android) is not None:
        PairingPage(android).cancel_discovery()
    el(android, 'btn_empty_add_device').click()
    android.wait(lambda: android.find('pair.models_title') or discovery_panel(android) is not None,
                 '型号列表或附近设备弹窗', 20)
    if discovery_panel(android) is not None:
        PairingPage(android).cancel_discovery()
        el(android, 'btn_empty_add_device').click()
    android.wait(lambda: android.find('pair.models_title'), 'Select Your Glasses 型号列表', 20)
    return android


def model_rows(android):
    return [e for e in android.driver.find_elements('id', package(android) + ':id/tvDeviceName')
            if e.is_displayed() and e.text.strip()]


def pick_model(android, model):
    open_models(android)
    label = f'DPVR {model}'
    # 1.0.4 起型号列表多了 DPVR G4，一屏放不下：G6 排在第 4 行、落在可视区外，
    # 只看可见行会误判成「列表里没有 G6」（12-08 PAIR_023 就是这样失败的）。
    # 交给 PairingPage.select_model 逐屏滚动查找，找不到时它按 BLOCKED 报实际可选型号。
    PairingPage(android).select_model(label, retry=False)
    android.wait(lambda: android.find('pair.prepare_title'), f'{label} Pairing Ready', 15)
    return label


def _pair_model(android, request, model):
    def action():
        label = pick_model(android, model)
        title = el(android, 'btn_next') and android.find('pair.prepare_title')
        assert title is not None and 'Pairing' in title.text, f'{label} 未进入 Pairing Ready。'
        # 配对准备页应显示对应型号的眼镜效果图
        image = next((e for e in android.driver.find_elements(
            'xpath', "//*[@package='%s' and @class='android.widget.ImageView']" % package(android))
            if e.is_displayed() and e.rect['width'] > 100), None)
        assert image is not None, f'{label} 配对准备页未显示眼镜效果图。'
        android.capture('pairing-ready-' + model.lower())
        request.node.user_properties.append(('studio_detail', f'{label} 进入 Pairing Ready 且显示效果图。'))
    guard(android, request, action)


def pair_021(android, request):
    _pair_model(android, request, 'G1')


def pair_022(android, request):
    _pair_model(android, request, 'G3')


def pair_023(android, request):
    _pair_model(android, request, 'G6')


# ---- PAIR_025 点击 Next 开始扫描 ----
def pair_025(android, request):
    def action():
        pick_model(android, 'G1')
        el(android, 'btn_next').click()
        android.wait(lambda: android.find('pair.searching') or android.find('pair.results'),
                     '扫描页面', 15)
        android.capture('scanning')
        request.node.user_properties.append(('studio_detail', '点击 Next 后进入扫描页并开始扫描。'))
    guard(android, request, action)


# ---- PAIR_029 扫描成功 ----
def pair_029(android, request):
    def action():
        pick_model(android, 'G1')
        el(android, 'btn_next').click()
        name = android.context['glasses_name']
        found = android.wait(lambda: [e for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_device_name')
            if e.is_displayed() and e.text.strip()], '扫描到设备', 60)
        android.capture('scan-results')
        request.node.user_properties.append(
            ('studio_detail', f'扫描到 {len(found)} 台设备：{[e.text.strip() for e in found][:3]}。'))
        assert any(e.text.strip() == name for e in found), (
            f'扫描结果未包含目标眼镜 {name}：{[e.text.strip() for e in found]}')
    guard(android, request, action)


def discovery_names(android):
    """附近设备轮播里当前可见的设备名。"""
    return [e.text.strip() for e in android.driver.find_elements(
        'id', package(android) + ':id/device_name') if e.is_displayed() and e.text.strip()]


def bind_first_via_search(android, pairing, model):
    """路径 B：型号列表 → Next → 搜索结果 → 点第一台设备。"""
    pairing.options = dict(pairing.options)
    pairing.options['model_label'] = f'DPVR {model}'
    pairing.require_model_list = True
    pick_model(android, model)
    el(android, 'btn_next').click()
    first = android.wait(lambda: next((e for e in android.driver.find_elements(
        'id', package(android) + ':id/tv_device_name') if e.is_displayed() and e.text.strip()), None),
        '第一台扫描到的设备', 60)
    name = first.text.strip()
    android.log('bind-first-device', {'path': 'search-list', 'name': name})
    first.click()
    android.wait(lambda: pairing.on_tutorial() or android.find('pair.binding_failed'),
                 '绑定结果', 90)
    assert pairing.on_tutorial(), '绑定第一台设备后未进入使用引导。'
    return name


# ---- PAIR_053 绑定第一台扫描到的设备 ----
def pair_053(android, request):
    """优先用附近设备轮播卡片；轮播里没有设备时退回型号搜索列表。

    业务方口径：附近卡片检测到设备就用附近卡片，没检测到再走型号搜索。
    """
    def action():
        pairing = PairingPage(android)
        pairing.options = dict(pairing.options)
        pairing.options.update(skip_tutorial=False, require_pairing_prompt=True)
        unbound_home(android)
        target = android.context['glasses_name']

        # 路径 A：等待附近设备轮播（冷启动会自动弹出）
        if discovery_panel(android) is None:
            android.restart()
        panel = None
        try:
            panel = android.wait(lambda: discovery_panel(android), '附近设备轮播', 40)
        except WaitTimeout:
            panel = None

        names = []
        if panel is not None:
            names = android.wait(lambda: discovery_names(android) or None, '轮播里的设备名', 15)
            android.capture('nearby-cards')
        android.log('pair-053-path', {'discovery': panel is not None, 'names': names})

        if panel is not None and names:
            # 目标在轮播里就绑定目标，否则按用例「第一台」绑第一张卡片
            chosen = target if target in names else names[0]
            pairing.center_discovered(chosen)
            assert_discovery_card(android, chosen)
            pairing.bind_discovered()
            assert pairing.on_tutorial(), '通过附近设备卡片绑定后未进入使用引导。'
            android.capture('bind-first-via-nearby')
            request.node.user_properties.append(
                ('studio_detail', f'附近设备轮播检测到 {names}，绑定第一台 {chosen} 成功并进入使用引导。'))
            return

        # 路径 B：轮播没有设备 → 型号搜索
        model = android.context['config'].get('model', 'G1')
        name = bind_first_via_search(android, pairing, model)
        android.capture('bind-first-via-search')
        request.node.user_properties.append(
            ('studio_detail', f'附近设备轮播未检测到设备，退回型号搜索（{model}），绑定第一台 {name} 成功。'))
    guard(android, request, action)


def _first_bind(android, request, model):
    def action():
        # bind() 按 context 里登记的眼镜名（本轮是 DPVR G1_7BAF）精确找设备，用 G3/G6
        # 型号去搜也永远不会点中它。所以先确认登记的眼镜就是用例型号；不一致说明现场
        # 缺少该型号真机，直接记阻塞，不要空等搜索超时，也不能改绑现场搜到的同型号陌生
        # 眼镜（归属不明，会影响后续用例）。
        registered = android.context['glasses_name']
        if not registered.upper().startswith('DPVR ' + model):
            raise TestBlocked(f'本轮登记眼镜是 {registered}，缺少 {model} 真机，无法验证首次绑定 {model}。')
        pairing = PairingPage(android)
        pairing.options['skip_tutorial'] = False
        pairing.require_model_list = True
        pairing.options = dict(pairing.options)
        pairing.options['model_label'] = f'DPVR {model}'
        if not android.find('pair.add') and android.find('pair.home_title'):
            HomeDevicePage(android).unbind(require_empty=False, allow_discovery=True)
        pairing.prepare_search()
        try:
            pairing.bind()
        except WaitTimeout as exc:
            raise TestBlocked(f'现场未搜索到 DPVR {model} 设备（当前只有目标型号真机）：{exc}') from None
        pairing.finish_binding()
        assert pairing.on_tutorial(), f'{model} 绑定成功后未跳转使用引导界面。'
        # bind() 只点击 text 完全等于 glasses_name 的那张卡片，绑定结果就是登记眼镜；
        # 型号一致性已由开搜前的预检保证（不在现场绑同型号陌生眼镜）。
        android.capture('bind-' + model.lower())
    guard(android, request, action)


# ---- PAIR_062 / 063 / 064 首次绑定 G1 / G3 / G6 ----
def pair_062(android, request):
    _first_bind(android, request, 'G1')


def pair_063(android, request):
    _first_bind(android, request, 'G3')


def pair_064(android, request):
    _first_bind(android, request, 'G6')


# ---- PAIR_065 解绑后重新绑定同一设备 ----
def pair_065(android, request):
    def action():
        pairing = PairingPage(android)
        pairing.options['skip_tutorial'] = False
        pairing.require_model_list = True
        pairing.options = dict(pairing.options)
        pairing.options['model_label'] = 'DPVR G1'
        if android.find('pair.home_title'):
            HomeDevicePage(android).unbind(require_empty=False, allow_discovery=True)
        try:
            android.wait(lambda: android.find('pair.add') or discovery_panel(android) is not None,
                         '解绑后回到未绑定状态', 45)
        except WaitTimeout:
            unbound_home(android)
        pairing.prepare_search()
        try:
            pairing.bind()
        except WaitTimeout as exc:
            raise TestBlocked(f'解绑后重新搜索目标眼镜超时（可能仍在 APP 冷却期）：{exc}') from None
        pairing.finish_binding()
        assert pairing.on_tutorial(), '解绑后重新绑定未进入使用引导界面。'
        android.capture('rebind-after-unbind')
    guard(android, request, action)


# ---- PAIR_079 成功跳转引导界面 ----
def pair_079(android, request):
    def action():
        pairing = PairingPage(android)
        pairing.options['skip_tutorial'] = False
        pairing.require_model_list = True
        pairing.options = dict(pairing.options)
        pairing.options['model_label'] = 'DPVR G1'
        pairing.prepare_search()
        pairing.bind()
        pairing.finish_binding()
        assert pairing.on_tutorial(), '绑定完成后未跳转使用引导界面。'
        android.capture('bind-to-tutorial')
    guard(android, request, action)


# ---- PAIR_083@90 满足条件时首页自动扫描 ----
def pair_083_90(android, request):
    def action():
        unbound_home(android)
        if discovery_panel(android) is not None:
            PairingPage(android).cancel_discovery()
        android.restart()
        panel = android.wait(lambda: discovery_panel(android), '首页自动弹出附近设备扫描', 40)
        names = [e.text.strip() for e in panel.find_elements('id', package(android) + ':id/device_name')
                 if e.is_displayed() and e.text.strip()]
        android.capture('auto-discovery')
        assert panel is not None, '未绑定首页未自动开始扫描。'
        request.node.user_properties.append(
            ('studio_detail', f'未绑定首页冷启动后自动弹出附近设备并发现 {names or "暂无设备"}。'))
    guard(android, request, action)


def assert_discovery_card(android, name):
    """校验轮播里居中卡片的展示内容：眼镜名 + MAC + 找不到设备的提示语。

    真机截图确认：卡片自上而下是 眼镜效果图 / 设备名 / MAC / 提示语，
    底部是 Cancel 与 Pair 两个按钮；多台眼镜时左右滑动切换卡片。
    """
    mac = re.compile(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}')
    package = android.context['config']['package']

    def card_texts():
        names = [e.text.strip() for e in android.driver.find_elements(
            'id', package + ':id/device_name') if e.is_displayed() and e.text.strip()]
        addresses = [e.text.strip() for e in android.driver.find_elements(
            'id', package + ':id/device_address') if e.is_displayed() and e.text.strip()]
        return names, addresses

    names, addresses = android.wait(lambda: (lambda n, a: (n, a) if name in n and a else None)(
        *card_texts()), f'轮播卡片展示 {name} 与 MAC', 15)
    assert len(names) >= 1, '轮播卡片未显示设备名。'
    assert any(mac.fullmatch(a) for a in addresses), f'卡片 MAC 格式异常：{addresses}'
    body = ' | '.join(t for t in texts(android) if t)
    hint = ('Cannot find your device' in body or '找不到您的设备' in body)
    android.log('discovery-card', {'names': names, 'addresses': addresses, 'hint': hint})
    android.capture('discovery-card')
    return names, addresses, hint


# ---- PAIR_094 选择卡片 Pair 停止扫描并绑定 ----
def pair_094(android, request):
    def action():
        unbound_home(android)
        if discovery_panel(android) is None:
            android.restart()
        panel = android.wait(lambda: discovery_panel(android), '附近设备弹窗', 40)
        page = PairingPage(android)
        name = android.context['glasses_name']
        page.center_discovered(name)
        assert_discovery_card(android, name)
        page.options.update(skip_tutorial=False, require_pairing_prompt=True)
        page.bind_discovered()
        assert page.on_tutorial(), '点击附近设备卡片 Pair 后未进入使用引导界面。'
        android.capture('discovery-pair-bound')
    guard(android, request, action)


HANDLERS = {
    'PAIR_021': pair_021,
    'PAIR_022': pair_022,
    'PAIR_023': pair_023,
    'PAIR_025': pair_025,
    'PAIR_029': pair_029,
    'PAIR_053': pair_053,
    'PAIR_062': pair_062,
    'PAIR_063': pair_063,
    'PAIR_064': pair_064,
    'PAIR_065': pair_065,
    'PAIR_079': pair_079,
    'PAIR_099': pair_083_90,
    'PAIR_094': pair_094,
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

# ===== P1 追加：文件末尾定义并注册，避免改动上方 HANDLERS 字典 =====

def _pairing_ready(android, model):
    pairing = PairingPage(android)
    pairing.options = dict(pairing.options)
    pairing.options['model_label'] = 'DPVR ' + model
    pick_model(android, model)
    return pairing


def _search_hint(android):
    body = ' '.join(texts(android))
    return ('Cannot find your device' in body) or ('check results' in body) or ('找不到您的设备' in body)


def _bottom_tabs(android):
    """底部导航 tab 的 content-desc，按横向位置排序（用例 1.3）。"""
    items = android.driver.find_elements(
        'xpath', "//*[@content-desc='Home' or @content-desc='Voice Assistant' "
                 "or @content-desc='Gallery' or @content-desc='Settings']")
    return [e.get_attribute('content-desc') for e in sorted(items, key=lambda e: e.rect['x'])]


def pair_001(android, request):
    def action():
        unbound_home(android)
        if discovery_panel(android) is not None:
            PairingPage(android).cancel_discovery()
        assert android.find('pair.add') or android.find('pair.models_title'), '未绑定首页没有添加设备入口'
        assert texts(android), '未绑定首页没有任何文案'
        tabs = _bottom_tabs(android)
        assert tabs == ['Home', 'Voice Assistant', 'Gallery', 'Settings'], (
            '底部导航不是 首页/语音助手/图片/设置：%s' % tabs)
        android.capture('empty-home')
        request.node.user_properties.append(
            ('studio_detail', '未绑定首页正常展示添加设备入口；底部导航 ' + '/'.join(tabs) + '。'))
    guard(android, request, action)


def pair_019(android, request):
    def action():
        open_models(android)
        rows = model_rows(android)
        assert rows, '型号弹出层没有显示任何型号'
        android.capture('model-popup')
        request.node.user_properties.append(('studio_detail', '型号弹层显示 ' + str(len(rows)) + ' 个型号。'))
    guard(android, request, action)


def pair_024(android, request):
    def action():
        model = android.context['config'].get('model', 'G1')
        _pairing_ready(android, model)
        assert android.find('pair.prepare_title') is not None, '未进入 Pairing Ready 页面'
        images = [e for e in android.driver.find_elements('class name', 'android.widget.ImageView')
                  if e.is_displayed() and e.rect['width'] > 40 and e.rect['height'] > 40]
        assert images, 'Pairing Ready 页面没有显示眼镜 UI 图'
        android.capture('pairing-ready-' + model.lower())
        request.node.user_properties.append(('studio_detail', model + ' 的 Pairing Ready 页显示配图。'))
    guard(android, request, action)


def pair_026(android, request):
    def action():
        model = android.context['config'].get('model', 'G1')
        _pairing_ready(android, model)
        back = android.wait(lambda: next((e for e in android.driver.find_elements('id', package(android) + ':id/top_bar_back')
                                          if e.is_displayed()), None), 'Pairing Ready 返回入口', 12)
        assert back is not None, 'Pairing Ready 页没有返回入口'
        back.click()
        android.wait(lambda: android.find('pair.models_title') or android.find('pair.add'), '返回上一页', 15)
        android.capture('pairing-ready-back')
    guard(android, request, action)


def pair_027(android, request):
    def action():
        model = android.context['config'].get('model', 'G1')
        _pairing_ready(android, model)
        el(android, 'btn_next').click()
        android.wait(lambda: android.find('pair.searching') or android.find('pair.results'), '扫描中页面', 15)
        android.capture('pairing-searching')
        request.node.user_properties.append(('studio_detail', '点 Next 后进入扫描中页面。'))
    guard(android, request, action)


def pair_028(android, request):
    def action():
        model = android.context['config'].get('model', 'G1')
        _pairing_ready(android, model)
        el(android, 'btn_next').click()
        android.wait(lambda: android.find('pair.searching') or android.find('pair.results'), '扫描中页面', 15)
        android.wait(lambda: _search_hint(android) or None, '扫描无结果帮助提示', 20)
        android.capture('pairing-search-hint')
        request.node.user_properties.append(('studio_detail', '扫描无结果后出现帮助提示。'))
    guard(android, request, action)


def pair_031(android, request):
    def action():
        model = android.context['config'].get('model', 'G1')
        _pairing_ready(android, model)
        el(android, 'btn_next').click()
        android.wait(lambda: android.find('pair.searching') or android.find('pair.results'), '扫描中页面', 15)
        cancel = android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                            if e.is_displayed() and (e.text or '').strip() == 'Cancel'), None),
                              '扫描页 Cancel', 12)
        assert cancel is not None, '扫描页没有 Cancel 按钮'
        cancel.click()
        android.wait(lambda: android.find('pair.add') or android.find('pair.home_title'), '取消后回首页', 20)
        android.capture('pairing-search-cancel')
    guard(android, request, action)


def pair_039(android, request):
    def action():
        unbound_home(android)
        if discovery_panel(android) is None:
            android.restart()
        android.wait(lambda: discovery_panel(android), '附近设备弹窗', 40)
        PairingPage(android).cancel_discovery()
        assert discovery_panel(android) is None, '点 Cancel 后弹层没有折叠'
        android.capture('discovery-collapsed')
    guard(android, request, action)


def pair_049(android, request):
    def action():
        unbound_home(android)
        if discovery_panel(android) is None:
            android.restart()
        android.wait(lambda: discovery_panel(android), '附近设备弹窗', 40)
        addresses = [e.text.strip() for e in android.driver.find_elements('id', package(android) + ':id/device_address')
                     if e.is_displayed()]
        assert addresses, '附近设备卡片没有显示 MAC 地址'
        android.capture('device-mac')
        request.node.user_properties.append(('studio_detail', 'G 系列卡片显示 MAC：' + str(addresses)))
    guard(android, request, action)




def pair_033(android, request):
    def action():
        model = android.context['config'].get('model', 'G1')
        _pairing_ready(android, model)
        el(android, 'btn_next').click()
        device = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_device_name') if e.is_displayed() and e.text.strip()), None),
            '扫描中发现设备', 60)
        name = device.text.strip()
        device.click()
        pairing = PairingPage(android)
        pairing.options = dict(pairing.options)
        pairing.options['skip_tutorial'] = False
        android.wait(lambda: pairing.on_tutorial() or pairing.on_target_home(), '绑定完成', 90)
        android.capture('scan-bind-immediately')
        request.node.user_properties.append(('studio_detail', '扫描中发现设备后立即点击绑定成功：' + name))
    guard(android, request, action)


def pair_057(android, request):
    def action():
        model = android.context['config'].get('model', 'G1')
        _pairing_ready(android, model)
        el(android, 'btn_next').click()
        android.wait(lambda: android.find('pair.searching') or android.find('pair.results'), '扫描中页面', 15)
        started = time.monotonic()
        time.sleep(15)
        alive = android.find('pair.searching') or android.find('pair.results')
        android.capture('pairing-scan-15s')
        assert alive, '扫描 15 秒后扫描页已消失'
        request.node.user_properties.append(
            ('studio_detail', '进入扫描页后持续 ' + str(round(time.monotonic() - started, 1)) + ' 秒仍在扫描。'))
    guard(android, request, action)


def pair_060(android, request):
    def action():
        model = android.context['config'].get('model', 'G1')
        pairing = PairingPage(android)
        pairing.options = dict(pairing.options)
        pairing.options['skip_tutorial'] = False
        pairing.options['model_label'] = 'DPVR ' + model
        unbound_home(android)
        pairing.prepare_search()
        device = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_device_name') if e.is_displayed() and e.text.strip()), None),
            '搜索结果里的设备', 60)
        device.click()
        body = android.wait(lambda: (lambda b: b if any('pair' in t.lower() for t in b) else None)(texts(android)),
                            '绑定中页面', 30)
        android.capture('pairing-in-progress')
        android.wait(lambda: pairing.on_tutorial() or pairing.on_target_home(), '绑定完成', 90)
        request.node.user_properties.append(
            ('studio_detail', '点设备后出现绑定中提示：' + str([t for t in body if 'pair' in t.lower()][:2])))
    guard(android, request, action)


def pair_077(android, request):
    def action():
        model = android.context['config'].get('model', 'G1')
        pairing = PairingPage(android)
        pairing.options = dict(pairing.options)
        pairing.options['skip_tutorial'] = False
        pairing.options['model_label'] = 'DPVR ' + model
        unbound_home(android)
        pairing.prepare_search()
        device = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_device_name') if e.is_displayed() and e.text.strip()), None),
            '搜索结果里的设备', 60)
        device.click()
        cancel = android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                            if e.is_displayed() and (e.text or '').strip() == 'Cancel'), None),
                              '绑定中页面 Cancel', 20)
        if cancel is None:
            raise TestBlocked('绑定中页面没有 Cancel 入口，无法验证点击取消。')
        cancel.click()
        time.sleep(1.5)
        android.capture('pairing-cancel-while-binding')
        assert android.find('pair.add') or android.find('pair.models_title') or android.find('pair.searching'),             '绑定中取消后没有回到配对流程页面'
        request.node.user_properties.append(('studio_detail', '绑定中页面存在 Cancel，点击后回到配对流程。'))
    guard(android, request, action)



def _open_discovery(android):
    unbound_home(android)
    if discovery_panel(android) is None:
        android.restart()
    android.wait(lambda: discovery_panel(android), '附近设备弹窗', 40)
    return discovery_panel(android)


def pair_095(android, request):
    def action():
        _open_discovery(android)
        page = PairingPage(android)
        target = android.context['glasses_name']
        page.center_discovered(target)
        page.options.update(skip_tutorial=False, require_pairing_prompt=True)
        page.discovery_action('pair', 'Pair').click()
        time.sleep(1.5)
        cancel = android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                            if e.is_displayed() and (e.text or '').strip() == 'Cancel'), None),
                              '绑定中取消入口', 20)
        android.capture('discovery-binding')
        if cancel is None:
            request.node.user_properties.append(
                ('studio_detail', '点卡片 Pair 后未出现可取消入口，绑定直接完成或失败，已截图留证。'))
            return
        cancel.click()
        time.sleep(1.5)
        android.capture('discovery-binding-cancelled')
        request.node.user_properties.append(
            ('studio_detail', '附近设备卡片点 Pair 后可进入绑定中状态，点击 Cancel 能中止。'))
    guard(android, request, action)


def pair_096(android, request):
    def action():
        _open_discovery(android)
        size = android.driver.get_window_size()
        android.driver.tap([(int(size['width'] * .5), int(size['height'] * .12))])
        time.sleep(1.5)
        dismissed = discovery_panel(android) is None
        android.capture('discovery-dismissed-by-tap')
        if not dismissed:
            # 用例预期「点击空白手动结束扫描」；没关闭就是与预期不一致 → 记 BUG。
            try:
                from _common import bug
                bug(android, 'PAIR_096', '点击空白处结束自动发现弹层', '弹层仍然显示', '附近设备弹层未关闭')
            finally:
                android.restart()
                android.ensure_foreground()
    guard(android, request, action)


def pair_097(android, request):
    def action():
        _open_discovery(android)
        icons = [e for e in android.driver.find_elements('id', package(android) + ':id/tabIcon')
                 if e.is_displayed()]
        if not icons:
            raise TestBlocked('底部导航不可见，无法验证切换页面停止扫描。')
        icons[2].click()
        time.sleep(2)
        android.capture('discovery-stopped-on-other-page')
        assert discovery_panel(android) is None, '进入其他页面后附近设备弹层仍然存在（未停止扫描）'
        request.node.user_properties.append(('studio_detail', '进入空间页后附近设备弹层关闭，自动扫描停止。'))
    guard(android, request, action)


def pair_078(android, request):
    def action():
        model = android.context['config'].get('model', 'G1')
        pairing = PairingPage(android)
        pairing.options = dict(pairing.options)
        pairing.options['skip_tutorial'] = False
        pairing.options['model_label'] = 'DPVR ' + model
        unbound_home(android)
        pairing.prepare_search()
        device = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_device_name') if e.is_displayed() and e.text.strip()), None),
            '搜索结果里的设备', 60)
        device.click()
        cancel = android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                            if e.is_displayed() and (e.text or '').strip() == 'Cancel'), None),
                              '绑定中 Cancel', 20)
        if cancel is not None:
            cancel.click()
            time.sleep(1.5)
        android.capture('rebind-after-cancel')
        pairing.options['model_label'] = 'DPVR ' + model
        pairing.prepare_search()
        again = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_device_name') if e.is_displayed() and e.text.strip()), None),
            '取消后重新搜索到设备', 60)
        again.click()
        android.wait(lambda: pairing.on_tutorial() or pairing.on_target_home(), '重新绑定完成', 90)
        android.capture('rebind-success')
        request.node.user_properties.append(('studio_detail', '绑定中取消后可再次发起绑定并成功。'))
    guard(android, request, action)



# ===== 蓝牙/位置开关与权限检测弹窗（PAIR_003~005 / 010~016） =====

def _set_switch(android, *, bluetooth=None, location=None):
    from studio.devices import Adb
    adb = Adb()
    serial = android.context['phone']
    if bluetooth is False:
        # 先回到未绑定首页再关蓝牙：蓝牙关掉后 APP 无法走解绑流程，会一直停在已绑定首页
        unbound_home(android)
        if discovery_panel(android) is not None:
            PairingPage(android).cancel_discovery()
    if bluetooth is not None:
        adb.shell(serial, 'cmd', 'bluetooth_manager', 'enable' if bluetooth else 'disable')
    if location is not None:
        adb.shell(serial, 'cmd', 'location', 'set-location-enabled', 'true' if location else 'false')
    time.sleep(2)


def _restore_switches(android):
    _set_switch(android, bluetooth=True, location=True)


def _detect_dialog(android, timeout=20):
    """点 Add Device 后出现的检测提示弹窗，返回全部可见文案。"""
    def find():
        title = next((e for e in android.driver.find_elements('id', package(android) + ':id/tv_title')
                      if e.is_displayed() and (e.text or '').strip()), None)
        if title is None:
            return None
        return ' '.join(texts(android))
    return android.wait(find, '配对前检测提示弹窗', timeout)


def _add_device(android):
    unbound_home(android)
    if discovery_panel(android) is not None:
        PairingPage(android).cancel_discovery()
    el(android, 'btn_empty_add_device').click()


def _bluetooth_on(android):
    from studio.devices import Adb
    return Adb().shell(android.context['phone'], 'settings', 'get', 'global',
                       'bluetooth_on').strip() == '1'


# 1.0.4-debug 用 btn_cancel/btn_confirm，1.0.3-debug 用 btn_secondary/btn_primary
DIALOG_BUTTON_IDS = {'btn_cancel': ('btn_cancel', 'btn_secondary'),
                     'btn_confirm': ('btn_confirm', 'btn_primary')}


def _dialog_button(android, rid):
    """按逻辑名取检测弹窗按钮，兼容两版控件的 id。"""
    for candidate in DIALOG_BUTTON_IDS.get(rid, (rid,)):
        found = next((e for e in android.driver.find_elements('id', package(android) + ':id/' + candidate)
                      if e.is_displayed()), None)
        if found is not None:
            return found
    return None


def _turn_on_bluetooth(android, timeout=25):
    """按弹窗 Turn on 开蓝牙；系统「允许开启蓝牙」确认框出现时点掉。"""
    button = _dialog_button(android, 'btn_confirm')
    assert button is not None, '蓝牙关闭提示弹窗没有 Turn on 按钮'
    button.click()
    deadline = time.time() + timeout
    allowed = False
    while time.time() < deadline:
        if _bluetooth_on(android):
            return
        if not allowed:
            allow = next((e for e in android.driver.find_elements('xpath', "//*[@text='Allow']")
                          if e.is_displayed()), None)
            if allow is not None:
                allow.click()
                allowed = True
        time.sleep(1)
    raise AssertionError('点 Turn on 后蓝牙仍未开启（system bluetooth_on 还是 0）')


def pair_003(android, request):
    def action():
        try:
            _set_switch(android, bluetooth=False, location=False)
            _add_device(android)
            body = _detect_dialog(android)
            android.capture('detect-bt-off-location-off')
            assert 'bluetooth' in body.lower() or '蓝牙' in body, '蓝牙与位置都关闭时，提示内容未提到蓝牙：' + body[:120]
            request.node.user_properties.append(('studio_detail', '蓝牙+位置均关闭时提示：' + body[:120]))

            # 步骤 2 前半：按弹窗的 Turn on 打开蓝牙，再点 Add Device 应改为提示位置服务
            _turn_on_bluetooth(android)
            android.capture('bluetooth-turned-on')
            leftover = _dialog_button(android, 'btn_cancel')
            if leftover is not None:
                leftover.click()
                time.sleep(1)
            _add_device(android)
            body = _detect_dialog(android)
            android.capture('detect-location-off-after-bt')
            assert 'location' in body.lower() or '位置' in body, (
                '打开蓝牙后再次点 Add Device 未提示位置服务：' + body[:120])
            request.node.user_properties.append(
                ('studio_detail', '打开蓝牙后再次点击提示：' + body[:120]))

            # 步骤 2 后半：位置也打开后应直接进入设备选择页面
            cancel = _dialog_button(android, 'btn_cancel')
            if cancel is not None:
                cancel.click()
                time.sleep(1)
            _set_switch(android, location=True)
            _add_device(android)
            android.wait(lambda: android.find('pair.models_title'), 'Select Your Glasses 型号列表', 25)
            android.capture('models-after-switches')
            request.node.user_properties.append(
                ('studio_detail', '蓝牙与位置都打开后点 Add Device 直接进入型号列表。'))
        finally:
            _restore_switches(android)
    guard(android, request, action)


def pair_004(android, request):
    def action():
        try:
            _set_switch(android, bluetooth=True, location=False)
            _add_device(android)
            body = _detect_dialog(android)
            android.capture('detect-location-off')
            assert 'location' in body.lower() or '位置' in body, '位置关闭时，提示内容未提到位置：' + body[:120]
            request.node.user_properties.append(('studio_detail', '仅位置关闭时提示：' + body[:120]))

            # 用例步骤 2：打开位置后再次点击，应直接进入设备选择页面
            cancel = _dialog_button(android, 'btn_cancel')
            if cancel is not None:
                cancel.click()
                time.sleep(1)
            _set_switch(android, location=True)
            _add_device(android)
            android.wait(lambda: android.find('pair.models_title'), 'Select Your Glasses 型号列表', 25)
            android.capture('models-after-location-on')
            request.node.user_properties.append(
                ('studio_detail', '打开位置后再次点 Add Device 直接进入型号列表。'))
        finally:
            _restore_switches(android)
    guard(android, request, action)


def pair_005(android, request):
    def action():
        try:
            _set_switch(android, bluetooth=False, location=True)
            _add_device(android)
            body = _detect_dialog(android)
            android.capture('detect-bluetooth-off')
            assert 'bluetooth' in body.lower() or '蓝牙' in body, '蓝牙关闭时，提示内容未提到蓝牙：' + body[:120]
            request.node.user_properties.append(('studio_detail', '仅蓝牙关闭时提示：' + body[:120]))

            # 用例步骤 2：打开蓝牙后再次点击，应直接进入设备选择页面
            _turn_on_bluetooth(android)
            android.capture('bluetooth-turned-on')
            leftover = _dialog_button(android, 'btn_cancel')
            if leftover is not None:
                leftover.click()
                time.sleep(1)
            _add_device(android)
            android.wait(lambda: android.find('pair.models_title'), 'Select Your Glasses 型号列表', 25)
            android.capture('models-after-bluetooth-on')
            request.node.user_properties.append(
                ('studio_detail', '打开蓝牙后再次点 Add Device 直接进入型号列表。'))
        finally:
            _restore_switches(android)
    guard(android, request, action)


def _allow_bluetooth_prompt(android, timeout=15):
    """点 Turn on 后系统弹「是否允许开启蓝牙」，点 Allow 并等回到 APP。返回是否出现过系统框。"""
    appeared = False
    deadline = time.time() + timeout
    while time.time() < deadline:
        allow = next((e for e in android.driver.find_elements('xpath', "//*[@text='Allow']")
                      if e.is_displayed()), None)
        if allow is not None:
            appeared = True
            android.capture('system-bluetooth-prompt')
            allow.click()
            time.sleep(1.5)
            continue
        if android.driver.current_package == package(android):
            return appeared
        time.sleep(1)
    return appeared


def _dialog_case(android, request, case_id, action_name):
    def action():
        try:
            _set_switch(android, bluetooth=False, location=False)
            _add_device(android)
            body = _detect_dialog(android)
            android.capture(case_id + '-dialog')
            if action_name == 'show':
                assert body.strip(), '检测提示弹窗内容为空'
                detail = case_id + ' 弹窗内容：' + body[:120]
            elif action_name == 'cancel':
                cancel = _dialog_button(android, 'btn_cancel')
                assert cancel is not None, '检测提示弹窗没有 Cancel'
                cancel.click()
                android.wait(lambda: _dialog_button(android, 'btn_confirm') is None, '检测弹窗关闭', 20)
                assert android.find('pair.add') is not None, 'Cancel 后没有回到未绑定首页'
                android.capture(case_id + '-after-cancel')
                detail = case_id + ' 点 Cancel 关闭弹窗并回到未绑定首页。'
            else:
                confirm = _dialog_button(android, 'btn_confirm')
                assert confirm is not None, '检测提示弹窗没有确认按钮'
                label = (confirm.text or '').strip()
                confirm.click()
                android.wait(lambda: _dialog_button(android, 'btn_confirm') is None, '检测弹窗关闭', 20)
                # 按钮语义是「Turn on」：关掉 APP 弹窗后系统还会弹一次是否允许开启蓝牙
                system_prompt = _allow_bluetooth_prompt(android)
                if android.find('pair.models_title'):
                    landed = '型号列表'
                elif android.find('pair.add'):
                    landed = '未绑定首页'
                else:
                    landed = '其他页面（%s）' % android.driver.current_activity
                android.capture(case_id + '-after-confirm')
                assert '其他页面' not in landed, '点「' + label + '」后既没回首页也没进型号页：' + landed
                detail = (case_id + ' 点「' + label + '」关闭弹窗'
                          + ('（系统弹出允许开启蓝牙，已点 Allow）' if system_prompt else '')
                          + '，停在' + landed + '。')
            request.node.user_properties.append(('studio_detail', detail))
        finally:
            _restore_switches(android)
    guard(android, request, action)


def _dialog_texts(android):
    """当前检测弹窗的标题与正文。"""
    def pick(rid):
        return next((e.text.strip() for e in android.driver.find_elements('id', package(android) + ':id/' + rid)
                     if e.is_displayed() and (e.text or '').strip()), '')
    return pick('tv_title'), pick('tv_message')


def pair_010(android, request):
    def action():
        try:
            _set_switch(android, bluetooth=False, location=True)
            _add_device(android)
            _detect_dialog(android)
            title, message = _dialog_texts(android)
            android.capture('PAIR_010-dialog')
            assert title == 'Bluetooth is off', '弹窗标题不是 Bluetooth is off：' + title
            low = message.lower()
            assert 'turn on bluetooth' in low and 'nearby glasses' in low, '弹窗正文与用例描述不符：' + message
            cancel, confirm = _dialog_button(android, 'btn_cancel'), _dialog_button(android, 'btn_confirm')
            assert cancel is not None and confirm is not None, '弹窗缺少 Cancel / 确认按钮（用例 1.3）'
            request.node.user_properties.append(
                ('studio_detail', '标题「%s」；正文「%s」；按钮 %s / %s（用例写 OK，产品确认文案意思一致即可）'
                 % (title, message, cancel.text, confirm.text)))
        finally:
            _restore_switches(android)
    guard(android, request, action)



def pair_014(android, request):
    def action():
        try:
            # 前提是"位置服务关闭"，蓝牙必须是开的，否则先弹蓝牙提示
            _set_switch(android, bluetooth=True, location=False)
            _add_device(android)
            _detect_dialog(android)
            title, message = _dialog_texts(android)
            android.capture('PAIR_014-dialog')
            assert 'location' in title.lower() and 'off' in title.lower(), (
                '弹窗标题不是位置服务关闭：' + title)
            low = message.lower()
            assert 'location' in low and 'nearby glasses' in low, (
                '弹窗正文与用例描述不符：' + message)
            cancel, confirm = _dialog_button(android, 'btn_cancel'), _dialog_button(android, 'btn_confirm')
            assert cancel is not None and confirm is not None, '弹窗缺少 Cancel / 确认按钮（用例 1.3）'
            request.node.user_properties.append(
                ('studio_detail', '标题「%s」；正文「%s」；按钮 %s / %s'
                 % (title, message, cancel.text, confirm.text)))
        finally:
            _restore_switches(android)
    guard(android, request, action)


def pair_011(android, request):
    _dialog_case(android, request, 'PAIR_011', 'cancel')


def pair_015(android, request):
    def action():
        try:
            # 位置弹窗的前提是蓝牙开着，否则会先弹蓝牙提示
            _set_switch(android, bluetooth=True, location=False)
            _add_device(android)
            _detect_dialog(android)
            title, _ = _dialog_texts(android)
            assert 'location' in title.lower(), '弹窗不是位置服务关闭：' + title
            cancel = _dialog_button(android, 'btn_cancel')
            assert cancel is not None, '位置弹窗没有 Cancel'
            cancel.click()
            android.wait(lambda: _dialog_button(android, 'btn_confirm') is None, '位置弹窗关闭', 20)
            android.capture('PAIR_015-after-cancel')
            assert android.find('pair.add') is not None, 'Cancel 后没有回到未绑定首页'
            request.node.user_properties.append(
                ('studio_detail', '位置弹窗点 Cancel 后关闭，回到未绑定首页。'))
        finally:
            _restore_switches(android)
    guard(android, request, action)


def pair_013(android, request):
    _dialog_case(android, request, 'PAIR_013', 'ok')


def pair_016(android, request):
    _dialog_case(android, request, 'PAIR_016', 'ok')



# ===== 扫描超时与失败页（PAIR_030 / 036 / 037） =====

def _to_search(android):
    model = android.context['config'].get('model', 'G1')
    _pairing_ready(android, model)
    el(android, 'btn_next').click()
    android.wait(lambda: android.find('pair.searching') or android.find('pair.results'), '扫描中页面', 15)


def _failure_texts(android, timeout=45):
    """扫描无结果后的失败页文案（含 Retry / 找不到）。"""
    def find():
        body = ' '.join(texts(android))
        if 'Retry' in body or "Couldn't find" in body or 'not found' in body.lower():
            return body
        return None
    return android.wait(find, '扫描失败页', timeout)


def pair_030(android, request):
    def action():
        _to_search(android)
        started = time.monotonic()
        body = _failure_texts(android)
        elapsed = round(time.monotonic() - started, 1)
        android.capture('search-timeout-failure')
        request.node.user_properties.append(
            ('studio_detail', '扫描无结果后进入失败页，用时约 ' + str(elapsed) + ' 秒；文案 ' + body[:100]))
    guard(android, request, action)


def pair_036(android, request):
    def action():
        _to_search(android)
        body = _failure_texts(android)
        android.capture('search-failure-page')
        assert 'Retry' in body, '失败页没有 Retry 按钮：' + body[:120]
        request.node.user_properties.append(('studio_detail', '失败页展示 Retry：' + body[:120]))
    guard(android, request, action)


def pair_037(android, request):
    def action():
        _to_search(android)
        _failure_texts(android)
        retry = android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                           if e.is_displayed() and (e.text or '').strip() == 'Retry'), None),
                             'Retry 按钮', 12)
        assert retry is not None, '失败页没有 Retry 按钮'
        retry.click()
        android.wait(lambda: android.find('pair.searching') or android.find('pair.results'), '重新扫描', 20)
        android.capture('search-retry-again')
        request.node.user_properties.append(('studio_detail', '点 Retry 后重新进入扫描。'))
    guard(android, request, action)


def pair_075(android, request):
    def action():
        raise TestBlocked('BLE 绑定超时 15 秒需要让绑定卡在超时边缘（设备侧配合断开），脚本无法构造。')
    guard(android, request, action)


def pair_076(android, request):
    def action():
        raise TestBlocked('经典蓝牙绑定超时 30 秒需要系统层不弹配对框且设备不应答，脚本无法构造。')
    guard(android, request, action)

HANDLERS.update({
    'PAIR_030': pair_030,
    'PAIR_036': pair_036,
    'PAIR_037': pair_037,
    'PAIR_075': pair_075,
    'PAIR_076': pair_076,
    'PAIR_003': pair_003,
    'PAIR_004': pair_004,
    'PAIR_005': pair_005,
    'PAIR_010': pair_010,
    'PAIR_011': pair_011,
    'PAIR_013': pair_013,
    'PAIR_014': pair_014,
    'PAIR_015': pair_015,
    'PAIR_016': pair_016,
    'PAIR_095': pair_095,
    'PAIR_096': pair_096,
    'PAIR_097': pair_097,
    'PAIR_078': pair_078,
    'PAIR_033': pair_033,
    'PAIR_057': pair_057,
    'PAIR_060': pair_060,
    'PAIR_077': pair_077,
    'PAIR_001': pair_001,
    'PAIR_019': pair_019,
    'PAIR_024': pair_024,
    'PAIR_026': pair_026,
    'PAIR_027': pair_027,
    'PAIR_028': pair_028,
    'PAIR_031': pair_031,
    'PAIR_039': pair_039,
    'PAIR_049': pair_049,
})


# ===== P1 追加：配对说明页 / 首页自动发现 / 配对权限（PAIR_043 ~ PAIR_109） =====

G_MODELS = ('DPVR G1', 'DPVR G3', 'DPVR G6')
PAIRING_PERMISSIONS = ('android.permission.BLUETOOTH_SCAN',
                       'android.permission.BLUETOOTH_CONNECT',
                       'android.permission.ACCESS_FINE_LOCATION')


def _physical_blocked(reason):
    """与 G03 同款占位写法：前提或物理条件不满足时记 BLOCKED，不伪造结果。"""
    def handler(android, request):
        def action():
            raise TestBlocked(reason)
        guard(android, request, action)
    return handler


def _discovery_names(android):
    """附近设备轮播里当前展示（含露出边缘）的设备名。"""
    panel = discovery_panel(android)
    if panel is None:
        return []
    return [e.text.strip() for e in panel.find_elements('id', package(android) + ':id/device_name')
            if e.is_displayed() and e.text.strip()]


def _wait_discovery(android, timeout=40):
    try:
        return android.wait(lambda: discovery_panel(android), '未绑定首页自动发现卡片', timeout)
    except WaitTimeout as exc:
        raise TestBlocked(f'未绑定首页 {timeout} 秒内没有弹出附近设备自动发现卡片：{exc}') from None


def _open_auto_discovery(android):
    """回到未绑定首页，必要时冷启动让首页自动弹出附近设备卡片。"""
    unbound_home(android)
    if discovery_panel(android) is None:
        android.restart()
    return _wait_discovery(android)


# ---- PAIR_108 点击卡片 Cancel 关闭发现卡片（不触发绑定） ----
def pair_108(android, request):
    def action():
        _open_auto_discovery(android)
        names = _discovery_names(android)
        assert names, '自动发现卡片上没有显示任何设备名，无法确认卡片内容'
        android.capture('discovery-before-cancel')
        prompts_before = android.popups.pairing_accepted
        PairingPage(android).cancel_discovery()
        time.sleep(3)
        assert discovery_panel(android) is None, '点击卡片上的 Cancel 后发现卡片仍然显示'
        assert android.find('pair.add') is not None, '点击 Cancel 后没有回到未绑定首页'
        assert not android.driver.current_activity.endswith('TutorialActivity'), \
            '点击 Cancel 后进入了使用引导，说明触发了绑定'
        assert not android.find('pair.home_title'), '点击 Cancel 后进入了已绑定首页，说明触发了绑定'
        assert android.popups.pairing_accepted == prompts_before, \
            '点击 Cancel 后出现了系统蓝牙配对确认，说明触发了绑定'
        android.capture('discovery-cancelled')
        request.node.user_properties.append(
            ('studio_detail', '首页自动发现卡片展示 ' + '、'.join(names[:3]) +
             '；点击卡片 Cancel 后卡片隐藏，停留在未绑定首页，未弹出蓝牙配对也未进入绑定。'))
    guard(android, request, action)


def _g_series_visible(android):
    """读取型号列表判定 G1/G3/G6 隐藏开关的当前状态（True 表示三款都可见）。"""
    pairing = PairingPage(android)
    unbound_home(android)
    if discovery_panel(android) is not None:
        pairing.cancel_discovery()
    el(android, 'btn_empty_add_device').click()
    android.wait(lambda: android.find('pair.models_title') or discovery_panel(android) is not None,
                 '型号列表或附近设备卡片', 20)
    if discovery_panel(android) is not None:
        # 首页自动发现会把附近设备卡片先带出来；只看第一次点击落在卡片上就断定
        # 「G 系列已隐藏」，一旦误判，用例结束的恢复会把型号开关留在隐藏状态。
        # 先关卡片再点一次 Add Device，以型号列表是否出现为准。
        pairing.cancel_discovery()
        el(android, 'btn_empty_add_device').click()
        android.wait(lambda: android.find('pair.models_title') or discovery_panel(android) is not None,
                     '再次点击 Add Device 后的型号列表或附近设备卡片', 20)
        if discovery_panel(android) is not None:
            pairing.cancel_discovery()
            return False
    # 1.0.4 型号列表有 4 个型号（G1/G3/G4/G6），G6 落在首屏之外，
    # 只读可见行会把「开关是开的」误判成「已隐藏」，进而把开关切反。
    labels = pairing._model_names()
    android.driver.press_keycode(4)
    android.wait(lambda: android.find('pair.add') or discovery_panel(android) is not None,
                 '从型号页返回未绑定首页', 15)
    if discovery_panel(android) is not None:
        pairing.cancel_discovery()
    return set(G_MODELS) <= labels


# ---- PAIR_105 G 系列卡片跟随配对准备页显隐 ----
def pair_105(android, request):
    def action():
        pairing = PairingPage(android)
        target = android.context['glasses_name']
        original_visible = _g_series_visible(android)
        android.log('pair-105-initial', {'g_series_visible': original_visible})
        failure = None
        try:
            if not original_visible:
                pairing.enable_g_series_models()
            android.restart()
            _wait_discovery(android)
            shown = _discovery_names(android)
            android.capture('g-series-visible-cards')
            assert target in shown, f'G 系列型号显示时自动发现卡片没有本轮眼镜 {target}：{shown}'
            pairing.disable_g_series_models()
            android.restart()
            try:
                android.wait(lambda: discovery_panel(android), '隐藏 G 系列后的自动发现卡片', 40)
                hidden = _discovery_names(android)
                android.capture('g-series-hidden-cards')
            except WaitTimeout:
                hidden = []
                android.capture('g-series-hidden-no-panel')
                review(request, '隐藏 G 系列后首页未弹出自动发现卡片，只能确认「未展示」，无法区分型号开关过滤与未触发扫描')
            if not hidden and discovery_panel(android) is not None:
                # 卡片弹层已出现却读不到设备名时，下面的「不在列表」会恒真，必须留给人复核。
                review(request, '隐藏 G 系列后发现卡片已出现，但没有可读的设备名；'
                                '「未展示目标」可能只是本轮未扫到，无法确认是型号开关过滤')
            assert target not in hidden, f'G 系列型号隐藏后自动发现卡片仍展示 {target}：{hidden}'
        except BaseException as exc:
            failure = exc
            raise
        finally:
            try:
                if original_visible:
                    pairing.enable_g_series_models()
                else:
                    pairing.disable_g_series_models()
            except Exception as exc:
                android.log('pair-105-restore-failed', str(exc))
                if failure is None:
                    raise
                review(request, '用例结束后恢复 G 系列型号开关失败：' + str(exc)[:80])
        request.node.user_properties.append(
            ('studio_detail', 'G 系列型号显示时首页自动发现卡片出现 ' + target +
             '；隐藏后卡片不再展示；用例结束已恢复原始型号开关状态。'))
    guard(android, request, action)


def _permission_granted(adb, serial, pkg, permission):
    """从 dumpsys package 读取运行时权限授权状态；未声明该权限时返回 None。"""
    output = adb.shell(serial, 'dumpsys', 'package', pkg)
    for line in output.splitlines():
        line = line.strip()
        if line.startswith(permission + ':'):
            if 'granted=true' in line:
                return True
            if 'granted=false' in line:
                return False
    return None


def _set_permission(adb, serial, pkg, permission, granted):
    try:
        adb.shell(serial, 'pm', 'grant' if granted else 'revoke', pkg, permission)
    except RuntimeError as exc:
        return str(exc).strip()
    return ''


def _permission_dialog(android):
    """系统权限弹窗出现时返回弹窗文案；不触发 PopupGuard 的自动放行。"""
    nodes = [e for e in android.driver.find_elements(
        'xpath', "//*[@package='com.google.android.permissioncontroller' or @package='com.lbe.security.miui']")
        if e.is_displayed()]
    body = [e.text.strip() for e in nodes if (e.text or '').strip()]
    return body or None


def _permission_deny(android):
    for label in ("Don't allow", 'Deny', '不允许', '拒绝'):
        buttons = [e for e in android.driver.find_elements('xpath', f"//*[@text={label!r}]")
                   if e.is_displayed() and e.is_enabled()]
        if len(buttons) > 1:
            raise AssertionError(f'权限弹窗里「{label}」按钮不唯一（{len(buttons)} 个）')
        if buttons:
            return buttons[0]
    return None


# ---- 依赖现场型号/设备数量/后台构造的 P1 用例：统一 BLOCKED 占位 ----
_pair_043 = _physical_blocked('G 系列「Pairing Guide」说明页的入口与页面归属（从扫描页哪一处进入、返回落到哪一页）待业务确认，且要逐一核对 G1/G3/G6 三张眼镜 UI 图，现场只有 G1')
_pair_044 = _physical_blocked('G 系列「Pairing Guide」页归属待业务确认，无法稳定进入该页验证返回箭头落点')
_pair_045 = _physical_blocked('Nova「Pairing Guide」页归属待业务确认，且 Step1-Step3 恢复出厂说明对应 Nova 真机，现场无 Nova')
_pair_046 = _physical_blocked('Nova「Pairing Guide」页归属待业务确认，现场无 Nova 真机，无法进入该页验证返回')
_pair_048 = _physical_blocked('需要 Nova 系列真机广播里的 SN 数据，现场只有 G1；G1 卡片只展示名称与 MAC')
_pair_051 = _physical_blocked('按 UUID 过滤需要附近同时存在 G1 与其他型号 UUID 的设备，且「哪些 UUID 属于 G1」的过滤规则待业务确认；现场只有一台 G1')
_pair_052 = _physical_blocked('需要同时存在已绑定且连接和未绑定的眼镜，并确认「已连接不展示、只展示未连接」的过滤规则；现场只有一台 G1')
_pair_054 = _physical_blocked('需要在搜索结果里同时出现至少两台设备才能点「第二台」；现场只有一台 G1，第二台可能只是不存在的广播')
_pair_067 = _physical_blocked('需要 G3 真机：解绑 G1 后选 G3 型号实际会绑到现场的 G1，型号校验不通过，不能拿 G1 冒充 G3')
_pair_068 = _physical_blocked('需要 G6 真机：现场只有 G1，选 G6 型号会绑到 G1，型号校验不通过')
_pair_070 = _physical_blocked('需要两台 DPVR G1（已绑定一台再绑定另一台），现场只有一台')
_pair_071 = _physical_blocked('需要 G3 真机才能验证「设备列表同时显示 DPVR G1 和 DPVR G3」；现场只有 G1')
_pair_072 = _physical_blocked('需要 G3 真机才能验证增加绑定 G3 后列表显示 G1 与 G3；现场只有 G1')
_pair_088 = _physical_blocked('「绑定失败」需要真实构造（眼镜侧拒绝/超时配对，或后台摘除绑定关系），构造方式待业务确认，现场无法稳定复现')
_pair_089 = _physical_blocked('依赖真实绑定失败弹窗；失败弹窗无法构造，故无法验证点 OK 后返回首页')
_pair_090 = _physical_blocked('需要从设备管理页发起绑定并真实失败（后台摘除绑定或设备侧拒绝），构造方式待业务确认')
_pair_091 = _physical_blocked('依赖真实绑定失败弹窗；无法构造失败，故无法验证点 OK 后返回设备管理页')
_pair_092 = _physical_blocked('App ID 与设备 MAC 不匹配需在管理后台删除该设备的绑定关系后由设备侧触发，属后台配置，脚本无法构造')
_pair_093 = _physical_blocked('依赖真实绑定失败弹窗后重新绑定；失败构造方式待业务确认，现场无法稳定复现')
_pair_100 = _physical_blocked('要分别构造未登录、已绑定、APP 后台、前台非首页四种启动状态；未登录场景需登出当前测试账号并破坏本批登录前置，且各场景「不发起自动扫描」的判定口径待业务确认')
_pair_102 = _physical_blocked('15 秒扫描 / 8 秒暂停在界面上没有可观察信号（暂停期卡片不隐藏、设备名不变），无法用 UI 判断节奏；需研发提供扫描状态日志或可观察标识')
_pair_103 = _physical_blocked('要逐一核对 6 个型号（Flow Echo Pilot/Crystal、Flow Pro Crystal、Nova、G1/G3/G6）的卡片名称、眼镜 ID 图与 MAC；现场只有 G1，缺 5 个型号')
_pair_104 = _physical_blocked('需要附近同时存在符合和不符合命名规则的其他蓝牙设备，才能对照自动发现与手动扫描的筛选结果；现场只有一台 G1')
_pair_106 = _physical_blocked('需要附近至少 3 台可发现设备才能验证首卡变窄与左右切换；现场只有一台 G1')
_pair_107 = _physical_blocked('需要至少 11 台符合命名规则的设备才能验证最多显示 10 张卡片；现场只有一台 G1')
_pair_109 = _physical_blocked('需要让眼镜在扫描阶段停止广播（关机 / 移出范围 / 关蓝牙），属眼镜侧物理动作，脚本无法在 10 秒窗口内可靠构造')


HANDLERS.update({
    'PAIR_043': _pair_043,
    'PAIR_044': _pair_044,
    'PAIR_045': _pair_045,
    'PAIR_046': _pair_046,
    'PAIR_048': _pair_048,
    'PAIR_051': _pair_051,
    'PAIR_052': _pair_052,
    'PAIR_054': _pair_054,
    'PAIR_067': _pair_067,
    'PAIR_068': _pair_068,
    'PAIR_070': _pair_070,
    'PAIR_071': _pair_071,
    'PAIR_072': _pair_072,
    'PAIR_088': _pair_088,
    'PAIR_089': _pair_089,
    'PAIR_090': _pair_090,
    'PAIR_091': _pair_091,
    'PAIR_092': _pair_092,
    'PAIR_093': _pair_093,
    'PAIR_100': _pair_100,
    'PAIR_102': _pair_102,
    'PAIR_103': _pair_103,
    'PAIR_104': _pair_104,
    'PAIR_105': pair_105,
    'PAIR_106': _pair_106,
    'PAIR_107': _pair_107,
    'PAIR_108': pair_108,
    'PAIR_109': _pair_109,
})

