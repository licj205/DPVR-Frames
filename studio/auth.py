"""G00 英文版账号流程。只允许操作用户指定的可销毁测试账号。"""
import re
import json
import os
import time
from pathlib import Path

from .devices import Adb
from .errors import TestBlocked, WaitTimeout
from .mailbox import VerificationMailbox

ROOT = Path(__file__).resolve().parents[1]
AUTH_PATH = ROOT / 'configs' / 'auth_private.json'
AUTH = json.loads(AUTH_PATH.read_text(encoding='utf-8'))
EMAIL = os.environ.get('VISIONRAY_TEST_ACCOUNT', AUTH['account'])
KNOWN_ACCOUNTS = {AUTH['account'], *AUTH.get('alternate_accounts', {})}
if EMAIL not in KNOWN_ACCOUNTS:
    raise ValueError(f'未配置测试账号：{EMAIL}')
PASSWORD = (AUTH['password'] if EMAIL == AUTH['account']
            else AUTH['alternate_accounts'][EMAIL]['password'])


def install_auth_variant(android, context, variant):
    """为 Google 登录用例全新安装指定版本，并核对手机上的实际版本。"""
    from .pgyer import OVERSEAS_DOWNLOAD_PAGE, download, install, resolve_build
    from .home_device import HomeDevicePage
    try:
        HomeDevicePage(android).unbind()
    except (TestBlocked, WaitTimeout) as exc:
        # 尚在登录页等无法确认绑定状态时，按整轮安装的既有规则继续卸载。
        android.log('auth-reinstall-unbind-unconfirmed', str(exc))
    version = context['app_version'] if variant == 'debug' else context['app_version'].removesuffix('-debug')
    path = ROOT / 'work' / 'downloads' / f'DPVRFrames-{version}.apk'
    apk = download(resolve_build(OVERSEAS_DOWNLOAD_PAGE, version, None, variant), path)
    install(context['phone'], apk, context['config']['package'])
    actual = re.search(r'(?m)^\s*versionName=([^\s]+)',
                       Adb().shell(context['phone'], 'dumpsys', 'package', context['config']['package']))
    if not actual or actual.group(1) != version:
        raise AssertionError(f'{variant} 包安装后版本错误：期望 {version}，实际 {actual.group(1) if actual else "未读取到"}')
    android.log('google-app-variant', {'expected': version, 'actual': actual.group(1)})


