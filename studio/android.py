import time
import json
import os
import operator
import re
from pathlib import Path
from .errors import TestBlocked, WaitTimeout
from .popups import PopupGuard


class Android:
    def __init__(self, context):
        self.context = context
        self.driver = None
        self.popups = PopupGuard(self)
        self.capture_index = 0
        self._evidence_busy = False
        self._case_logcat_ready = False

    # 内部诊断事件不算业务步骤，避免为框架噪声生成截图。
    STEP_EVIDENCE_SKIP = {'capture-error', 'transient-driver-error', 'focus-property-fallback'}

    def connect(self):
        from appium import webdriver
        from appium.options.android import UiAutomator2Options
        from selenium.common.exceptions import WebDriverException
        config = self.context['config']
        options = UiAutomator2Options().load_capabilities({
            'platformName': 'Android', 'appium:automationName': 'UiAutomator2',
            # 不传 appActivity：SplashActivity 会自行结束，UiAutomator2 会话恢复时
            # 若显式携带它可能把 APP 带回桌面。前台恢复统一由 ensure_foreground 的 Launcher Intent 完成。
            'appium:udid': self.context['phone'], 'appium:appPackage': config['package'],
            'appium:noReset': True,
            'appium:autoLaunch': False, 'appium:newCommandTimeout': max(config.get('new_command_timeout', 60), 900)})
        try:
            self.driver = webdriver.Remote(config['appium_url'], options=options)
        except WebDriverException as exc:
            sdk_error = (exc.msg or '')
            if (('The Android SDK root folder' in sdk_error and 'does not exist' in sdk_error) or
                    'Neither ANDROID_HOME nor ANDROID_SDK_ROOT environment variable was exported' in sdk_error):
                from .service import restart_stale_sdk
                try:
                    restart_stale_sdk(Path(__file__).resolve().parents[1])
                    self.driver = webdriver.Remote(config['appium_url'], options=options)
                except Exception as retry_exc:
                    raise RuntimeError(
                        'Appium 服务缺少有效 Android SDK 环境；自动重启后仍未建立会话。'
                        '请重新运行 setup_environment.cmd。'
                        f' 首次错误：{exc.msg}；重试错误：{retry_exc}'
                    ) from retry_exc
            elif 'Appium Settings app is not running' not in (exc.msg or ''):
                raise
            else:
                from .devices import Adb
                adb = Adb()
                try:
                    adb.shell(self.context['phone'], 'pm', 'grant', 'io.appium.settings',
                              'android.permission.ACCESS_COARSE_LOCATION')
                    adb.shell(self.context['phone'], 'am', 'force-stop', 'io.appium.settings')
                    adb.shell(self.context['phone'], 'am', 'start', '-n', 'io.appium.settings/.Settings')
                    self.driver = webdriver.Remote(config['appium_url'], options=options)
                except Exception as retry_exc:
                    raise RuntimeError(
                        '自动修复 Appium Settings 位置权限并重试后，会话仍未建立。'
                        '请检查该应用的位置权限和小米后台自启动权限。'
                        f' 首次错误：{exc.msg}；重试错误：{retry_exc}'
                    ) from retry_exc
        self._ensure_focus_properties()
        if os.environ.get('GLASSES_EVIDENCE_DIR'):
            self._start_case_logcat()
            (Path(os.environ['GLASSES_EVIDENCE_DIR'])/'session.json').write_text(json.dumps({
                'url': config['appium_url'], 'session_id': self.driver.session_id}), encoding='utf-8')
        return self

    def _ensure_focus_properties(self):
        """兼容 Appium 3.x：新版 uiautomator2 driver 移除了 current_package /
        current_activity 接口（返回 404），而框架用它判定前台页面。原生属性
        不可用时，用 ADB 的 mCurrentFocus 解析「包名/Activity」兜底，保持所有
        调用点不变。
        """
        try:
            _ = self.driver.current_package
            _ = self.driver.current_activity
            return
        except Exception as exc:
            from .errors import TestBlocked
            self.log('focus-property-fallback', type(exc).__name__)
        serial = self.context.get('phone')
        if not serial:
            raise TestBlocked('当前 Appium 不提供前台包名接口，且未选择手机设备，无法判定前台页面。')
        from .devices import Adb
        import re
        adb = Adb()

        def focus():
            try:
                output = adb.shell(serial, 'dumpsys', 'window')
            except Exception:
                return '', ''
            for line in output.splitlines():
                if 'mCurrentFocus' not in line:
                    continue
                match = re.search(r'(\S+)/(\S+)\}', line)
                if match:
                    return match.group(1), match.group(2)
            return '', ''

        # Appium 3.x server 期望 findElements 用 {strategy, selector}，而
        # Selenium client 发 {using, value}；覆盖两个定位方法做字段转换。
        from selenium.common.exceptions import NoSuchElementException
        strategy_map = {'id': 'id', 'xpath': 'xpath', 'class name': 'class name',
                        'css selector': 'css selector', 'accessibility id': 'accessibility id'}

        def find_elements(self, by, value):
            strategy = strategy_map.get(by, by)
            result = self.execute('findElements', {'strategy': strategy, 'selector': value})
            return result.get('value') or []

        def find_element(self, by, value):
            elements = self.find_elements(by, value)
            if not elements:
                raise NoSuchElementException(f'未找到元素：{by}={value}')
            return elements[0]

        # WebElement 的 text / is_displayed / is_enabled 在新版 server 上返回 404；
        # get_attribute 仍可用，用它兜底。
        from appium.webdriver.webelement import WebElement as AppiumElement

        def _attr(element, name, default=None):
            try:
                return element.get_attribute(name)
            except Exception:
                return default

        def element_text(self):
            value = _attr(self, 'text', '')
            return value or ''

        def is_displayed(self):
            return str(_attr(self, 'displayed', 'true')).lower() == 'true'

        def is_enabled(self):
            return str(_attr(self, 'enabled', 'true')).lower() == 'true'

        # WebElement 的子元素查找同样用 {strategy, selector} 格式，并带 context
        # 限定在当前元素内；否则 Appium 3.x 报 UnknownMethodException。
        def element_find_elements(self, by, value):
            strategy = strategy_map.get(by, by)
            result = self._parent.execute('findElements', {
                'strategy': strategy, 'selector': value, 'context': self.id})
            return result.get('value') or []

        def element_find_element(self, by, value):
            found = self.find_elements(by, value)
            if not found:
                raise NoSuchElementException(f'未找到子元素：{by}={value}')
            return found[0]

        # 只在确实失效时替换 WebElement 的行为，避免影响老版本。
        # 用底层命令取元素（此时 driver 兼容方法尚未安装）。
        try:
            raw = self.driver.execute('findElements', {
                'strategy': 'xpath', 'selector': '//*[@text]'})
            probe = (raw.get('value') or [None])[0]
        except Exception:
            probe = None
        if probe is not None:
            try:
                probe.is_displayed()
            except Exception:
                AppiumElement.text = property(element_text)
                AppiumElement.is_displayed = is_displayed
                AppiumElement.is_enabled = is_enabled
            # 子元素查找是独立的旧命令（FIND_CHILD_ELEMENTS），is_displayed
            # 可用不代表它可用，必须单独探测。
            try:
                probe.find_elements('xpath', './/*')
            except Exception:
                AppiumElement.find_elements = element_find_elements
                AppiumElement.find_element = element_find_element

        # get_window_size / get_window_rect 也被移除，用 ADB wm size 兜底。
        def window_size(self):
            try:
                output = adb.shell(serial, 'wm', 'size')
                match = re.search(r'(\d+)x(\d+)', output)
                if match:
                    return {'width': int(match.group(1)), 'height': int(match.group(2))}
            except Exception:
                pass
            return {'width': 1080, 'height': 1920}

        def window_rect(self):
            size = window_size(self)
            return {'x': 0, 'y': 0, 'width': size['width'], 'height': size['height']}

        driver_type = type(self.driver)
        compat = type(driver_type.__name__ + 'FocusCompat', (driver_type,), {
            'current_package': property(lambda self: focus()[0]),
            'current_activity': property(lambda self: focus()[1]),
            'find_elements': find_elements,
            'find_element': find_element,
            'get_window_size': window_size,
            'get_window_rect': window_rect,
        })
        self.driver.__class__ = compat

    def ensure_foreground(self):
        package = self.context['config']['package']
        phone = self.context.get('phone')
        if phone:
            from .devices import Adb
            adb = Adb()

            def focused():
                # Appium 会话的 current_package 可能滞后于真实进程；只相信 ADB 焦点。
                # Samsung Android 14 的 ``dumpsys window windows`` 不输出 mCurrentFocus；
                # 使用完整 ``dumpsys window`` 才能取得实际焦点行。
                output = adb.shell(phone, 'dumpsys', 'window')
                # mFocusedApp 在切到桌面后可能仍保留旧 APP；只有 mCurrentFocus 代表当前窗口。
                # 启动器会先短暂显示 SplashActivity；它结束前不能开始找业务元素，
                # 否则部分机型会在初始化后回到桌面而产生“启动成功”的假象。
                current = [line for line in output.splitlines() if 'mCurrentFocus' in line]
                if any('permissioncontroller' in line.lower() or 'com.lbe.security.miui' in line.lower()
                       for line in current):
                    if self.popups.handle():
                        return False
                if any('NotificationShade' in line for line in current):
                    # 长轮次中手机可能已熄屏；仅收起通知栏不足以离开锁屏。
                    adb.shell(phone, 'input', 'keyevent', '224')  # KEYCODE_WAKEUP
                    adb.shell(phone, 'wm', 'dismiss-keyguard')
                    adb.shell(phone, 'cmd', 'statusbar', 'collapse')
                    return False
                if any(package in line and 'SplashActivity' not in line for line in current):
                    return True
                # 首次协议由 SplashActivity 承载。普通用例会先由 PopupGuard 同意协议；
                # 但 NF_004/NF_005 明确保留该页做断言，因此仅在协议元素真实存在时
                # 将它作为合法前台，不能放宽为任意 SplashActivity。
                source = self.driver.page_source
                return (any(package in line and 'SplashActivity' in line for line in current)
                        and (f'{package}:id/ll_user_privacy' in source
                             or f'{package}:id/tvPolicyTitle' in source)
                        and f'{package}:id/tv_agree' in source)

            for attempt in range(3):
                if focused():
                    break
                # 分享用例会暂时进入 Android Chooser；若上条异常中断，先退出它，
                # 否则 Launcher Intent 会被系统面板拦截，造成后续用例假性启动失败。
                current = self.driver.current_package
                if current in ('com.android.intentresolver', 'android'):
                    self.log('dismiss-system-panel', {'package': current, 'attempt': attempt + 1})
                    self.driver.press_keycode(4)
                    time.sleep(.5)
                elif current and current != package:
                    # 上一条用例可能停在系统设置/电池优化等页面，monkey 拉起会被当前
                    # 页面挡住（12-08 一轮里 My_012 之后连续 3 条就卡在这里）。先回桌面再拉。
                    self.log('ensure-foreground-home', {'from': current, 'attempt': attempt + 1})
                    adb.shell(phone, 'input', 'keyevent', '3')  # KEYCODE_HOME
                    time.sleep(.8)
                if attempt == 2:
                    # 最后一次仍拉不起来：进程可能已僵死，重启后再拉起。
                    self.log('ensure-foreground-restart', package)
                    adb.shell(phone, 'am', 'force-stop', package)
                    time.sleep(.8)
                self.log('launch-app', {'from': self.driver.current_package, 'target': package,
                                        'attempt': attempt + 1})
                # 不得使用 SplashActivity 或 activate_app；两者可能在启动初始化后回到桌面。
                adb.shell(phone, 'monkey', '-p', package, '-c', 'android.intent.category.LAUNCHER', '1')
                try:
                    self.wait(lambda: focused() and self.driver.current_package == package,
                              'DPVRFrames 成为实际前台窗口并由 Appium 识别', 12)
                    break
                except WaitTimeout:
                    # APP 被系统置为 stopped（被 force-stop 或长时间挂起）后，隐式 LAUNCHER
                    # intent 不会拉起它；真机确认此时 monkey 无效、显式组件 am start 有效。
                    component = self._launcher_component(adb, phone, package)
                    if component:
                        self.log('launch-app-explicit', {'component': component, 'attempt': attempt + 1})
                        adb.shell(phone, 'am', 'start', '-n', component)
                        try:
                            self.wait(lambda: focused() and self.driver.current_package == package,
                                      'DPVRFrames 显式启动后成为前台窗口', 12)
                            break
                        except WaitTimeout:
                            pass
                    if attempt == 2:
                        raise
                    self.log('launch-app-retry', {'attempt': attempt + 1})
        elif self.driver.current_package != package:  # 仅供无 ADB 的单元测试驱动使用。
            self.driver.activate_app(package)
        self.wait(lambda: self.driver.current_package == package, 'Appium 识别 DPVRFrames 前台', 25)

    @staticmethod
    def _launcher_component(adb, phone, package):
        """解析 APP 的 launcher 组件（package/Activity），用于显式启动。"""
        try:
            output = adb.shell(phone, 'cmd', 'package', 'resolve-activity', '--brief',
                               '-c', 'android.intent.category.LAUNCHER', package)
        except Exception:
            return None
        for line in reversed([item.strip() for item in (output or '').splitlines() if '/' in item]):
            if line.startswith(package + '/'):
                return line
        return None

    def restart(self):
        """停止后通过启动器恢复 APP，并确认真实前台窗口。"""
        phone = self.context.get('phone')
        if not phone:
            raise TestBlocked('重启 APP 需要已选择手机设备。')
        from .devices import Adb
        Adb().shell(phone, 'am', 'force-stop', self.context['config']['package'])
        self.ensure_foreground()

    def _start_case_logcat(self):
        """每轮只在第一条用例前清空 logcat；同轮后续用例保留连续日志。"""
        folder = os.environ.get('GLASSES_EVIDENCE_DIR')
        phone = self.context.get('phone')
        if not folder or not phone:
            return
        folder_path = Path(folder).resolve()
        batch = folder_path.parent if folder_path.parent.name != 'manual' else folder_path
        marker = batch / '.logcat-reset.done'
        self._case_logcat_ready = True
        if marker.is_file():
            return
        from .devices import Adb
        try:
            Adb().run('-s', phone, 'logcat', '-c', timeout=10)
            marker.write_text('logcat cleared at batch start\n', encoding='utf-8')
        except Exception as exc:
            self._case_logcat_ready = False
            (Path(folder) / 'case-logcat-error.txt').write_text(
                f'清空 logcat 失败：{exc}\n', encoding='utf-8')

    def _save_case_logcat(self):
        """把本轮完整 logcat 落到证据目录，一条用例只保留一个日志。"""
        folder = os.environ.get('GLASSES_EVIDENCE_DIR')
        phone = self.context.get('phone')
        if not folder or not phone:
            return
        from .devices import Adb
        try:
            log = Adb().run('-s', phone, 'logcat', '-d', '-v', 'threadtime',
                            '-t', '40000', timeout=60)
            (Path(folder) / 'case-logcat.txt').write_text(log + '\n', encoding='utf-8')
        except Exception as exc:
            (Path(folder) / 'case-logcat-error.txt').write_text(
                f'导出完整 logcat 失败：{exc}\n', encoding='utf-8')

    def _step_evidence(self, event):
        """为当前步骤保存截图和页面 XML；logcat 由用例统一导出。"""
        folder = os.environ.get('GLASSES_EVIDENCE_DIR')
        if not folder:
            return None
        self._evidence_busy = True
        evidence = {}
        try:
            label = re.sub(r'[^A-Za-z0-9_-]+', '-', str(event))[:48] or 'step'
            before = self.capture_index
            self.capture(label)
            if self.capture_index > before:
                index = self.capture_index
                evidence['png'] = f'{index:03d}-{label}.png'
                evidence['xml'] = f'{index:03d}-{label}.xml'
        except Exception as exc:
            # 不能调用 self.log，否则会递归触发证据采集。
            with (Path(folder) / 'step-evidence-error.txt').open('a', encoding='utf-8') as f:
                f.write(f'{event}: {exc}\n')
        finally:
            self._evidence_busy = False
        return evidence or None

    def log(self, event, detail):
        print(f'{event}: {detail}', flush=True)
        folder = os.environ.get('GLASSES_EVIDENCE_DIR')
        record = {'time': time.time(), 'event': event, 'detail': detail}
        if (folder and not self._evidence_busy
                and os.environ.get('GLASSES_STEP_EVIDENCE', '1') != '0'
                and event not in self.STEP_EVIDENCE_SKIP):
            evidence = self._step_evidence(event)
            if evidence:
                record['evidence'] = evidence
        if folder:
            with (Path(folder)/'steps.jsonl').open('a', encoding='utf-8') as f:
                f.write(json.dumps(record, ensure_ascii=False)+'\n')

    def capture(self, label):
        folder = os.environ.get('GLASSES_EVIDENCE_DIR')
        if not folder or not self.driver:
            return
        self.capture_index += 1
        path = Path(folder)/f'{self.capture_index:03d}-{label}'
        try:
            path.with_suffix('.xml').write_text(self.driver.page_source, encoding='utf-8')
            self.driver.save_screenshot(str(path.with_suffix('.png')))
        except Exception as exc:
            self.log('capture-error', str(exc))

    def find(self, key):
        spec = self.context['config']['elements'][key]
        required = spec.get('requires')
        if required and not any(e.is_displayed() for e in self.driver.find_elements(required['by'], required['value'])):
            return None
        found = [e for e in self.driver.find_elements(spec['by'], spec['value']) if e.is_displayed()]
        if not found and spec.get('fallback'):
            fallback = spec['fallback']
            found = [e for e in self.driver.find_elements(fallback['by'], fallback['value']) if e.is_displayed()]
        if len(found) > 1:
            raise AssertionError(f'元素 {key} 匹配到 {len(found)} 项，请增加定位范围。')
        return found[0] if found else None

    def settle(self):
        """页面断言前先让公共弹窗处理器清掉非测试弹窗，再读页面状态。

        覆盖 APP 更新、固件更新、系统蓝牙确认、系统权限等 popup_rules 里的弹窗：
        这些弹窗盖住页面时，任何一次性页面判断（Activity/元素快照）都会误判。
        wait() 内部已经逐轮处理，这里只服务直接读页面做断言的地方。
        """
        for _ in range(7):
            if not self.popups.handle():
                return
            time.sleep(.25)
        raise TestBlocked('连续处理弹窗 6 次后仍有弹窗遮挡，停止当前用例并保留现场。')

    def wait(self, predicate, label, timeout=10, handle_popups=True):
        from selenium.common.exceptions import StaleElementReferenceException, WebDriverException
        deadline = time.monotonic() + timeout
        handled = 0
        try:
            while time.monotonic() < deadline:
                try:
                    if handle_popups and self.popups.handle():
                        handled += 1
                        if handled > 6:
                            raise TestBlocked('弹窗反复出现，停止当前用例并保留现场。')
                        time.sleep(.25)
                        continue
                    result = predicate()
                    if result:
                        return result
                except (StaleElementReferenceException, WebDriverException) as exc:
                    if 'session is either terminated or not started' in str(exc).lower():
                        raise RuntimeError('Appium 会话在等待期间失效；请检查长等待保活与手机连接。') from exc
                    if 'instrumentation process is not running' in str(exc):
                        raise RuntimeError('UiAutomator2 服务进程已退出，当前会话无法继续读取页面。') from exc
                    self.log('transient-driver-error', str(exc).splitlines()[0])
                time.sleep(.3)
            raise WaitTimeout(f'等待超时：{label}（{timeout} 秒），请查看 XML 和截图。')
        except Exception:
            self.capture('wait-failed')
            raise

    def assert_wait(self, read, expected, label, timeout=10, compare=operator.eq):
        """等待业务结果；到期后复读实际值并报告断言差异。"""
        actual = None
        def matches():
            nonlocal actual
            actual = read()
            return compare(actual, expected)
        try:
            self.wait(matches, label, timeout)
        except WaitTimeout:
            actual = read()
            if not compare(actual, expected):
                raise AssertionError(f'{label}未达预期：期望 {expected}，实际 {actual}（等待 {timeout} 秒）。') from None
        return actual

    def element(self, key, timeout=10):
        return self.wait(lambda: self.find(key), key, timeout)

    def click(self, key, timeout=10):
        from selenium.common.exceptions import StaleElementReferenceException
        for attempt in range(2):
            try:
                self.element(key, timeout).click()
                self.log('click', key)
                return
            except StaleElementReferenceException:
                if attempt:
                    raise

    def close(self):
        try:
            self._save_case_logcat()
        finally:
            if self.driver:
                from selenium.common.exceptions import WebDriverException
                try:
                    self.driver.quit()
                except WebDriverException as exc:
                    if 'session is either terminated or not started' not in str(exc).lower():
                        raise
