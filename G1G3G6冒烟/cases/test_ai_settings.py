"""Frame DP AI 设置：音色切换（AI_002）与英文使用教程（AI_003~006）。

移植自 VisionRay cases/g_series/test_settings.py，但 Frame 的 AI 设置页入口
不是 Setting 列表里的 DP AI，而是用例表「AI设置」对应的新版首页
Voice Assistant 功能卡片直达 AiAssistActivity（标题 DP AI Settings）。
教程项标题大小写与 VisionRay 不同
（Frame 为 "Wake Up / Exit"），按真机实际文案断言。

自动化可覆盖：页面可达、控件存在、教程详情英文文案非空、返回设置页、音色
UI 往返切换。眼镜实际音色听感与语音播报属于人工验收点，无法自动判定。
"""
import pytest

from studio.errors import TestBlocked
from studio.home_device import HomeDevicePage
from studio.settings import SettingsPage


# 用例验收的英文教程标题（Frame 真机实际文案）
TUTORIALS = {
    'AI_003': 'Wake Up / Exit',
    'AI_004': 'Voice Control for Glasses',
    'AI_005': 'Ask Questions',
    'AI_006': 'Visual Search / Translation',
}


def guarded(android, request, action):
    def inner():
        HomeDevicePage(android).home()
        action()
    try:
        inner()
    except TestBlocked as exc:
        android.capture('blocked')
        request.node.user_properties.append(('studio_status', 'BLOCKED'))
        pytest.skip(str(exc))


def open_ai_settings(android):
    """从用例表「AI设置」卡片（新版 UI：Voice Assistant）进入 DP AI Settings。"""
    p = HomeDevicePage(android)
    p.card('AI设置')
    p.text('DP AI Settings', 15)
    android.capture('ai-settings-opened')
    return SettingsPage(android)


# ---- DPVRFrames_0055 / AI_002：音色切换 ----
def test_ai_voice_type(android, request):
    def action():
        page = open_ai_settings(android)
        initial = page.one('tv_speaker').text.strip()
        android.log('voice-initial', initial)
        other = 'Woman' if initial == 'Man' else 'Man'
        # 切到另一音色 → 校验文案；再切回初始音色 → 校验恢复。
        page.choose_voice(other)
        android.capture('voice-switched-' + other.lower())
        page.choose_voice(initial)
        android.capture('voice-restored-' + initial.lower())
        final = page.one('tv_speaker').text.strip()
        assert final == initial, f'音色未切回初始值：初始 {initial}，最终 {final}。'
        android.log('voice-roundtrip', {'initial': initial, 'other': other, 'final': final})
    guarded(android, request, action)


def run_tutorial(android, request, title):
    def action():
        page = open_ai_settings(android)
        # 教程项在 DP AI Settings 的 recyclerView 中，用可见文本定位并点击。
        item = page.home.text(title, 15)
        # Frame 的 uiautomator2 不支持 mobile: clickGesture，用原生点击。
        item.click()

        def texts():
            return [e.text.strip() for e in android.driver.find_elements('xpath', '//*[@text]')
                    if e.is_displayed() and e.text.strip()]
        android.wait(lambda: len(texts()) >= 3, title + ' 教程内容', 12)
        content = texts()
        # 列表标题与详情页标题的连词可能不同（列表 "Wake Up / Exit"，
        # 详情 "Wake Up & Exit"），用首个关键词校验详情页确为该项教程。
        keyword = title.split()[0]
        assert any(keyword in t for t in content), (
            f'教程详情页未显示标题关键词 {keyword}：{content[:5]}')
        # 详情页应含实质性英文说明（除标题外至少 2 段非空文案）。
        body = [t for t in content if t != title and len(t) > 10]
        assert len(body) >= 2, f'{title} 教程详情文案不足：{content[:5]}'
        android.capture('tutorial-' + title.lower().replace(' ', '-').replace('/', '-'))
        android.log('tutorial-content', {'title': title, 'lines': len(content), 'body': len(body)})
        android.driver.press_keycode(4)
        page.home.text('DP AI Settings', 12)
    guarded(android, request, action)


# ---- DPVRFrames_0056 / AI_003：唤醒退出教程-英文 ----
def test_ai_wake_exit_english(android, request):
    run_tutorial(android, request, TUTORIALS['AI_003'])


# ---- DPVRFrames_0057 / AI_004：语音控制教程-英文 ----
def test_ai_voice_control_english(android, request):
    run_tutorial(android, request, TUTORIALS['AI_004'])


# ---- DPVRFrames_0058 / AI_005：语音问问题教程-英文 ----
def test_ai_questions_english(android, request):
    run_tutorial(android, request, TUTORIALS['AI_005'])


# ---- DPVRFrames_0059 / AI_006：拍照识图教程-英文 ----
def test_ai_visual_search_english(android, request):
    run_tutorial(android, request, TUTORIALS['AI_006'])