def save_password(password, account=None):
    global PASSWORD
    account = account or EMAIL
    if account == AUTH['account']:
        AUTH['password'] = password
    else:
        AUTH['alternate_accounts'][account]['password'] = password
    if account == EMAIL:
        PASSWORD = password
    AUTH_PATH.write_text(json.dumps(AUTH, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


class AuthPage:
    def __init__(self, android, account=None):
        self.a = android
        self.d = android.driver
        self.package = android.context['config']['package']
        self.email = account or EMAIL
        if self.email not in KNOWN_ACCOUNTS:
            raise ValueError(f'未配置测试账号：{self.email}')
        self.mail = VerificationMailbox(ROOT, self.email)
        self.original_password = (AUTH['password'] if self.email == AUTH['account']
                                  else AUTH['alternate_accounts'][self.email]['password'])
        self.password = self.original_password
        self.password_changed = False
        self.keep_code_page = False

    def installed_variant(self):
        """读取手机当前安装包，避免把工作台输入的 debug 版本误当作实际安装版本。"""
        dump = Adb().shell(self.a.context['phone'], 'dumpsys', 'package', self.package)
        version = re.search(r'\bversionName=([^\s]+)', dump)
        if version and version.group(1).lower().endswith('-debug'):
            return 'debug'
        if re.search(r'\b(?:pkgFlags|flags)=\[[^\]]*\bDEBUGGABLE\b', dump):
            return 'debug'
        return 'release' if version else 'unknown'

    def all(self, resource):
        return [e for e in self.d.find_elements('id', self.package + ':id/' + resource) if e.is_displayed()]

    def has(self, resource):
        return bool(self.all(resource))

    def el(self, resource):
        def one():
            found = self.all(resource)
            assert len(found) <= 1, f'{resource} 匹配不唯一'
            return found[0] if found else None
        return self.a.wait(one, resource, 15)

    def click(self, resource):
        self.el(resource).click()

    def _keyboard_shown(self):
        # Frame 的 uiautomator2 不支持 is_keyboard_shown 扩展命令，降级为 False。
        try:
            return bool(self.d.is_keyboard_shown())
        except Exception:
            return False

    def hide_keyboard(self):
        if self._keyboard_shown():
            try:
                self.d.hide_keyboard()
            except Exception:
                self.a.driver.back()
            self.a.wait(lambda: not self._keyboard_shown(), '键盘已收起', 5)
        self.settle()

    def text(self, value):
        return self.a.wait(lambda: next((e for e in self.d.find_elements('xpath',
            f'//*[@package="{self.package}" and @text="{value}"]') if e.is_displayed()), None), value, 20)

    def fill(self, resource, value):
        field = self.el(resource)
        field.clear()
        if value:
            field.send_keys(value)
        self.hide_keyboard()

    def disabled_login_stays_here(self):
        """空值、非法邮箱等本地校验：按钮不可用且等待后仍留在登录页。"""
        button = self.el('tv_login_btn')
        assert not button.is_enabled(), '不合法登录输入时 Log in 应置灰'
        button.click()
        time.sleep(3)
        self.text('Log in Your Account')
        assert not self.has('tabIcon'), '不合法登录输入意外进入已登录页'

    def click_privacy_link(self, label):
        """兼容协议文本未单独暴露为 UI 节点的版本。"""
        links = [e for e in self.d.find_elements('xpath', f'//*[@package="{self.package}" and @text="{label}"]')
                 if e.is_displayed()]
        if len(links) == 1:
            links[0].click()
            return
        text = self.el('tv_privacy')
        content = text.text
        start = content.find(label)
        if start < 0:
            raise TestBlocked(f'登录页未显示协议链接：{label}')
        rect = text.rect
        # 两行 TextView 的 Privacy Policy 在第二行左侧；整行字符比例会点到空白处。
        x_ratio, y_ratio = ((.15, .75) if label == 'Privacy Policy' else (.65, .25))
        x = int(rect['x'] + rect['width'] * x_ratio)
        y = int(rect['y'] + rect['height'] * y_ratio)
        self.d.execute_script('mobile: clickGesture', {'x': x, 'y': y})

    def assert_page_title(self, title):
        def visible_privacy_page():
            # 协议页由系统浏览器承载时，不属于 App package；页面地址仍可作为加载成功信号。
            return self.d.current_package != self.package and any(e.is_displayed() and (
                title.lower() in e.text.lower() or 'rs.dpaiglasses.com' in e.text.lower()
            ) for e in self.d.find_elements('xpath', '//*[@text]'))

        self.a.wait(visible_privacy_page, title + ' 页面标题', 20)

    def no_new_mail(self, checkpoint):
        time.sleep(3)
        latest = self.mail.checkpoint()
        assert latest['uid'] == checkpoint['uid'], '本不应发送验证码，但邮箱收到了新邮件'

    def value(self, resource):
        field = self.el(resource)
        value = field.text
        return '' if value == field.get_attribute('hint') else value

    def settle(self):
        time.sleep(.8)

    def leave_pending_guide(self):
        """恢复上轮遗留的使用引导，保证账号流程从可导航页面开始。

        引导入口页刚渲染时点击 Skip 可能丢事件（尤其在上一轮被强制中断、
        APP 由桌面重新拉起后），所以这里带重试，避免整条用例被前置卡死。
        """
        for _ in range(3):
            if self.a.find('pair.skip_title'):
                self.a.click('pair.skip_confirm')
                self.a.wait(lambda: self.has('tabIcon'), '确认跳过引导后主页面', 15)
                return
            if not self.a.find('pair.tutorial_begin'):
                return
            self.a.click('pair.skip')
            try:
                self.a.element('pair.skip_title', 6)
            except WaitTimeout:
                self.a.log('leave-pending-guide-retry', '点击 Skip 后未弹出确认框，重试')
                continue
            self.a.click('pair.skip_confirm')
            self.a.wait(lambda: self.has('tabIcon'), '跳过引导后主页面', 15)
            return

    def home(self):
        self.a.ensure_foreground()
        from .firmware_ota import leave_failed_update
        leave_failed_update(self.a)
        # A previous pairing attempt can leave the device-not-found dialog on screen.
        # Close it before looking for account navigation.
        missing = [e for e in self.d.find_elements('id', self.package + ':id/tv_not_found_title')
                   if e.is_displayed()]
        if missing:
            cancel = [e for e in self.d.find_elements('id', self.package + ':id/btn_cancel')
                      if e.is_displayed() and e.text == 'Cancel']
            if len(cancel) == 1:
                cancel[0].click()
                for _ in range(3):
                    if self.has('tabIcon') or self.has('tv_login_by_email'):
                        break
                    self.d.back()
                    self.settle()
        if self.a.find('pair.binding_failed'):
            buttons = [e for e in self.d.find_elements('id', self.package + ':id/btn_primary')
                       if e.is_displayed() and e.text == 'OK']
            if len(buttons) == 1:
                buttons[0].click()
        self.leave_pending_guide()
        # 解绑后的配对用例可能停在 Pairing Ready / 型号页。账号和“我的”
        # 页面不需要重新绑定眼镜，先退出配对流程再寻找底部导航。
        for _ in range(3):
            if not any(self.a.find(key) for key in ('pair.prepare_title', 'pair.models_title',
                                                     'pair.searching', 'pair.results')):
                break
            self.d.back()
            self.settle()
        from .pairing import PairingPage, discovery_panel

        def account_ready():
            # 未绑定首页会自动弹「附近设备」轮播/卡片；它盖住底部导航时
            # tabIcon、登录入口都读不到，先取消掉再继续找账号入口（12-07 一轮里
            # 这个状态让 71 条用例在 setup 等 25 秒后 ERROR）。
            if discovery_panel(self.a) is not None:
                try:
                    PairingPage(self.a).cancel_discovery()
                except AssertionError as exc:
                    self.a.log('discovery-cancel-retry', str(exc).splitlines()[0][:120])
                return False
            return any(self.has(k) for k in ('tabIcon', 'tv_login_by_email',
                                             'back_iv', 'tv_cancel',
                                             'btn_empty_add_device', 'devices_title'))

        try:
            self.a.wait(account_ready, '账号流程页面加载完成', 25)
        except WaitTimeout:
            # 卡片偶尔连元素都读不到（页面树只剩 content 节点），按返回关掉再等一次。
            self.a.log('auth-home-covered', '账号页 25 秒不可读，按返回关闭遮挡窗口后重试')
            self.d.back()
            time.sleep(1)
            self.a.wait(account_ready, '关闭遮挡窗口后账号流程页面加载完成', 15)
        for _ in range(9):
            self.leave_pending_guide()
            if self.has('tv_cancel') and 'ID Verification' in self.d.page_source:
                self.click('tv_cancel')
                self.settle()
                continue
            if self.has('tv_login_by_email'):
                if self.has('tv_skip'):
                    self.click('tv_skip')
                    self.a.wait(lambda: self.has('tabIcon'), 'Skip 后主页面', 15)
                else:
                    self.login_for_pairing()
                    continue
            tabs = self.all('tabIcon')
            if tabs:
                tabs[-1].click()
                self.text('Account')
                return
            if self._keyboard_shown():
                self.hide_keyboard()
            else:
                self.d.back()
            self.settle()
            self.a.wait(lambda: any(self.has(k) for k in ('tabIcon', 'tv_login_by_email',
                'back_iv', 'tv_cancel')), '返回上一页面', 15)
        raise TestBlocked('无法返回 My；请检查是否停留在配对或首次引导。')

    def account(self):
        self.home()
        hint = self.el('hint').text
        if hint != self.email:
            raise TestBlocked(f'当前账号不是指定测试邮箱：{hint}；不操作其他账号。')
        self.text('Account').click()
        assert self.el('tv_email').text == self.email

    def entry(self):
        self.home()
        hint = self.el('hint').text
        if hint in KNOWN_ACCOUNTS:
            self.text('Account').click()
            self.click('tv_logout')
            # 退出确认框按 id 点确认：真机 XML 里 tv_confirm 是「Log Out」，
            # tv_cancel 是「Cancel」。旧实现假设两者 id 与语义相反，点了 Cancel 后
            # 用文案断言兜底，结果把弹窗留在原地。退出是否成功由登录入口断言证明。
            self.click('tv_confirm')
        elif hint == 'Not logged in':
            self.text('Account').click()
        else:
            raise TestBlocked('当前登录的是其他账号，不自动退出。')
        self.el('tv_login_by_email')

    def login_page(self):
        self.entry()
        self.click('tv_login_by_email')
        self.text('Log in Your Account')
        self.hide_keyboard()

    def login_result(self, password=None):
        """探测服务端账号状态，不把未注册或密码错误误记为导航超时。"""
        self.login_page()
        return self._submit_login(password)

    def _submit_login(self, password=None, *, allow_models=False):
        password = self.password if password is None else password
        self.fill('et_email', self.email)
        self.fill('et_pwd', password)
        self.click('tv_login_btn')
        def result():
            if self.has('tabIcon') or (allow_models and self.a.find('pair.models_title')):
                return 'logged_in'
            if allow_models:
                from .pairing import discovery_panel
                if discovery_panel(self.a) is not None:
                    return 'logged_in'
            titles = self.all('tv_title')
            if titles and titles[0].text in ('Not registered', 'Login Failed'):
                return {'Not registered': 'unregistered', 'Login Failed': 'wrong_password'}[titles[0].text]
            return None
        return self.a.wait(result, '登录成功或明确账号状态', 25)

    def login_for_pairing(self):
        """Add Device 已打开登录入口，兼容包含 Skip 的旧页面。"""
        if self.has('tv_skip'):
            self.registered()
            return
        self.click('tv_login_by_email')
        self.text('Log in Your Account')
        self.hide_keyboard()
        result = self._submit_login(allow_models=True)
        self.a.log('auth-precondition', {'required': 'registered', 'observed': result})
        if result != 'logged_in':
            reason = {'unregistered': '测试账号尚未注册', 'wrong_password': '测试账号登录失败'}.get(result, result)
            raise TestBlocked(f'配对前置登录未完成：{reason}。')

    def login(self, password=None):
        password = self.password if password is None else password
        result = self.login_result(password)
        assert result == 'logged_in', f'登录未成功：{result}'
        self.home()
        assert self.el('hint').text == self.email

    def registered(self, verify_password=False):
        self.home()
        hint = self.el('hint').text
        if hint not in (*KNOWN_ACCOUNTS, 'Not logged in'):
            raise TestBlocked('当前账号不是指定测试邮箱，不恢复其密码。')
        if hint != self.email or verify_password:
            result = self.login_result()
            self.a.log('auth-precondition', {'required': 'registered', 'observed': result})
            if result == 'unregistered':
                self.register()
            elif result == 'wrong_password':
                self.reset(self.password)
                self.login()
                self.password_changed = False
        else:
            assert self.el('hint').text == self.email, '只允许指定测试账号'
        self.home()
        assert self.el('hint').text == self.email, '准备后未登录指定测试账号'

    def unregistered(self, allow_delete=True):
        self.home()
        if self.el('hint').text not in (*KNOWN_ACCOUNTS, 'Not logged in'):
            raise TestBlocked('当前账号不是指定测试邮箱，不改变账号状态。')
        # 本地登录提示可能过期；用服务端结果决定是否还需要注销。
        result = self.login_result()
        self.a.log('auth-precondition', {'required': 'unregistered', 'observed': result})
        if result != 'unregistered':
            if not allow_delete:
                raise TestBlocked('测试账号仍已注册；本用例限制只发一封验证码，前置条件不自动注销。')
            if result == 'wrong_password':
                self.reset(self.password)
                self.login()
                self.password_changed = False
            self.delete()

    def prepare(self, number):
        self.a.log('auth-prepare', f'AUTH_{number:03d}')
        # 页面检查不依赖服务端账号；不能为检查空输入而强制登录或注册。
        neutral = {1, 3, 4, 5, 6, 11, 22, 23, 50, 51, 52, 57}
        absent = {15, 16, 17, 24, 28, 29, 30, 31, 32, 33, 34, 37, 38, 41, 42, 43, 44, 45, 46, 47, 48, 49, 55, 56}
        try:
            if number in absent:
                self.unregistered()
            elif number not in neutral:
                self.registered(verify_password=True)
            self.home()
        except (AssertionError, TimeoutError) as exc:
            self.a.capture('precondition-failed')
            raise TestBlocked(f'AUTH_{number:03d} 前置条件准备失败：{exc}') from exc

    def email_page(self, mode):
        self.login_page() if mode == 'reset' else self.entry()
        self.click('tv_forgot_pwd' if mode == 'reset' else 'tv_create_new_account')
        self.text('Find your account' if mode == 'reset' else "What's your email?")
        self.hide_keyboard()

    def new_code(self, trigger):
        for attempt in range(2):
            try:
                return self._new_code_once(trigger)
            except TestBlocked as exc:
                if attempt or '请求次数过于频繁' not in str(exc):
                    raise
                self.a.log('verification-code-rate-limit', {'wait_seconds': 300, 'reason': str(exc)})
                time.sleep(300)

    def _new_code_once(self, trigger):
        checkpoint = self.mail.checkpoint()
        since = float(Adb().shell(self.a.context['phone'], 'date', '+%s'))
        trigger()
        try:
            self.el('et_code1')
            result = self.mail.wait_for_code(checkpoint)
        except TimeoutError as exc:
            self.a.capture('mail-code-unavailable')
            message = self.request_failure(since)
            raise TestBlocked(message or str(exc)) from exc
        except Exception:
            self.a.capture('mail-code-unavailable')
            raise
        assert re.fullmatch(r'\d{6}', result['code']), '邮件验证码不是6位数字'
        return result['code']

    def request_failure(self, since):
        """调试版将短暂 toast 对应的业务错误写入 OKHttp 日志；只返回错误文案。"""
        adb = Adb()
        phone = self.a.context['phone']
        pid = adb.shell(phone, 'pidof', self.package).split()[0]
        log = adb.run('-s', phone, 'logcat', '--pid=' + pid, '-d', '-v', 'epoch', '-t', '1500')
        messages = []
        for line in log.splitlines():
            stamp = re.match(r'\s*(\d+\.\d+)', line)
            if not stamp or float(stamp[1]) < since or 'OKHttp' not in line or '{' not in line:
                continue
            try:
                body = json.loads(line[line.index('{'):])
            except ValueError:
                continue
            if body.get('success') is False and isinstance(body.get('message'), str):
                messages.append(body['message'])
        return messages[-1] if messages else ''

    def deletion_code_result(self, since, code):
        """读取本次注销验证码校验的业务结果，避免短暂 Toast 被 UI 轮询漏掉。"""
        adb = Adb()
        phone = self.a.context['phone']
        pid = adb.shell(phone, 'pidof', self.package).split()[0]
        log = adb.run('-s', phone, 'logcat', '--pid=' + pid, '-d', '-v', 'epoch', '-t', '5000')
        pending = {}
        for line in log.splitlines():
            match = re.match(r'\s*(\d+\.\d+)\s+\d+\s+(\d+)\s+[A-Z]\s+OKHttp\s*:\s*(.*)', line)
            if not match or float(match[1]) < since:
                continue
            thread, text = match[2], match[3]
            if text.startswith('--> POST ') and '/email/verifyCode' in text:
                pending[thread] = 'request'
            elif text.startswith('<-- ') and '/email/verifyCode' in text:
                pending[thread] = 'response' if pending.get(thread) == 'matched' else None
            elif text.startswith('{') and pending.get(thread) in ('request', 'response'):
                try:
                    body = json.loads(text)
                except ValueError:
                    continue
                if pending[thread] == 'request':
                    pending[thread] = ('matched' if str(body.get('operation')) == '4' and
                                       body.get('email') == self.email and body.get('code') == code else None)
                elif isinstance(body.get('success'), bool):
                    return {key: body.get(key) for key in ('success', 'errorCode', 'message')}
        return None

    def request_code(self, trigger):
        """每个测试动作只允许一次发码，避免自动重试耗尽日配额。"""
        used = self.mail.today_code_count()
        if used >= 50:
            raise TestBlocked(f'{self.mail.account} 今日已接收 {used} 条验证码，达到每天 50 条上限。')
        since = float(Adb().shell(self.a.context['phone'], 'date', '+%s'))
        trigger()
        try:
            self.a.wait(lambda: self.has('et_code1') or self.has('tvDesc'), '发送验证码页面响应', 8)
        except WaitTimeout:
            message = self.request_failure(since)
        else:
            if self.has('et_code1'):
                return
            message = self.el('tvDesc').text
        raise TestBlocked('发送验证码被拒绝：' + (message or '未取得可确认的发送结果'))

    def code_page(self, mode):
        self.email_page(mode)
        self.fill('et_email', self.email)
        code = self.new_code(lambda: self.request_code(lambda: self.click('tv_email_next')))
        self.text('Enter your verification code')
        assert self.email in self.el('tv_summary').text
        for i in range(1, 7):
            self.el(f'et_code{i}')
        return code

    def resend_code(self):
        def trigger():
            self.a.assert_wait(lambda: self.el('tv_resend_captcha').is_enabled(), True,
                               '重发验证码按钮可用状态', 75)
            used = self.mail.today_code_count()
            if used >= 50:
                raise TestBlocked(f'{self.mail.account} 今日已接收 {used} 条验证码，达到每天 50 条上限。')
            since = float(Adb().shell(self.a.context['phone'], 'date', '+%s'))
            self.click('tv_resend_captcha')
            self.settle()
            message = self.request_failure(since)
            if message:
                raise TestBlocked('重发验证码被拒绝：' + message)
        return self.new_code(trigger)

    def enter_code(self, code):
        for i in range(6, 0, -1):
            self.el(f'et_code{i}').clear()
        # 每格单独填入，避免不同键盘的粘贴分发行为不一致。
        for i, digit in enumerate(code, 1):
            self.el(f'et_code{i}').send_keys(digit)
        if self._keyboard_shown():
            self.hide_keyboard()

    def verify(self, code, mode):
        self.enter_code(code)
        self.click('tv_captcha_next')
        self.text('Create new password' if mode == 'reset' else 'Create password')

    def password_page(self, mode):
        self.verify(self.code_page(mode), mode)

    def delete_prompt(self):
        self.registered()
        self.account()
        self.click('cl_delete_account')
        self.text('Delete Account')

    def start_delete_code(self):
        def trigger():
            self.delete_prompt()
            self.click('tv_confirm')
        self.request_code(trigger)

    def delete_code(self):
        self.delete_prompt()
        code = self.new_code(lambda: self.request_code(lambda: self.click('tv_confirm')))
        self.text('ID Verification')
        assert self.email in self.el('tv_summary').text
        return code

    def delete(self):
        code = self.delete_code()
        # 输入第6位会自动提交注销，随后确认游客状态。
        self.enter_code(code)
        self.a.assert_wait(lambda: self.has('tabIcon'), True, '注销后主页面状态', 25)
        self.home()
        assert self.el('hint').text == 'Not logged in'

    def register(self, password=None):
        password = self.password if password is None else password
        self.password_page('register')
        self.complete_registration(password)

    def complete_registration(self, password=None):
        """当前已在 Create password 页时提交注册，避免重复发送验证码。"""
        password = self.password if password is None else password
        self.fill('et_pwd', password)
        self.click('tv_pwd_ok')
        self.a.assert_wait(lambda: self.has('tabIcon'), True, '注册后自动登录状态', 25)
        self.home()
        assert self.el('hint').text == self.email
        self.password = password
        save_password(password, self.email)
        self.password_changed = password != self.original_password

    def reset(self, password):
        self.password_page('reset')
        self.complete_password_reset(password)

    def complete_password_reset(self, password):
        """在现有 Create new password 页提交密码，不再次请求验证码。"""
        self.fill('et_pwd', password)
        self.click('tv_pwd_ok')
        self.text('Log in Your Account')
        self.password = password
        save_password(password, self.email)
        self.password_changed = password != self.original_password

    def restore(self):
        if self.password_changed:
            self.reset(self.original_password)
            self.login(self.original_password)
            self.password_changed = False
        # 注册/注销页检查允许保留未注册状态，下一条从真实状态准备。
        # 避免每条重复注销+注册耗尽邮箱配额，也不让无关 UI 用例因强制登录报错。
        self.home()

    def eye(self, rounds):
        self.fill('et_pwd', self.password)
        assert self.el('et_pwd').get_attribute('password') == 'true'
        for _ in range(rounds):
            self.click('iv_hide_pwd')
            assert self.el('et_pwd').get_attribute('password') == 'false'
            assert self.value('et_pwd') == self.password
            self.click('iv_hide_pwd')
            assert self.el('et_pwd').get_attribute('password') == 'true'
        self.click('iv_hide_pwd')
        assert self.value('et_pwd') == self.password
        self.click('iv_hide_pwd')

    def unchanged(self, marker):
        self.settle()
        self.el(marker)
        assert not self.has('tabIcon'), '意外进入已登录页面'

    def wrong_login(self):
        self.login_page()
        self.fill('et_email', self.email)
        self.fill('et_pwd', 'wrong123')
        self.click('tv_login_btn')
        self.text('Login Failed')
        self.text('Incorrect account or password.')

    def unregistered_login(self, mode='login'):
        # 调用前由 prepare 校验未注册；此处执行被测登录/找回动作。
        self.login_page() if mode == 'login' else self.email_page('reset')
        self.fill('et_email', self.email)
        if mode == 'login':
            self.fill('et_pwd', self.password)
        self.click('tv_login_btn' if mode == 'login' else 'tv_email_next')
        self.text('Not registered')

    def restart(self):
        Adb().shell(self.a.context['phone'], 'am', 'force-stop', self.package)
        self.a.ensure_foreground()
        self.a.wait(lambda: self.has('tabIcon'), '重启后主页', 25)
        self.home()
        assert self.el('hint').text == self.email
