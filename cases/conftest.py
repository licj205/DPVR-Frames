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


@pytest.fixture
def android(context, request):
    if reason := context.get('skip_case_nodes', {}).get(request.node.nodeid):
        pytest.skip(reason)
    adapter = Android(context)
    try:
        adapter.connect()
        from studio.preconditions import (needs_business_preparation, prepare_business,
                                          ensure_import_idle, needs_login_preparation, prepare_login)
        if needs_business_preparation(request.node.nodeid):
            prepare_business(adapter)
            # 每条业务用例开始前确认首页没有遗留导入进度、待导入通知归零，
            # 否则等待/先导入掉，避免上一条用例的导入状态级联阻塞本条用例。
            ensure_import_idle(adapter)
        elif needs_login_preparation(request.node.nodeid):
            # 配对/引导用例仍自己管绑定与引导状态，只统一恢复账号登录。
            prepare_login(adapter)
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
