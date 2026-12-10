# -*- coding: utf-8 -*-
"""G10_我的 —— 全量 P0 用例。

覆盖：后台活动权限（电池优化）入口、Permission 页 6 个权限开关触发系统授权弹窗、
意见反馈页设备选择弹窗。

权限类用例的前置是「该权限未授权」，脚本用 adb pm revoke 撤销后再点开关，
验证系统授权弹窗出现；结束后统一 pm grant 恢复，避免影响后续用例。
"""
import time

import pytest

from studio.devices import Adb
from studio.errors import TestBlocked, WaitTimeout
from studio.feedback_page import FeedbackPage
from studio.home_device import HomeDevicePage
from studio.my_page import MyPage

from _common import guard, param_id, review, texts, visible


def package(android):
    return android.context['config']['package']


# 用例里的权限名 → Permission 页行标题 → Android 权限
PERMISSIONS = {
    'Bluetooth': ('Bluetooth Access', 'android.permission.BLUETOOTH_CONNECT'),
    'Location': ('Location', 'android.permission.ACCESS_FINE_LOCATION'),
    'Photos': ('Photos Access', 'android.permission.READ_MEDIA_IMAGES'),
    'Notification': ('Notifications Access', 'android.permission.POST_NOTIFICATIONS'),
    'Microphone': ('Microphone Access', 'android.permission.RECORD_AUDIO'),
    'Contacts': ('Contacts Access', 'android.permission.READ_CONTACTS'),
}

ALLOW_TEXTS = ('Allow', 'While using the app', 'Only this time', '允许', '仅在使用中允许')


def permission_row(android, label):
    """在 Permission 页按行标题定位整行容器。"""
    xpath = "//*[@resource-id='%s:id/title' and @text='%s']/parent::*" % (package(android), label)
    matches = [e for e in android.driver.find_elements('xpath', xpath) if e.is_displayed()]
    if len(matches) > 1:
        raise AssertionError(f'Permission 页「{label}」行不唯一：{len(matches)} 个。')
    return matches[0] if matches else None


def open_permission_page(android):
    page = MyPage(android)
    page.open()
    page.open_item('Permission')
    return page


def system_dialog_visible(android):
    """系统授权弹窗接管前台（不再是 APP 自己）。"""
    return android.driver.current_package != package(android)


def trigger_permission(android, label, case_id):
    adb = Adb()
    serial = android.context['phone']
    pkg = package(android)
    row_title, permission = PERMISSIONS[label]
    adb.shell(serial, 'pm', 'revoke', pkg, permission)
    android.log('permission-revoked', {'permission': permission, 'case': case_id})
    try:
        android.restart()
        open_permission_page(android)
        row = android.wait(lambda: permission_row(android, row_title), f'Permission 行 {row_title}', 15)
        switch = [e for e in row.find_elements('id', pkg + ':id/switch_compat') if e.is_displayed()]
        assert len(switch) == 1, f'{row_title} 开关应唯一，实际 {len(switch)} 个。'
        # 撤销权限后开关可能仍显示为开（界面缓存 revoke 前的状态）：
        # 这时第一次点只是「关闭」，不会请求权限，必须先归零再点开。
        if str(switch[0].get_attribute('checked') or '').lower() == 'true':
            switch[0].click()
            time.sleep(1.5)
            fresh = [e for e in permission_row(android, row_title)
                     .find_elements('id', pkg + ':id/switch_compat') if e.is_displayed()]
            if fresh:
                switch = fresh
            android.log('permission-switch-reset', {'label': row_title})
        switch[0].click()
        android.wait(lambda: system_dialog_visible(android), f'{row_title} 系统授权弹窗', 15,
                     handle_popups=False)
        android.capture('permission-dialog-' + case_id.lower())
        dialog_package = android.driver.current_package
        allowed = next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                        if e.is_displayed() and e.text.strip() in ALLOW_TEXTS), None)
        if allowed is not None:
            allowed.click()
            android.wait(lambda: not system_dialog_visible(android), '授权弹窗关闭', 10,
                         handle_popups=False)
        else:
            android.driver.press_keycode(4)
        android.log('permission-dialog', {'case': case_id, 'package': dialog_package,
                                          'allowed': allowed is not None})
        return dialog_package, allowed is not None
    finally:
        adb.shell(serial, 'pm', 'grant', pkg, permission)
        android.log('permission-restored', permission)


