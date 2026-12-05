# -*- coding: utf-8 -*-
"""G09_固件更新 —— 全量 P0 用例。

完全仿照冒烟套件 `cases/frame/test_firmware_ota.py` 的做法：
复用 `studio.firmware_ota.manual_update` / `startup_update`，
它们负责选目标（configs/ota_versions.ini 里 G1/G3/G6 的 task_id + 目标版本）、
下发测试推送、进入固件更新页、点击 Update Now、等待
下载 → 传输 → 更新 → 完成 全流程，并用系统设置里的实际版本做最终结论。

全量 P0 的这些条目是同一次升级过程的不同阶段，因此每条用例都完整走一遍
升级流程，然后断言自己负责的阶段；重复编号行（@49/@57/@71/@79/@80/@84）
是同一用例的第二轮，直接复用相同实现。

前置：OTA 后台可访问（configs/ota_private.json）、目标眼镜已连接、
配置里对应型号/固件方向有有效 task_id 与 version。
"""
import re
import time
from xml.etree import ElementTree as ET

import pytest

from studio.devices import Adb
from studio.errors import TestBlocked, WaitTimeout
from studio.firmware_ota import (FirmwareUpdatePage, choose_target, clear_target,
                                 firmware_version, manual_update, prepare_target)
from studio.home_device import HomeDevicePage

from cases.frame_full._common import guard, param_id, review, texts


def _run(android, firmware='bluetooth', acknowledge=True):
    """走一遍完整固件升级流程，返回 (升级前版本, 升级后版本, 目标版本, 过程说明)。"""
    page = FirmwareUpdatePage(android)
    page.dismiss_stale_startup_popup()
    before, target, direction = choose_target(android, firmware)
    android.log('ota-target', {'firmware': firmware, 'before': before,
                               'target': target['version'], 'direction': direction,
                               'model': target['model']})
    detail = manual_update(android, firmware, acknowledge=acknowledge)
    after = firmware_version(android, firmware)
    return before, after, target['version'], detail


def _ota_dialog(android, detail=''):
    """取 studio 在升级成功瞬间记录的 Updated Complete 弹窗快照。

    读实际版本要先进 Device Info 页，home() 会顺手点掉这个弹窗，用例层再等只会超时；
    没有快照就说明本次 OTA 根本没弹 Updated Complete。
    """
    dialog = android.context.get('ota_dialog') or {}
    if not dialog.get('message'):
        raise AssertionError('本次 OTA 未弹出 Updated Complete 弹窗。'
                             + (f'过程说明：{detail}' if detail else ''))
    return dialog


def _assert_updated(android, firmware, label):
    before, after, expected, detail = _run(android, firmware)
    assert after == expected, (
        f'{label}后固件版本未达到目标：升级前 {before}，期望 {expected}，实际 {after}。')
    android.capture('ota-done-' + label)
    return before, after, expected, detail


OTA_STAGES = ('download', 'transfer', 'update')


def _stage_case(android, firmware, label):
    """一次升级里验证 传输 → 更新 → Updated Complete，并记录下载阶段。

    固件包已在手机/眼镜侧缓存时，download 阶段会在两次两秒轮询之间被跳过：
    DPVRFrames_1586/1595（F-OTA_002/011）的 observed 只有 transfer/update。
    这是既有实现已知的行为，不能据此判失败，只记录「跳过」。
    降级方向若 APP 先弹 Update Failed 但版本已达标，本次没有 Updated Complete 弹窗，
    也不能在用例层硬等它；成功弹窗只在本次结果确为 success 时断言。
    """
    before, after, expected, detail = _run(android, firmware)
    stages = android.context.get('ota_stages') or []
    critical = [s for s in ('transfer', 'update') if s not in stages]
    assert not critical, f'{label} 升级未观察到阶段：{critical}；实际 {stages}'
    skipped = [s for s in OTA_STAGES if s not in stages]
    android.context['ota_skipped_stages'] = skipped
    outcome = android.context.get('ota_outcome')
    if outcome == 'success':
        dialog = _ota_dialog(android, detail)
        assert dialog['message'].lower() == 'updated complete', f'完成弹窗文案异常：{dialog["message"]!r}'
        assert dialog['ok'], '完成弹窗缺少 OK 按钮。'
        assert dialog['dismissed'], '点击 OK 后 Updated Complete 弹窗未关闭。'
    android.capture(f'{label}-stages-done')
    assert after == expected, f'版本未达目标：期望 {expected}，实际 {after}。'
    return before, after, expected, stages


# ---- F-OTA_002 四项条件满足进入下载 ----
def f_ota_002(android, request):
    def action():
        before, after, expected, stages = _stage_case(android, 'bluetooth', 'bluetooth-ota')
        skipped = android.context.get('ota_skipped_stages') or []
        note = f'；{skipped} 阶段被缓存跳过/未捕获' if skipped else ''
        request.node.user_properties.append(
            ('studio_detail',
             f'蓝牙固件一次升级观察到 {stages}{note}；结果 {android.context.get("ota_outcome")}，'
             f'版本 {before} → {after}（目标 {expected}）。'))
    guard(android, request, action)


# ---- F-OTA_011 下载完成自动进入传输 ----
def f_ota_011(android, request):
    def action():
        before, after, expected, stages = _stage_case(android, 'wifi', 'wifi-ota')
        skipped = android.context.get('ota_skipped_stages') or []
        note = f'；{skipped} 阶段被缓存跳过/未捕获' if skipped else ''
        request.node.user_properties.append(
            ('studio_detail',
             f'WiFi 固件一次升级观察到 {stages}{note}；结果 {android.context.get("ota_outcome")}，'
             f'版本 {before} → {after}（目标 {expected}）。'))
    guard(android, request, action)


# ---- F-OTA_026 传输完成自动进入更新 ----
def f_ota_026(android, request):
    def action():
        before, after, expected, detail = _assert_updated(android, 'bluetooth', 'update')
        request.node.user_properties.append(
            ('studio_detail', f'传输完成后自动进入更新阶段并完成：{before} → {after}（目标 {expected}）。'))
    guard(android, request, action)


# ---- F-OTA_037 更新成功弹出完成提示 ----
def f_ota_037(android, request):
    def action():
        before, after, expected, detail = _run(android, 'wifi')
        dialog = _ota_dialog(android, detail)
        assert dialog['message'].lower() == 'updated complete', (
            f'完成弹窗文案不符：{dialog["message"]!r}，期望 Updated Complete。')
        assert dialog['dismissed'], '点击 OK 后 Updated Complete 弹窗未关闭。'
        assert after == expected, f'版本未达目标：期望 {expected}，实际 {after}。'
        android.capture('updated-complete')
        request.node.user_properties.append(
            ('studio_detail', f'更新完成后弹出「{dialog["message"]}」弹窗并点 OK 关闭：'
                              f'{before} → {after}（目标 {expected}）。'))
    guard(android, request, action)


# ---- F-OTA_040 更新成功弹窗 UI 正确 ----
def f_ota_040(android, request):
    def action():
        before, after, expected, detail = _run(android, 'bluetooth')
        dialog = _ota_dialog(android, detail)
        assert dialog['message'].lower() == 'updated complete', (
            f'完成弹窗文案不符：{dialog["message"]!r}。')
        assert dialog['ok'] == 1, f'完成弹窗 OK 按钮应唯一，实际 {dialog["ok"]} 个。'
        assert after == expected, f'版本未达目标：期望 {expected}，实际 {after}。'
        android.capture('updated-complete-ui')
        request.node.user_properties.append(
            ('studio_detail',
             f'更新成功弹窗内容正确：文案「{dialog["message"]}」+ 唯一 OK 按钮；升级结果 {before} → {after}。'))
    guard(android, request, action)


