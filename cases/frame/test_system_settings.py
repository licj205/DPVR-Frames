"""Frame 系统设置类用例（SS_001~004）。

参考 VisionRay cases/g_series/test_settings.py 的同名函数。
Frame 差异：系统设置页标题为 'Setting'（Capture/General 分区平铺同页），
SettingsPage.system() 已对 Frame 兼容；其余控件 id（recording_duration /
force_restart / factory_reset）与 VisionRay 一致。

破坏性说明：SS_002 重启眼镜、SS_003 恢复出厂、SS_004 取消配对都会中断
当前绑定；每个用例由 conftest 的 prepare_business 在开始前恢复目标绑定，
最后一条（SS_004）在用例内主动恢复，避免污染后续工作。
"""
import time
import pytest

from studio.errors import TestBlocked
from studio.ble_commands import BleMediaCommands
from studio.gallery import GalleryPage
from studio.home_device import HomeDevicePage
from studio.settings import SettingsPage


def run(android, action):
    try:
        action()
    except TestBlocked as exc:
        android.capture('settings-blocked')
        pytest.skip(str(exc))


def _restore_binding(android):
    """解绑/恢复出厂后重新绑定目标眼镜，供后续用例使用。"""
    from studio.preconditions import prepare_business
    prepare_business(android, force=True)
    HomeDevicePage(android).connected()


def test_system_recording_duration(android, record_property):
    """SS_001：录音时长 30Min → 60Min 切换成功（DPVRFrames_0065）。"""
    def action():
        android.log('case-step', 'start-test_system_recording_duration')
        page = SettingsPage(android)
        page.system()
        # 用例前提为当前 30Min；探测时设备实际为 60Min。先对齐到 30Min，
        # 再执行用例要求的切换到 60Min，确保真实走过切换流程与结果断言。
        page.set_duration('recording_duration', '30Min')
        android.log('recording-duration-aligned', '30Min')
        page.set_duration('recording_duration', '60Min')
        android.log('recording-duration-switched', '60Min')
        record_property('studio_detail', '录音时长由 30Min 切换到 60Min，弹窗关闭且显示刷新为 60Min。')
    run(android, action)


def test_system_restart(android, record_property):
    """SS_002：重启眼镜后重新回连（DPVRFrames_0066）。"""
    def action():
        android.log('case-step', 'start-test_system_restart')
        page = SettingsPage(android)
        page.system()
        # success=None：VisionRay 原样，重启后 toast 由 connected() 的回连断言替代。
        page.confirm('force_restart', None)
        android.log('force-restart-confirmed', '等待眼镜重启并回连')
        HomeDevicePage(android).connected()
        record_property('studio_detail', '点击 Restart Glasses 并确认，眼镜重启后 APP 重新显示电量并回连。')
    run(android, action)


def test_system_factory_reset(android, record_property):
    """SS_003：恢复出厂设置成功（DPVRFrames_0067）。"""
    def action():
        android.log('case-step', 'start-test_system_factory_reset')
        gallery = GalleryPage(android)
        before = gallery.stable_media_baseline()
        BleMediaCommands(android).take_photo()
        android.assert_wait(lambda: gallery.pending_count_or_zero('home'), before + 1,
                            '恢复出厂前首页待导入媒资数量', 90)
        page = SettingsPage(android)
        page.system()
        page.factory_reset()  # confirm('factory_reset', 'Factory reset successful')
        android.log('factory-reset-confirmed', '等待眼镜恢复出厂并开机')
        # 恢复出厂后眼镜会重启并清空媒资，等待回连后再回首页断言卡片消失。
        _restore_binding(android)
        gallery.open_home()
        assert not gallery.import_card(), '恢复出厂并回到 APP 首页后仍显示恢复前的媒资卡片。'
        record_property('studio_detail', '恢复出厂前拍照产生待导入媒资，恢复出厂后媒资清空、眼镜开机回连且首页无待导入卡片。')
    run(android, action)


def test_system_single_unbind(android, record_property):
    """SS_004：单台设备取消配对后跳转未绑定首页（DPVRFrames_0068）。"""
    def action():
        android.log('case-step', 'start-test_system_single_unbind')
        HomeDevicePage(android).unbind()
        android.log('single-unbind-done', '已跳转未绑定设备首页')
        # 本批最后一条：主动恢复目标绑定，避免设备停留在未绑定状态。
        _restore_binding(android)
        record_property('studio_detail', '仅绑定一台眼镜时取消配对成功并跳转未绑定首页，随后已重新绑定目标眼镜。')
    run(android, action)
