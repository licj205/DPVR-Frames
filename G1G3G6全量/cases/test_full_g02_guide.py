"""G02_使用引导 —— 全量 P0 用例。

覆盖：引导入口自动跳转、Begin 开始引导、左右滑动翻页、Skip 弹窗 Cancel/Skip、
Done 结束引导。页面结构沿用冒烟套件已验证的 GuidePage/PairingPage。
"""
import re
import time

import pytest

from studio.errors import TestBlocked, WaitTimeout
from studio.guide import GuidePage
from studio.home_device import HomeDevicePage
from studio.pairing import PairingPage

from _common import guard, param_id


def _package(android):
    return android.context['config']['package']


def _in_guide(android):
    """当前是否停留在使用引导页内（Begin 之后的翻页区）。"""
    return (android.driver.current_activity
            == android.context['config']['pairing']['tutorial_activity'])


def page_number(android):
    """读取「3 / 7」页码；读不到或元素不唯一时返回 None。"""
    labels = android.driver.find_elements('id', _package(android) + ':id/tvPageCount')
    values = [re.fullmatch(r'\s*(\d+)\s*/\s*(\d+)\s*', label.text)
              for label in labels if label.is_displayed()]
    matches = [match for match in values if match]
    if len(matches) == 1:
        return tuple(map(int, matches[0].groups()))
    return None


def _enter_tutorial(android):
    """确保停在引导入口页（带 Begin 的那一页）。"""
    pairing = PairingPage(android)
    android.ensure_foreground()
    # 先让公共弹窗处理器关掉 APP 更新、固件更新、系统蓝牙确认等非测试弹窗，
    # 再做页面判断；否则弹窗盖住引导页时 on_tutorial() 会误判。
    android.settle()
    if pairing.on_tutorial():
        return pairing
    if _in_guide(android) and android.find('pair.skip'):
        # 已经进入翻页区，退回入口页需要重新配对，这里直接重建前置。
        pass
    pairing.options['skip_tutorial'] = False
    pairing.require_model_list = True
    pairing.run()
    try:
        # 绑定完成后的系统蓝牙确认框可能晚于 observe_late_pairing 的观察窗口出现，
        # 弹框盖住引导页时单次快照会误判；等待期间由 wait 顺带确认该弹框。
        android.wait(pairing.on_tutorial, '重新绑定后回到使用引导入口页',
                     pairing.options['late_popup_timeout'])
    except WaitTimeout:
        raise AssertionError('重新绑定后未进入使用引导入口页。') from None
    return pairing


def enter_guide(android):
    """确保停在引导第 1 页（Begin 之后）。"""
    pairing = _enter_tutorial(android)
    android.settle()
    if android.find('pair.tutorial_begin'):
        android.click('pair.tutorial_begin')
        android.wait(lambda: not android.find('pair.tutorial_begin') and android.find('pair.skip'),
                     '进入引导第一页', 12)
    elif not _in_guide(android):
        raise AssertionError('未处于使用引导页。')
    android.capture('guide-page-1')
    return pairing


def _swipe(android, direction):
    size = android.driver.get_window_size()
    y = int(size['height'] * .62)
    if direction == 'left':
        start, end = int(size['width'] * .85), int(size['width'] * .12)
    else:
        start, end = int(size['width'] * .12), int(size['width'] * .85)
    android.driver.swipe(start, y, end, y, 450)
    android.log('guide-swipe', direction)


def _swipe_to(android, target, timeout=15):
    """向左滑动直到页码到达 target。"""
    def reached():
        current = page_number(android)
        return current if current and current[0] >= target else None
    if reached():
        return
    _swipe(android, 'left')
    android.wait(reached, f'引导翻页到第 {target} 页', timeout)


def open_skip_dialog(android):
    """点击 Skip 唤出确认弹窗，返回 (标题元素, 取消按钮, 确认按钮)。"""
    android.click('pair.skip')
    android.element('pair.skip_title', 12)
    package = _package(android)
    cancel = next((e for e in android.driver.find_elements('xpath',
                    "//*[@package='%s' and @text='Cancel']" % package) if e.is_displayed()), None)
    if cancel is None:
        cancel = next((e for e in android.driver.find_elements('id', package + ':id/tv_cancel')
                       if e.is_displayed()), None)
    android.capture('guide-skip-dialog')
    return cancel