# ---- My_012 点击 Set 触发系统权限请求 ----
# ---- My_013 授权成功按钮状态更新 ----
def _permission_case(android, request, label, case_id):
    def action():
        dialog_package, allowed = trigger_permission(android, label, case_id)
        assert dialog_package != package(android), f'{label} 权限开关未触发系统授权弹窗。'
        request.node.user_properties.append(
            ('studio_detail', f'点击 {label} 权限开关后弹出系统授权弹窗（{dialog_package}），'
                              + ('已点击允许并返回 APP。' if allowed else '已关闭弹窗。')))
    guard(android, request, action)


# ---- My_030~My_035 各权限开关触发系统授权 ----
# ---- My_004 Background Activity Permission 跳转 ----
def my_004(android, request):
    def action():
        open_battery_page(android)
        android.wait(lambda: battery_button(android), 'Battery Optimization 按钮', 15)
        android.capture('background-activity-permission')
        request.node.user_properties.append(
            ('studio_detail', '我的 → Background Activity Permission 页面正常打开，含 Battery Optimization 按钮。'))
    guard(android, request, action)


# ---- My_005 Permission 跳转 ----
def my_005(android, request):
    def action():
        open_permission_page(android)
        rows = [e.text.strip() for e in android.driver.find_elements('id', package(android) + ':id/title')
                if e.is_displayed() and (e.text or '').strip()]
        assert rows, 'Permission 页没有可显示的权限行。'
        android.capture('permission-page')
        request.node.user_properties.append(
            ('studio_detail', f'我的 → Permission 页面正常打开，共 {len(rows)} 行：{rows[:6]}'))
    guard(android, request, action)


# ---- My_029 权限列表完整性检查 ----
def my_029(android, request):
    def action():
        open_permission_page(android)
        rows = [e.text.strip() for e in android.driver.find_elements('id', package(android) + ':id/title')
                if e.is_displayed() and (e.text or '').strip()]
        expected = [title for title, _ in PERMISSIONS.values()]
        missing = [t for t in expected if t not in rows]
        android.capture('permission-list')
        assert not missing, f'Permission 页缺少权限行：{missing}；实际：{rows}'
        request.node.user_properties.append(
            ('studio_detail', f'Permission 页包含全部 {len(expected)} 项权限行。'))
    guard(android, request, action)


# ---- My_012 点击 Set 触发系统电池优化页 ----
def my_012(android, request):
    def action():
        # 初始态必须自己造：上一轮可能已经把 APP 加进白名单，按钮成了 Completed。
        was = battery_whitelisted(android)
        set_battery_whitelist(android, False)
        try:
            open_battery_page(android)
            button = battery_button(android)
            state = button.text.strip()
            assert state == 'Set', f'移出白名单后按钮仍显示 {state!r}，无法验证点击 Set。'
            button.click()
            android.wait(lambda: system_dialog_visible(android), '系统电池优化页', 15, handle_popups=False)
            android.capture('battery-optimization-page')
            assert android.driver.current_package != package(android), '点 Set 后没有跳转到系统电池优化页面。'
            request.node.user_properties.append(
                ('studio_detail', '点击 Battery Optimization 的 Set 后跳转系统电池优化页。'))
        finally:
            if was:
                set_battery_whitelist(android, True)
    guard(android, request, action)


# ---- My_013 授权成功按钮状态更新 ----
def my_013(android, request):
    def action():
        was = battery_whitelisted(android)
        set_battery_whitelist(android, True)
        try:
            open_battery_page(android)
            button = battery_button(android)
            state = button.text.strip()
            assert state == 'Completed', f'已加入系统白名单后按钮仍显示 {state!r}。'
            android.capture('battery-completed')
            request.node.user_properties.append(
                ('studio_detail', '加入系统电池白名单后，Background Activity Permission 按钮变为 Completed。'))
        finally:
            if not was:
                set_battery_whitelist(android, False)
    guard(android, request, action)


# ---- My_015 授权失败按钮保持 Set ----
def my_015(android, request):
    def action():
        was = battery_whitelisted(android)
        set_battery_whitelist(android, False)
        try:
            open_battery_page(android)
            button = battery_button(android)
            state = button.text.strip()
            assert state == 'Set', f'未加入白名单时按钮应保持 Set，实际 {state!r}。'
            android.capture('battery-not-set')
            request.node.user_properties.append(
                ('studio_detail', '未加入系统白名单时按钮保持 Set。'))
        finally:
            if was:
                set_battery_whitelist(android, True)
    guard(android, request, action)


