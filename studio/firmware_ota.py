"""固件 OTA 的前置处理、页面操作和版本校验。"""

from __future__ import annotations

import re
import time
from xml.etree import ElementTree as ET

from .errors import TestBlocked, WaitTimeout
from .home_device import HomeDevicePage
from .ota import OtaClient
from .ota_targets import target_info


TEST_TASKS = (164, 165, 171, 155)
_MODEL_NAMES = {"G1": "DPVR G1", "G3": "DPVR G3", "G6": "DPVR G6"}
_FLOW_MODELS = {
    'G7': ('Flow Pro Pilot', 'Flow Pro Crystal'),
    'G5': ('Flow Echo Pilot', 'Flow Echo Crystal'),
}


def _numbers(version: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", version)
    if not parts:
        raise ValueError(f"无法比较的固件版本：{version!r}")
    return tuple(int(part) for part in parts)


def _system_label_value(android, label):
    package = android.context['config']['package']
    locator = (f"//*[@resource-id='{package}:id/tv_title' and @text='{label}']/parent::*"
               f"//*[@resource-id='{package}:id/tv_hint']")
    for _ in range(5):
        values = [e.text.strip() for e in android.driver.find_elements('xpath', locator)
                  if e.is_displayed() and e.text.strip()]
        if len(values) == 1:
            return values[0]
        if len(values) > 1:
            break
        size = android.driver.get_window_size()
        android.driver.swipe(size['width'] // 2, int(size['height'] * .3),
                             size['width'] // 2, int(size['height'] * .8), 400)
    raise TestBlocked(f'系统设置页未显示唯一的 {label}。')


def _firmware_model(android):
    family = android.context['config'].get('model')
    if family in _FLOW_MODELS:
        model = _system_label_value(android, 'Model')
        if model not in _FLOW_MODELS[family]:
            raise TestBlocked(f'{family} 系统设置里的型号不受此 OTA 用例支持：{model}。')
        android.log('firmware-device-model', model)
        return model
    model = _MODEL_NAMES.get(family)
    if not model:
        raise TestBlocked("固件 OTA 仅支持已配置的 G1/G3/G6/G7/G5 型号。")
    return model


def _frame_firmware_version(android, firmware: str) -> str:
    """Frame 的 Device Info 页用标题/值行展示版本，没有独立版本资源 ID。"""
    package = android.context['config']['package']
    labels = {'bluetooth': 'Firmware Version', 'wifi': 'WiFi Software Version'}
    if firmware not in labels:
        raise TestBlocked(f'Frame 固件类型不受支持：{firmware}。')
    page = HomeDevicePage(android)
    page.setting('System Settings')
    entry = None
    for _ in range(9):
        found = [e for e in android.driver.find_elements('id', package + ':id/frames_device_info')
                 if e.is_displayed() and e.is_enabled()]
        if len(found) == 1:
            entry = found[0]
            break
        size = android.driver.get_window_size()
        android.driver.swipe(size['width'] // 2, int(size['height'] * .80),
                             size['width'] // 2, int(size['height'] * .30), 400)
        time.sleep(.3)
    if entry is None:
        raise TestBlocked('Frame 设置页未找到 Device Info 入口。')
    entry.click()
    page.text('Device Info', 15)
    version = _system_label_value(android, labels[firmware])
    android.log('firmware-version', {'firmware': firmware, 'version': version})
    return version


def _target(model: str, firmware: str, direction: str) -> dict:
    node = target_info(f"{model}.{firmware}.{direction}", "glasses")
    if not node["task_id"] or not node["version"]:
        raise TestBlocked(f"{model} {firmware} {direction} 的 OTA task_id 或实际版本尚未配置。")
    return dict(node, firmware=firmware, direction=direction, model=model)


def firmware_version(android, firmware='bluetooth') -> str:
    """从系统设置的对应固件行读取实际版本。"""
    if android.context['config'].get('product') == 'Frame':
        return _frame_firmware_version(android, firmware)
    page = HomeDevicePage(android)
    page.setting("System Settings")
    if android.context['config'].get('model') == 'G5':
        labels = {'bluetooth': 'Bluetooth Version', 'isp': 'ISP Version'}
        if firmware not in labels:
            raise TestBlocked(f'G5 固件类型不受支持：{firmware}。')
        version = _system_label_value(android, labels[firmware])
        android.log('firmware-version', {'firmware': firmware, 'version': version})
        return version
    row_id = 'wifi_sw_version' if firmware == 'wifi' else 'firmware_version'
    locator = (f"//*[@resource-id='{page.package}:id/{row_id}']"
               f"//*[@resource-id='{page.package}:id/tv_hint']")
    # 该页可能保留滚动位置，先向上找蓝牙版本，再向下找 Wi-Fi 版本。
    for _ in range(8):
        values = [e for e in android.driver.find_elements('xpath', locator) if e.is_displayed()]
        if len(values) == 1 and values[0].text.strip():
            version = values[0].text.strip()
            android.log('firmware-version', {'firmware': firmware, 'version': version})
            return version
        size = android.driver.get_window_size()
        up = firmware != 'wifi'
        android.driver.swipe(size['width'] // 2, int(size['height'] * (.30 if up else .78)),
                             size['width'] // 2, int(size['height'] * (.82 if up else .30)), 400)
    raise TestBlocked(f'系统设置页未找到 {row_id} 的实际版本。')


def choose_target(android, firmware: str) -> tuple[str, dict, str]:
    """按当前实际版本决定本轮做升级或降级，避免重复推同一版本。"""
    current = firmware_version(android, firmware)
    model = _firmware_model(android)
    upgrade = _target(model, firmware, "upgrade")
    downgrade = _target(model, firmware, "downgrade")
    if model in _FLOW_MODELS['G5']:
        _ota_task_ids(model)
    try:
        if model in _FLOW_MODELS['G5']:
            up, down, installed = map(_numbers, (upgrade['version'], downgrade['version'], current))
            if up == down or installed not in (up, down):
                raise TestBlocked(f'{model} {firmware} 当前版本 {current} 无法对应一组有效的 OTA 目标。')
            direction = 'downgrade' if installed == up else 'upgrade'
        else:
            direction = 'upgrade' if _numbers(current) < _numbers(upgrade['version']) else 'downgrade'
    except ValueError as exc:
        raise TestBlocked(str(exc)) from exc
    target = upgrade if direction == "upgrade" else downgrade
    android.log("firmware-target", {"current": current, "target": target["version"], "task_id": target["task_id"],
                                    "direction": direction, "firmware": firmware})
    return current, target, direction


def ensure_system_bluetooth_pairing(android) -> None:
    """Pair the exact G-series glasses in Android Bluetooth settings before OTA."""
    model = android.context['config'].get('model')
    if model not in ('G1', 'G3', 'G5', 'G6', 'G7'):
        return
    from .devices import Adb
    adb = Adb()
    phone = android.context['phone']
    name = android.context['glasses_name']
    if not name:
        raise AssertionError('固件 OTA 缺少目标眼镜蓝牙完整名称。')
    if "'" in name:
        raise AssertionError('目标眼镜蓝牙名称含有无法用于精确定位的引号。')

    def visible_target():
        from selenium.common.exceptions import StaleElementReferenceException
        locator = f"//*[@text='{name}' or @content-desc='{name}']"
        try:
            matches = [e for e in android.driver.find_elements('xpath', locator) if e.is_displayed()]
        except StaleElementReferenceException:
            return None  # Bluetooth list refreshed during this read.
        if len(matches) > 1:
            raise AssertionError(f'系统蓝牙设置中目标眼镜 {name} 匹配不唯一。')
        return matches[0] if matches else None

    def paired():
        output = adb.shell(phone, 'dumpsys', 'bluetooth_manager')
        if 'Bonded devices:' not in output:
            return False
        devices = output.split('Bonded devices:', 1)[1].split('Scan Mode Changes:', 1)[0].lower()
        suffix = re.search(r'([0-9a-f]{4})$', name, re.I)
        tail = suffix.group(1).lower() if suffix else ''
        return name.lower() in devices or bool(tail and f'{tail[:2]}:{tail[2:]}' in devices)

    def connected():
        output = adb.shell(phone, 'dumpsys', 'bluetooth_manager')
        if 'Bonded devices:' not in output:
            return False
        section = output.split('Bonded devices:', 1)[1].split('Devices in DB:', 1)[0]
        suffix = re.search(r'([0-9a-f]{4})$', name, re.I)
        tail = suffix.group(1).lower() if suffix else ''
        for line in section.splitlines():
            lower = line.lower()
            if (name.lower() in lower or bool(tail and f'{tail[:2]}:{tail[2:]}' in lower)) \
                    and lower.strip().startswith('(connected)'):
                return True
        return False

    def shown_disconnected():
        root = ET.fromstring(android.driver.page_source)
        parents = {child: parent for parent in root.iter() for child in parent}
        for node in root.iter():
            if node.get('text', '').strip() != name:
                continue
            row = parents.get(parents.get(node)) or parents.get(node)
            if row is None:
                return False
            labels = ' '.join(item.get('text', '') for item in row.iter()).lower()
            return ('not connected' in labels or 'disconnected' in labels
                    or '未连接' in labels or '已断开' in labels)
        return False

    if adb.shell(phone, 'settings', 'get', 'global', 'bluetooth_on').strip() == '0':
        adb.shell(phone, 'cmd', 'bluetooth_manager', 'enable')
    adb.shell(phone, 'input', 'keyevent', '224')
    adb.shell(phone, 'wm', 'dismiss-keyguard')
    adb.shell(phone, 'am', 'start', '-a', 'android.settings.BLUETOOTH_SETTINGS')
    android.log('system-bluetooth', {'target': name, 'phase': 'opened-settings'})
    try:
        if android.context['config'].get('product') == 'Frame' and connected():
            # 已配对并连接时，Android 13 的蓝牙设置不会把眼镜列在可发现设备里；
            # 直接从 dumpsys 确认连接状态即可，无需再等待周围设备扫描。
            android.log('system-bluetooth', {'target': name, 'phase': 'already-connected'})
            return
        target = None
        for attempt in range(3):
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                target = visible_target()
                if target:
                    break
                time.sleep(1)
            if target:
                break
            refresh = [e for e in android.driver.find_elements('xpath',
                       "//*[@content-desc='Scan for devices' or @text='Scan' or @text='扫描设备' or @text='扫描']")
                       if e.is_displayed() and e.is_enabled()]
            if len(refresh) == 1:
                refresh[0].click()
            elif len(refresh) > 1:
                refresh[0].click()  # Nested scan icon and touch target have the same action.
            size = android.driver.get_window_size()
            android.driver.swipe(size['width'] // 2, int(size['height'] * .75),
                                 size['width'] // 2, int(size['height'] * .35), 400)
        if not target:
            android.capture('system-bluetooth-target-not-found')
            raise AssertionError(f'手机蓝牙周围设备连续扫描未找到 {name}；请确认眼镜可被系统蓝牙发现。')
        if paired() and not shown_disconnected():
            android.log('system-bluetooth', {'target': name, 'phase': 'already-paired'})
            return
        if not target.is_enabled():
            raise AssertionError(f'手机蓝牙列表显示 {name}，但该设备当前不可点击。')
        android.capture('system-bluetooth-target-found')
        target.click()
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            android.popups.handle()
            if paired() and not shown_disconnected():
                android.log('system-bluetooth', {'target': name, 'phase': 'paired'})
                return
            time.sleep(1)
        android.capture('system-bluetooth-pairing-failed')
        raise AssertionError(f'已在手机蓝牙设置中点击 {name}，但 35 秒内未确认系统配对成功。')
    finally:
        android.ensure_foreground()


def _ota_task_ids(model):
    firmware_types = ('bluetooth', 'isp') if model == 'DPVR G5' or model.startswith('Flow Echo ') else ('bluetooth', 'wifi')
    tasks = tuple(target_info(f'{model}.{kind}.{direction}', 'glasses')['task_id']
                  for kind in firmware_types for direction in ('upgrade', 'downgrade'))
    if any(task <= 0 for task in tasks) or len(set(tasks)) != len(tasks):
        raise TestBlocked(f'{model} 固件 OTA 需配置四个不同的有效 task_id。')
    return tasks


def prepare_target(task_id: int, mandatory: bool, model: str = 'DPVR G1') -> None:
    """只上线本轮固件，并同步本轮是否强制升级。"""
    tasks = _ota_task_ids(model)
    client = OtaClient()
    client.activate_only(task_id, tasks, apply=True)
    client.set_force(task_id, mandatory, apply=True)


def manual_update(android, firmware, acknowledge=True):
    FirmwareUpdatePage(android).dismiss_stale_startup_popup()
    before, target, direction = choose_target(android, firmware)
    ensure_system_bluetooth_pairing(android)
    try:
        prepare_target(target['task_id'], mandatory=False, model=target['model'])
        page = FirmwareUpdatePage(android)
        page.open()
        page.start()
        return page.wait_for_completion(target['version'], before, direction, firmware=firmware,
                                        acknowledge=acknowledge)
    finally:
        clear_target(target['task_id'])


def _prepare_optional_startup(android, model):
    if android.context['config'].get('product') == 'Frame':
        # Frame 非强制弹窗按设备标识只提示一次。VisionRay 通过重装 debug 包
        # 重置设备标识；这里只清除本地 device_id，保留登录会话和绑定状态。
        from .devices import Adb
        adb = Adb()
        phone = android.context['phone']
        package = android.context['config']['package']
        android.log('optional-startup-prep', '重置本地 device_id 以重新触发非强制固件提示')
        adb.shell(phone, 'am', 'force-stop', package)
        adb.shell(phone, 'run-as', package, 'rm',
                  f'/data/data/{package}/shared_prefs/dpvr_navo_prefs.xml')
        from .preconditions import prepare_business
        try:
            prepare_business(android, force=True)
            HomeDevicePage(android).home()
        except WaitTimeout:
            if not FirmwareUpdatePage(android).has_startup_popup():
                raise
        return
    from .auth import install_auth_variant
    install_auth_variant(android, android.context, 'debug')
    android.ensure_foreground()
    from .preconditions import prepare_business
    config = android.context['config']
    pairing = config.get('pairing', {})
    original = pairing.get('model_label')
    if model in _FLOW_MODELS['G5']:
        pairing['model_label'] = model
    try:
        prepare_business(android, force=True)
        HomeDevicePage(android).home()
    except WaitTimeout:
        if not FirmwareUpdatePage(android).has_startup_popup():
            raise
    finally:
        if model in _FLOW_MODELS['G5']:
            pairing['model_label'] = original


def startup_update(android, firmware, mandatory):
    FirmwareUpdatePage(android).dismiss_stale_startup_popup()
    before, target, direction = choose_target(android, firmware)
    if mandatory:
        ensure_system_bluetooth_pairing(android)
    task_id = target['task_id']
    try:
        prepare_target(task_id, mandatory=mandatory, model=target['model'])
        if not mandatory:
            _prepare_optional_startup(android, target['model'])
        if not FirmwareUpdatePage(android).has_startup_popup():
            android.restart()
        page = FirmwareUpdatePage(android)
        try:
            page.startup_popup(mandatory)
        except AssertionError as exc:
            if mandatory:
                raise
            raise AssertionError(
                f'非强制升级弹窗未出现：{target["model"]} 的 {firmware} 固件，'
                f'当前 {before}、目标 {target["version"]}、后台任务 {task_id}；'
                f'{("已重置本地 device_id" if android.context["config"].get("product") == "Frame" else "已重装 APP")}、'
                f'登录并重新绑定。原检查结果：{exc}') from None

        def finish_notification():
            clear_target(task_id)
            android.restart()

        return page.wait_for_completion(target['version'], before, direction, firmware=firmware,
                                        after_outcome=finish_notification)
    finally:
        try:
            clear_target(task_id)
        finally:
            android.restart()


def clear_target(task_id: int) -> None:
    """升级用例结束后撤下测试推送，避免强制弹窗影响后续模块。"""
    client = OtaClient()
    errors = []
    for label, operation in (
        ('下线', lambda: client.set_state(task_id, 'offline', apply=True)),
        ('取消强制', lambda: client.set_force(task_id, False, apply=True)),
    ):
        try:
            operation()
        except Exception as exc:
            errors.append(f'{label}失败：{exc}')
    if errors:
        raise RuntimeError(f'固件任务 {task_id} 后置清理未完成：' + '；'.join(errors))


def leave_failed_update(android) -> bool:
    """离开上条 OTA 失败页，供后续独立用例恢复前置页面。"""
    package = android.context['config']['package']
    def visible(resource, value):
        return next((e for e in android.driver.find_elements('id', package + ':id/' + resource)
                     if e.is_displayed() and e.text.strip() == value), None)
    failed = visible('uof_btn_text', 'Update Failed')
    quit_prompt = visible('tv_title', 'Quit the update')
    if not failed and not quit_prompt:
        return False
    if failed and not quit_prompt:
        back = [e for e in android.driver.find_elements('id', package + ':id/top_bar_back') if e.is_displayed()]
        if len(back) != 1:
            raise AssertionError('固件更新失败页缺少返回入口，无法准备后续用例。')
        back[0].click()
        android.wait(lambda: visible('tv_title', 'Quit the update') or
                     not visible('uof_btn_text', 'Update Failed'), '退出失败的固件更新', 8)
        quit_prompt = visible('tv_title', 'Quit the update')
    if not quit_prompt:
        android.log('firmware-recovery', 'left failed update')
        return True
    quit_button = visible('tv_cancel', 'Quit')
    if not quit_button:
        raise AssertionError('固件更新退出弹窗缺少 Quit 按钮。')
    quit_button.click()
    android.log('firmware-recovery', 'left failed update')
    return True


def completion_dialog(android):
    """更新成功弹窗（真机截图确认）：勾选图标 + 'Updated Complete' + 唯一 OK 按钮。

    读实际版本必须进 Device Info 页，而 home() 会顺手点掉这个弹窗；调用方只能在
    离开更新页之前取快照，否则用例层再也等不到它。
    """
    package = android.context['config']['package']
    message = next((e for e in android.driver.find_elements('id', package + ':id/tv_message')
                    if e.is_displayed() and (e.text or '').strip()), None)
    if message is None:
        return None
    ok = [e for e in android.driver.find_elements('id', package + ':id/tv_confirm')
          if e.is_displayed() and (e.text or '').strip() == 'OK']
    return {'message': message.text.strip(), 'ok': ok}


def leave_completed_update(android) -> bool:
    """Acknowledge a completed OTA left visible by an interrupted prior case."""
    dialog = completion_dialog(android)
    if not dialog or dialog['message'].lower() != 'updated complete':
        return False
    if len(dialog['ok']) != 1:
        raise AssertionError('固件更新成功弹窗缺少 OK 按钮。')
    android.capture('firmware-completed-recovery')
    dialog['ok'][0].click()
    android.log('firmware-recovery', 'acknowledged Updated Complete')
    return True


class FirmwareUpdatePage:
    def __init__(self, android):
        self.a = android
        self.package = android.context["config"]["package"]

    def _visible_text(self, values, timeout=12):
        values = tuple(values)
        return self.a.wait(lambda: next((e for e in self.a.driver.find_elements(
            "xpath", f"//*[@package='{self.package}' and @text]")
            if e.is_displayed() and e.text.strip() in values), None), " / ".join(values), timeout)

    def _any_text(self, phrases):
        texts = [node.get('text', '').strip() for node in ET.fromstring(self.a.driver.page_source).iter()
                 if node.get('package') == self.package and node.get('displayed') != 'false']
        return any(any(phrase.lower() in text.lower() for phrase in phrases) for text in texts)

    def has_startup_popup(self):
        if self.a.driver.current_package != self.package:
            # 通知可能把其他应用带到前台；固件弹窗仍属于 Frame，先恢复前台再判定。
            self.a.ensure_foreground()
        return (any(e.is_displayed() and e.text.strip().lower() == 'firmware update'
                    for e in self.a.driver.find_elements('id', self.package + ':id/tv_title'))
                and any(e.is_displayed() for e in self.a.driver.find_elements(
                    'id', self.package + ':id/tv_update_content')))

    def dismiss_stale_startup_popup(self):
        """Leave an OTA prompt left on screen by an earlier interrupted run without starting transfer."""
        if leave_completed_update(self.a):
            return True
        if not self.has_startup_popup():
            return False
        cancels = [e for e in self.a.driver.find_elements('id', self.package + ':id/tv_cancel')
                   if e.is_displayed() and e.text.strip() == 'Cancel']
        if len(cancels) == 1:
            cancels[0].click()
            self.a.wait(lambda: self.a.find('pair.home_title'), '关闭遗留非强制固件弹窗', 15)
            self.a.log('firmware-recovery', 'dismissed stale optional popup')
            return True
        confirms = [e for e in self.a.driver.find_elements('id', self.package + ':id/tv_confirm')
                    if e.is_displayed() and e.text.strip() in ('Update Now', 'Update')]
        if len(confirms) != 1:
            raise AssertionError('遗留固件更新弹窗缺少确认入口。')
        confirms[0].click()
        self.a.wait(lambda: any(e.is_displayed() for e in self.a.driver.find_elements(
            'id', self.package + ':id/uof_btn')), '遗留固件弹窗进入详情页', 15)
        self.a.driver.press_keycode(4)
        quit_buttons = [e for e in self.a.driver.find_elements('id', self.package + ':id/tv_cancel')
                        if e.is_displayed() and e.text.strip() == 'Quit']
        if len(quit_buttons) == 1:
            quit_buttons[0].click()
        self.a.wait(lambda: self.a.find('pair.home_title'), '退出遗留固件详情页', 15)
        self.a.log('firmware-recovery', 'dismissed stale startup popup before selecting target')
        return True

    def open(self):
        from .errors import WaitTimeout
        for attempt in range(2):
            HomeDevicePage(self.a).setting("System Settings")
            if self.a.context['config'].get('product') == 'Frame':
                # Frame 的固件入口在平铺 Setting 页底部，滚动位置会被保留。
                rows = []
                for _ in range(9):
                    rows = [e for e in self.a.driver.find_elements('id', self.package + ':id/version')
                            if e.is_displayed() and e.is_enabled()]
                    if rows:
                        break
                    size = self.a.driver.get_window_size()
                    self.a.driver.swipe(size['width'] // 2, int(size['height'] * .80),
                                        size['width'] // 2, int(size['height'] * .30), 400)
                    time.sleep(.3)
            else:
                # 入口位于设置页底部，先滚动到中部再点击整行。
                size = self.a.driver.get_window_size()
                self.a.driver.swipe(size['width'] // 2, int(size['height'] * .8),
                                    size['width'] // 2, int(size['height'] * .4), 350)
                rows = self.a.wait(lambda: [e for e in self.a.driver.find_elements(
                    'id', self.package + ':id/version') if e.is_displayed() and e.is_enabled()],
                    'Firmware Update 设置入口', 15)
            if len(rows) != 1:
                raise TestBlocked(f'Firmware Update 设置入口不唯一：{len(rows)} 项。')
            rows[0].click()
            try:
                def opened():
                    if self._any_text(('Firmware is up to date',)):
                        raise AssertionError('APP 提示 Firmware is up to date；当前上线任务未被识别为可更新固件，请核对 OTA 后台版本和目标设备。')
                    return any(e.is_displayed() for resource in ('uof_btn', 'uof_version')
                               for e in self.a.driver.find_elements('id', self.package + ':id/' + resource))
                self.a.wait(opened,
                            '真正进入 Firmware Update 页面', 15)
                self.a.capture("firmware-update-page")
                return
            except WaitTimeout:
                if attempt:
                    raise
                self.a.log('firmware-retry', '固件更新页未打开，确认眼镜连接后重试入口')
                HomeDevicePage(self.a).connected()

    def start(self):
        self._visible_text(("Update Now", "Update"), 15).click()
        self.a.log("firmware-update", "started")

    def startup_popup(self, mandatory: bool):
        """验证启动弹窗；非强制弹窗的安装、登录、绑定前置由调用方保证。"""
        self.a.wait(self.has_startup_popup,
                    '固件更新启动弹窗', 20)
        cancel = [e for e in self.a.driver.find_elements('id', self.package + ':id/tv_cancel')
                  if e.is_displayed()]
        if mandatory and cancel:
            raise AssertionError("强制固件升级弹窗不应提供 Cancel。")
        if not mandatory and self.a.context['config'].get('model') == 'G5' and len(cancel) != 1:
            raise AssertionError('G5 非强制固件升级弹窗未显示唯一的 Cancel。')
        confirm = self.a.wait(lambda: next((e for e in self.a.driver.find_elements('id', self.package + ':id/tv_confirm')
                                           if e.is_displayed() and e.text.strip() in ('Update Now', 'Update')), None),
                              '固件更新弹窗确认按钮', 10)
        self.a.capture('firmware-startup-popup')
        confirm.click()
        self.a.wait(lambda: any(e.is_displayed() for e in self.a.driver.find_elements('id', self.package + ':id/uof_btn')),
                    '弹窗确认后进入固件详情页', 15)
        # The popup opens the details page. A second tap is needed only while the
        # page still offers Update Now; some builds start transfer automatically.
        labels = [e for e in self.a.driver.find_elements('id', self.package + ':id/uof_btn_text')
                  if e.is_displayed() and e.text.strip() in ('Update Now', 'Update')]
        if labels:
            labels[0].click()
            self.a.log('firmware-update', 'started from details page')

    def update_page_visible(self):
        """是否仍停留在固件更新详情页：uof_btn 只在更新页出现。"""
        return any(e.is_displayed() for e in self.a.driver.find_elements(
            'id', self.package + ':id/uof_btn'))

    def _settled(self, predicate, timeout):
        """在 timeout 内轮询页面状态并返回最终真假。

        页面状态用布尔值交给用例断言成 FAIL，不用 WaitTimeout 变成执行 ERROR。
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(.3)
        return bool(predicate())

    def _record_completion_dialog(self, acknowledge):
        """记下 Updated Complete 弹窗的文案、OK 数，以及点 OK 后的页面跳转。"""
        dialog = completion_dialog(self.a)
        record = {'message': dialog['message'] if dialog else '',
                  'ok': len(dialog['ok']) if dialog else 0,
                  'acknowledged': False, 'dismissed': None, 'left_update_page': None}
        if not (acknowledge and dialog and len(dialog['ok']) == 1):
            return record
        dialog['ok'][0].click()
        record['acknowledged'] = True
        self.a.log('firmware-success', 'confirmed Updated Complete')
        record['dismissed'] = self._settled(lambda: completion_dialog(self.a) is None, 15)
        if record['dismissed']:
            record['left_update_page'] = self._settled(lambda: not self.update_page_visible(), 10)
        return record

    def wait_for_completion(self, expected: str, before: str, direction: str, timeout=1200,
                            firmware='bluetooth', after_outcome=None, acknowledge=True):
        """检查下载/传输/更新过程，并以更新后的实际版本作为最终结论。"""
        stages = (("download", ("download",)), ("transfer", ("transfer",)), ("update", ("updating", "installing")))
        deadline = time.monotonic() + timeout
        observed = set()
        outcome = 'timeout'
        failure_message = ''
        while time.monotonic() < deadline:
            if self._any_text(('Bluetooth not connected', 'Please pair your glasses')):
                self.a.capture('firmware-bluetooth-disconnected')
                raise AssertionError('固件更新无法开始：APP 提示 Bluetooth not connected；请确认手机系统蓝牙中已配对目标眼镜。APP 内绑定并不代表系统蓝牙配对成功。')
            if self._any_text(('Update Failed', 'Upgrade Failed', 'Download Failed', 'Transfer Failed')):
                self.a.capture('firmware-update-failed')
                descriptions = [e.text.strip() for e in self.a.driver.find_elements('id', self.package + ':id/tvDesc')
                                if e.is_displayed() and e.text.strip()]
                failure_message = descriptions[0] if descriptions else 'APP 显示 Update Failed'
                outcome = 'failed'
                break
            for name, words in stages:
                if name not in observed and self._any_text(words):
                    observed.add(name)
                    self.a.capture("firmware-" + name)
                    self.a.log("firmware-stage", name)
            if self._any_text(("update successful", "update complete", "updated complete",
                               "updated successfully", "upgrade successful")):
                self.a.capture("firmware-success")
                outcome = 'success'
                break
            time.sleep(2)
        if outcome == 'timeout':
            self.a.capture('firmware-update-timeout')
        if outcome == 'success':
            # 成功弹窗只在更新页存在，随后的版本校验会导航到 Device Info 并把它点掉，
            # 因此在这里取快照，供用例断言文案、OK 按钮和点 OK 后的页面跳转。
            self.a.context['ota_dialog'] = self._record_completion_dialog(acknowledge)
            self.a.log('firmware-dialog', self.a.context['ota_dialog'])
        if after_outcome:
            after_outcome()
        if outcome == 'failed' and direction == 'upgrade':
            raise AssertionError(f'{firmware} 升级失败；APP 提示：{failure_message}。')
        try:
            actual = firmware_version(self.a, firmware)
        except Exception as exc:
            raise AssertionError(f'固件更新{outcome}，且无法读取更新后的 {firmware} 实际版本：{exc}') from exc
        # 记录本次升级实际观察到的阶段，供用例做阶段级断言（不改变返回值签名）。
        self.a.context['ota_stages'] = sorted(observed)
        self.a.context['ota_outcome'] = outcome
        self.a.log('firmware-result', {'outcome': outcome, 'message': failure_message, 'observed': sorted(observed),
                                       'before': before, 'expected': expected, 'actual': actual})
        if _numbers(actual) != _numbers(expected):
            reason = f'；APP 提示：{failure_message}' if failure_message else ''
            raise AssertionError(f"固件更新{outcome}{reason}；版本未达到目标：期望 {expected}，实际 {actual}。")
        is_g5 = self.a.context['config'].get('model') == 'G5'
        if is_g5 and _numbers(actual) == _numbers(before):
            raise AssertionError(f'G5 {firmware} OTA 前后版本相同：{before}。')
        if not is_g5 and direction == "upgrade" and _numbers(actual) <= _numbers(before):
            raise AssertionError(f"升级后版本未高于更新前：{before} -> {actual}。")
        if not is_g5 and direction == "downgrade" and _numbers(actual) >= _numbers(before):
            raise AssertionError(f"降级后版本未低于更新前：{before} -> {actual}。")
        if direction == 'downgrade' and outcome == 'failed':
            return (f'{firmware} 降级实际版本 {before} → {actual}（目标 {expected}），判定 Passed。'
                    f'备注：APP 提示 OTA 失败（{failure_message}），但实际版本已达到降级目标；'
                    '后台任务配置是否异常待人工核对。')
        if is_g5:
            if outcome != 'success':
                reason = f' APP 提示：{failure_message}。' if failure_message else ''
                raise AssertionError(f'G5 {firmware} OTA 未显示更新成功，实际版本 {before} → {actual}。{reason}')
            label = 'BT' if firmware == 'bluetooth' else 'ISP'
            return f'{label} 固件 {before} → {actual}（目标 {expected}）'