# ---- UG_001 配对成功后自动进入使用引导页 ----
def ug_001(android, request):
    def action():
        pairing = PairingPage(android)
        pairing.options['skip_tutorial'] = False
        pairing.require_model_list = True
        android.ensure_foreground()
        pairing.run()
        try:
            # 同上：延迟出现的系统蓝牙确认框会遮住引导页，等待期间由 wait 顺带确认。
            android.wait(pairing.on_tutorial, '配对成功后进入使用引导入口页',
                         pairing.options['late_popup_timeout'])
        except WaitTimeout:
            raise AssertionError(
                '配对成功后未跳转使用引导页，当前 Activity：%s'
                % android.driver.current_activity) from None
        android.capture('guide-auto-entry')
    guard(android, request, action)


# ---- UG_002 点击 Begin 开始新手引导 ----
def ug_002(android, request):
    def action():
        pairing = _enter_tutorial(android)
        android.click('pair.tutorial_begin')
        android.wait(lambda: not android.find('pair.tutorial_begin') and android.find('pair.skip'),
                     '进入引导第一页', 12)
        number = android.wait(lambda: page_number(android), '引导页码', 10)
        assert number[0] == 1, f'点击 Begin 后应停在第 1 页，实际 {number}。'
        body = [t for t in android.driver.find_elements('xpath', '//*[@text]')
                if t.is_displayed() and len(t.text.strip()) > 3]
        assert body, '引导第一页没有显示任何引导内容。'
        android.capture('guide-begin-first-page')
        android.log('guide-begin', {'page': number, 'texts': len(body)})
    guard(android, request, action)


# ---- UG_006 左滑切换下一页 ----
def ug_006(android, request):
    def action():
        enter_guide(android)
        before = page_number(android)
        assert before, '未读取到引导页码。'
        if before[0] >= before[1]:
            raise TestBlocked('引导只有一页，无法验证左滑翻页。')
        _swipe(android, 'left')
        after = android.wait(lambda: (lambda n: n if n and n[0] > before[0] else None)(page_number(android)),
                             '左滑后页码前进', 15)
        android.capture('guide-swipe-left')
        android.log('guide-swipe-left', {'before': before, 'after': after})
        body = [t for t in android.driver.find_elements('xpath', '//*[@text]')
                if t.is_displayed() and len(t.text.strip()) > 3]
        assert body, '左滑后的引导页没有显示内容。'
    guard(android, request, action)


# ---- UG_007 右滑切换上一页 ----
def ug_007(android, request):
    def action():
        enter_guide(android)
        _swipe_to(android, 2)
        before = page_number(android)
        assert before and before[0] >= 2, f'未能进入第二页，当前 {before}。'
        _swipe(android, 'right')
        after = android.wait(lambda: (lambda n: n if n and n[0] < before[0] else None)(page_number(android)),
                             '右滑后页码后退', 15)
        android.capture('guide-swipe-right')
        android.log('guide-swipe-right', {'before': before, 'after': after})
        assert after[0] == before[0] - 1, f'右滑应回到上一页，实际 {before} → {after}。'
    guard(android, request, action)


# ---- UG_017 点击 Cancel 关闭 Skip 弹窗 ----
def ug_017(android, request):
    def action():
        enter_guide(android)
        _swipe_to(android, 2)
        before = page_number(android)
        cancel = open_skip_dialog(android)
        assert cancel is not None, 'Skip 确认弹窗未找到 Cancel 按钮。'
        cancel.click()
        android.wait(lambda: android.find('pair.skip_title') is None, 'Skip 弹窗关闭', 10)
        after = page_number(android)
        assert _in_guide(android), 'Cancel 后离开了引导页。'
        assert after == before, f'Cancel 后引导页未停留在原页：{before} → {after}。'
        android.capture('guide-skip-cancelled')
        android.log('guide-skip-cancel', {'page': after})
    guard(android, request, action)


