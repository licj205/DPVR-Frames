# -*- coding: utf-8 -*-
"""G06_AI对话记录&设置 —— 全量 P0 用例。

入口（业务方截图确认）：
  - AI 对话记录页：底部导航第 2 个 tab（图标 AI），标题 Voice Assistant，
    右上角齿轮进入 AI 设置；
  - AI 设置入口：首页「语音助手」功能卡片（新版 UI：Voice Assistant）。

设置页关键控件：voice_wakeup_switch（语音唤醒开关）、tv_speaker（当前音色）。
"""
import datetime
import os
import re
import time
from io import BytesIO

import pytest
from PIL import Image

from studio.devices import Adb
from studio.errors import TestBlocked, WaitTimeout
from studio.home_device import HomeDevicePage
from studio.settings import SettingsPage

from cases.frame_full._common import guard, param_id, review, texts, visible


def package(android):
    return android.context['config']['package']


def open_ai_chat(android):
    """进入 AI 对话记录页（底部 AI tab）。"""
    HomeDevicePage(android).home()
    icons = [e for e in android.driver.find_elements('id', package(android) + ':id/tabIcon')
             if e.is_displayed()]
    if len(icons) < 2:
        raise TestBlocked('底部导航入口不足，无法进入 AI 对话记录页。')
    icons[1].click()
    HomeDevicePage(android).text('Voice Assistant', 20)
    android.capture('ai-chat-page')
    return android


def open_ai_settings_from_chat(android):
    """从 AI 对话记录页右上角设置按钮（iv_setting）进入 DP AI Settings。"""
    open_ai_chat(android)
    gear = android.wait(lambda: next((e for e in android.driver.find_elements(
        'id', package(android) + ':id/iv_setting') if e.is_displayed()), None),
        'AI 对话页右上角设置按钮', 12)
    gear.click()
    HomeDevicePage(android).text('DP AI Settings', 15)
    android.capture('ai-settings-from-chat')
    return SettingsPage(android)
# ---- AI_006 进入页面显示最新内容 ----
def ai_006(android, request):
    def action():
        open_ai_chat(android)
        size = android.driver.get_window_size()
        # 最新内容应在列表底部：最后一条可见文案的底边落在屏幕下半部分。
        blocks = [e for e in android.driver.find_elements('xpath', "//*[@package='%s' and @text]" % package(android))
                  if e.is_displayed() and (e.text or '').strip()]
        if not blocks:
            raise TestBlocked('AI 对话记录页没有任何内容，无法验证「显示最新一页」。')
        last = max(blocks, key=lambda e: e.rect['y'] + e.rect['height'])
        bottom = last.rect['y'] + last.rect['height']
        # 内容足够多时最新一条应贴底；内容不足一屏时整页可见同样算“显示最新”。
        fits_on_screen = len(blocks) < 12
        assert fits_on_screen or bottom >= size['height'] * 0.45, (
            f'打开页面后最新内容没有落在屏幕下半部分（最后一条底边 {bottom}，屏高 {size["height"]}，'
            f'可见文案块 {len(blocks)}）。')
        android.capture('ai-chat-latest')
        request.node.user_properties.append(
            ('studio_detail', f'进入 AI 对话页后直接显示最新内容；最后一条文案：{last.text.strip()[:40]!r}。'))
    guard(android, request, action)


# ---- AI_021 正常提问流式显示 ----
# ---- AI_060 进退 AI 设置页面 ----
def ai_060(android, request):
    """AI 对话记录页右上角设置按钮 → DP AI Settings → 返回应回到 AI 对话记录页。"""
    def action():
        open_ai_settings_from_chat(android)
        android.driver.press_keycode(4)
        title = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', package(android) + ':id/title_tv') if e.is_displayed() and (e.text or '').strip()), None),
            '返回 AI 对话记录页', 15)
        assert title is not None and 'Voice Assistant' in title.text, (
            f'设置页返回后不在 AI 对话记录页，当前标题：{title.text if title else None}')
        assert visible(android, 'id', package(android) + ':id/iv_setting') is not None, (
            '返回 AI 对话记录页后右上角设置按钮不见了。')
        android.capture('ai-chat-back')
        request.node.user_properties.append(
            ('studio_detail', 'AI 对话页右上角设置按钮进入 DP AI Settings；返回后回到 AI 对话记录页'
                              '（标题 Voice Assistant、右上角设置按钮仍在）。'))
    guard(android, request, action)
# ---- AI_065 / AI_066 默认状态与眼镜端一致 ----
def _toggle_wakeup(android, request, expect_on):
    """把语音唤醒开关切到指定状态并断言（AI_067 要求打开、AI_069 要求关闭）。

    结束时恢复进入前的状态，避免影响后续用例。
    """
    page = open_ai_settings_from_chat(android)
    original = page.is_on(page.one('voice_wakeup_switch'))
    try:
        if original != expect_on:
            page.one('voice_wakeup_switch').click()
            android.wait(lambda: page.is_on(page.one('voice_wakeup_switch')) == expect_on,
                         '语音唤醒开关切换为' + ('开' if expect_on else '关'), 10)
        now = page.is_on(page.one('voice_wakeup_switch'))
        assert now == expect_on, (
            f'语音唤醒开关未达到预期状态：期望 {"开" if expect_on else "关"}，实际 {"开" if now else "关"}。')
        android.capture('wakeup-%s' % ('on' if now else 'off'))
        request.node.user_properties.append(
            ('studio_detail', f'语音唤醒开关由 {"开" if original else "关"} 切到 {"开" if now else "关"}'
                              f'（用例要求 {"开" if expect_on else "关"}）。'))
    finally:
        try:
            if page.is_on(page.one('voice_wakeup_switch')) != original:
                page.one('voice_wakeup_switch').click()
                time.sleep(1)
        except Exception:
            pass
# ---- AI_067 开启 AI 助手成功 ----
def ai_067(android, request):
    guard(android, request, lambda: _toggle_wakeup(android, request, True))


# ---- AI_069 关闭 AI 助手成功 ----
def ai_069(android, request):
    guard(android, request, lambda: _toggle_wakeup(android, request, False))


# ---- AI_081 切换音色 ----
def ai_081(android, request):
    def action():
        try:
            page = open_ai_settings_from_chat(android)
        except WaitTimeout:
            # 上一条用例可能停在别的位置，回首页重进一次
            android.log('ai-settings-retry', '首次进入 DP AI Settings 超时，重试')
            android.ensure_foreground()
            page = open_ai_settings_from_chat(android)
        initial = page.one('tv_speaker').text.strip()
        other = 'Woman' if initial == 'Man' else 'Man'
        page.choose_voice(other)
        android.capture('voice-changed')
        page.choose_voice(initial)
        final = page.one('tv_speaker').text.strip()
        assert final == initial, f'音色未切回初始值：初始 {initial}，最终 {final}。'
        android.capture('voice-restored')
        request.node.user_properties.append(
            ('studio_detail', f'音色在 {initial} 与 {other} 之间切换成功并已恢复为 {initial}。'))
    guard(android, request, action)