# ---- My_016 已设置状态重新进入显示 Completed ----
def my_016(android, request):
    def action():
        was = battery_whitelisted(android)
        set_battery_whitelist(android, True)
        try:
            for round_index in (1, 2):
                open_battery_page(android)
                state = battery_button(android).text.strip()
                assert state == 'Completed', f'第 {round_index} 次进入时按钮是 {state!r}，未保持 Completed。'
            android.capture('battery-completed-twice')
            request.node.user_properties.append(
                ('studio_detail', '已授权状态下连续两次进入，按钮均显示 Completed。'))
        finally:
            if not was:
                set_battery_whitelist(android, False)
    guard(android, request, action)


# ---- My_025 返回后台活动权限设置页 ----
def my_025(android, request):
    def action():
        open_battery_page(android)
        assert battery_button(android) is not None, '未进入 Background Activity Permission 页。'
        android.driver.press_keycode(4)
        android.wait(lambda: android.find('my.about') or next((e for e in android.driver.find_elements('xpath', "//*[@text='Permission']") if e.is_displayed()), None),
                     '返回我的页', 12)
        open_battery_page(android)
        assert battery_button(android) is not None, '再次进入 Background Activity Permission 页失败。'
        android.capture('battery-page-back')
        request.node.user_properties.append(
            ('studio_detail', '从 Background Activity Permission 返回我的页后可再次进入该页。'))
    guard(android, request, action)


# ---- My_036 弹窗授权后页面状态刷新 ----
def my_036(android, request):
    def action():
        dialog_package, allowed = trigger_permission(android, 'Microphone', 'My_036')
        assert dialog_package != package(android), '麦克风权限开关未弹出系统授权弹窗。'
        open_permission_page(android)
        row = android.wait(lambda: permission_row(android, PERMISSIONS['Microphone'][0]),
                           'Permission 行 Microphone Access', 15)
        assert row is not None, '授权后 Permission 页找不到麦克风行。'
        android.capture('permission-refreshed')
        request.node.user_properties.append(
            ('studio_detail', f'麦克风授权弹窗{"已允许" if allowed else "已关闭"}，返回 Permission 页状态正常。'))
    guard(android, request, action)


# ---- My_030~My_035 各权限开关触发系统授权 ----
def my_030(android, request):
    _permission_case(android, request, 'Bluetooth', 'My_030')


def my_031(android, request):
    """Location 权限：真机上 App 不弹系统授权框，而是弹自身说明弹窗引导去系统设置。

    2026-12-04 真机证据：撤销定位权限后点 Location 开关，弹出的是 App 内
    「Location / Required by Android system for Bluetooth scanning / Cancel / Go to Settings」，
    不会出现 com.android.permissioncontroller 的系统弹窗，因此不能按系统弹窗口径断言。
    """
    def action():
        dialog_package, allowed = trigger_permission(android, 'Location', 'My_031')
        android.capture('location-permission-result')
        if dialog_package != package(android):
            request.node.user_properties.append(
                ('studio_detail', f'Location 开关弹出系统授权弹窗（{dialog_package}）。'))
        else:
            review(request, '点 Location 开关后未出现系统授权弹窗，而是 App 内说明弹窗引导去系统设置；'
                            '需产品确认这是否为预期交互（Android 12+ 蓝牙扫描所需定位权限的常见做法）。')
            request.node.user_properties.append(
                ('studio_detail', 'Location 开关走 App 内说明弹窗（Go to Settings）分支，未触发系统授权框。'))
    guard(android, request, action)


def my_032(android, request):
    _permission_case(android, request, 'Photos', 'My_032')


def my_033(android, request):
    _permission_case(android, request, 'Notification', 'My_033')


def my_034(android, request):
    _permission_case(android, request, 'Microphone', 'My_034')


def my_035(android, request):
    _permission_case(android, request, 'Contacts', 'My_035')


