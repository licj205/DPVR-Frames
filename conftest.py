import json
import os
from pathlib import Path
import pytest
from studio.devices import Adb
from studio.android import Android


@pytest.fixture
def context():
    return json.loads(Path(os.environ['GLASSES_RUN_CONTEXT']).read_text(encoding='utf-8'))


@pytest.fixture
def adb():
    return Adb()


def _prep_blocked(adapter, request, exc):
    """前置不满足时记 BLOCKED，而不是让 setup 失败被记成 ERROR。"""
    request.node.user_properties.append(('studio_status', 'BLOCKED'))
    try:
        adapter.capture('blocked-setup')
    except Exception:
        # 取证本身失败不能把 BLOCKED 变成 setup ERROR，也不在这里追加日志
        # （log 自己写盘失败时同样会抛）。唯一目的是保证下面的 skip 一定执行。
        pass
    pytest.skip(str(exc))


@pytest.fixture
def android(context, request):
    if reason := context.get('skip_case_nodes', {}).get(request.node.nodeid):
        pytest.skip(reason)
    adapter = Android(context)
    try:
        adapter.connect()
        from studio.errors import TestBlocked
        from studio.preconditions import (needs_business_preparation, prepare_business,
                                          ensure_import_idle, needs_login_preparation, prepare_login)
        try:
            if needs_business_preparation(request.node.nodeid):
                prepare_business(adapter)
                # 每条业务用例开始前确认首页没有遗留导入进度、待导入通知归零，
                # 否则等待/先导入掉，避免上一条用例的导入状态级联阻塞本条用例。
                # 录音机/纪要、固件、配对等模块不依赖媒资导入；眼镜上若存在无法导入的
                # 历史媒资，这一步会反复超时，可用环境变量临时跳过。
                if os.environ.get('GLASSES_SKIP_IMPORT_IDLE') != '1':
                    ensure_import_idle(adapter)
            elif needs_login_preparation(request.node.nodeid):
                # 配对/引导用例仍自己管绑定与引导状态，只统一恢复账号登录。
                prepare_login(adapter)
        except TestBlocked as exc:
            _prep_blocked(adapter, request, exc)
        yield adapter
    finally:
        try:
            multi_device_tests = {
                'test_reconnect_after_switch_and_restart',
                'test_g5_device_list', 'test_g5_switch_bound_device',
                'test_g5_pair_from_device_management',
                'test_g5_unbind_one_of_multiple_devices',
            }
            if (context['config'].get('model') == 'G5'
                    and request.node.originalname in multi_device_tests
                    and getattr(adapter, 'driver', None) is not None):
                from cases.g5.test_device_management import DeviceManagement
                DeviceManagement(adapter).keep_only_target()
        finally:
            adapter.close()
