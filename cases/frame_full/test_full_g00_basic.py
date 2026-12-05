# -*- coding: utf-8 -*-
"""G00_基础项 —— 全量 P0 用例（仅海外强制登录）。

业务方口径：国内强制登录（N_F_009）本版不做，已在注册表里按 skip_reason 标记。

海外强制登录验收点：
  1. 启动/退出账号后停在登录页，且**没有 Skip 入口**；
  2. 未登录时无法进入首页使用功能（底部导航不可达）；
  3. 输入有效账号密码后能登录成功，并进入首页正常使用。
"""
import time

import pytest

from studio.auth import AuthPage
from studio.errors import TestBlocked, WaitTimeout
from studio.home_device import HomeDevicePage

from cases.frame_full._common import guard, param_id, texts


def _no_skip_input(android):
    """登录页的跳过入口（旧版本曾用 tv_skip）。"""
    return next((e for e in android.driver.find_elements(
        'id', android.context['config']['package'] + ':id/tv_skip') if e.is_displayed()), None)


# 海外强制登录页（真机截图确认）：
#   DPVR Frames 图标 + 「邮箱登录」+「Google登录」+「注册账号」，页面内没有 Skip。
# 用例在英文 locale 下执行，所以中英文案都接受。
EMAIL_ENTRIES = ('邮箱登录', 'Email Login', 'Login with Email', 'Log in with Email',
                  'Sign in with Email')
GOOGLE_ENTRIES = ('Google登录', 'Google Login', 'Log in with Google', 'Sign in with Google',
                   'Continue with Google')
REGISTER_ENTRIES = ('注册账号', 'Register', 'Sign Up', 'Create Account')


def _find_entry(body, keywords):
    return next((t for t in body if any(k.lower() in t.lower() for k in keywords)), None)


# ---- N_F_010 海外登录页无跳过且登录后可使用 App ----
def n_f_010(android, request):
    def action():
        auth = AuthPage(android)
        # 退出当前账号，回到未登录的登录入口
        auth.entry()
        android.capture('login-entry')
        assert auth.has('tv_login_by_email'), '未停在登录入口（缺少「邮箱登录」入口）。'
        body = texts(android)
        email_entry = _find_entry(body, EMAIL_ENTRIES)
        google_entry = _find_entry(body, GOOGLE_ENTRIES)
        register_entry = _find_entry(body, REGISTER_ENTRIES)
        assert email_entry, f'登录页未显示「邮箱登录」入口，当前文案：{body[:10]}'
        assert google_entry, f'登录页未显示「Google 登录」入口，当前文案：{body[:10]}'
        assert register_entry, f'登录页未显示「注册账号」入口，当前文案：{body[:10]}'
        assert _no_skip_input(android) is None, '登录页出现了 Skip（跳过）入口，不符合强制登录要求。'
        assert not auth.all('tabIcon'), '未登录状态下仍能看到底部导航（可进入首页）。'
        android.log('overseas-login-entry', {'email': email_entry, 'google': google_entry,
                                             'register': register_entry, 'skip': False, 'tabs': 0})

        # 未登录尝试回到主界面：返回键后仍应停在登录页
        android.driver.press_keycode(4)
        time.sleep(1)
        android.ensure_foreground()
        assert not auth.all('tabIcon'), '未登录按返回键后进入了主界面。'
        assert auth.has('tv_login_by_email') or android.driver.current_package != \
            android.context['config']['package'], '未登录状态异常：既没有登录入口也不在前台。'
        android.capture('login-still-required')

        # 完成有效登录
        auth.login()
        assert auth.all('tabIcon'), '登录成功后未进入主界面（底部导航缺失）。'
        android.capture('logged-in')
        auth.home()
        assert auth.el('hint').text == auth.email, '登录后的账号与测试账号不一致。'
        HomeDevicePage(android).home()
        android.capture('home-usable')
        request.node.user_properties.append(
            ('studio_detail',
             f'登录页显示「{email_entry}」「{google_entry}」「{register_entry}」三个入口且无 Skip；'
             '未登录无法进入首页；使用测试账号登录成功后进入首页可正常使用。'))
    guard(android, request, action)


HANDLERS = {
    'N_F_010': n_f_010,
}


def pytest_generate_tests(metafunc):
    """用例 id 在收集阶段才展开，文件末尾追加的 HANDLERS 也能被收集。"""
    if 'case_id' not in metafunc.fixturenames:
        return
    ids = list(HANDLERS)
    metafunc.parametrize('case_id', ids, ids=[param_id(k) for k in ids])
def test_case(android, request, case_id):
    HANDLERS[case_id](android, request)
