# -*- coding: utf-8 -*-
"""G12_APP保活(仅Android) —— 全量 P0 用例。

用例要求 APP 切后台或锁屏后保持 30 分钟，再验证进程、BLE 连接和语音唤醒。
脚本可自动验证「进程存活」和「BLE 连接保持」；语音唤醒类需要眼镜侧发声，
按 BLOCKED 记录。等待时长可用环境变量 G12_WAIT_MINUTES 缩短（默认 30），
便于先做冒烟自检，正式执行保持 30。
"""
import os
import time

import pytest

from studio.devices import Adb
from studio.errors import TestBlocked
from studio.home_device import HomeDevicePage

from cases.frame_full._common import guard, param_id

WAIT_MINUTES = int(os.environ.get('G12_WAIT_MINUTES', '30'))
CLASSIC_PROFILE_MARKERS = ('AudioSink', 'Handsfree', '00001101', '0000110e')


def package(android):
    return android.context['config']['package']


def wait_minutes(android, minutes):
    android.log('keepalive-wait', {'minutes': minutes})
    time.sleep(minutes * 60)


def ble_connected(adb, serial, name):
    dump = adb.shell(serial, 'dumpsys', 'bluetooth_manager')
    return any(name in line and '(Connected)' in line
               and any(m in line for m in CLASSIC_PROFILE_MARKERS)
               for line in dump.splitlines())


def app_pid(adb, serial, pkg):
    output = adb.shell(serial, 'pidof', pkg).strip()
    return output.split()[0] if output else ''


def go_background(android):
    android.driver.press_keycode(3)  # HOME
    time.sleep(1)
    assert android.driver.current_package != package(android), '按 Home 后 APP 仍在前台。'


def lock_screen(android):
    adb = Adb()
    serial = android.context['phone']
    adb.shell(serial, 'input', 'keyevent', '26')  # POWER
    time.sleep(2)
    focus = adb.shell(serial, 'dumpsys', 'window')
    android.log('keepalive-locked', {'focus': [l for l in focus.splitlines() if 'mCurrentFocus' in l][:1]})


def unlock_screen(android):
    adb = Adb()
    serial = android.context['phone']
    adb.shell(serial, 'input', 'keyevent', '224')  # WAKEUP
    adb.shell(serial, 'wm', 'dismiss-keyguard')
    time.sleep(1)
    android.ensure_foreground()


def _keepalive(android, request, *, background, check):
    adb = Adb()
    serial = android.context['phone']
    pkg = package(android)
    HomeDevicePage(android).home()
    pid_before = app_pid(adb, serial, pkg)
    assert pid_before, '切后台前未取到 APP 进程号。'
    if background == 'home':
        go_background(android)
    else:
        lock_screen(android)
    try:
        wait_minutes(android, WAIT_MINUTES)
    finally:
        if background != 'home':
            unlock_screen(android)
    pid_after = app_pid(adb, serial, pkg)
    if check == 'pid':
        assert pid_after == pid_before, (
            f'等待 {WAIT_MINUTES} 分钟后 APP 进程未保持：{pid_before} → {pid_after or "已退出"}。')
        android.capture('keepalive-pid')
    else:
        assert pid_after, f'等待 {WAIT_MINUTES} 分钟后 APP 进程已退出。'
        assert ble_connected(adb, serial, android.context['glasses_name']), (
            f'等待 {WAIT_MINUTES} 分钟后经典蓝牙连接已断开。')
        android.capture('keepalive-ble')


# ---- BG-001 切换后台 30min 唤醒大模型提问 ----
def bg_001(android, request):
    def action():
        raise TestBlocked('「后台 30 分钟后通过眼镜唤醒大模型提问」需要眼镜侧发声，脚本无法注入语音。')
    guard(android, request, action)


# ---- BG-002 切换后台 30min BLE 维持连接 ----
def bg_002(android, request):
    def action():
        _keepalive(android, request, background='home', check='ble')
        request.node.user_properties.append(
            ('studio_detail', f'切后台保持 {WAIT_MINUTES} 分钟后经典蓝牙仍连接。'))
    guard(android, request, action)


# ---- BG-003 切换后台 30min 进程保持 ----
def bg_003(android, request):
    def action():
        _keepalive(android, request, background='home', check='pid')
        request.node.user_properties.append(
            ('studio_detail', f'切后台保持 {WAIT_MINUTES} 分钟后 APP 进程号未变化。'))
    guard(android, request, action)


# ---- BG-004 锁屏 30min 唤醒大模型提问 ----
def bg_004(android, request):
    def action():
        raise TestBlocked('「锁屏 30 分钟后通过眼镜唤醒大模型提问」需要眼镜侧发声，脚本无法注入语音。')
    guard(android, request, action)


# ---- BG-005 锁屏 30min BLE 维持连接 ----
def bg_005(android, request):
    def action():
        _keepalive(android, request, background='lock', check='ble')
        request.node.user_properties.append(
            ('studio_detail', f'锁屏保持 {WAIT_MINUTES} 分钟后经典蓝牙仍连接。'))
    guard(android, request, action)


# ---- BG-006 锁屏 30min 进程号存在 ----
def bg_006(android, request):
    def action():
        _keepalive(android, request, background='lock', check='pid')
        request.node.user_properties.append(
            ('studio_detail', f'锁屏保持 {WAIT_MINUTES} 分钟后 APP 进程号未变化。'))
    guard(android, request, action)


# ---- BG-023 后台运行拉距重连 ----
def bg_023(android, request):
    def action():
        raise TestBlocked('「拉距」需要把眼镜移到超出蓝牙范围，属于物理动作，脚本无法模拟。')
    guard(android, request, action)


# ---- BG-027 后台语音控制 ----
def bg_027(android, request):
    def action():
        raise TestBlocked('「后台语音控制」需要眼镜侧发声，脚本无法注入语音。')
    guard(android, request, action)


HANDLERS = {
    'BG-001': bg_001,
    'BG-002': bg_002,
    'BG-003': bg_003,
    'BG-004': bg_004,
    'BG-005': bg_005,
    'BG-006': bg_006,
    'BG-023': bg_023,
    'BG-027': bg_027,
}


def pytest_generate_tests(metafunc):
    """用例 id 在收集阶段才展开，文件末尾追加的 HANDLERS 也能被收集。"""
    if 'case_id' not in metafunc.fixturenames:
        return
    ids = list(HANDLERS)
    metafunc.parametrize('case_id', ids, ids=[param_id(k) for k in ids])
def test_case(android, request, case_id):
    HANDLERS[case_id](android, request)