# ---- AI_085 切换角色后音色检查 ----
HANDLERS = {
    'AI_006': ai_006,
    'AI_060': ai_060,
    'AI_067': ai_067,
    'AI_069': ai_069,
    'AI_081': ai_081,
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


# ===== P1 补写（2026-12-03）：对话记录列表 / AI 设置 / 音色 / 教程 / 语言 / 语音控制 =====

CHAT_TITLES = ('Voice Assistant', '语音助手')
AI_SETTINGS_TITLES = ('DP AI Settings', 'DP AI 设置')
MAN_LABELS = ('Man', '男生')
WOMAN_LABELS = ('Woman', '女生')
# 真机/APK 里的提示原文带句号（resources.arsc: "Please connect your glasses first."），
# 提示可能是 Toast 也可能是弹窗，比较时做去尾部标点的归一化。
CONNECT_TOAST = ('Please connect your glasses first', 'Please connect your glasses first.',
                 '请先连接眼镜', '请先连接眼镜。')

TUTORIAL_LABELS = (
    ('Wake Up / Exit', ('唤醒 / 退出', '唤醒/退出', '唤醒退出', '唤醒、退出')),
    ('Ask Questions', ('提问', '提出问题', '语音问问题', '问问题')),
    ('Voice Control for Glasses', ('语音控制眼镜', '眼镜语音控制', '使用AI助手控制眼镜', '语音控制')),
    ('Visual Search / Translation', ('视觉搜索 / 翻译', '视觉搜索/翻译', 'AI识图/翻译', '拍照识图')),
)
TUTORIAL_KEYWORDS = (
    ('wake', '唤醒', 'sunny', 'touchpad', '退出', 'exit'),
    ('ask', 'question', '提问', '问题', 'say', '说'),
    ('voice', 'control', '语音', '控制', 'command', '指令'),
    ('visual', 'search', 'translate', '翻译', '识图', 'image', 'photo'),
)
TUTORIAL_MARKERS = ('phone_assistant_guide_root', 'voice_shortcuts_switch', 'll_voice_ctl',
                    'rvContent', 'tv_step_title', 'ivGlasses', 'fragmentContainer', 'tv_next')

DIALOGUE_LANGUAGES = (
    ('Chinese', ('chinese', 'mandarin')),
    ('English', ('english',)),
    ('Japanese', ('japanese',)),
    ('Korean', ('korean',)),
    ('Cantonese', ('cantonese',)),
    ('French', ('french',)),
    ('German', ('german',)),
    ('Italian', ('italian',)),
    ('Spanish', ('spanish',)),
    ('Arabic', ('arabic',)),
    ('Russian', ('russian',)),
    ('Hindi', ('hindi',)),
    ('Swedish', ('swedish',)),
    ('Finnish', ('finnish',)),
    ('Danish', ('danish',)),
    ('Norwegian', ('norwegian',)),
    ('Portuguese', ('portuguese',)),
    ('Thai', ('thai',)),
    ('Vietnamese', ('vietnamese',)),
    ('Indonesian', ('indonesian',)),
)


def _visible_ids(android, resource):
    return [e for e in android.driver.find_elements('id', package(android) + ':id/' + resource)
            if e.is_displayed()]


def _page_title(android):
    for element in _visible_ids(android, 'title_tv'):
        text = (element.text or '').strip()
        if text:
            return text
    return ''


def _cjk(text):
    return any(chr(0x4e00) <= ch <= chr(0x9fff) for ch in text)


def _normalize_label(text):
    return re.sub(r'[\s/、]+', '', (text or '').strip()).lower()


def _label_matches(label, expected):
    """教程入口文案匹配：忽略空格/斜杠差异，允许别名包含关系。"""
    normalized = _normalize_label(label)
    if not normalized:
        return False
    return any(_normalize_label(candidate) == normalized
               or _normalize_label(candidate) in normalized
               for candidate in expected)


def _open_chat(android):
    """进入 AI 对话记录页；不依赖首页已连接，断连用例也能进入设置。"""
    android.ensure_foreground()
    tabs = _visible_ids(android, 'tabIcon')
    if len(tabs) < 2:
        HomeDevicePage(android).home()
        tabs = _visible_ids(android, 'tabIcon')
    if len(tabs) < 2:
        raise TestBlocked('底部导航缺少 AI 对话记录 tab，无法进入 AI 对话页。')
    tabs[1].click()
    android.wait(lambda: next((e for e in _visible_ids(android, 'title_tv')
                               if (e.text or '').strip() in CHAT_TITLES), None),
                 'AI 对话记录页', 20)
    android.capture('g06-ai-chat')
    return android


def _open_ai_settings(android):
    _open_chat(android)
    try:
        gear = android.wait(lambda: next(iter(_visible_ids(android, 'iv_setting')), None),
                            'AI 对话页右上角设置按钮', 12)
    except WaitTimeout as exc:
        raise TestBlocked(f'AI 对话页没有显示右上角设置按钮，无法进入 AI 设置；'
                          f'当前页面标题 {_page_title(android)!r}。') from exc
    gear.click()
    android.wait(lambda: next((e for e in _visible_ids(android, 'title_tv')
                               if (e.text or '').strip() in AI_SETTINGS_TITLES), None),
                 'DP AI Settings 页', 15)
    android.capture('g06-ai-settings')
    return SettingsPage(android)


def _chat_items(android):
    items = []
    for kind, resource in (('ai', 'tv_ai'), ('user', 'tv_user'), ('user_image', 'iv_user')):
        for element in _visible_ids(android, resource):
            text = (element.text or '').strip()
            if kind != 'user_image' and not text:
                continue
            items.append({'kind': kind, 'text': text, 'rect': element.rect, 'element': element})
    items.sort(key=lambda item: item['rect']['y'])
    return items


def _require_chat(android, minimum):
    items = _chat_items(android)
    if len(items) < minimum:
        raise TestBlocked(f'AI 对话记录可见消息只有 {len(items)} 条（需要至少 {minimum} 条），'
                          '当前账号记录不足以验证该用例。')
    return items


def _chat_times(android):
    result = []
    for element in _visible_ids(android, 'tv_time'):
        text = (element.text or '').strip()
        if text:
            result.append({'text': text, 'rect': element.rect})
    # 按屏幕纵坐标排序，时间分隔的顺序校验不能被 find_elements 的返回顺序影响。
    return sorted(result, key=lambda item: item['rect']['y'])


def _parse_chat_time(text):
    match = re.search(r'(\d{1,2}):(\d{2})', text)
    if not match:
        return None
    minutes = int(match.group(1)) * 60 + int(match.group(2))
    lowered = text.lower()
    if 'today' in lowered or '今天' in text:
        return (0, minutes)
    if 'yesterday' in lowered or '昨天' in text:
        return (-1, minutes)
    absolute = re.search(r'(\d{4})[-/](\d{1,2})[-/](\d{1,2})', text)
    if absolute:
        try:
            day = datetime.date(int(absolute.group(1)), int(absolute.group(2)),
                                int(absolute.group(3)))
        except ValueError:
            return None
        return ((day - datetime.date.today()).days, minutes)
    return None


def _image_variance(android, rect):
    image = Image.open(BytesIO(android.driver.get_screenshot_as_png())).convert('RGB')
    left = max(0, int(rect['x']))
    top = max(0, int(rect['y']))
    right = min(image.width, int(rect['x'] + rect['width']))
    bottom = min(image.height, int(rect['y'] + rect['height']))
    if right - left < 8 or bottom - top < 8:
        return 0.0
    pixels = list(image.crop((left, top, right, bottom)).resize((64, 64)).getdata())
    mean = sum(sum(pixel) / 3 for pixel in pixels) / len(pixels)
    return sum((sum(pixel) / 3 - mean) ** 2 for pixel in pixels) / len(pixels)


def _largest_image(android):
    best = None
    for element in android.driver.find_elements(
            'xpath', "//*[contains(@class,'ImageView') or contains(@class,'ScaleImageView')]"):
        if not element.is_displayed():
            continue
        rect = element.rect
        if rect['width'] < 50 or rect['height'] < 50:
            continue
        area = rect['width'] * rect['height']
        if best is None or area > best[0]:
            best = (area, element)
    return best[1] if best else None


def _image_detail_state(android):
    activity = android.driver.current_activity or ''
    if 'DisplayDetail' in activity:
        return 'activity:' + activity
    for resource in ('rv_images', 'vp_footer'):
        if _visible_ids(android, resource):
            return resource
    return None


def _open_image_detail(android, image):
    image['element'].click()
    state = android.wait(lambda: _image_detail_state(android), '图片详情页', 15)
    android.capture('g06-image-detail')
    return state


def _normalize_text(value):
    """去掉首尾空白与句末标点，避免提示文案差一个句号就判失败。"""
    return re.sub(r'[\s.。!！]+$', '', (value or '').strip())


def _toast_visible(android, texts_to_find):
    from xml.etree import ElementTree as ET
    try:
        root = ET.fromstring(android.driver.page_source)
    except ET.ParseError:
        return False
    wanted = {_normalize_text(item) for item in texts_to_find}
    for node in root.iter():
        if _normalize_text(node.get('text')) in wanted:
            return True
    return False


def _wait_toast(android, candidates, timeout=8):
    return android.wait(lambda: _toast_visible(android, candidates), 'Toast ' + '/'.join(candidates),
                        timeout, handle_popups=False)


def _bluetooth(android, enable):
    """仅 AI_075 的显式开关路径使用：关手机蓝牙会让 App 弹「Bluetooth is off」，
    且本项目记录过 adb 关蓝牙导致测试机重启/批次中断，默认不自动执行。"""
    adb = Adb()
    serial = android.context['phone']
    adb.shell(serial, 'cmd', 'bluetooth_manager', 'enable' if enable else 'disable')
    android.wait(lambda: adb.shell(serial, 'settings', 'get', 'global', 'bluetooth_on')
                 == ('1' if enable else '0'),
                 '手机蓝牙已' + ('开启' if enable else '关闭'), 15, handle_popups=False)


def _glasses_battery(android):
    values = [e.text.strip() for e in _visible_ids(android, 'tv_battery_percent')
              if (e.text or '').strip()]
    return values[0] if len(values) == 1 else None


def _wait_reconnected(android, timeout=120):
    return android.wait(lambda: _glasses_battery(android), '眼镜重新连接并上报电量', timeout,
                        handle_popups=False)


def _require_disconnected(android):
    """前置：已绑定但当前未连接；现场已连接时判 BLOCKED，不主动断开。

    脚本不改手机蓝牙：关蓝牙后 App 弹的是「Bluetooth is off / Please turn on Bluetooth
    on your phone」（证据 work/tmp/batch/g6run/evidence/004-test_case_H-DM_007/
    003-disconnect-state.xml），与用例要求验证的「眼镜未连接」不是同一状态；
    本项目也记录过 adb 关蓝牙会让测试机重启（见 test_full_g08_system.py 的
    _require_disconnected）。因此断开动作交给人工：关闭眼镜电源或移出范围。
    """
    android.ensure_foreground()
    android.popups.handle()
    tabs = _visible_ids(android, 'tabIcon')
    if tabs:
        tabs[0].click()
    try:
        android.wait(lambda: _visible_ids(android, 'devices_title')
                     or _visible_ids(android, 'tv_battery_percent'), '首页设备卡片', 15)
    except WaitTimeout as exc:
        raise TestBlocked('未能回到首页设备卡片，无法确认眼镜连接状态。') from exc
    battery = _glasses_battery(android)
    if battery and re.search(r'\d', battery):
        raise TestBlocked(
            f'用例前提为「已绑定但当前未连接」；现场眼镜已连接（电量 {battery}）。'
            '脚本不主动关闭手机蓝牙（关蓝牙后 App 会弹 Bluetooth is off，属于另一种故障，'
            '且本机曾因关蓝牙重启/中断批次）。请人工关闭眼镜电源或移出范围后重跑。')


def _tutorial_marker(android, activity_before, texts_before):
    activity = android.driver.current_activity or ''
    if activity_before and activity and activity != activity_before:
        return 'activity:' + activity
    for resource in TUTORIAL_MARKERS:
        if _visible_ids(android, resource):
            return resource
    title = _page_title(android)
    if title not in AI_SETTINGS_TITLES:
        return 'title:' + title
    if len(set(texts(android)) - texts_before) >= 3:
        return 'text'
    return None


def _tap_tutorial(android, index, activity_before, texts_before):
    items = _visible_ids(android, 'item_title_tv')
    if len(items) < 4:
        raise TestBlocked(f'AI 设置页「探索」区只有 {len(items)} 个教程入口，需要 4 个。')
    label = (items[index].text or '').strip()
    items[index].click()
    marker = android.wait(lambda: _tutorial_marker(android, activity_before, texts_before),
                          f'教程/子页面「{label}」', 15)
    android.capture('g06-tutorial-%d' % index)
    return label, marker


def _back_to_settings(android):
    for _ in range(3):
        if _page_title(android) in AI_SETTINGS_TITLES:
            return
        android.driver.press_keycode(4)
        time.sleep(1)
    if _page_title(android) in CHAT_TITLES:
        _open_ai_settings(android)
        return
    assert _page_title(android) in AI_SETTINGS_TITLES, (
        f'从教程/子页面返回后没有回到 AI 设置页，当前标题 {_page_title(android)!r}。')


def _swipe_back_to_settings(android):
    size = android.driver.get_window_size()
    android.driver.swipe(int(size['width'] * .02), int(size['height'] * .5),
                         int(size['width'] * .9), int(size['height'] * .5), 350)
    time.sleep(1.2)
    _back_to_settings(android)


def _my_tab(android):
    android.ensure_foreground()
    for _ in range(3):
        tabs = _visible_ids(android, 'tabIcon')
        if tabs:
            tabs[-1].click()
            return
        android.driver.press_keycode(4)
        time.sleep(.5)
    raise TestBlocked('底部导航缺少 My tab，无法切换 App 语言。')


def _about_row(android):
    def preferred():
        for element in _visible_ids(android, 'title'):
            text = (element.text or '').strip()
            if text in ('About App', '关于App'):
                return element
        return None
    row = preferred()
    if row:
        return row
    size = android.driver.get_window_size()
    android.driver.swipe(size['width'] // 2, int(size['height'] * .75),
                         size['width'] // 2, int(size['height'] * .35), 400)
    time.sleep(.5)
    row = preferred()
    if row:
        return row
    fuzzy = [e for e in _visible_ids(android, 'title')
             if 'about' in (e.text or '').lower() or '关于' in (e.text or '')]
    if len(fuzzy) > 1:
        raise AssertionError(f'My 页「关于」入口不唯一：{[e.text for e in fuzzy]}。')
    return fuzzy[0] if fuzzy else None


def _app_language(android):
    _my_tab(android)
    android.wait(lambda: _visible_ids(android, 'title'), 'My 页列表', 12)
    row = _about_row(android)
    if not row:
        return None
    return 'zh' if '关于' in (row.text or '') else 'en'


def _set_app_language(android, language):
    if _app_language(android) == language:
        return
    for _ in range(2):
        row = _about_row(android)
        if not row:
            raise TestBlocked('My 页未找到 About App 入口，无法切换 App 语言。')
        row.click()
        entry = android.wait(lambda: next(iter(_visible_ids(android, 'language')), None),
                             'About App 页语言入口', 12)
        entry.click()
        button_id = 'btnChinese' if language == 'zh' else 'btnEnglish'
        button = android.wait(lambda: next(iter(_visible_ids(android, button_id)), None),
                              '语言选项', 10)
        button.click()
        confirm = android.wait(lambda: next(iter(_visible_ids(android, 'tv_confirm')), None),
                               '语言确认按钮', 10)
        confirm.click()
        android.wait(lambda: not _visible_ids(android, button_id), '语言选择弹窗关闭', 12)
        if _app_language(android) == language:
            return
    raise AssertionError(f'App 语言切换未生效，目标 {language}。')


def _language_rows(android):
    rows = []
    for element in _visible_ids(android, 'language_option'):
        names = element.find_elements('id', package(android) + ':id/tv_language_name')
        text = (names[0].text or '').strip() if names else ''
        rows.append((text, element))
    return rows


def _selected_language(android):
    checked = []
    for name, element in _language_rows(android):
        marks = [m for m in element.find_elements('id', package(android) + ':id/iv_language_check')
                 if m.is_displayed()]
        if marks:
            checked.append(name)
    if len(checked) == 1:
        return checked[0]
    selected = [name for name, element in _language_rows(android)
                if element.get_attribute('selected') == 'true']
    if len(selected) == 1:
        return selected[0]
    if not checked and not selected:
        return None
    raise AssertionError(f'语言弹窗选中态异常：勾选 {checked}，selected {selected}。')


def _collect_language_names(android, page_swipes=10):
    names = []
    stable = 0
    for _ in range(page_swipes):
        current = [name for name, _ in _language_rows(android) if name]
        new = [name for name in current if name not in names]
        if new:
            names.extend(new)
            stable = 0
        else:
            stable += 1
            if stable >= 2:
                break
        size = android.driver.get_window_size()
        android.driver.swipe(size['width'] // 2, int(size['height'] * .75),
                             size['width'] // 2, int(size['height'] * .35), 400)
        time.sleep(.4)
    return names


def _find_language_row(android, name):
    for _ in range(10):
        for text, element in _language_rows(android):
            if text == name:
                return element
        size = android.driver.get_window_size()
        android.driver.swipe(size['width'] // 2, int(size['height'] * .75),
                             size['width'] // 2, int(size['height'] * .35), 400)
        time.sleep(.4)
    raise TestBlocked(f'对话语言弹窗里没有找到「{name}」，无法完成语言切换。')


def _open_language_dialog(android):
    _open_ai_settings(android)
    rows = _visible_ids(android, 'cl_dialogue_language')
    if len(rows) != 1:
        raise AssertionError(f'对话语言入口应唯一显示，实际 {len(rows)} 个。')
    rows[0].click()
    android.wait(lambda: _visible_ids(android, 'language_options'), '对话语言弹窗', 12)
    android.wait(lambda: _visible_ids(android, 'language_option'), '对话语言列表', 8)
    android.capture('g06-language-dialog')
    return android


def _dialogue_language_text(android):
    """设置页「Language」当前值；控件未渲染时返回 None，便于放进 wait 里轮询。"""
    rows = _visible_ids(android, 'tv_dialogue_language')
    return (rows[0].text or '').strip() if len(rows) == 1 else None


def _close_language_dialog(android):
    if not _visible_ids(android, 'language_options'):
        return
    cancel = _visible_ids(android, 'tv_cancel')
    if cancel:
        cancel[0].click()
    else:
        android.driver.press_keycode(4)
    android.wait(lambda: not _visible_ids(android, 'language_options'), '对话语言弹窗关闭', 10)


def _restore_dialogue_language(android, request, original):
    """用例收尾：把对话语言恢复为 original。

    收尾失败只留 review+日志，不抛异常掩盖用例本身的断言结果。
    """
    try:
        _close_language_dialog(android)
        _open_ai_settings(android)
        current = android.wait(lambda: _dialogue_language_text(android), '设置页对话语言行', 10)
        if current == original:
            return
        android.log('language-restore', '恢复对话语言为 ' + original)
        _open_language_dialog(android)
        _find_language_row(android, original).click()
        confirm = _visible_ids(android, 'tv_confirm')
        assert confirm, '对话语言弹窗缺少确认按钮。'
        confirm[0].click()
        android.wait(lambda: not _visible_ids(android, 'language_options'), '语言保存后弹窗关闭', 12)
        android.wait(lambda: _dialogue_language_text(android) == original,
                     '对话语言恢复初始值', 15)
    except Exception as exc:
        android.log('language-restore-failed', str(exc).splitlines()[0] if str(exc) else repr(exc))
        review(request, f'用例结束后恢复原对话语言 {original!r} 失败：{exc}')


def _speaker_checked(android):
    marks = []
    for key in ('man', 'woman'):
        if [m for m in _visible_ids(android, 'iv_%s_check' % key) if m.is_displayed()]:
            marks.append(key)
    if len(marks) == 1:
        return marks[0]
    selected = [key for key in ('man', 'woman')
                if _visible_ids(android, 'cl_' + key)
                and _visible_ids(android, 'cl_' + key)[0].get_attribute('selected') == 'true']
    if len(selected) == 1:
        return selected[0]
    if not marks and not selected:
        return None
    raise TestBlocked(f'无法读取音色弹窗选中态：勾选图标 {marks}，selected {selected}。')


def _voice_switch(android):
    for resource in ('voice_shortcuts_switch', 'voiceSwitch'):
        found = _visible_ids(android, resource)
        if len(found) == 1:
            return found[0]
    return None


def _open_voice_shortcuts(android):
    _open_ai_settings(android)
    items = _visible_ids(android, 'item_title_tv')
    if len(items) < 3:
        raise TestBlocked(f'AI 设置页「探索」区只有 {len(items)} 个入口，无法进入语音控制。')
    label = (items[2].text or '').strip()
    items[2].click()
    try:
        control = android.wait(lambda: _voice_switch(android), '语音控制快捷指令开关', 12)
    except WaitTimeout as exc:
        raise TestBlocked(
            f'点击「{label}」后没有出现快捷指令开关，当前页面标题 {_page_title(android)!r}；'
            '无法确认当前版本的语音控制入口位置。') from exc
    android.capture('g06-voice-shortcuts')
    return label, control


def _close_page(android):
    if _visible_ids(android, 'iv_close'):
        _visible_ids(android, 'iv_close')[0].click()
    else:
        android.driver.press_keycode(4)
    time.sleep(.8)


# ---- AI_001 对话记录时间排序 ----
def ai_001(android, request):
    def action():
        _open_chat(android)
        items = _require_chat(android, 2)
        times = _chat_times(android)
        parsed = [(item['text'], _parse_chat_time(item['text']), item) for item in times]
        known = [entry for entry in parsed if entry[1] is not None]
        if len(known) >= 2:
            ordered = [entry[1] for entry in sorted(known, key=lambda entry: entry[2]['rect']['y'])]
            assert ordered == sorted(ordered), (
                '对话记录时间分隔不是按时间升序排列：' + '，'.join(
                    f'{entry[0]}@{entry[2]["rect"]["y"]}' for entry in known))
            if len(set(ordered)) < 2:
                review(request, '多条时间分隔显示同一时间，无法据此判断记录先后顺序。')
        elif not times:
            review(request, '对话记录页没有时间分隔，无法从界面验证按时间排序，仅验证最新记录位于底部。')
        else:
            review(request, f'只有 {len(known)} 个可解析的时间分隔（共 {len(times)} 个），'
                            '无法完整验证多条记录的时间顺序。')
        size = android.driver.get_window_size()
        last = max(items, key=lambda item: item['rect']['y'] + item['rect']['height'])
        bottom = last['rect']['y'] + last['rect']['height']
        assert len(items) < 12 or bottom >= size['height'] * .45, (
            f'最新记录没有落在屏幕下半部分（底边 {bottom}，屏高 {size["height"]}）。')
        android.capture('g06-ai-chat-order')
        request.node.user_properties.append(
            ('studio_detail', f'对话页按时间顺序展示 {len(items)} 条可见消息，最新消息位于列表底部；'
                              f'最后一条：{last["text"][:40] or "图片消息"}。'))
    guard(android, request, action)


# ---- AI_002 消息气泡展示 ----
def ai_002(android, request):
    def action():
        _open_chat(android)
        items = _require_chat(android, 2)
        ai_items = [item for item in items if item['kind'] == 'ai']
        user_items = [item for item in items if item['kind'] in ('user', 'user_image')]
        if not ai_items:
            raise TestBlocked('对话记录里没有 AI 生成内容，无法验证左侧气泡。')
        if not user_items:
            raise TestBlocked('对话记录里没有用户输入内容（文字或图片），无法验证右侧气泡。')
        size = android.driver.get_window_size()
        for item in ai_items:
            rect = item['rect']
            assert rect['width'] > 0 and rect['height'] > 0, 'AI 消息气泡尺寸为 0。'
            assert rect['x'] < size['width'] * .35, (
                f'AI 消息没有显示在左侧：x={rect["x"]}，屏宽 {size["width"]}。')
        for item in user_items:
            rect = item['rect']
            assert rect['width'] > 0 and rect['height'] > 0, '用户消息气泡尺寸为 0。'
            assert (rect['x'] + rect['width'] >= size['width'] * .8
                    and rect['x'] + rect['width'] / 2 >= size['width'] * .5), (
                f'用户消息没有显示在右侧：右边缘 {(rect["x"] + rect["width"]):.0f}，'
                f'中心 {(rect["x"] + rect["width"] / 2):.0f}，屏宽 {size["width"]}。')
        android.capture('g06-ai-bubbles')
        request.node.user_properties.append(
            ('studio_detail', f'左侧 AI 文本气泡 {len(ai_items)} 个、右侧用户消息 '
                              f'{len(user_items)} 个，左右布局与气泡尺寸正常。'))
        review(request, '真机 XML 里 AI 回复的 tv_ai 是整行宽度（0~1080），'
                        '「AI 在左」是由用户消息右对齐反推的，无法直接读取气泡背景位置。')
    guard(android, request, action)


# ---- AI_003 消息内容完整显示 ----
def ai_003(android, request):
    def action():
        _open_chat(android)
        items = _require_chat(android, 1)
        ai_items = [item for item in items if item['kind'] == 'ai']
        if not ai_items:
            raise TestBlocked('对话记录里没有 AI 生成文字，无法验证内容完整性。')
        long_items = [item for item in ai_items if len(item['text']) >= 40]
        if not long_items:
            raise TestBlocked('对话记录里没有中长句 AI 回复，无法验证长文本是否被截断。')
        for item in ai_items:
            text = item['text']
            assert text.strip(), 'AI 消息文本为空，疑似未完整显示。'
            assert not text.endswith(('...', '…')), f'AI 消息以省略号结尾，疑似被截断：{text[-30:]!r}。'
        android.capture('g06-ai-text-complete')
        request.node.user_properties.append(
            ('studio_detail', f'可见 {len(ai_items)} 条 AI 文本均非空、无省略号截断，'
                              f'最长 {max(len(item["text"]) for item in ai_items)} 字。'))
        review(request, '是否与 AI 原始回答完全一致需原文比对，脚本只能校验控件文本非空且无省略号截断。')
    guard(android, request, action)


# ---- AI_007 下滑查看历史记录 ----
def ai_007(android, request):
    def action():
        _open_chat(android)
        items = _require_chat(android, 1)
        before = {item['text'] for item in items if item['text']}
        top = min(items, key=lambda item: item['rect']['y'])
        top_text, top_y = top['text'], top['rect']['y']
        size = android.driver.get_window_size()
        # 对话页默认停在最新记录（列表底部）：手指向下拖，内容下移才会露出更早的历史。
        android.driver.swipe(size['width'] // 2, int(size['height'] * .3),
                             size['width'] // 2, int(size['height'] * .72), 500)
        time.sleep(1.2)
        after = _chat_items(android)
        after_texts = {item['text'] for item in after if item['text']}
        if after_texts == before:
            raise TestBlocked('向下拖动后页面文案没有任何变化，当前对话记录不足一屏，无法验证查看更多历史。')
        appeared = [item['text'] for item in after
                    if item['text'] and item['text'] not in before]
        first_visible = next((item['text'] for item in
                              sorted(after, key=lambda item: item['rect']['y']) if item['text']), '')
        revealed = bool(first_visible and first_visible not in before)
        top_moved = False
        if top_text:
            moved = [item for item in after if item['text'] == top_text]
            top_moved = bool(moved and moved[0]['rect']['y'] > top_y)
        assert revealed or top_moved, (
            '拖动后没有露出更早的历史记录：屏幕顶部仍是原内容'
            f'（{first_visible[:30]!r}），原顶部消息也没有下移（{top_y}）。')
        android.capture('g06-ai-history-scroll')
        android.driver.swipe(size['width'] // 2, int(size['height'] * .72),
                             size['width'] // 2, int(size['height'] * .3), 400)
        request.node.user_properties.append(
            ('studio_detail', f'对话页可向下拖动查看更早历史，新出现内容示例：{appeared[:3]}。'))
    guard(android, request, action)


# ---- AI_009 记录中图片展示 ----
def ai_009(android, request):
    def action():
        _open_chat(android)
        items = _require_chat(android, 1)
        images = [item for item in items if item['kind'] == 'user_image']
        if not images:
            raise TestBlocked('对话记录里没有图片消息，无法验证图片展示。')
        variances = []
        for image in images:
            rect = image['rect']
            assert rect['width'] > 100 and rect['height'] > 100, (
                f'对话图片尺寸异常：{rect["width"]}x{rect["height"]}。')
            variance = _image_variance(android, rect)
            assert variance > 1.0, f'图片区域接近纯色（方差 {variance:.2f}），疑似破图或未加载。'
            variances.append(variance)
        android.capture('g06-ai-image')
        request.node.user_properties.append(
            ('studio_detail', f'对话记录中 {len(images)} 张图片均正常渲染（尺寸大于 100px、'
                              f'像素方差 {max(variances):.1f}）。'))
        review(request, '“无破图”以图片区域像素方差做近似判断，未与原始图片逐像素比对。')
    guard(android, request, action)


# ---- AI_010 点击图片进入详情 ----
def ai_010(android, request):
    def action():
        _open_chat(android)
        items = _require_chat(android, 1)
        images = [item for item in items if item['kind'] == 'user_image']
        if not images:
            raise TestBlocked('对话记录里没有图片消息，无法验证点击图片进入详情。')
        state = _open_image_detail(android, images[0])
        android.driver.press_keycode(4)
        android.wait(lambda: _page_title(android) in CHAT_TITLES, '返回 AI 对话页', 12)
        request.node.user_properties.append(
            ('studio_detail', f'点击对话图片后进入图片详情页（{state}），返回键回到对话记录页。'))
    guard(android, request, action)


# ---- AI_011 图片详情显示正常 ----
def ai_011(android, request):
    def action():
        _open_chat(android)
        items = _require_chat(android, 1)
        images = [item for item in items if item['kind'] == 'user_image']
        if not images:
            raise TestBlocked('对话记录里没有图片消息，无法验证图片详情显示。')
        _open_image_detail(android, images[0])
        biggest = _largest_image(android)
        assert biggest is not None, '图片详情页没有显示图片控件。'
        rect = biggest.rect
        size = android.driver.get_window_size()
        assert rect['width'] >= size['width'] * .5 and rect['height'] >= size['height'] * .2, (
            f'详情页图片区域过小：{rect["width"]}x{rect["height"]}，屏 {size["width"]}x{size["height"]}。')
        variance = _image_variance(android, rect)
        assert variance > 1.0, f'详情页图片接近纯色（方差 {variance:.2f}），疑似未加载完整。'
        android.capture('g06-image-detail-display')
        android.driver.press_keycode(4)
        android.wait(lambda: _page_title(android) in CHAT_TITLES, '返回 AI 对话页', 12)
        request.node.user_properties.append(
            ('studio_detail', f'图片详情页大图显示正常：{rect["width"]}x{rect["height"]}，'
                              f'像素方差 {variance:.1f}。'))
        review(request, '“图片清晰完整”以详情页大图尺寸与像素方差判断，未做原图分辨率比对。')
    guard(android, request, action)


# ---- AI_016 多轮对话展示 ----
def ai_016(android, request):
    def action():
        _open_chat(android)
        items = _require_chat(android, 2)
        times = _chat_times(android)
        assert times, '对话记录里没有时间分隔，无法验证多轮对话的时间分隔。'
        separated = []
        for time_item in times:
            top = time_item['rect']['y']
            bottom = top + time_item['rect']['height']
            above = [item for item in items if item['rect']['y'] + item['rect']['height'] <= top]
            below = [item for item in items if item['rect']['y'] >= bottom]
            if above and below:
                separated.append((time_item['text'], len(above), len(below)))
        assert separated, '时间分隔没有位于两条对话之间，多轮对话没有按时间分组展示。'
        known = [value for value in (_parse_chat_time(item['text']) for item in times)
                 if value is not None]
        if len(known) >= 2:
            assert known == sorted(known), (
                f'时间分隔不是按时间升序排列：{[item["text"] for item in times]}。')
        else:
            review(request, f'可解析的时间分隔只有 {len(known)} 个（共 {len(times)} 个：'
                            f'{[item["text"] for item in times]}），未校验分隔本身的时间先后。')
        android.capture('g06-ai-turns')
        request.node.user_properties.append(
            ('studio_detail', f'多轮对话按时间顺序展示，时间分隔 {len(separated)} 处，'
                              f'示例：{separated[0][0]}（上方 {separated[0][1]} 条、下方 {separated[0][2]} 条）。'))
    guard(android, request, action)


# ---- AI_061 子页面返回正常 ----
def ai_061(android, request):
    def action():
        _open_ai_settings(android)
        labels = [(e.text or '').strip() for e in _visible_ids(android, 'item_title_tv')]
        if len(labels) != 4:
            raise TestBlocked(f'AI 设置页「探索」区有 {len(labels)} 个教程入口，用例要求 4 个，'
                              '无法逐页验证进入/返回。')
        assert all(labels) and len(set(labels)) == 4, f'教程入口文案为空或重复：{labels}。'
        visited = []
        for index in range(4):
            before_texts = set(texts(android))
            activity_before = android.driver.current_activity
            label, marker = _tap_tutorial(android, index, activity_before, before_texts)
            visited.append((label, marker))
            _back_to_settings(android)
        before_texts = set(texts(android))
        activity_before = android.driver.current_activity
        label, _ = _tap_tutorial(android, 0, activity_before, before_texts)
        _swipe_back_to_settings(android)
        request.node.user_properties.append(
            ('studio_detail', '四个「探索」教程页均可进入，返回键回到 AI 设置页；'
                              f'{label} 教程页侧滑返回同样回到 AI 设置页。进入记录：{visited}。'))
        review(request, '用例步骤「点击/滑动两次返回」未说明是两次返回键还是点击+滑动各一次；'
                        '这里按「四个教程页逐个返回键返回」+「再进一页用侧滑返回」两条路径验证，'
                        '需与产品确认「两次」的含义。')
    guard(android, request, action)


# ---- AI_072 眼镜未连接功能限制 ----
def ai_072(android, request):
    """眼镜未连接时语音唤醒置灰、点音色弹连接提示。

    前置「眼镜未连接」需人工制造（关闭眼镜电源/移出范围）：脚本不改手机蓝牙，
    因为关蓝牙后 App 弹的是「Bluetooth is off」，不是用例要求的连接提示。
    """
    def action():
        _require_disconnected(android)
        _open_ai_settings(android)
        switches = _visible_ids(android, 'voice_wakeup_switch')
        assert len(switches) == 1, f'语音唤醒开关应唯一显示，实际 {len(switches)} 个。'
        attrs = {name: str(switches[0].get_attribute(name) or '').lower()
                 for name in ('enabled', 'clickable')}
        assert attrs['enabled'] == 'false' or attrs['clickable'] == 'false', (
            f'眼镜未连接时语音唤醒开关仍可操作：enabled={attrs["enabled"]!r}，'
            f'clickable={attrs["clickable"]!r}。')
        page = SettingsPage(android)
        before = page.is_on(switches[0])
        rect = switches[0].rect
        android.driver.tap([(int(rect['x'] + rect['width'] * .5),
                             int(rect['y'] + rect['height'] * .5))])
        time.sleep(1)
        again = _visible_ids(android, 'voice_wakeup_switch')
        assert again, '点击语音唤醒开关后控件消失。'
        assert page.is_on(again[0]) == before, (
            f'眼镜未连接时点击语音唤醒开关，状态由 {before} 变为 {page.is_on(again[0])}。')
        rows = _visible_ids(android, 'cl_speaker')
        assert len(rows) == 1, f'音色入口应唯一显示，实际 {len(rows)} 个。'
        rows[0].click()
        appeared = False
        try:
            _wait_toast(android, CONNECT_TOAST, 8)
            appeared = True
        except WaitTimeout:
            appeared = False
        assert appeared, ('眼镜未连接时点击音色入口没有出现'
                          f'「Please connect your glasses first」提示；当前文案：{texts(android)[:8]}。')
        assert not _visible_ids(android, 'cl_man'), '眼镜未连接时点击音色入口仍弹出了音色选择弹窗。'
        android.capture('g06-ai-disconnected')
        request.node.user_properties.append(
            ('studio_detail', '眼镜未连接时语音唤醒开关置灰（点击后状态不变）；点击音色入口弹出'
                              '「Please connect your glasses first」提示，未打开音色弹窗。'))
    guard(android, request, action)


# ---- AI_075 断开后恢复连接 ----
def ai_075(android, request):
    """断开 → 重新连接 → 开关/音色恢复可操作。

    需要一次真实的断连-回连迁移。脚本默认不改手机蓝牙（关蓝牙后 App 弹
    「Bluetooth is off」而不是「眼镜未连接」，且本项目记录过 adb 关蓝牙会让测试机
    重启/中断批次，见 test_full_g08_system.py 的 _require_disconnected），因此默认
    判 BLOCKED；确认设备空闲并接受该副作用时设 GLASSES_G06_BT_CYCLE=1 才自动执行。
    """
    def action():
        if os.environ.get('GLASSES_G06_BT_CYCLE') != '1':
            raise TestBlocked(
                '需要「先断开眼镜、再重新连接」的真实迁移：脚本默认不改手机蓝牙'
                '（关蓝牙会产生「Bluetooth is off」而非眼镜未连接，本机也出现过关蓝牙后批次中断）。'
                '人工确认设备空闲后设置 GLASSES_G06_BT_CYCLE=1 重跑，或人工断连后观察蓝牙回连。')
        _bluetooth(android, False)
        try:
            _open_ai_settings(android)
            switches = _visible_ids(android, 'voice_wakeup_switch')
            assert len(switches) == 1, f'语音唤醒开关应唯一显示，实际 {len(switches)} 个。'
            attrs = {name: str(switches[0].get_attribute(name) or '').lower()
                     for name in ('enabled', 'clickable')}
            assert attrs['enabled'] == 'false' or attrs['clickable'] == 'false', (
                f'断开连接后语音唤醒开关应置灰：enabled={attrs["enabled"]!r}，'
                f'clickable={attrs["clickable"]!r}。')
            android.capture('g06-reconnect-disabled')
        finally:
            _bluetooth(android, True)
        try:
            _wait_reconnected(android)
        except WaitTimeout as exc:
            raise TestBlocked('手机蓝牙重新开启后眼镜未在 120 秒内回连，'
                              '无法验证恢复后的可操作性。') from exc
        page = _open_ai_settings(android)
        switches = _visible_ids(android, 'voice_wakeup_switch')
        assert len(switches) == 1 and switches[0].get_attribute('enabled') != 'false', (
            '恢复连接后语音唤醒开关仍不可操作。')
        original = page.is_on(switches[0])
        switches[0].click()
        android.wait(lambda: page.is_on(page.one('voice_wakeup_switch')) != original,
                     '恢复连接后语音唤醒开关翻转', 10)
        page.one('voice_wakeup_switch').click()
        android.wait(lambda: page.is_on(page.one('voice_wakeup_switch')) == original,
                     '语音唤醒开关恢复初始状态', 10)
        initial = page.one('tv_speaker').text.strip()
        chinese_ui = _cjk(initial)
        if initial in MAN_LABELS:
            other = '女生' if chinese_ui else 'Woman'
        else:
            other = '男生' if chinese_ui else 'Man'
        page.choose_voice(other)
        page.choose_voice(initial)
        assert page.one('tv_speaker').text.strip() == initial, '音色切换后未恢复初始值。'
        android.capture('g06-reconnected')
        request.node.user_properties.append(
            ('studio_detail', f'断开时语音唤醒开关置灰；重新连接后开关可正常开关，'
                              f'音色可在 {initial}/{other} 间切换并恢复。'))
        review(request, '「重新连接」由关闭/开启手机蓝牙触发的 BLE 回连完成，不是用例描述的'
                        '人工重新配对；回连耗时依赖设备，属近似复现。')
    guard(android, request, action)


# ---- AI_079 音色选择弹窗 ----
def ai_079(android, request):
    def action():
        page = _open_ai_settings(android)
        initial = page.one('tv_speaker').text.strip()
        initial_key = 'man' if initial in MAN_LABELS else 'woman'
        other_key = 'woman' if initial_key == 'man' else 'man'
        rows = _visible_ids(android, 'cl_speaker')
        assert len(rows) == 1, f'音色入口应唯一显示，实际 {len(rows)} 个。'
        rows[0].click()
        android.wait(lambda: _visible_ids(android, 'cl_man') and _visible_ids(android, 'cl_woman'),
                     '音色选择弹窗', 10)
        man_text = _visible_ids(android, 'tv_man')
        woman_text = _visible_ids(android, 'tv_woman')
        assert man_text and woman_text and man_text[0].text.strip() and woman_text[0].text.strip(), (
            '音色选择弹窗没有同时显示男声/女声文案。')
        checked = _speaker_checked(android)
        assert checked == initial_key, (
            f'弹窗高亮项与设置页当前音色不一致：高亮 {checked}，设置页 {initial!r}。')
        if initial_key == 'woman':
            review(request, '当前音色已是女声，无法在原状态下证明「默认选中女声」；'
                            '本次先切男声再切回女声，验证高亮与生效。')
        # 步骤 2：点另一音色，验证弹窗高亮跟随（当前音色若已是女声，这一步保证切换非空操作）。
        _visible_ids(android, 'cl_' + other_key)[0].click()
        time.sleep(.5)
        now_checked = _speaker_checked(android)
        assert now_checked == other_key, (
            f'点击 {other_key} 后弹窗高亮为 {now_checked!r}，没有跟随选择。')
        android.capture('g06-voice-other-checked')
        # 步骤 3：点回女声，验证高亮与设置页生效。
        _visible_ids(android, 'cl_woman')[0].click()
        time.sleep(.5)
        assert _speaker_checked(android) == 'woman', '点击女声后弹窗没有高亮女声。'
        android.capture('g06-voice-woman-checked')
        confirm = _visible_ids(android, 'tv_confirm')
        assert confirm, '音色弹窗缺少确认按钮。'
        confirm[0].click()
        android.wait(lambda: page.one('tv_speaker').text.strip() in WOMAN_LABELS,
                     '音色切换为女声', 10)
        android.capture('g06-voice-woman-applied')
        # 恢复初始音色，避免影响后续用例
        if initial_key == 'man':
            page.one('cl_speaker').click()
            android.wait(lambda: _visible_ids(android, 'cl_man'), '音色弹窗', 10)
            _visible_ids(android, 'cl_man')[0].click()
            _visible_ids(android, 'tv_confirm')[0].click()
            android.wait(lambda: page.one('tv_speaker').text.strip() in MAN_LABELS,
                         '音色恢复初始值', 10)
        request.node.user_properties.append(
            ('studio_detail', f'音色弹窗显示男声/女声且当前音色 {initial} 高亮；点另一音色高亮跟随，'
                              '点女声后高亮并生效；用例结束后已恢复初始音色。'))
        review(request, '弹窗默认选中项取决于已保存音色（本次为 %r），无法证明产品默认值是女声；'
                        '「眼镜使用新音色播报」需人工试听，脚本只能验证 App 侧音色值与高亮。'
                        % initial)
    guard(android, request, action)


# ---- AI_106 切换音色弹窗【取消】 ----
def ai_106(android, request):
    def action():
        page = _open_ai_settings(android)
        initial = page.one('tv_speaker').text.strip()
        page.one('cl_speaker').click()
        android.wait(lambda: _visible_ids(android, 'cl_man') and _visible_ids(android, 'cl_woman'),
                     '音色选择弹窗', 10)
        other_key = 'woman' if initial in MAN_LABELS else 'man'
        _visible_ids(android, 'cl_' + other_key)[0].click()
        assert _speaker_checked(android) == other_key, '点击另一音色后弹窗没有切换高亮。'
        cancel = _visible_ids(android, 'tv_cancel')
        assert cancel, '音色弹窗缺少取消按钮。'
        cancel[0].click()
        android.wait(lambda: not _visible_ids(android, 'cl_man'), '音色弹窗关闭', 10)
        final = page.one('tv_speaker').text.strip()
        assert final == initial, f'点击取消后音色仍被修改：初始 {initial!r}，现在 {final!r}。'
        android.capture('g06-voice-cancel')
        request.node.user_properties.append(
            ('studio_detail', f'音色弹窗选择另一音色后点取消，弹窗关闭且设置页音色保持 {initial}。'))
    guard(android, request, action)


# ---- AI_086~093 四个教程页中/英文案 ----
def _tutorial_case(android, request, index, chinese):
    expected_en, expected_zh = TUTORIAL_LABELS[index]
    expected = expected_zh if chinese else (expected_en,)
    language = 'zh' if chinese else 'en'

    def action():
        switched = False
        try:
            try:
                # 用例前置是「系统语言为中文/英文」；套件统一英文环境，这里用 App 内语言设置对齐，
                # 结束时恢复英文，避免污染后续用例。
                _set_app_language(android, language)
                switched = True
            except AssertionError as exc:
                raise TestBlocked(
                    f'用例前置为{language}界面，App 内语言切换未生效，无法验证教程文案：{exc}') from exc
            _open_ai_settings(android)
            before_texts = set(texts(android))
            activity_before = android.driver.current_activity
            label, marker = _tap_tutorial(android, index, activity_before, before_texts)
            assert _label_matches(label, expected), (
                f'第 {index + 1} 个教程入口文案不符：{label!r}，预期 {expected}。')
            body = [text for text in texts(android) if text]
            assert len(body) >= 3, f'教程页可见文案过少（{len(body)} 条），疑似未加载。'
            if chinese:
                assert any(_cjk(text) for text in body), '中文环境下教程页没有任何中文文案。'
            else:
                assert any(ch.isalpha() and ch.isascii() for text in body for ch in text), (
                    '英文环境下教程页没有任何英文文案。')
            hits = [text for text in body
                    if text != label and label not in text
                    and any(keyword.lower() in text.lower() for keyword in TUTORIAL_KEYWORDS[index])]
            assert hits, f'教程页未出现与 {expected_en} 对应的说明文案，可见文案：{body[:5]}。'
            android.capture('g06-tutorial-content-%d' % index)
            _back_to_settings(android)
            request.node.user_properties.append(
                ('studio_detail', f'「{label}」教程页可进入并返回 AI 设置页；'
                                  f'可见文案 {len(body)} 条，命中说明文案：{hits[0][:50]!r}。'))
        finally:
            if switched:
                try:
                    _set_app_language(android, 'en')
                except Exception as exc:
                    android.log('language-restore-failed', str(exc).splitlines()[0])
                    review(request, f'用例结束后恢复英文界面失败：{exc}')
        if chinese:
            review(request, '用例前置为系统语言中文；套件统一英文环境，这里用 App 内语言设置切到中文'
                            '验证文案，系统语言未改动。')
        if index in (1, 3):
            review(request, f'用例标题与教程入口文案命名不一致：入口 {label!r}；'
                            '已按「探索」区顺序映射到第 %d 个教程，需与产品确认口径。' % (index + 1))
        review(request, '教程页「UI 效果与原型一致」缺少设计稿基线，脚本只校验页面可进、'
                        '语言正确、文案非空且含对应说明关键词。')
    guard(android, request, action)


def ai_086(android, request):
    _tutorial_case(android, request, 0, True)


def ai_087(android, request):
    _tutorial_case(android, request, 0, False)


def ai_088(android, request):
    _tutorial_case(android, request, 2, True)


def ai_089(android, request):
    _tutorial_case(android, request, 2, False)


def ai_090(android, request):
    _tutorial_case(android, request, 1, True)


def ai_091(android, request):
    _tutorial_case(android, request, 1, False)


def ai_092(android, request):
    _tutorial_case(android, request, 3, True)


def ai_093(android, request):
    _tutorial_case(android, request, 3, False)


# ---- AI_097 支持语言、单选和排序 ----
def ai_097(android, request):
    def action():
        _open_ai_settings(android)
        original = android.wait(lambda: _dialogue_language_text(android), '设置页对话语言行', 10)
        try:
            _open_language_dialog(android)
            names = _collect_language_names(android)
            assert len(names) >= 20, f'对话语言弹窗只列出 {len(names)} 种语言：{names}。'
            lowered = [name.lower() for name in names]
            missing = [display for display, aliases in DIALOGUE_LANGUAGES
                       if not any(alias in name for name in lowered for alias in aliases)]
            assert not missing, f'对话语言列表缺少用例要求的语言：{missing}；实际 {names}。'
            assert names == sorted(names, key=lambda name: name.lower()), (
                f'对话语言列表不是按字母顺序排列：{names}。')
            if _selected_language(android) is None:
                raise TestBlocked('无法从弹窗读取当前选中的对话语言（勾选图标与 selected 属性都不可用）。')
            # 关闭后重新打开，从列表顶部依次点选三种语言验证单选。
            _close_language_dialog(android)
            _open_language_dialog(android)
            picked = []
            for name, element in _language_rows(android)[:3]:
                element.click()
                time.sleep(.4)
                selected = _selected_language(android)
                if selected is None:
                    raise TestBlocked(
                        '点选语言后无法从弹窗读取选中态（勾选图标与 selected 属性都不可用），'
                        f'无法验证单选；已依次点选 {picked + [name]}。')
                assert selected == name, f'点选「{name}」后弹窗选中项为 {selected!r}，不是单选。'
                picked.append(name)
            assert len(picked) == 3, f'语言弹窗顶部可点选语言不足 3 种：{picked}。'
            android.capture('g06-language-single-select')
            _close_language_dialog(android)
            request.node.user_properties.append(
                ('studio_detail', f'对话语言弹窗共 {len(names)} 种语言，按字母排序；'
                                  f'依次点选 {picked} 时始终只有一项选中。'))
            if len(names) > 20:
                review(request, f'语言列表共 {len(names)} 种，多于用例列出的 20 种：{names}。')
        finally:
            # 点选若被产品实现为立即保存，这里把语言恢复回用例开始时的值。
            _restore_dialogue_language(android, request, original)
    guard(android, request, action)


# ---- AI_098 切换语言后本地保存 ----
def ai_098(android, request):
    def action():
        _open_ai_settings(android)
        original = android.wait(lambda: _dialogue_language_text(android), '设置页对话语言行', 10)
        target = 'Japanese' if original != 'Japanese' else 'French'
        try:
            _open_language_dialog(android)
            _find_language_row(android, target).click()
            selected_now = _selected_language(android)
            if selected_now is None:
                raise TestBlocked('点选后无法从弹窗读取选中态，无法确认切换结果。')
            assert selected_now == target, f'点选 {target} 后弹窗选中项为 {selected_now!r}。'
            _visible_ids(android, 'tv_confirm')[0].click()
            android.wait(lambda: not _visible_ids(android, 'language_options'), '语言保存后弹窗关闭', 12)
            android.wait(lambda: _dialogue_language_text(android) == target,
                         '设置页显示切换后的语言', 15)
            android.capture('g06-language-saved')
            android.driver.press_keycode(4)
            _open_ai_settings(android)
            assert android.wait(lambda: _dialogue_language_text(android), '设置页对话语言行', 10) == target, (
                '退出设置页重新进入后对话语言没有保留。')
            android.restart()
            android.ensure_foreground()
            _open_ai_settings(android)
            assert android.wait(lambda: _dialogue_language_text(android), '设置页对话语言行', 10) == target, (
                '重启 App 后对话语言没有保留。')
            _open_language_dialog(android)
            selected = _selected_language(android)
            if selected is None:
                raise TestBlocked('重启后打开语言弹窗，无法读取选中态。')
            assert selected == target, f'重启后打开语言弹窗，选中项为 {selected!r}，不是 {target}。'
            android.capture('g06-language-persisted')
            _close_language_dialog(android)
        finally:
            # 恢复原语言，避免影响后续用例与账号状态（收尾失败留 review，不掩盖原断言）。
            _restore_dialogue_language(android, request, original)
        request.node.user_properties.append(
            ('studio_detail', f'对话语言由 {original} 切换为 {target}，退出重进与重启 App 后均保留，'
                              '弹窗选中项一致；用例结束已尝试恢复初始语言。'))
    guard(android, request, action)


# ---- AI_102 进入语音控制并检查默认开关 ----
def ai_102(android, request):
    def action():
        label, switch = _open_voice_shortcuts(android)
        expected_en, expected_zh = TUTORIAL_LABELS[2]
        assert _label_matches(label, (expected_en,) + expected_zh), (
            f'第 3 个「探索」入口不是「使用AI助手控制眼镜」：{label!r}，'
            f'预期 {expected_en} / {expected_zh}。')
        state = SettingsPage(android).is_on(switch)
        assert state, f'「{label}」入口内快捷指令开关默认不是开启状态。'
        android.capture('g06-voice-shortcuts-on')
        _close_page(android)
        request.node.user_properties.append(
            ('studio_detail', f'AI 设置 →「{label}」进入语音控制页，快捷指令开关为开启状态。'))
        review(request, '「默认开启」只证明本次进入时为开启态；若此前有别的用例/人工改过该开关，'
                        '无法证明是出厂默认值（当前套件没有其他用例修改该开关）。')
    guard(android, request, action)


# ---- AI_103 未连接眼镜时开关置灰并提示 ----
def ai_103(android, request):
    """未连接眼镜时快捷指令开关置灰并提示。

    前置「已配对但当前未连接」需人工制造（关闭眼镜电源/移出范围）：脚本不改手机蓝牙，
    关蓝牙后 App 弹的是「Bluetooth is off / Please turn on Bluetooth on your phone」，
    与用例要求的连接提示不是同一状态。
    """
    def action():
        _require_disconnected(android)
        _open_ai_settings(android)
        items = _visible_ids(android, 'item_title_tv')
        if len(items) < 3:
            raise TestBlocked(f'AI 设置页「探索」区只有 {len(items)} 个入口，无法进入语音控制。')
        label = (items[2].text or '').strip()
        items[2].click()
        switch = None
        toast_seen = False
        for _ in range(10):
            switch = _voice_switch(android)
            if switch is not None:
                break
            if _toast_visible(android, CONNECT_TOAST):
                toast_seen = True
                break
            time.sleep(.6)
        if switch is not None:
            attrs = {name: str(switch.get_attribute(name) or '').lower()
                     for name in ('enabled', 'clickable')}
            android.capture('g06-voice-shortcuts-disabled')
            assert attrs['enabled'] == 'false' or attrs['clickable'] == 'false', (
                f'眼镜未连接时快捷指令开关没有置灰：enabled={attrs["enabled"]!r}，'
                f'clickable={attrs["clickable"]!r}。')
            page = SettingsPage(android)
            before = page.is_on(switch)
            rect = switch.rect
            android.driver.tap([(int(rect['x'] + rect['width'] * .5),
                                 int(rect['y'] + rect['height'] * .5))])
            time.sleep(1)
            again = _voice_switch(android)
            assert again is not None, '点击快捷指令开关后控件消失。'
            assert page.is_on(again) == before, '眼镜未连接时点击快捷指令开关，状态发生了改变。'
            appeared = False
            try:
                _wait_toast(android, CONNECT_TOAST, 8)
                appeared = True
            except WaitTimeout:
                appeared = False
            assert appeared, '点击置灰的快捷指令开关没有出现连接提示 Toast。'
            request.node.user_properties.append(
                ('studio_detail', '眼镜未连接时快捷指令开关置灰，点击后状态不变并提示'
                                  '「Please connect your glasses first」。'))
        else:
            assert toast_seen or _toast_visible(android, CONNECT_TOAST), (
                f'眼镜未连接时点击「{label}」既没有进入语音控制页，也没有出现连接提示；'
                f'当前页面文案：{texts(android)[:8]}。')
            android.capture('g06-voice-shortcuts-toast')
            request.node.user_properties.append(
                ('studio_detail', '眼镜未连接时点击语音控制入口直接提示'
                                  '「Please connect your glasses first」，未进入页面。'))
            review(request, '用例预期「进入页面后开关置灰」，实测未连接时入口直接弹连接提示、'
                            '未展示置灰开关；入口行为与用例描述不一致，需产品确认。')
    guard(android, request, action)


# ---- 需要眼镜侧发声/多型号记录等无法脚本化的用例 ----
def _blocked(reason):
    def handler(android, request):
        def action():
            raise TestBlocked(reason)
        guard(android, request, action)
    return handler


_VOICE_COMMANDS = {
    'AI_032': ('拍照', '已拍照', '中文'),
    'AI_033': ('开始录像', '已开始录像', '中文'),
    'AI_034': ('开始录音', '已开始录音', '中文'),
    'AI_035': ('播放', '已播放', '中文'),
    'AI_036': ('暂停', '已暂停', '中文'),
    'AI_037': ('下一首', '已切换下一首', '中文'),
    'AI_038': ('上一首', '已切换上一首', '中文'),
    'AI_039': ('增大音量', '音量已增大', '中文'),
    'AI_040': ('减少音量', '音量已减少', '中文'),
    'AI_041': ('音量调到最大', '音量已调到最大', '中文'),
    'AI_042': ('音量调到最小', '音量已调到最小', '中文'),
    'AI_043': ('音量调到10%', '音量已调到10%', '中文'),
    'AI_044': ('打电话', '开始拨号', '中文'),
    'AI_045': ('查询电量', '电量剩余xx%', '中文'),
    'AI_046': ('take a photo', 'Photo taken', '英文'),
    'AI_047': ('start recording video', 'Video recording started', '英文'),
    'AI_048': ('start recording audio', 'Audio recording started', '英文'),
    'AI_049': ('play', 'Playback started', '英文'),
    'AI_050': ('pause', 'Playback paused', '英文'),
    'AI_051': ('next track', 'Switched to next track', '英文'),
    'AI_052': ('previous track', 'Switched to previous track', '英文'),
    'AI_053': ('increase volume', 'Volume increased', '英文'),
    'AI_054': ('decrease volume', 'Volume decreased', '英文'),
    'AI_055': ('max volume', 'Volume maxed', '英文'),
    'AI_056': ('min volume', 'Volume minimized', '英文'),
    'AI_057': ('set volume to 10%', 'Volume set to 10%', '英文'),
    'AI_058': ('make a call', 'Call dialing started', '英文'),
    'AI_059': ('check battery', 'Battery: XX%', '英文'),
}

_BLOCKED_REASONS = {
    'AI_015': '需要账号下没有任何 AI 对话记录（空状态）；当前账号已有记录，脚本无法在不删除云端记录/'
              '清空账号数据的前提下构造空态。',
    'AI_017': '需要同一账号同时存在 Nova 与 G 系列（G1/G3/G6）的对话记录；脚本只能操作当前绑定的'
              'G 系列眼镜，无法造出跨型号记录。',
    'AI_018': '需要同一账号同时存在两种 G 系列（如 G1 与 G3）的对话记录；现场只有当前一台眼镜，'
              '无法造出跨型号记录。',
    'AI_022': '需要眼镜侧语音提问，并对比播报内容与显示内容；脚本无法向眼镜注入语音，也无法采集'
              '播报音频。',
    'AI_023': '需要眼镜侧语音提问并观察流式输出过程；脚本无法向眼镜注入语音。',
    'AI_026': '需要眼镜侧语音触发指令词（如“拍照”）并观察对话记录；脚本无法向眼镜注入语音指令。',
    'AI_028': '需要断开网络后由眼镜侧语音提问，核对中文失败提示；脚本无法向眼镜注入语音。',
    'AI_029': '需要断开网络后由眼镜侧语音提问，核对英文失败提示；脚本无法向眼镜注入语音。',
    'AI_030': '需要模拟网络超时并由眼镜侧语音提问，核对中文超时提示；脚本无法注入语音，也无法稳定'
              '构造 App 与云端之间的超时。',
    'AI_031': '需要模拟网络超时并由眼镜侧语音提问，核对英文超时提示；脚本无法注入语音，也无法稳定'
              '构造 App 与云端之间的超时。',
    'AI_078': '需要关闭 AI 助手后对眼镜说唤醒词并确认眼镜无响应；脚本无法发声，也无法观测眼镜端'
              '是否被唤醒。',
    'AI_096': '需要先清除已保存的对话语言（首装或清数据）才能验证「默认跟随 App 语言」；脚本无法在'
              '不破坏账号、绑定与既有记录的前提下复位该设置。',
    'AI_100': '需要唤醒 AI 后用与目标语言不同的语言语音提问，并核对回复与播报语言；脚本无法向眼镜'
              '注入语音、无法采集播报音频。',
    'AI_101': '需要语音试用中/英文离线指令词并核对眼镜实际响应；脚本无法注入语音，离线指令词由'
              '眼镜端识别执行。',
    'AI_105': '需要免唤醒逐项说出接听/拒接、拍照、录像、播放等英文指令，并准备来电与媒体播放环境；'
              '脚本无法向眼镜注入语音。',
}


P1_HANDLERS = {
    'AI_001': ai_001,
    'AI_002': ai_002,
    'AI_003': ai_003,
    'AI_007': ai_007,
    'AI_009': ai_009,
    'AI_010': ai_010,
    'AI_011': ai_011,
    'AI_016': ai_016,
    'AI_061': ai_061,
    'AI_072': ai_072,
    'AI_075': ai_075,
    'AI_079': ai_079,
    'AI_086': ai_086,
    'AI_087': ai_087,
    'AI_088': ai_088,
    'AI_089': ai_089,
    'AI_090': ai_090,
    'AI_091': ai_091,
    'AI_092': ai_092,
    'AI_093': ai_093,
    'AI_097': ai_097,
    'AI_098': ai_098,
    'AI_102': ai_102,
    'AI_103': ai_103,
    'AI_106': ai_106,
}

for _case_id, (_command, _expected, _language) in _VOICE_COMMANDS.items():
    _BLOCKED_REASONS[_case_id] = (
        f'需要眼镜侧语音触发{_language}「{_command}」并核对对话记录提示「{_expected}」；'
        '脚本无法向眼镜注入语音，也无法确认眼镜端是否执行了对应动作。')

for _case_id, _reason in _BLOCKED_REASONS.items():
    P1_HANDLERS[_case_id] = _blocked(_reason)

HANDLERS.update(P1_HANDLERS)