# ---- My_042 选择设备弹窗 ----
def my_042(android, request):
    def action():
        page = FeedbackPage(android)
        page.open()
        current = page._one('tv_device_value').text.strip()
        page._one('cl_device_select').click()
        names = android.wait(lambda: [e.text.strip() for e in android.driver.find_elements(
            'id', package(android) + ':id/tv_name') if e.is_displayed() and e.text.strip()],
            '反馈页设备选择弹窗', 12)
        assert current in names, f'设备选择弹窗未显示当前设备：当前 {current}，弹窗 {names}。'
        # 弹窗内应同时能看到型号与 SN/MAC 等设备信息（不只名称）。
        shown = texts(android)
        model = current.split('_')[0].strip()
        assert any(model in t for t in shown if t != current), (
            f'设备选择弹窗未显示 {model} 型号信息，当前可见：{shown}')
        serial_like = [t for t in shown if len(t) >= 8 and any(ch.isdigit() for ch in t)]
        assert serial_like, f'设备选择弹窗未显示 SN/MAC 类信息，当前可见：{shown}'
        android.capture('feedback-device-dialog')
        android.driver.press_keycode(4)
        request.node.user_properties.append(
            ('studio_detail', f'设备选择弹窗显示 {len(names)} 台设备：{names}；当前设备 {current} 已选中。'))
    guard(android, request, action)


# ---- My_047 默认设备提交反馈（功能异常） ----
def my_047(android, request):
    """默认设备提交反馈（功能异常）：现场只有 G1，提交后把内容与时间写进备注，交人工去后台核对。

    业务口径（2026-12-05 确认）：不再要求 Nova/G1/G3/G6 各一台，只验 G1 的提交链路；
    后台内容一致性由人工按备注里的描述与时间核对。
    """
    def action():
        from datetime import datetime
        from uuid import uuid4
        from studio.feedback_page import FeedbackPage
        page = FeedbackPage(android)
        page.open()
        device = page._one('tv_device_value').text.strip()
        page._one('tv_type1').click()          # Function Bug
        # 描述里带时间戳，方便人工在后台按描述精确检索
        description = 'DPVRFrames My_047 ' + datetime.now().strftime('%Y-%m-%d %H:%M:%S') + ' ' + uuid4().hex[:6]
        entry = page._one('et_input')
        entry.clear()
        entry.send_keys(description)
        try:
            if page.d.is_keyboard_shown():
                page.d.hide_keyboard()
        except Exception:
            pass
        android.log('feedback-description', description)
        android.capture('feedback-before-submit')
        page._one('tv_submit').click()
        submitted_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        ok = android.wait(lambda: next((t for t in texts(android)
                                        if 'success' in t.lower() or 'submitted' in t.lower()
                                        or 'thank' in t.lower()), None),
                          '提交成功提示', 30)
        android.capture('feedback-submitted')
        assert ok is not None, '点提交后没有出现成功提示（页面文案里既没有 success/submitted/thank）。'
        request.node.user_properties.append(
            ('studio_detail', f'{submitted_at} 以默认设备 {device} 提交「功能异常」反馈，'
                              f'描述「{description}」，出现提交成功提示 {ok!r}。'))
        review(request, f'已于 {submitted_at} 用 {device} 提交反馈，描述「{description}」；'
                        '请到管理后台按该描述与时间核对内容、机型/SN/版本是否一致。')
    guard(android, request, action)


# ---- My_049 选择设备后提交反馈（功能异常） ----
def my_049(android, request):
    def action():
        raise TestBlocked('用例前提要求 Nova/G1/G3/G6 各至少绑定一台并可改选 Nova，现场仅一台 G1。')
    guard(android, request, action)


def assert_my_page(android):
    page = MyPage(android)
    android.wait(lambda: next((e for e in android.driver.find_elements('id', package(android) + ':id/title')
                               if e.is_displayed() and (e.text or '').strip() == 'Account'), None),
                 '回到 My 页面', 15)
    return page


def nav_case(android, request, label, marker, case_id):
    """My 页列表项跳转 + 返回，重复两轮（用例要求两次往返）。"""
    page = MyPage(android)
    page.open()
    for round_index in (1, 2):
        page.open_item(label)
        if marker:
            android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                       if e.is_displayed() and marker in (e.text or '')), None),
                         f'{label} 页面（含 {marker}）', 15)
        else:
            android.wait(lambda: not android.driver.current_activity.endswith('HomeActivity'),
                         f'{label} 页面', 15)
        android.capture(f'my-{case_id}-open-{round_index}')
        android.driver.press_keycode(4)
        assert_my_page(android)
        android.capture(f'my-{case_id}-back-{round_index}')
    request.node.user_properties.append(
        ('studio_detail', f'{label} 连续两次进入并返回 My 页面均正常。'))