# ---- UG_018 点击 Skip 跳过引导 ----
def ug_018(android, request):
    def action():
        enter_guide(android)
        open_skip_dialog(android)
        android.click('pair.skip_confirm')
        for _ in range(2):
            if android.find('pair.skip_title') is None:
                break
            android.click('pair.skip_confirm')
        assert android.find('pair.skip_title') is None, 'Skip 确认弹窗未关闭。'
        pairing = PairingPage(android)
        pairing.options['skip_tutorial'] = True
        home = android.wait(pairing.on_target_home, '跳过引导后进入 APP 首页', 30)
        assert home, '点击 Skip 后未进入 APP 首页。'
        android.capture('guide-skipped-home')
    guard(android, request, action)


# ---- UG_024 点击 Done 结束引导 ----
def ug_024(android, request):
    def action():
        GuidePage(android).done_to_home()
        pairing = PairingPage(android)
        assert pairing.on_target_home(), '点击 Done 后未进入 APP 首页。'
        HomeDevicePage(android).home()
        android.capture('guide-done-home')
    guard(android, request, action)


GUIDE_PAGES = 13


def guide_body(android):
    return [t for t in android.driver.find_elements('xpath', '//*[@text]')
            if t.is_displayed() and (t.text or '').strip()]


def page_content(android):
    """当前引导页的正文文案（排除页码和 Skip 之类控件）。"""
    skip = {'Skip', 'Begin', 'Done'}
    values = []
    for e in guide_body(android):
        text = e.text.strip()
        if not text or text in skip:
            continue
        if re.fullmatch(r'\d+\s*/\s*\d+', text):
            continue
        values.append(text)
    return values


def go_to_page(android, target, limit=20):
    """从当前页滑到指定页。"""
    for _ in range(limit):
        current = page_number(android)
        if not current:
            break
        if current[0] == target:
            return current
        _swipe(android, 'left' if current[0] < target else 'right')
        time.sleep(1)
    current = page_number(android)
    assert current and current[0] == target, f'未能滑到第 {target} 页，当前 {current}。'
    return current


def skip_and_confirm(android):
    open_skip_dialog(android)
    android.click('pair.skip_confirm')
    for _ in range(2):
        if android.find('pair.skip_title') is None:
            break
        android.click('pair.skip_confirm')
    assert android.find('pair.skip_title') is None, 'Skip 确认弹窗未关闭。'
    pairing = PairingPage(android)
    pairing.options['skip_tutorial'] = True
    return android.wait(pairing.on_target_home, '跳过引导后进入 APP 首页', 30)


# ---- UG_003 引导页面数量验证 ----
def ug_003(android, request):
    def action():
        enter_guide(android)
        number = page_number(android)
        assert number, '未读取到引导页码。'
        assert number[1] == GUIDE_PAGES, f'引导页总数应为 {GUIDE_PAGES}，实际 {number[1]}。'
        last = go_to_page(android, GUIDE_PAGES)
        assert last[1] == GUIDE_PAGES, f'最后一页页码异常：{last}'
        android.capture('guide-last-page-count')
        request.node.user_properties.append(
            ('studio_detail', f'引导共 {number[1]} 页，滑到最后一页显示 {last[0]}/{last[1]}。'))
    guard(android, request, action)


# ---- UG_004 引导页面UI效果验证 ----
def ug_004(android, request):
    def action():
        enter_guide(android)
        total = 1
        checked = []
        for index in range(1, GUIDE_PAGES + 1):
            current = go_to_page(android, index)
            total = current[1]
            content = page_content(android)
            images = [e for e in android.driver.find_elements('class name', 'android.widget.ImageView')
                      if e.is_displayed() and e.rect['width'] > 0 and e.rect['height'] > 0]
            assert content, f'第 {index} 页没有任何引导文案。'
            assert images, f'第 {index} 页没有显示引导配图。'
            checked.append(index)
            if index in (1, GUIDE_PAGES):
                android.capture(f'guide-page-{index}')
        request.node.user_properties.append(
            ('studio_detail', f'逐页检查 {checked} 共 {len(checked)} 页，均有文案与配图，无空白页。'))
    guard(android, request, action)


