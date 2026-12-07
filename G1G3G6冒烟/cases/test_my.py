"""Frame「我的」页面用例（MY_001~MY_009）。

参考 VisionRay cases/g_series/test_my.py：
- MY_001~007 校验 My 页列表项的「整行点击 / 右侧箭头点击」两种入口，
  以及「返回按钮 / 侧滑」两种返回方式。
- MY_008/009 在意见反馈页提交反馈，并由管理后台核对分类、回访授权、
  描述及元数据字段。

Frame 差异：
- Frame Appium 不接受 mobile: clickGesture，MyPage 已改为 adb 坐标点击。
- 当前 Frame 版本的 My 页没有「Personal Info & Privacy」列表项，MY_005
  会按 TestBlocked 记为 SKIP 并保留截图/XML 证据。
- MY_009 规格要求默认 G3、改选 G6；当前只绑定了 G1，代码会在设备列表
  不足两台时 SKIP，不伪造提交结果。
"""
import pytest

from studio.errors import TestBlocked
from studio.feedback_page import FeedbackPage
from studio.my_page import MyPage


def run(android, label, record_property):
    try:
        page = MyPage(android)
        page.open()
        page.assert_two_entries(label)
        record_property('studio_detail', f'{label} 行点击/箭头点击均可跳转，返回按钮与侧滑均可回到 My 页面。')
    except TestBlocked as exc:
        android.capture('my-blocked')
        pytest.skip(str(exc))


def feedback(android, request, case_id, record_property):
    try:
        record = FeedbackPage(android).submit_and_verify(case_id)
    except TestBlocked as exc:
        android.capture('feedback-blocked')
        request.node.user_properties.append(('studio_status', 'BLOCKED'))
        pytest.skip(str(exc))
    record_property('studio_detail', (
        f'反馈已提交并在管理后台核对：分类 {record["type"]}，回访授权 {record["followup"]}，'
        f'设备 {record["device_type"]}/{record["device_sn"]}。'))


def test_account(android, record_property):
    run(android, 'Account', record_property)


def test_file_history(android, record_property):
    run(android, 'File History', record_property)


def test_background_activity_permission(android, record_property):
    run(android, 'Background Activity Permission', record_property)


def test_permission(android, record_property):
    run(android, 'Permission', record_property)


def test_personal_info_privacy(android, record_property):
    run(android, 'Personal Info & Privacy', record_property)


def test_feedback_navigation(android, record_property):
    run(android, 'Feedback', record_property)


def test_about_app(android, record_property):
    run(android, 'About App', record_property)


def test_feedback_bug_allow(android, request, record_property):
    """MY_008：默认设备提交功能异常反馈，允许回访。"""
    feedback(android, request, 'MY_008', record_property)


def test_feedback_idea_deny(android, request, record_property):
    """MY_009：改选设备后提交产品建议反馈，拒绝回访。"""
    feedback(android, request, 'MY_009', record_property)