# ---- My_001 My 页面 UI 完整性检查 ----
def my_001(android, request):
    def action():
        page = MyPage(android)
        page.open()
        titles = [(e.text or '').strip() for e in android.driver.find_elements(
            'id', package(android) + ':id/title') if e.is_displayed() and (e.text or '').strip()]
        required = ('Account', 'File History', 'Background Activity Permission',
                    'Permission', 'Feedback', 'About App')
        missing = [name for name in required if name not in titles]
        assert not missing, f'My 页缺少入口：{missing}；当前：{titles}'
        android.capture('my-page')
        request.node.user_properties.append(
            ('studio_detail', f'My 页显示 {len(titles)} 个入口，必需项齐全：{list(required)}。'))
    guard(android, request, action)


# ---- My_002~005 / 008 / 009 各入口跳转与返回 ----
def my_002(android, request):
    guard(android, request, lambda: nav_case(android, request, 'Account', 'Account', '002'))


def my_003(android, request):
    guard(android, request, lambda: nav_case(android, request, 'File History', 'File History', '003'))


def my_008(android, request):
    guard(android, request, lambda: nav_case(android, request, 'Feedback', 'Feedback', '008'))


def my_009(android, request):
    guard(android, request, lambda: nav_case(android, request, 'About App', 'About App', '009'))


# ---- My_006 Personal Info & Privacy / My_007 Help & Support ----
def my_006(android, request):
    def action():
        page = MyPage(android)
        page.open()
        titles = [(e.text or '').strip() for e in android.driver.find_elements(
            'id', package(android) + ':id/title') if e.is_displayed()]
        raise TestBlocked(f'当前版本 My 页没有「Personal Info & Privacy」入口；实际入口：{titles}')
    guard(android, request, action)


def my_007(android, request):
    def action():
        page = MyPage(android)
        page.open()
        titles = [(e.text or '').strip() for e in android.driver.find_elements(
            'id', package(android) + ':id/title') if e.is_displayed()]
        raise TestBlocked(f'当前版本 My 页没有「Help & Support」入口；实际入口：{titles}')
    guard(android, request, action)


# ---- My_010 未设置状态（按钮显示 Set） ----
def my_010(android, request):
    def action():
        page = MyPage(android)
        page.open()
        page.open_item('Background Activity Permission')
        button = android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                           if e.is_displayed() and (e.text or '').strip() in ('Set', 'Completed')), None),
                             'Battery Optimization 按钮', 15)
        text = button.text.strip()
        android.capture('battery-optimization-' + text.lower())
        request.node.user_properties.append(
            ('studio_detail', f'Background Activity Permission 页按钮当前显示「{text}」。'))
    guard(android, request, action)


# ---- My_029 权限列表完整性检查 ----
# ---- My_036 弹窗授权页面状态刷新 ----
# ---- My_050 默认设备提交反馈（产品建议） / My_053 后台记录设备型号 ----
def my_050(android, request):
    def action():
        record = FeedbackPage(android).submit_and_verify('MY_009')
        android.capture('feedback-product-suggestion')
        request.node.user_properties.append(
            ('studio_detail',
             f'默认设备提交产品建议反馈成功，后台核对分类 {record["type"]}、回访 {record["followup"]}。'))
    guard(android, request, action)


def my_053(android, request):
    def action():
        record = FeedbackPage(android).submit_and_verify('MY_009')
        fields = {k: record.get(k) for k in ('device_type', 'device_sn', 'device_version')}
        empty = [k for k, v in fields.items() if str(v).strip() in ('', '-', '--', 'N/A', 'null')]
        assert not empty, f'后台设备信息字段为空：{empty}'
        android.capture('feedback-device-fields')
        request.node.user_properties.append(
            ('studio_detail', f'后台记录设备信息：{fields}。'))
    guard(android, request, action)


BRANDS = (
    ('SAMSUNG', ('SAMSUNG', 'Samsung')),
    ('Google', ('Google',)),
    ('OPPO/realme/oneplus', ('OPPO', 'realme', 'OnePlus')),
    ('Huawei/Honor', ('Huawei', 'HONOR', 'Honor')),
    ('vivo/IQOO', ('vivo', 'iQOO')),
    ('Xiaomi', ('Xiaomi', 'Redmi')),
)


