"""Frame 固件 OTA 用例（F-OTA_001~004）。

流程与 VisionRay cases/g_series/test_firmware_ota.py 保持一致：
手动更新从 Firmware Update 入口开始；弹窗更新保留固件弹窗并校验启动弹窗。
Frame 差异（设备信息页、固件入口滚动位置）已在 studio/firmware_ota.py 适配。
"""
import pytest

from studio.errors import TestBlocked
from studio.firmware_ota import manual_update, startup_update


def run(android, action, preserve_popup=False):
    if preserve_popup:
        android.popups.preserve.add("firmware_update")
    try:
        return action()
    except TestBlocked as exc:
        android.capture('firmware-ota-blocked')
        pytest.skip(str(exc))
    finally:
        android.popups.preserve.discard("firmware_update")


def test_bluetooth_firmware_update(android, record_property):
    """F-OTA_001：蓝牙固件更新成功（DPVRFrames_0070）。"""
    detail = run(android, lambda: manual_update(android, "bluetooth"))
    record_property('studio_detail', detail or '蓝牙固件从 Firmware Update 入口更新完成，系统设置版本达到目标。')


def test_wifi_firmware_update(android, record_property):
    """F-OTA_002：WiFi 固件更新成功（DPVRFrames_0071）。"""
    detail = run(android, lambda: manual_update(android, "wifi"))
    record_property('studio_detail', detail or 'WiFi 固件从 Firmware Update 入口更新完成，系统设置版本达到目标。')


def test_bluetooth_forced_update_on_start(android, record_property):
    """F-OTA_003：APP 弹窗_蓝牙固件强制更新（DPVRFrames_0072）。"""
    detail = run(android, lambda: startup_update(android, "bluetooth", mandatory=True), preserve_popup=True)
    record_property('studio_detail', detail or '启动后出现强制固件更新弹窗，更新完成且系统设置版本达到目标。')


def test_wifi_optional_update_on_start(android, record_property):
    """F-OTA_004：APP 弹窗_WiFi 固件非强制更新（DPVRFrames_0073）。"""
    detail = run(android, lambda: startup_update(android, "wifi", mandatory=False), preserve_popup=True)
    record_property('studio_detail', detail or '启动后出现非强制固件更新弹窗，更新完成且系统设置版本达到目标。')