# ---- UG_005 引导页面文案验证 ----
def ug_005(android, request):
    def action():
        enter_guide(android)
        problems = []
        collected = []
        for index in range(1, GUIDE_PAGES + 1):
            go_to_page(android, index)
            content = page_content(android)
            if not content:
                problems.append(f'第 {index} 页无文案')
                continue
            for text in content:
                collected.append(text)
                if '\ufffd' in text or '???' in text:
                    problems.append(f'第 {index} 页出现乱码：{text[:30]}')
                if len(text.strip()) < 2:
                    problems.append(f'第 {index} 页文案过短：{text!r}')
        assert not problems, '引导文案存在问题：' + '；'.join(problems[:5])
        assert len(collected) >= GUIDE_PAGES, f'引导文案条数异常：{len(collected)}'
        request.node.user_properties.append(
            ('studio_detail', f'13 页引导文案共 {len(collected)} 条，未发现乱码或空文案。'))
    guard(android, request, action)


# ---- UG_010 点击 Skip 弹出弹窗 ----
def ug_010(android, request):
    def action():
        enter_guide(android)
        cancel = open_skip_dialog(android)
        title = android.find('pair.skip_title')
        assert title is not None, '点击 Skip 后未弹出确认弹窗。'
        buttons = [(e.text or '').strip() for e in android.driver.find_elements(
            'id', _package(android) + ':id/tv_confirm') if e.is_displayed()]
        cancels = [(e.text or '').strip() for e in android.driver.find_elements(
            'id', _package(android) + ':id/tv_cancel') if e.is_displayed()]
        assert buttons, 'Skip 弹窗缺少确认按钮。'
        assert cancels, 'Skip 弹窗缺少 Cancel 按钮。'
        assert cancel is not None, 'Skip 弹窗缺少取消入口。'
        request.node.user_properties.append(
            ('studio_detail', f'Skip 弹窗标题「{title.text.strip()}」，按钮 {cancels + buttons}。'))
        cancel.click()
    guard(android, request, action)


# ---- UG_011 指示器随页面切换更新 ----
def ug_011(android, request):
    def action():
        enter_guide(android)
        seen = []
        for target in (1, 2, 3, 2):
            current = go_to_page(android, target)
            seen.append(current)
            assert current[0] == target, f'页码指示未跟随切换：期望 {target}，实际 {current}。'
        assert seen[3][0] == 2, f'返回上一页后页码未回退：{seen}'
        android.capture('guide-indicator')
        request.node.user_properties.append(
            ('studio_detail', f'页码指示变化 {" → ".join(str(s[0]) for s in seen)}，与滑动方向一致。'))
    guard(android, request, action)


# ---- UG_012 当前页面指示器高亮 ----
def ug_012(android, request):
    """页码文字本身就是指示器：高亮页 = 当前页码，切页后跟着变。"""
    def action():
        enter_guide(android)
        first = page_number(android)
        assert first and first[0] == 1, f'进入引导后页码不是 1：{first}'
        labels = [e for e in android.driver.find_elements('id', _package(android) + ':id/tvPageCount')
                  if e.is_displayed()]
        assert len(labels) == 1, f'页码指示器应唯一，实际 {len(labels)} 个。'
        second = go_to_page(android, 2)
        assert second[0] == 2, f'切到第二页后页码未更新：{second}'
        third = go_to_page(android, 3)
        assert third[0] == 3, f'切到第三页后页码未更新：{third}'
        back = go_to_page(android, 2)
        assert back[0] == 2, f'返回第二页后页码未更新：{back}'
        android.capture('guide-current-indicator')
        request.node.user_properties.append(
            ('studio_detail', f'页码指示器唯一且随页面更新：1 → 2 → 3 → 2（共 {first[1]} 页）。'))
    guard(android, request, action)


def _skip_at_page(android, page, label):
    enter_guide(android)
    go_to_page(android, page)
    assert skip_and_confirm(android), f'{label} 点 Skip 并确认后未进入 APP 首页。'
    android.capture(f'skip-at-{label}')


# ---- UG_019 引导佩戴页跳过 ----
def ug_019(android, request):
    guard(android, request, lambda: _skip_at_page(android, 2, 'wear'))