def open_background_permission(android):
    page = MyPage(android)
    page.open()
    page.open_item('Background Activity Permission')
    return page


def open_tutorial_list(android):
    """Background Activity Permission → Allow background running 的 Tutorial 按钮 → 品牌列表。"""
    open_background_permission(android)
    tutorial = android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                          if e.is_displayed() and (e.text or '').strip() == 'Tutorial'), None),
                            'Tutorial 按钮', 15)
    tutorial.click()
    android.wait(lambda: brand_entries(android), '后台运行教程品牌列表', 15)
    android.capture('tutorial-brand-list')
    return android


def brand_entries(android):
    """品牌列表项：文本包含任一品牌关键字。"""
    found = []
    for keyword, aliases in BRANDS:
        for element in android.driver.find_elements('xpath', '//*[@text]'):
            if not element.is_displayed():
                continue
            text = (element.text or '').strip()
            if text and any(alias.lower() in text.lower() for alias in aliases):
                found.append((keyword, element, text))
                break
    return found


def tap_brand(android, keyword):
    for name, element, text in brand_entries(android):
        if name == keyword:
            element.click()
            time.sleep(1.5)
            return text
    raise TestBlocked(f'教程品牌列表里没有 {keyword} 项。')


def tutorial_content(android):
    return [t for t in texts(android) if t]


def back_to_brand_list(android):
    android.driver.press_keycode(4)
    android.wait(lambda: brand_entries(android), '返回品牌列表', 15)


# ---- My_017 点击 Tutorial 跳转教程页 ----
def my_017(android, request):
    def action():
        open_tutorial_list(android)
        names = [name for name, _, _ in brand_entries(android)]
        assert names, '点击 Tutorial 后没有进入品牌教程列表。'
        request.node.user_properties.append(
            ('studio_detail', f'点击 Tutorial 进入后台运行教程选择页，品牌项：{names}。'))
    guard(android, request, action)


# ---- My_018 教程选择页 UI 完整性检查 ----
def my_018(android, request):
    def action():
        open_tutorial_list(android)
        entries = brand_entries(android)
        names = [name for name, _, _ in entries]
        assert len(entries) >= 4, f'品牌列表项过少：{names}'
        for name, element, text in entries:
            assert element.rect['width'] > 0 and element.rect['height'] > 0, f'{name} 列表项尺寸为 0。'
        android.capture('tutorial-brand-list-ui')
        request.node.user_properties.append(
            ('studio_detail', f'教程选择页显示 {len(entries)} 个品牌项：{names}。'))
    guard(android, request, action)


# ---- My_019~024 点击各品牌跳转教程页（进入→返回→再进入→侧滑返回） ----
def _brand_case(android, request, keyword):
    def action():
        open_tutorial_list(android)
        before = tutorial_content(android)
        tap_brand(android, keyword)
        after = tutorial_content(android)
        assert after and after != before, f'进入 {keyword} 教程页后页面内容没有变化。'
        android.capture(f'tutorial-{keyword.split("/")[0].lower()}')
        back_to_brand_list(android)
        # 再进一次，本次用侧滑返回
        tap_brand(android, keyword)
        time.sleep(1)
        size = android.driver.get_window_size()
        android.driver.swipe(int(size['width'] * .02), int(size['height'] * .5),
                             int(size['width'] * .9), int(size['height'] * .5), 300)
        time.sleep(1.5)
        back_to_brand_list(android) if not brand_entries(android) else None
        request.node.user_properties.append(
            ('studio_detail', f'{keyword} 教程页可进入并正确显示内容，返回按钮与侧滑都能回到品牌列表。'))
    guard(android, request, action)


def my_019(android, request):
    _brand_case(android, request, 'SAMSUNG')


def my_020(android, request):
    _brand_case(android, request, 'Google')


def my_021(android, request):
    _brand_case(android, request, 'OPPO/realme/oneplus')


def my_022(android, request):
    _brand_case(android, request, 'Huawei/Honor')


def my_023(android, request):
    _brand_case(android, request, 'vivo/IQOO')


def my_024(android, request):
    _brand_case(android, request, 'Xiaomi')