# ---- F-OTA_041 点击 OK 跳转回来源界面 ----
def f_ota_041(android, request):
    def action():
        before, after, expected, detail = _run(android, 'wifi')
        dialog = _ota_dialog(android, detail)
        assert dialog['ok'], '完成弹窗缺少 OK 按钮，无法验证点击后的跳转。'
        assert dialog['acknowledged'], '完成弹窗的 OK 未被点击，无法验证点击后的跳转。'
        assert dialog['dismissed'], '点击 OK 后 Updated Complete 弹窗未关闭。'
        # 升级完成后点击 OK 应退出固件更新页：跳转只能在流程内观察，
        # 读版本已导航到 Device Info，用例层再看 uof_btn 恒为假。
        assert dialog['left_update_page'], '点击 OK 后仍停留在固件更新详情页。'
        request.node.user_properties.append(
            ('studio_detail', f'点击 OK 后退出固件更新页并回到系统设置/首页，升级结果 {before} → {after}。'))
    guard(android, request, action)


# ---- F-OTA_052 固件更新成功 ----
def f_ota_052(android, request):
    def action():
        before, after, expected, detail = _assert_updated(android, 'bluetooth', 'success')
        request.node.user_properties.append(
            ('studio_detail', f'固件更新成功，系统设置版本由 {before} 变为 {after}（目标 {expected}）。'))
    guard(android, request, action)