# ---- UG_020 引导拍照页跳过 ----
def ug_020(android, request):
    guard(android, request, lambda: _skip_at_page(android, 3, 'photo'))


# ---- UG_021 引导最后一页跳过 ----
def ug_021(android, request):
    guard(android, request, lambda: _skip_at_page(android, GUIDE_PAGES, 'last'))


# ---- UG_023 引导首页跳过 ----
def ug_023(android, request):
    guard(android, request, lambda: _skip_at_page(android, 1, 'first'))


# ---- UG_025 多次滑动 Done 正常显示 ----
def ug_025(android, request):
    def action():
        enter_guide(android)
        last = go_to_page(android, GUIDE_PAGES)
        done_visible = lambda: next((e for e in android.driver.find_elements(
            'xpath', "//*[@package='%s' and @text='Done']" % _package(android)) if e.is_displayed()), None)
        assert done_visible() is not None, '最后一页未显示 Done 按钮。'
        # 回退一页：Done 应消失
        _swipe(android, 'right')
        prev = android.wait(lambda: (lambda n: n if n and n[0] < last[0] else None)(page_number(android)),
                            '回退到上一页', 15)
        assert done_visible() is None, '回到上一页后 Done 按钮仍然显示。'
        # 再前进回最后一页：Done 应重新出现
        _swipe(android, 'left')
        android.wait(done_visible, '再次前进后 Done 重新显示', 15)
        android.capture('guide-done-again')
        assert prev[0] == GUIDE_PAGES - 1, f'回退页码异常：{prev}'
        request.node.user_properties.append(
            ('studio_detail', '最后一页显示 Done；回退一页 Done 消失；再前进 Done 重新显示。'))
    guard(android, request, action)


# ---- UG_026 / 027 / 028 G1 / G3 / G6 引导 UI 图检查 ----
def _ui_image_check(android, request, model):
    context = request.getfixturevalue('context')
    name = (context.get('glasses_name') or '').upper()
    if not name.startswith('DPVR ' + model):
        raise TestBlocked(
            f'现场眼镜是 {context.get("glasses_name")}，不是 {model}；引导配图按型号区分，需要对应真机。')
    enter_guide(android)
    checked = 0
    for index in range(1, GUIDE_PAGES + 1):
        go_to_page(android, index)
        images = [e for e in android.driver.find_elements('class name', 'android.widget.ImageView')
                  if e.is_displayed() and e.rect['width'] > 40 and e.rect['height'] > 40]
        assert images, f'{model} 引导第 {index} 页没有显示眼镜 UI 图。'
        checked += 1
    android.capture(f'guide-ui-{model.lower()}')
    request.node.user_properties.append(
        ('studio_detail', f'{model} 引导 {checked} 页均显示眼镜 UI 图。'))


def ug_026(android, request):
    guard(android, request, lambda: _ui_image_check(android, request, 'G1'))


def ug_027(android, request):
    guard(android, request, lambda: _ui_image_check(android, request, 'G3'))


def ug_028(android, request):
    guard(android, request, lambda: _ui_image_check(android, request, 'G6'))


HANDLERS = {
    'UG_001': ug_001,
    'UG_002': ug_002,
    'UG_006': ug_006,
    'UG_007': ug_007,
    'UG_017': ug_017,
    'UG_018': ug_018,
    'UG_024': ug_024,
    'UG_003': ug_003, 'UG_004': ug_004, 'UG_005': ug_005, 'UG_010': ug_010,
    'UG_011': ug_011, 'UG_012': ug_012, 'UG_019': ug_019, 'UG_020': ug_020,
    'UG_021': ug_021, 'UG_023': ug_023, 'UG_025': ug_025,
    'UG_026': ug_026, 'UG_027': ug_027, 'UG_028': ug_028,
}


def pytest_generate_tests(metafunc):
    """用例 id 在收集阶段才展开，文件末尾追加的 HANDLERS 也能被收集。"""
    if 'case_id' not in metafunc.fixturenames:
        return
    ids = list(HANDLERS)
    metafunc.parametrize('case_id', ids, ids=[param_id(k) for k in ids])
def test_case(android, request, case_id):
    HANDLERS[case_id](android, request)