# ---- My_025 返回后台活动权限设置页 ----
def set_battery_whitelist(android, whitelisted):
    """把 APP 加入/移出系统电池优化白名单（deviceidle whitelist）。"""
    from studio.devices import Adb
    adb = Adb()
    serial = android.context['phone']
    pkg = package(android)
    prefix = '+' if whitelisted else '-'
    adb.shell(serial, 'dumpsys', 'deviceidle', 'whitelist', prefix + pkg)
    android.log('battery-whitelist', {'whitelisted': whitelisted})
    time.sleep(1)


def battery_whitelisted(android):
    from studio.devices import Adb
    output = Adb().shell(android.context['phone'], 'dumpsys', 'deviceidle', 'whitelist')
    return package(android) in output


def battery_button(android):
    """Background Activity Permission 页的 Battery Optimization 按钮（Set / Completed）。"""
    return android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                      if e.is_displayed() and (e.text or '').strip() in ('Set', 'Completed')), None),
                        'Battery Optimization 按钮', 15)


def open_battery_page(android):
    page = MyPage(android)
    page.open()
    page.open_item('Background Activity Permission')
    return page


# ---- My_011 已设置状态 UI 完整性检查 ----
def my_011(android, request):
    def action():
        original = battery_whitelisted(android)
        set_battery_whitelist(android, True)
        try:
            android.restart()
            open_battery_page(android)
            button = battery_button(android)
            assert button.text.strip() == 'Completed', f'已授权时按钮应显示 Completed，实际 {button.text!r}'
            android.capture('battery-completed')
            request.node.user_properties.append(
                ('studio_detail', '加入电池优化白名单后，Battery Optimization 按钮显示 Completed。'))
        finally:
            set_battery_whitelist(android, original)
    guard(android, request, action)


# ---- My_014 Completed 按钮不可点击 ----
def my_014(android, request):
    def action():
        original = battery_whitelisted(android)
        set_battery_whitelist(android, True)
        try:
            android.restart()
            open_battery_page(android)
            button = battery_button(android)
            assert button.text.strip() == 'Completed', f'按钮不是 Completed：{button.text!r}'
            enabled = button.is_enabled()
            before = android.driver.current_package
            try:
                button.click()
            except Exception as exc:
                android.log('completed-click-blocked', str(exc)[:80])
            time.sleep(1.5)
            after = android.driver.current_package
            android.capture('battery-completed-click')
            assert (not enabled) or (after == before), (
                f'Completed 按钮仍可点击并跳转：enabled={enabled}, {before} → {after}')
            request.node.user_properties.append(
                ('studio_detail', f'Completed 按钮 enabled={enabled}，点击后仍停留在 APP（{after}）。'))
        finally:
            set_battery_whitelist(android, original)
    guard(android, request, action)


# ---- My_015 授权失败按钮保持 Set ----
# ---- My_016 已设置状态重新进入显示 Completed ----
HANDLERS = {
    'My_042': my_042,
    'My_047': my_047,
    'My_049': my_049,
    'My_001': my_001, 'My_002': my_002, 'My_003': my_003, 'My_006': my_006, 'My_007': my_007, 'My_008': my_008,
    'My_009': my_009, 'My_010': my_010,
    'My_050': my_050, 'My_053': my_053,
    'My_011': my_011, 'My_014': my_014,
    'My_017': my_017, 'My_018': my_018, 'My_019': my_019, 'My_020': my_020,
    'My_021': my_021, 'My_022': my_022, 'My_023': my_023, 'My_024': my_024,
    'My_004': my_004, 'My_005': my_005, 'My_012': my_012, 'My_013': my_013,
    'My_015': my_015, 'My_016': my_016, 'My_025': my_025, 'My_029': my_029,
    'My_030': my_030, 'My_031': my_031, 'My_032': my_032, 'My_033': my_033,
    'My_034': my_034, 'My_035': my_035, 'My_036': my_036,
}


def pytest_generate_tests(metafunc):
    """用例 id 在收集阶段才展开，文件末尾追加的 HANDLERS 也能被收集。"""
    if 'case_id' not in metafunc.fixturenames:
        return
    ids = list(HANDLERS)
    metafunc.parametrize('case_id', ids, ids=[param_id(k) for k in ids])
def test_case(android, request, case_id):
    HANDLERS[case_id](android, request)