HANDLERS = {
    'F-OTA_002': f_ota_002,
    'F-OTA_011': f_ota_011,
    'F-OTA_026': f_ota_026,
    'F-OTA_037': f_ota_037,
    'F-OTA_040': f_ota_040,
    'F-OTA_041': f_ota_041,
    'F-OTA_052': f_ota_052,
    # 同一用例的第二轮（表格里编号重复、按行号区分）
    'F-OTA_088': f_ota_002,
    'F-OTA_096': f_ota_011,
    'F-OTA_110': f_ota_026,
    'F-OTA_118': f_ota_037,
    'F-OTA_119': f_ota_041,
    'F-OTA_123': f_ota_052,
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


# ============================================================================
# P1 追加批次（26 条）：初始界面、前置异常弹窗、阶段 UI、失败弹窗、双固件、警示提示
#
# 定位依据（真实资源 id 取自 work/tmp/batch、runs 下的 evidence XML）：
#   uof_version / uof_version_tips / uof_upgrade_instructions /
#   uof_upgrade_instructions_tips / uof_battery_info / uof_btn / uof_btn_text /
#   uof_btn_progress / uof_upgrade_warning / red_dot / version（设置页更新入口）
#   弹窗：tv_title / tvDesc / tv_message / tv_confirm / btn_cancel / btn_confirm
#   固件更新页标题「Firmware Update」没有 resource-id，按文案定位。
#
# 文案基线（2026-12-03 核对全部证据 XML）：uof_btn_text 只出现过「Update Now」和
# 「Firmware Transferring」；「Firmware Downloading」「Firmware Updating」摘自用例正文，
# 没有真机基线。取不到这两个文案时按 BLOCKED / review 处理，不要改断言去迁就。
# 更新开始后 Update Details 与底部电量提示会被 uof_upgrade_warning 区域替代，阶段页
# 一致性断言只硬校验标题与版本号。
#
# 只验证页面/弹窗的用例只激活任务、不点 Update Now；需要真刷机的用例沿用
# studio.firmware_ota 的选目标 + 完成判定，finally 里 clear_target 撤推送。
# ============================================================================

EN_WARNING = ('Please stay in the app, keep your phone screen on, and ensure your glasses '
              'remain powered on while updating, to prevent the upgrade from failing.')
ZH_WARNING = '升级过程中请勿退出 App、关闭手机屏幕，并保持眼镜开机，避免系统升级失败。'
STAGE_TEXT = {'download': 'Firmware Downloading',
              'transfer': 'Firmware Transferring',
              'update': 'Firmware Updating'}
STAGE_ORDER = ('download', 'transfer', 'update')
BATTERY_MIN = 20


def _physical_blocked(reason):
    def handler(android, request):
        def action():
            raise TestBlocked(reason)
        guard(android, request, action)
    return handler


def _snapshot(android):
    """一次 XML 读取取齐固件更新页要素，避免多次读取时页面已翻页。"""
    package = android.context['config']['package']
    snap = {'texts': [], 'headline': None, 'version': None, 'tips': None, 'instructions': None,
            'details': None, 'battery': None, 'btn_text': None, 'btn_clickable': None,
            'btn_enabled': None, 'progress': False, 'warning': None, 'warning_icon': False}
    for node in ET.fromstring(android.driver.page_source).iter():
        if node.get('package') != package:
            continue
        rid = (node.get('resource-id') or '').split('/')[-1]
        text = (node.get('text') or '').strip()
        if node.get('displayed') != 'false' and text:
            snap['texts'].append(text)
        if rid == 'uof_version':
            snap['version'] = text or None
        elif rid == 'uof_version_tips':
            snap['tips'] = text or None
        elif rid == 'uof_upgrade_instructions':
            snap['instructions'] = text or None
        elif rid == 'uof_upgrade_instructions_tips':
            snap['details'] = text or None
        elif rid == 'uof_battery_info':
            snap['battery'] = text or None
        elif rid == 'uof_btn_text':
            snap['btn_text'] = text or None
        elif rid == 'uof_btn':
            snap['btn_clickable'] = node.get('clickable') == 'true'
            snap['btn_enabled'] = node.get('enabled') == 'true'
        elif rid == 'uof_btn_progress':
            # 进度控件会随动画留在树上，只有可见时才代表按钮处于 loading。
            snap['progress'] = snap['progress'] or node.get('displayed') != 'false'
        elif rid == 'uof_upgrade_warning':
            snap['warning'] = ' '.join(n.get('text') for n in node.iter()
                                       if (n.get('text') or '').strip()).strip() or None
            snap['warning_icon'] = any('ImageView' in (n.get('class') or '') for n in node.iter())
    snap['headline'] = next((item for item in snap['texts'] if item == 'Firmware Update'), None)
    return snap


def _wait_dialog(android, title, timeout=45):
    """等标题为 title 的弹窗出现；超时把当前可见文案写进断言，方便定位真实弹窗口径。"""
    deadline = time.monotonic() + timeout
    body = []
    while time.monotonic() < deadline:
        body = texts(android)
        if title in body:
            android.capture('dialog')
            return body
        time.sleep(.5)
    raise AssertionError('等待「' + title + '」弹窗超时（' + str(timeout) + ' 秒）；当前可见文案：'
                         + str(body[:12]))


def _dialog_body(android):
    """弹窗正文：OTA 失败弹窗用 tvDesc，通用弹窗用 tv_message。"""
    package = android.context['config']['package']
    for rid in ('tvDesc', 'tv_message'):
        values = [(node.get('text') or '').strip() for node in ET.fromstring(android.driver.page_source).iter()
                  if node.get('package') == package
                  and (node.get('resource-id') or '').endswith(':id/' + rid)
                  and node.get('displayed') != 'false' and (node.get('text') or '').strip()]
        if len(values) == 1:
            return values[0]
        if len(values) > 1:
            raise AssertionError('弹窗正文 ' + rid + ' 不唯一（' + str(len(values)) + ' 项），无法判断文案。')
    return None


def _click_text(android, label):
    """按可见文案点击唯一按钮。"""
    package = android.context['config']['package']
    buttons = [e for e in android.driver.find_elements(
        'xpath', "//*[@package='" + package + "' and @text='" + label + "']")
        if e.is_displayed() and e.is_enabled()]
    assert len(buttons) == 1, '可点击按钮「' + label + '」应唯一，实际 ' + str(len(buttons)) + ' 个。'
    android.capture('click-' + label.lower().replace(' ', '-'))
    buttons[0].click()
    android.log('click-text', label)


def _turn_on_button(android):
    """蓝牙弹窗里「打开蓝牙」按钮：实测文案是 Turn on，用例文案是 Turn On Now。"""
    package = android.context['config']['package']
    labels = [e for e in android.driver.find_elements('xpath', "//*[@package='" + package + "' and @text]")
              if e.is_displayed() and e.is_enabled()
              and (e.text or '').strip().lower().startswith('turn on')]
    assert len(labels) == 1, ('蓝牙弹窗应有一个打开蓝牙按钮（Turn On Now/Turn on），实际 '
                              + str(len(labels)) + ' 个。')
    return labels[0]


def _dialog_closed(android, title, timeout=20):
    return android.wait(lambda: title not in texts(android), '「' + title + '」弹窗关闭', timeout,
                        handle_popups=False)


def _adb(android):
    return Adb(), android.context['phone']


def _bluetooth_on(adb, serial):
    return adb.shell(serial, 'settings', 'get', 'global', 'bluetooth_on').strip() == '1'


def _set_bluetooth(android, enable):
    """手机系统蓝牙开关（OTA 前置要求蓝牙开启，蓝牙未开启弹窗也要靠它构造）。"""
    adb, serial = _adb(android)
    adb.shell(serial, 'cmd', 'bluetooth_manager', 'enable' if enable else 'disable')
    android.wait(lambda: _bluetooth_on(adb, serial) == enable,
                 '手机蓝牙已' + ('开启' if enable else '关闭'), 20, handle_popups=False)
    android.log('bluetooth-state', {'enable': enable})


def _wifi_on(adb, serial):
    return adb.shell(serial, 'settings', 'get', 'global', 'wifi_on').strip() == '1'


def _set_network(android, enable):
    """手机联网开关：Wi-Fi 为主，移动数据尽力而为（部分 ROM 拒绝 svc data）。"""
    adb, serial = _adb(android)
    adb.shell(serial, 'svc', 'wifi', 'enable' if enable else 'disable')
    try:
        adb.shell(serial, 'svc', 'data', 'enable' if enable else 'disable')
    except RuntimeError as exc:
        android.log('network-data-toggle', {'enable': enable, 'error': str(exc).splitlines()[0]})
    android.wait(lambda: _wifi_on(adb, serial) == enable,
                 '手机 Wi-Fi 已' + ('开启' if enable else '关闭'), 20, handle_popups=False)
    android.log('network-state', {'enable': enable,
                                  'mobile_data': adb.shell(serial, 'settings', 'get', 'global', 'mobile_data')})


def _bluetooth_enabled_or_settings(android, timeout=25):
    """点「Turn On Now」后要么直接打开蓝牙，要么跳转系统蓝牙设置。"""
    adb, serial = _adb(android)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _bluetooth_on(adb, serial):
            return 'enabled'
        if android.driver.current_package != android.context['config']['package']:
            return 'settings'
        time.sleep(1)
    raise AssertionError('点击开启蓝牙按钮后 ' + str(timeout) + ' 秒内既没打开蓝牙，也没跳转系统蓝牙设置。')


def _battery_percent(android):
    """首页设备卡片的眼镜电量（tv_battery_percent）；读不到返回 None。"""
    package = android.context['config']['package']
    HomeDevicePage(android).home()
    values = [(e.text or '').strip() for e in android.driver.find_elements(
        'id', package + ':id/tv_battery_percent') if e.is_displayed()]
    values = [value for value in values if value not in ('', '-')]
    if len(values) != 1:
        return None
    match = re.search(r'\d+', values[0])
    return int(match.group()) if match else None


def _activate(android, firmware='bluetooth'):
    """只在后台激活一条可更新任务（不点 Update Now、不刷机）；调用方负责 clear_target。"""
    page = FirmwareUpdatePage(android)
    page.dismiss_stale_startup_popup()
    before, target, direction = choose_target(android, firmware)
    prepare_target(target['task_id'], mandatory=False, model=target['model'])
    android.log('ota-target', {'firmware': firmware, 'before': before, 'target': target['version'],
                               'direction': direction, 'model': target['model'],
                               'mode': 'activate-only'})
    return before, target, direction


def _open_update_page(android):
    page = FirmwareUpdatePage(android)
    page.open()
    return page


def _ota_finished(snap):
    """升级是否已经给出成功/失败结论（弹窗文案），供阶段轮询提前收尾。"""
    body = ' | '.join(snap['texts']).lower()
    if 'update failed' in body or 'upgrade failed' in body:
        return True
    return any(phrase in body for phrase in
               ('updated complete', 'update complete', 'update successful', 'upgraded successfully'))


def _wait_stage(android, stage, timeout):
    """等主按钮文案进入指定阶段；返回当时的快照，超时或升级已越过/结束返回 None。"""
    expected = STAGE_TEXT[stage].lower()
    later = [STAGE_TEXT[key].lower() for key in STAGE_ORDER[STAGE_ORDER.index(stage) + 1:]]
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = _snapshot(android)
        current = (last['btn_text'] or '').lower()
        if current == expected or current.startswith(expected):
            android.capture('stage-' + stage)
            return last
        if any(current.startswith(item) for item in later):
            android.log('stage-passed', {'stage': stage, 'button': last['btn_text']})
            return None
        if _ota_finished(last):
            android.log('stage-skipped', {'stage': stage, 'dialog': 'updated/failed'})
            return None
        time.sleep(1)
    android.log('stage-missing', {'stage': stage, 'last_button': last and last['btn_text']})
    return None


def _finish(android, page, before, target, direction, firmware, label):
    """把已经开始的升级跑完（弹窗与阶段由调用方先断言），返回升级后的实际版本。"""
    page.wait_for_completion(target['version'], before, direction, firmware=firmware, acknowledge=True)
    actual = firmware_version(android, firmware)
    assert actual == target['version'], (
        label + ' 后固件版本未达目标：升级前 ' + before + '，期望 ' + target['version']
        + '，实际 ' + actual + '。')
    android.capture('ota-done-' + label)
    return actual


def _assert_completed_dialog(android, request, label):
    """更新成功弹窗（用例 3.1/6.3）与点 OK 后的跳转（3.2/6.4）。

    快照由 wait_for_completion 在离开更新页之前记录。降级方向 APP 可能先弹
    Update Failed 但版本已达标，这种轮次没有 Updated Complete，只记 review。
    """
    record = android.context.get('ota_dialog') or {}
    outcome = android.context.get('ota_outcome')
    if outcome != 'success':
        review(request, label + '本轮 ota_outcome=' + str(outcome)
                        + '（降级时 APP 可能先报失败但版本已达标），没有 Updated Complete 弹窗，'
                        '「更新成功弹窗提示」未覆盖。')
        return {}
    assert record.get('message'), label + '升级成功但没有记录到 Updated Complete 弹窗。'
    assert record['message'].lower() == 'updated complete', (
        label + '完成弹窗文案不符：' + repr(record['message']) + '。')
    assert record['ok'] == 1, (
        label + '完成弹窗 OK 按钮应唯一，实际 ' + str(record['ok']) + ' 个。')
    assert record['acknowledged'], label + '完成弹窗的 OK 未被点击。'
    assert record['dismissed'], label + '点击 OK 后 Updated Complete 弹窗未关闭。'
    assert record['left_update_page'], (
        label + '点击 OK 后仍停留在固件更新页，没有跳到系统设置页。')
    return record


def _ready(android):
    snap = _snapshot(android)
    return snap if snap['btn_text'] == 'Update Now' else None


def _assert_ready(android, label):
    """失败/提示弹窗确认后应回到「未开始下载」的固件更新初始页。"""
    snap = android.wait(lambda: _ready(android), label + '后回到固件更新初始页', 30, handle_popups=False)
    assert not snap['progress'], label + '后仍显示传输进度条，未回到初始状态。'
    return snap


def _assert_stage_page(android, request, label, snap, initial):
    """阶段页与初始页的一致性：标题与版本号必须一致。

    Update Details 与底部电量提示在更新开始后会被 uof_upgrade_warning 警示区域替代
    （真机证据 XML 里这两个节点直接消失），所以缺失时只记 review，不按用例
    「与初始界面一致」硬判失败；节点在时必须逐字一致。
    """
    assert snap['headline'] == 'Firmware Update', (
        label + '页面标题应为 Firmware Update，实际可见文案：' + str(snap['texts'][:8]))
    assert snap['version'] == initial['version'], (
        label + '版本号 ' + repr(snap['version']) + ' 与初始页 ' + repr(initial['version'])
        + ' 不一致。')
    for field, name in (('details', '更新详情（uof_upgrade_instructions_tips）'),
                        ('battery', '底部电量提示（uof_battery_info）')):
        if snap[field] is None:
            review(request, label + '页面没有 ' + name + '：更新开始后该区域被 '
                            'uof_upgrade_warning 警示提示替代（真机 XML 实测），用例要求'
                            '「与初始界面一致」，需人工确认口径。')
            continue
        assert snap[field] == initial[field], (
            label + '的 ' + name + ' ' + repr(snap[field]) + ' 与初始页 '
            + repr(initial[field]) + ' 不一致。')


def _ota_dot_visible(android):
    return any(e.is_displayed() for e in android.driver.find_elements(
        'id', android.context['config']['package'] + ':id/red_dot'))


def _settings_page(android):
    """回到 Frame 设置页（Firmware Update 入口所在页）；不强制校验设备卡片名称。"""
    HomeDevicePage(android).setting('System Settings', require_target=False)
    return android.wait(lambda: any(e.is_displayed() for e in android.driver.find_elements(
        'id', android.context['config']['package'] + ':id/version')),
        '设置页固件更新入口', 15, handle_popups=False)


def _wait_ota_dot(android, visible, timeout):
    """等 OTA 入口黄点出现/消失，返回是否达到期望。"""
    if visible:
        predicate = lambda: _ota_dot_visible(android)
        label = 'OTA 入口更新黄点出现'
    else:
        predicate = lambda: not _ota_dot_visible(android)
        label = 'OTA 入口更新黄点消失'
    try:
        android.wait(predicate, label, timeout, handle_popups=False)
        return True
    except WaitTimeout:
        return False


def _accept_hotspot_dialog(android, timeout=600):
    """WiFi 固件下载完成后可能弹「连接眼镜热点」请求；出现则点 Connect。

    仓库里没有这张弹窗的 XML 基线，不能按 android:id/button1 这类编造的 id 定位，
    只按用例步骤 6 的「弹窗点击连接」认唯一可见的 Connect 按钮。旧实现只等 30 秒，
    下载还没结束就放弃了，这里改为等到传输/更新阶段出现或升级结束再收工。
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        body = texts(android)
        if any(text == 'Connect' for text in body):
            buttons = [e for e in android.driver.find_elements('xpath', "//*[@text='Connect']")
                       if e.is_displayed() and e.is_enabled()]
            assert len(buttons) == 1, ('眼镜热点连接弹窗应有唯一的 Connect 按钮，实际 '
                                       + str(len(buttons)) + ' 项；当前可见文案：' + str(body[:10]))
            android.capture('hotspot-dialog')
            buttons[0].click()
            android.log('hotspot', 'connected')
            return True
        lowered = ' | '.join(body).lower()
        if any(STAGE_TEXT[key].lower() in lowered for key in ('transfer', 'update')):
            android.log('hotspot-missing', '已进入传输/更新阶段，未出现热点连接弹窗')
            return False
        if any(phrase in lowered for phrase in
               ('updated complete', 'update failed', 'upgrade failed')):
            android.log('hotspot-missing', '升级已给出结论，未出现热点连接弹窗')
            return False
        time.sleep(1)
    return False


def _collect_stage_warnings(android, timeout=1800):
    """一次升级里按阶段记录 uof_upgrade_warning（警示图标 + 文案），升级结束即返回。"""
    seen = {}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        snap = _snapshot(android)
        current = (snap['btn_text'] or '').lower()
        for key in STAGE_ORDER:
            label = STAGE_TEXT[key].lower()
            if key in seen or not (current == label or current.startswith(label)):
                continue
            seen[key] = {'button': snap['btn_text'], 'warning': snap['warning'],
                         'icon': snap['warning_icon']}
            android.capture('warning-' + key)
        if _ota_finished(snap):
            break
        time.sleep(1)
    return seen


# ---- F-OTA_001 初始界面 UI 展示正确 ----
def f_ota_001(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        try:
            _open_update_page(android)
            snap = _snapshot(android)
            assert snap['headline'] == 'Firmware Update', (
                '固件更新页标题应为 Firmware Update，实际可见文案：' + str(snap['texts'][:8]))
            assert snap['version'], '固件更新页未显示固件版本号（uof_version 为空）。'
            assert re.fullmatch(r'\d+(\.\d+)+', snap['version']), (
                'uof_version 不是固件版本号格式：' + repr(snap['version']) + '。')
            if snap['version'] != before:
                review(request, '固件更新页版本号实测 ' + str(snap['version']) + '，当前设备版本 '
                                + before + '、目标版本 ' + target['version']
                                + '；与用例「1.2 版本号显示当前设备版本」不一致。真机取证里 uof_version '
                                '出现过当前版本与目标版本之外的第三个数（设备 2.00.05 / 目标 2.00.04 / '
                                '页面 2.00.06），数值口径需人工确认。')
            assert snap['tips'] == 'New firmware available.', (
                '版本说明文案不符：' + repr(snap['tips']))
            assert (snap['instructions'] or '').startswith('Update Details'), (
                '更新详情区域标题应为 Update Details，实际 ' + repr(snap['instructions']))
            if snap['instructions'] != 'Update Details':
                review(request, '更新详情区域标题实测 ' + repr(snap['instructions'])
                                + '，用例文案为 Update Details（实际带冒号）。')
            assert snap['details'], '更新详情条目为空（uof_upgrade_instructions_tips）。'
            assert snap['battery'] == 'Keep the glasses battery above 20%.', (
                '底部提示文案不符：' + repr(snap['battery']))
            assert snap['btn_text'] == 'Update Now', (
                '主按钮文案应为 Update Now，实际 ' + repr(snap['btn_text']))
            assert snap['btn_clickable'], 'Update Now 按钮（uof_btn）不可点击。'
            android.capture('F-OTA_001-initial-page')
            request.node.user_properties.append(
                ('studio_detail',
                 '固件更新初始页元素齐全：标题 Firmware Update、版本号 ' + str(snap['version'])
                 + '、「' + snap['tips'] + '」、' + snap['instructions'] + ' '
                 + snap['details'] + '、「' + snap['battery'] + '」、可点击的 ' + snap['btn_text'] + '。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_003 蓝牙未开启提示及更新 ----
def f_ota_003(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        try:
            page = _open_update_page(android)
            _set_bluetooth(android, False)
            try:
                page.start()
                body = _wait_dialog(android, 'Bluetooth is off', 45)
                assert 'Please turn on Bluetooth to find and connect to nearby glasses.' in body, (
                    '蓝牙未开启弹窗提示文案不符，当前可见文案：' + str(body[:10]))
                _click_text(android, 'Cancel')
                _dialog_closed(android, 'Bluetooth is off')
                snap = _snapshot(android)
                assert snap['btn_text'] == 'Update Now', (
                    '点击 Cancel 后应仍停留在固件更新初始页（Update Now），实际按钮 '
                    + repr(snap['btn_text']))
                page.start()
                _wait_dialog(android, 'Bluetooth is off', 45)
                button = _turn_on_button(android)
                label = (button.text or '').strip()
                button.click()
                android.log('bluetooth-dialog', {'button': label})
                if label != 'Turn On Now':
                    review(request, '蓝牙未开启弹窗的开启按钮实测 ' + repr(label)
                                    + '，用例文案为 Turn On Now。')
                turned = _bluetooth_enabled_or_settings(android)
            finally:
                _set_bluetooth(android, True)
            before2, after2, expected2, detail2 = _assert_updated(android, 'bluetooth', 'bt-on-update')
            request.node.user_properties.append(
                ('studio_detail',
                 '关闭手机蓝牙后点 Update Now 弹出「Bluetooth is off」弹窗；点 Cancel 后仍停在固件更新页；'
                 '再次唤出并点「' + label + '」后蓝牙经 ' + turned + ' 恢复，随后升级成功 '
                 + before2 + ' → ' + after2 + '（目标 ' + expected2 + '）。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_005 电量不足提示及更新 ----
def f_ota_005(android, request):
    def action():
        level = _battery_percent(android)
        if level is None:
            raise TestBlocked('首页未读到眼镜电量（tv_battery_percent 无有效值），无法确认「电量<20%」前置。')
        if level >= BATTERY_MIN:
            raise TestBlocked('用例要求眼镜电量真实低于 ' + str(BATTERY_MIN) + '%，当前 ' + str(level)
                              + '%；需要物理放电到 20% 以下才能验证电量不足弹窗。')
        before, target, direction = _activate(android, 'bluetooth')
        try:
            page = _open_update_page(android)
            page.start()
            body = _wait_dialog(android, 'Low Battery', 45)
            assert 'Battery below 20%. Please charge and try again.' in body, (
                '电量不足弹窗提示文案不符，当前可见文案：' + str(body[:10]))
            _click_text(android, 'OK')
            _dialog_closed(android, 'Low Battery')
            _assert_ready(android, '电量不足弹窗')
            charged = _battery_percent(android)
            if charged is None or charged < BATTERY_MIN:
                raise TestBlocked('电量不足弹窗与点击 OK 回到初始态已通过；当前电量 ' + str(charged)
                                  + '% 仍低于 ' + str(BATTERY_MIN) + '%，'
                                  '需要人工充电到 20% 以上才能验证「恢复后升级成功」。')
            before2, after2, expected2, detail2 = _assert_updated(android, 'bluetooth', 'charged-update')
            request.node.user_properties.append(
                ('studio_detail',
                 '电量 ' + str(level) + '% 时点 Update Now 弹出「Low Battery」，内容与用例一致，'
                 '点 OK 后回到固件更新初始页；充电到 ' + str(charged) + '% 后升级成功 '
                 + before2 + ' → ' + after2 + '（目标 ' + expected2 + '）。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_006 无网络提示及更新 ----
def f_ota_006(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        try:
            page = _open_update_page(android)
            _set_network(android, False)
            try:
                page.start()
                body = _wait_dialog(android, 'No Network', 60)
                assert 'Network connection failed. Please check and try again.' in body, (
                    '无网络弹窗提示文案不符，当前可见文案：' + str(body[:10]))
                _click_text(android, 'OK')
                _dialog_closed(android, 'No Network')
                _assert_ready(android, '无网络弹窗')
            finally:
                _set_network(android, True)
            before2, after2, expected2, detail2 = _assert_updated(android, 'bluetooth', 'network-restored')
            request.node.user_properties.append(
                ('studio_detail',
                 '断开手机网络后点 Update Now 弹出「No Network」弹窗，正文与用例一致，点 OK 后回到初始页；'
                 '恢复网络后升级成功 ' + before2 + ' → ' + after2 + '（目标 ' + expected2 + '）。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_010 下载中 UI 展示正确 ----
def f_ota_010(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        page = _open_update_page(android)
        initial = _snapshot(android)
        try:
            page.start()
            snap = _wait_stage(android, 'download', 300)
            _finish(android, page, before, target, direction, 'bluetooth', 'download-ui')
            if snap is None:
                raise TestBlocked('未观察到下载阶段（主按钮没有变成 Firmware Downloading）；'
                                  '本地已缓存固件包时下载阶段会被跳过，而且仓库全部真机证据里 '
                                  'uof_btn_text 只出现过 Update Now / Firmware Transferring，'
                                  '没有下载中文案的基线，无法验证下载中 UI。')
            _assert_stage_page(android, request, '下载中', snap, initial)
            assert (snap['btn_text'] or '').lower() == 'firmware downloading', (
                '下载中主按钮文案应为 Firmware Downloading，实际 ' + repr(snap['btn_text']))
            assert snap['progress'], '下载中主按钮缺少 loading 动画控件（uof_btn_progress）。'
            review(request, 'XML 只能证明 uof_btn_progress 覆盖层存在，「loading 加载动画」是否在动'
                            '需人工核对截图。')
            review(request, '下载中「按钮置灰不可重复点击」属视觉状态：XML 里 uof_btn 仍为 enabled='
                            + str(snap['btn_enabled']) + ', clickable=' + str(snap['btn_clickable'])
                            + '，需人工核对截图。')
            request.node.user_properties.append(
                ('studio_detail',
                 '下载阶段页面标题/版本号 ' + str(snap['version']) + ' 与初始页一致，'
                 '主按钮文案变为 Firmware Downloading 且出现 loading 控件；本轮升级最终 '
                 + before + ' → ' + target['version'] + '。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_013 下载中断网提示及更新 ----
def f_ota_013(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        page = _open_update_page(android)
        desc = None
        try:
            page.start()
            snap = _wait_stage(android, 'download', 120)
            if snap is None:
                _finish(android, page, before, target, direction, 'bluetooth', 'download-missing')
                raise TestBlocked('下载阶段未出现（主按钮没有变成 Firmware Downloading），'
                                  '无法构造下载中断网场景。')
            _set_network(android, False)
            try:
                _wait_dialog(android, 'Update Failed', 300)
                desc = _dialog_body(android)
                assert desc, '下载失败弹窗缺少正文（tvDesc）。'
                assert 'failed' in desc.lower(), '下载失败弹窗正文未说明失败：' + repr(desc)
                if desc != 'Firmware download failed. Please try again later.':
                    review(request, '下载失败弹窗正文实测 ' + repr(desc)
                                    + '，用例文案为 Firmware download failed. Please try again later.')
                _click_text(android, 'OK')
                _dialog_closed(android, 'Update Failed')
                _assert_ready(android, '下载失败弹窗')
            finally:
                _set_network(android, True)
            before2, after2, expected2, detail2 = _assert_updated(android, 'bluetooth', 'download-retry')
            request.node.user_properties.append(
                ('studio_detail',
                 '下载中切断手机网络后弹出「Update Failed」（' + str(desc) + '），点 OK 后回到固件更新初始页；'
                 '恢复网络重新 Update Now 后升级成功 ' + before2 + ' → ' + after2
                 + '（目标 ' + expected2 + '）。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_024 传输中 UI 展示正确 ----
def f_ota_024(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        page = _open_update_page(android)
        initial = _snapshot(android)
        try:
            page.start()
            snap = _wait_stage(android, 'transfer', 900)
            _finish(android, page, before, target, direction, 'bluetooth', 'transfer-ui')
            if snap is None:
                raise TestBlocked('未观察到传输阶段（主按钮没有变成 Firmware Transferring），'
                                  '无法验证传输中 UI。')
            _assert_stage_page(android, request, '传输中', snap, initial)
            assert (snap['btn_text'] or '').lower() == 'firmware transferring', (
                '传输中主按钮文案应为 Firmware Transferring，实际 ' + repr(snap['btn_text']))
            assert snap['progress'], '传输中未显示进度条控件（uof_btn_progress）。'
            review(request, 'uof_btn_progress 是覆盖整个按钮的自绘 View，XML 没有百分比或进度值'
                            '（同 F-OTA_025 的阻塞原因），只能证明进度条存在、无法读出进度。')
            review(request, '传输中「按钮置灰」属视觉状态：XML 里 uof_btn 仍为 enabled='
                            + str(snap['btn_enabled']) + ', clickable=' + str(snap['btn_clickable'])
                            + '，需人工核对截图。')
            request.node.user_properties.append(
                ('studio_detail',
                 '传输阶段页面标题/版本号 ' + str(snap['version']) + ' 与初始页一致，'
                 '主按钮文案变为 Firmware Transferring 且展示进度条 uof_btn_progress；本轮升级最终 '
                 + before + ' → ' + target['version'] + '。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_027 传输阶段蓝牙断连，重新升级 ----
def f_ota_027(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        page = _open_update_page(android)
        desc = None
        try:
            page.start()
            snap = _wait_stage(android, 'transfer', 900)
            if snap is None:
                _finish(android, page, before, target, direction, 'bluetooth', 'transfer-missing')
                raise TestBlocked('未观察到传输阶段（主按钮没有变成 Firmware Transferring），'
                                  '无法构造传输中断蓝牙场景。')
            _set_bluetooth(android, False)
            try:
                _wait_dialog(android, 'Update Failed', 300)
                desc = _dialog_body(android)
                assert desc, '更新失败弹窗缺少正文（tvDesc）。'
                assert 'failed' in desc.lower(), '更新失败弹窗正文未说明失败：' + repr(desc)
                if desc != 'Firmware transfer failed. Please try again later.':
                    review(request, '传输失败弹窗正文实测 ' + repr(desc)
                                    + '，用例文案为 Firmware transfer failed. Please try again later.')
                _click_text(android, 'OK')
                _dialog_closed(android, 'Update Failed')
                _assert_ready(android, '传输失败弹窗')
            finally:
                _set_bluetooth(android, True)
            before2, after2, expected2, detail2 = _assert_updated(android, 'bluetooth', 'bt-retry')
            request.node.user_properties.append(
                ('studio_detail',
                 '传输中关闭手机蓝牙后弹出「Update Failed」（' + str(desc) + '），点 OK 后回到初始状态；'
                 '蓝牙恢复后重新 Update Now 升级成功 ' + before2 + ' → ' + after2
                 + '（目标 ' + expected2 + '）。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_035 传输中杀进程后状态 ----
def f_ota_035(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        page = _open_update_page(android)
        try:
            page.start()
            snap = _wait_stage(android, 'transfer', 900)
            if snap is None:
                _finish(android, page, before, target, direction, 'bluetooth', 'transfer-missing')
                raise TestBlocked('未观察到传输阶段（主按钮没有变成 Firmware Transferring），'
                                  '无法构造传输中杀进程场景。')
            android.restart()
            android.log('kill-process', '传输阶段强制停止 APP 并重新拉起')
            page = _open_update_page(android)
            resumed = _snapshot(android)
            if resumed['btn_text'] == 'Update Now':
                page.start()
            actual = _finish(android, page, before, target, direction, 'bluetooth', 'killed-transfer')
            review(request, '传输中杀进程后重新进入固件更新页，主按钮为 ' + repr(resumed['btn_text'])
                            + '；用例没有写明是自动续传还是重新开始下载，本轮按「能继续传输并成功升级」判定。')
            request.node.user_properties.append(
                ('studio_detail',
                 '传输阶段强停 APP 并重新打开后进入固件更新页（主按钮 ' + str(resumed['btn_text'])
                 + '），升级继续并成功：' + before + ' → ' + actual
                 + '（目标 ' + target['version'] + '）。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_036 更新中 UI 展示正确 ----
def f_ota_036(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        page = _open_update_page(android)
        initial = _snapshot(android)
        try:
            page.start()
            snap = _wait_stage(android, 'update', 900)
            _finish(android, page, before, target, direction, 'bluetooth', 'update-ui')
            if snap is None:
                raise TestBlocked('未观察到更新阶段（主按钮没有变成 Firmware Updating），'
                                  '无法验证更新中 UI；仓库全部真机证据（含升级成功的那轮）里更新期间'
                                  'uof_btn_text 仍是 Firmware Transferring，没有 Firmware Updating 的基线。')
            _assert_stage_page(android, request, '更新中', snap, initial)
            assert (snap['btn_text'] or '').lower() == 'firmware updating', (
                '更新中主按钮文案应为 Firmware Updating，实际 ' + repr(snap['btn_text']))
            assert snap['progress'], '更新中主按钮缺少 loading 动画控件（uof_btn_progress）。'
            review(request, 'XML 只能证明 uof_btn_progress 覆盖层存在，「loading 加载动画」是否在动'
                            '需人工核对截图。')
            request.node.user_properties.append(
                ('studio_detail',
                 '更新阶段页面标题/版本号 ' + str(snap['version']) + ' 与初始页一致，'
                 '主按钮文案变为 Firmware Updating 且出现 loading 控件；本轮升级最终 '
                 + before + ' → ' + target['version'] + '。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_042 固件版本号刷新 ----
def f_ota_042(android, request):
    def action():
        before, after, expected, detail = _assert_updated(android, 'bluetooth', 'version-refresh')
        assert after != before, '升级后版本号未变化：升级前后都是 ' + str(before) + '。'
        again = firmware_version(android, 'bluetooth')
        assert again == expected, (
            '重新进入系统设置 Device Info 读取的蓝牙固件版本为 ' + again
            + '，与升级目标 ' + expected + ' 不一致。')
        request.node.user_properties.append(
            ('studio_detail',
             '升级完成后系统设置 Device Info 的蓝牙固件版本由 ' + before + ' 刷新为 ' + again
             + '（目标 ' + expected + '），二次读取一致。'))
    guard(android, request, action)


# ---- F-OTA_045 无网络弹窗 UI 展示正确 ----
def f_ota_045(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        try:
            page = _open_update_page(android)
            _set_network(android, False)
            try:
                page.start()
                body = _wait_dialog(android, 'No Network', 60)
                assert 'Network connection failed. Please check and try again.' in body, (
                    '无网络弹窗提示文本不符，当前可见文案：' + str(body[:10]))
                assert 'Cancel' not in body, '无网络弹窗不应出现 Cancel 按钮：' + str(body[:10])
                _click_text(android, 'OK')
                _dialog_closed(android, 'No Network')
                _assert_ready(android, '无网络弹窗')
            finally:
                _set_network(android, True)
            request.node.user_properties.append(
                ('studio_detail',
                 '无网络弹窗标题「No Network」、正文「Network connection failed. Please check and try '
                 'again.」与唯一 OK 按钮均符合用例，点 OK 后回到固件更新初始页。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_046 蓝牙弹窗 UI 展示正确 ----
def f_ota_046(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        try:
            page = _open_update_page(android)
            _set_bluetooth(android, False)
            label = ''
            try:
                page.start()
                body = _wait_dialog(android, 'Bluetooth is off', 45)
                assert 'Please turn on Bluetooth to find and connect to nearby glasses.' in body, (
                    '蓝牙弹窗提示文本不符，当前可见文案：' + str(body[:10]))
                assert 'Cancel' in body, '蓝牙弹窗缺少 Cancel 按钮：' + str(body[:10])
                button = _turn_on_button(android)
                label = (button.text or '').strip()
                if label != 'Turn On Now':
                    review(request, '蓝牙弹窗的开启按钮实测 ' + repr(label)
                                    + '，用例文案为 Turn On Now。')
                _click_text(android, 'Cancel')
                _dialog_closed(android, 'Bluetooth is off')
                _assert_ready(android, '蓝牙弹窗')
            finally:
                _set_bluetooth(android, True)
            request.node.user_properties.append(
                ('studio_detail',
                 '蓝牙弹窗标题「Bluetooth is off」、提示文本与用例一致，操作按钮为 Cancel + '
                 + repr(label) + '，点 Cancel 后回到固件更新初始页。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_047 电量不足弹窗 UI 展示正确 ----
def f_ota_047(android, request):
    def action():
        level = _battery_percent(android)
        if level is None:
            raise TestBlocked('首页未读到眼镜电量（tv_battery_percent 无有效值），无法确认「电量<20%」前置。')
        if level >= BATTERY_MIN:
            raise TestBlocked('用例要求眼镜电量真实低于 ' + str(BATTERY_MIN) + '%，当前 ' + str(level)
                              + '%；需要物理放电到 20% 以下才能触发电量不足弹窗。')
        before, target, direction = _activate(android, 'bluetooth')
        try:
            page = _open_update_page(android)
            page.start()
            body = _wait_dialog(android, 'Low Battery', 45)
            assert 'Battery below 20%. Please charge and try again.' in body, (
                '电量不足弹窗提示文本不符，当前可见文案：' + str(body[:10]))
            assert 'Cancel' not in body, '电量不足弹窗不应出现 Cancel 按钮：' + str(body[:10])
            _click_text(android, 'OK')
            _dialog_closed(android, 'Low Battery')
            _assert_ready(android, '电量不足弹窗')
            request.node.user_properties.append(
                ('studio_detail',
                 '电量 ' + str(level) + '% 时点 Update Now 弹出「Low Battery」，正文'
                 '「Battery below 20%. Please charge and try again.」与唯一 OK 按钮符合用例，'
                 '点 OK 后回到固件更新初始页。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_049 下载失败弹窗 UI 展示正确 ----
def f_ota_049(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        page = _open_update_page(android)
        desc = None
        try:
            page.start()
            snap = _wait_stage(android, 'download', 120)
            if snap is None:
                _finish(android, page, before, target, direction, 'bluetooth', 'download-missing')
                raise TestBlocked('下载阶段未出现（主按钮没有变成 Firmware Downloading），'
                                  '无法构造下载失败弹窗。')
            _set_network(android, False)
            try:
                body = _wait_dialog(android, 'Update Failed', 300)
                desc = _dialog_body(android)
                assert desc, '下载失败弹窗缺少正文（tvDesc）。'
                assert 'failed' in desc.lower(), '下载失败弹窗正文未说明失败：' + repr(desc)
                assert 'Cancel' not in body, '下载失败弹窗不应出现 Cancel 按钮：' + str(body[:10])
                if desc != 'Firmware download failed. Please try again later.':
                    review(request, '下载失败弹窗正文实测 ' + repr(desc)
                                    + '，用例文案为 Firmware download failed. Please try again later.')
                _click_text(android, 'OK')
                _dialog_closed(android, 'Update Failed')
                _assert_ready(android, '下载失败弹窗')
            finally:
                _set_network(android, True)
            request.node.user_properties.append(
                ('studio_detail',
                 '下载中切断网络后弹出「Update Failed」弹窗，正文 ' + repr(desc)
                 + '、唯一 OK 按钮符合用例，点 OK 后回到固件更新初始页。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_050 传输失败弹窗 UI 展示正确 ----
def f_ota_050(android, request):
    def action():
        before, target, direction = _activate(android, 'bluetooth')
        page = _open_update_page(android)
        desc = None
        try:
            page.start()
            snap = _wait_stage(android, 'transfer', 900)
            if snap is None:
                _finish(android, page, before, target, direction, 'bluetooth', 'transfer-missing')
                raise TestBlocked('未观察到传输阶段（主按钮没有变成 Firmware Transferring），'
                                  '无法构造传输失败弹窗。')
            _set_bluetooth(android, False)
            try:
                body = _wait_dialog(android, 'Update Failed', 300)
                desc = _dialog_body(android)
                assert desc, '传输失败弹窗缺少正文（tvDesc）。'
                assert 'failed' in desc.lower(), '传输失败弹窗正文未说明失败：' + repr(desc)
                assert 'Cancel' not in body, '传输失败弹窗不应出现 Cancel 按钮：' + str(body[:10])
                if desc != 'Firmware transfer failed. Please try again later.':
                    review(request, '传输失败弹窗正文实测 ' + repr(desc)
                                    + '，用例文案为 Firmware transfer failed. Please try again later.')
                _click_text(android, 'OK')
                _dialog_closed(android, 'Update Failed')
                _assert_ready(android, '传输失败弹窗')
            finally:
                _set_bluetooth(android, True)
            request.node.user_properties.append(
                ('studio_detail',
                 '传输中关闭手机蓝牙后弹出「Update Failed」弹窗，正文 ' + repr(desc)
                 + '、唯一 OK 按钮符合用例，点 OK 后回到固件更新初始页。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


# ---- F-OTA_086 / 087 BT+WiFi OTA 下载、传输、升级期间的警示提示 ----
def _warning_case(android, request, firmware, label):
    def action():
        before, target, direction = _activate(android, firmware)
        page = _open_update_page(android)
        try:
            page.start()
            seen = _collect_stage_warnings(android)
            actual = _finish(android, page, before, target, direction, firmware, label)
            assert seen, '启动更新后在下载/传输/更新任何阶段都没有读到警示提示（uof_upgrade_warning）。'
            for key, item in seen.items():
                assert item['warning'], STAGE_TEXT[key] + ' 阶段警示提示没有文案。'
                assert item['icon'], STAGE_TEXT[key] + ' 阶段警示提示缺少警示图标。'
                text = item['warning']
                assert text.startswith('Please stay in the app') or ('升级' in text and '眼镜' in text), (
                    STAGE_TEXT[key] + ' 阶段警示文案既不是英文也不是中文警示：' + repr(text))
                if text not in (EN_WARNING, ZH_WARNING):
                    review(request, STAGE_TEXT[key] + ' 阶段警示文案实测 ' + repr(text)
                                    + '，与用例给的中英文文案不完全一致。')
            missing = [STAGE_TEXT[key] for key in STAGE_ORDER if key not in seen]
            if missing:
                review(request, '本轮未观察到阶段 ' + str(missing) + '，这些阶段的警示提示无法验证。')
            languages = sorted({'英文' if item['warning'] == EN_WARNING else '中文'
                                for item in seen.values()})
            review(request, '本轮只覆盖 ' + '、'.join(languages)
                            + ' 文案；用例第 3 步要求切换另一语言环境复测，未在本轮执行。')
            request.node.user_properties.append(
                ('studio_detail',
                 firmware + ' 固件升级过程中按阶段读到带警示图标的提示：'
                 + '；'.join(STAGE_TEXT[key] + '→' + (item['warning'] or '')[:28] + '…'
                            for key, item in seen.items())
                 + '；升级结果 ' + before + ' → ' + actual + '（目标 ' + target['version'] + '）。'))
        finally:
            clear_target(target['task_id'])
    guard(android, request, action)


def f_ota_086(android, request):
    _warning_case(android, request, 'wifi', 'wifi-warning')


def f_ota_087(android, request):
    _warning_case(android, request, 'bluetooth', 'bt-warning')


# ---- F-OTA_124 蓝牙 + WiFi 固件先后更新 ----
def f_ota_124(android, request):
    def action():
        # 前置：蓝牙和 WiFi 两个固件都要有可更新目标。缺一个就在开始刷机前 BLOCKED，
        # 不能先花半小时刷完蓝牙、再发现 WiFi 任务没配。
        for firmware in ('bluetooth', 'wifi'):
            choose_target(android, firmware)
        bt_before, bt_target, bt_direction = _activate(android, 'bluetooth')
        try:
            page = _open_update_page(android)
            snap = _snapshot(android)
            assert snap['details'], '固件更新页更新详情为空，没有显示蓝牙固件更新内容。'
            if bt_target['version'] not in (snap['details'] or ''):
                review(request, '页面更新详情 ' + repr(snap['details']) + ' 未包含蓝牙目标版本 '
                                + bt_target['version'] + '；详情文案来自后台任务描述，'
                                '是否对应蓝牙固件需人工确认。')
            bt_details = snap['details']
            android.context.pop('ota_dialog', None)
            page.start()
            after_bt = _finish(android, page, bt_before, bt_target, bt_direction, 'bluetooth', 'bt-first')
            bt_stages = android.context.get('ota_stages') or []
            assert 'transfer' in bt_stages, (
                '蓝牙固件没有观察到传输阶段（用例 2.2「下载完成自动传输并更新」）；实际阶段 '
                + str(bt_stages))
            if 'download' not in bt_stages:
                review(request, '蓝牙固件下载阶段未捕获（下载不到 1 秒或固件已缓存），用例 2.1'
                                '「开始下载蓝牙固件」只能由后续自动传输与升级成功间接证明。')
            _assert_completed_dialog(android, request, '蓝牙固件')
        finally:
            clear_target(bt_target['task_id'])
        # 3.3 还要有 WiFi 固件可更新，OTA 入口的黄点才会保留
        wifi_before, wifi_target, wifi_direction = _activate(android, 'wifi')
        hotspot = False
        try:
            _settings_page(android)
            dot = _wait_ota_dot(android, True, 20)
            if not dot:
                _settings_page(android)
                dot = _wait_ota_dot(android, True, 20)
                if dot:
                    review(request, '系统设置页 OTA 入口黄点要重新进入设置页才出现，刷新时机需人工确认。')
            assert dot, ('蓝牙固件升级完成后系统设置 OTA 入口没有更新黄点（red_dot）；'
                         'WiFi 目标 ' + wifi_target['version'] + ' 已激活。')
            page = _open_update_page(android)
            snap = _snapshot(android)
            assert snap['details'], '再次进入固件更新页后更新详情为空，没有显示 WiFi 固件更新内容。'
            assert snap['details'] != bt_details, (
                '再次进入固件更新页的更新详情仍是蓝牙固件的 ' + repr(snap['details'])
                + '，没有切换到 WiFi 固件内容。')
            if wifi_target['version'] not in (snap['details'] or ''):
                review(request, '页面更新详情 ' + repr(snap['details']) + ' 未包含 WiFi 目标版本 '
                                + wifi_target['version'] + '；详情文案来自后台任务描述，'
                                '是否对应 WiFi 固件需人工确认。')
            android.context.pop('ota_dialog', None)
            page.start()
            hotspot = _accept_hotspot_dialog(android)
            after_wifi = _finish(android, page, wifi_before, wifi_target, wifi_direction, 'wifi',
                                 'wifi-second')
            wifi_stages = android.context.get('ota_stages') or []
            assert 'transfer' in wifi_stages, (
                'WiFi 固件没有观察到传输阶段（用例 6.1「开始传输 WIFI 固件」）；实际阶段 '
                + str(wifi_stages))
            if 'download' not in wifi_stages:
                review(request, 'WiFi 固件下载阶段未捕获（下载不到 1 秒或固件已缓存），用例 5.1'
                                '「开始下载 WIFI 固件」只能由后续自动传输与升级成功间接证明。')
            _assert_completed_dialog(android, request, 'WiFi 固件')
        finally:
            clear_target(wifi_target['task_id'])
        _settings_page(android)
        assert _wait_ota_dot(android, False, 20), (
            'WiFi 固件升级完成后系统设置 OTA 入口仍有更新黄点（red_dot）。')
        if not hotspot:
            review(request, 'WiFi 固件下载完成后没有出现「连接眼镜热点」弹窗，用例 5.2 无法验证；'
                            '可能是当前版本自动连接了眼镜热点，也可能弹窗按钮文案不是 Connect。')
        request.node.user_properties.append(
            ('studio_detail',
             '先完成蓝牙固件 ' + bt_before + ' → ' + after_bt + '（目标 ' + bt_target['version']
             + '），回到设置页后 OTA 入口仍有黄点；再次进入显示 WiFi 固件内容并完成 '
             + wifi_before + ' → ' + after_wifi + '（目标 ' + wifi_target['version']
             + '），随后 OTA 入口黄点消失。'))
    guard(android, request, action)


# ---- 无法脚本化的前置：统一按 BLOCKED 记录缺口 ----
_f_ota_004 = _physical_blocked(
    '需要眼镜真正断开（关机或移出蓝牙范围）才能看到「Connect glasses and try again.」Toast；'
    '关手机蓝牙会先命中「Bluetooth is off」前置，脚本无法在保留绑定且眼镜在线的前提下断开眼镜，'
    '恢复连接还要人工给眼镜开机。')
_f_ota_014 = _physical_blocked(
    '需要服务端下发 MD5 与固件包不一致的包才能触发校验失败（按钮变 RetryDownload）；'
    'OTA 后台和仓库都没有构造校验失败的入口。')
_f_ota_015 = _physical_blocked(
    '同 F-OTA_014：必须先构造 MD5 校验失败，才能检查本地安装包是否被删除；'
    '固件包在私有目录，取证还需要 run-as/root。')
_f_ota_016 = _physical_blocked(
    '同 F-OTA_014：需要在 MD5 校验失败后由服务端恢复正常包再点 RetryDownload 重试，故障注入不可控。')
_f_ota_025 = _physical_blocked(
    '传输进度条 uof_btn_progress 是自绘 View，XML 里没有 progress/百分比属性，页面也没有百分比文案'
    '（证据里唯一含 % 的是电量提示），无法读取 0%→100% 的数值递增。')
_f_ota_028 = _physical_blocked(
    '需要把眼镜关机或移出范围制造「眼镜断连」的传输中断；关手机蓝牙属于 F-OTA_027 的场景，'
    '恢复还需人工给眼镜开机重新连接。')
_f_ota_051 = _physical_blocked(
    '需要眼镜端真的更新失败（刷入失败或中途断电）才会弹出「Firmware update failed」；'
    '仓库没有可控的失败注入，真机也不接受故意刷坏。')


HANDLERS.update({
    'F-OTA_001': f_ota_001,
    'F-OTA_003': f_ota_003,
    'F-OTA_004': _f_ota_004,
    'F-OTA_005': f_ota_005,
    'F-OTA_006': f_ota_006,
    'F-OTA_010': f_ota_010,
    'F-OTA_013': f_ota_013,
    'F-OTA_014': _f_ota_014,
    'F-OTA_015': _f_ota_015,
    'F-OTA_016': _f_ota_016,
    'F-OTA_024': f_ota_024,
    'F-OTA_025': _f_ota_025,
    'F-OTA_027': f_ota_027,
    'F-OTA_028': _f_ota_028,
    'F-OTA_035': f_ota_035,
    'F-OTA_036': f_ota_036,
    'F-OTA_042': f_ota_042,
    'F-OTA_045': f_ota_045,
    'F-OTA_046': f_ota_046,
    'F-OTA_047': f_ota_047,
    'F-OTA_049': f_ota_049,
    'F-OTA_050': f_ota_050,
    'F-OTA_051': _f_ota_051,
    'F-OTA_086': f_ota_086,
    'F-OTA_087': f_ota_087,
    'F-OTA_124': f_ota_124,
})
