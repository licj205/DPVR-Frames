"""业务用例在重装或未绑定状态下恢复登录、目标绑定和首页。"""
import os
import time
from pathlib import PurePosixPath

# 前置等待遗留导入的上限。这些时间计入用例自身超时，按用例超时动态缩放，
# 保证前置最多占用用例预算的 IMPORT_BUDGET_RATIO，剩余时间留给用例本体。
IMPORT_IDLE_WAIT = 90
IMPORT_IDLE_RECHECK = 20
IMPORT_CLEAR_TIMEOUT = 240
IMPORT_BUDGET_RATIO = 0.4


def _import_budget():
    """返回 (wait, recheck, clear_timeout)，按用例超时缩放前置等待时间。"""
    try:
        case_timeout = int(os.environ.get('GLASSES_CASE_TIMEOUT', '0'))
    except ValueError:
        case_timeout = 0
    if case_timeout <= 0:
        return IMPORT_IDLE_WAIT, IMPORT_IDLE_RECHECK, IMPORT_CLEAR_TIMEOUT
    ceiling = max(20, int(case_timeout * IMPORT_BUDGET_RATIO))
    # 三个等待按 45% / 10% / 45% 分配前置预算，且各自不超过默认上限。
    return (min(IMPORT_IDLE_WAIT, int(ceiling * .45)),
            min(IMPORT_IDLE_RECHECK, int(ceiling * .10)),
            min(IMPORT_CLEAR_TIMEOUT, int(ceiling * .45)))


SELF_MANAGED_BINDING_FILES = {
    # 冒烟套件
    'test_pairing.py', 'test_pairing_cards.py', 'test_guide.py',
    # 全量套件：配对/引导用例自己建立绑定与引导状态，前置只恢复登录
    'test_full_g01_pair.py', 'test_full_g02_guide.py',
}
AUTH_FILES = {
    'test_auth.py',
    # 全量套件：强制登录用例自己要控制登录/登出状态
    'test_full_g00_basic.py',
}


def _node_parts(nodeid):
    path, _, name = nodeid.replace('\\', '/').partition('::')
    return PurePosixPath(path).name, name


def _is_auth_case(nodeid):
    """账号流程用例必须自己控制登录/注册状态，不能被统一登录前置改写。"""
    filename, _ = _node_parts(nodeid)
    return filename in AUTH_FILES


def _is_self_managed_binding_case(nodeid):
    """配对/引导用例自己建立绑定与引导状态，但账号登录应统一前置。"""
    filename, name = _node_parts(nodeid)
    normalized = name.lower().replace('unpair', '').replace('unbind', '')
    return (filename in SELF_MANAGED_BINDING_FILES
            or name == 'test_nearby_card_cancel'
            or 'pair' in normalized
            or 'bind' in normalized)


def needs_business_preparation(nodeid):
    """业务用例统一恢复登录+绑定+引导；配对/引导/账号用例不自动绑定。"""
    # Frame 与 VisionRay 使用同一套账号体系，configs/auth_private.json 已配置测试账号。
    return not (_is_auth_case(nodeid) or _is_self_managed_binding_case(nodeid))


def needs_login_preparation(nodeid):
    """配对/引导用例仍自己管绑定，但账号登录不能在批次开头靠顺序碰运气。"""
    return _is_self_managed_binding_case(nodeid)


def prepare_business(android, *, force=False, reset=True):
    from .auth import AuthPage
    from .home_device import HomeDevicePage
    from .pairing import PairingPage, discovery_panel

    android.ensure_foreground()
    auth = AuthPage(android)
    fresh = force or auth.has('tv_login_by_email') or any(android.find(key) for key in (
        'pair.add', 'pair.tutorial_begin', 'pair.skip_title')) or discovery_panel(android) is not None
    if not fresh:
        if reset:
            ensure_ready_state(android)
        return
    android.log('business-preparation', '恢复登录、目标绑定并跳过新手引导')
    pairing = PairingPage(android)
    original = pairing.options.copy()
    try:
        pairing.options.update(skip_tutorial=True, require_pairing_prompt=False)
        # 非配对用例的前置：APP 可能处于未绑定状态（解绑后或首次登录）。
        # 附近设备卡片上如果有多台设备，bind_discovered() 会左右滑动定位目标卡片后
        # 再点 Pair；不能直接取消卡片，否则 APP 仍未绑定，connected() 必然失败。
        # 这条要放在 auth 之前：卡片盖住底部导航时 auth.home() 等不到 tabIcon，
        # 12-07 SS_065/SS_066 就是这样在 setup 报 25 秒超时的。
        if not auth.has('tv_login_by_email') and discovery_panel(android) is not None:
            pairing.bind_discovered()
            android.log('business-preparation', '附近设备卡片滑动定位目标并完成绑定')
        if auth.has('tv_login_by_email'):
            auth.login_for_pairing()
        else:
            auth.registered()
        # auth.home() 会把页面停在「我的」；未绑定又没弹附近设备轮播时，这里看不到
        # Add Device，后面的 connected() 会 BLOCKED。先回首页 tab 再判断。
        if not android.find('pair.add') and not android.find('pair.home_title'):
            tabs = [e for e in android.driver.find_elements(
                'id', android.context['config']['package'] + ':id/tabIcon') if e.is_displayed()]
            if tabs:
                tabs[0].click()
                time.sleep(.8)
        if android.find('pair.add'):
            pairing.require_model_list = True
            pairing.run()
            android.log('business-preparation', '通过型号列表完成目标绑定')
        HomeDevicePage(android).connected()
    finally:
        pairing.options.clear()
        pairing.options.update(original)
    android.capture('business-preparation-target-ready')
    if reset:
        ensure_ready_state(android)


def ensure_ready_state(android):
    """业务用例开始前验收现场：不合格先就地修复，修不动才解绑重置。

    上一条用例失败或被中断时，APP 可能停在未绑定首页、附近设备卡片、引导页或
    二级页面。这种现场会让本条用例的 setup 直接超时——12-07 一轮里 SS_051 收尾
    失败后，紧接着 71 条业务用例全部在 25 秒后 ERROR（G10 十条、G14 五十九条），
    共烧掉 38 分钟。验收不过时先 home() 就地修复，再不行解绑重置，仍不行记 BLOCKED，
    不把脏现场算到本条用例头上。
    """
    from .errors import TestBlocked, WaitTimeout
    from .home_device import HomeDevicePage
    from .pairing import discovery_panel

    name = android.context['glasses_name']

    def ready():
        title = android.find('pair.home_title')
        return (title is not None and (title.text or '').strip() == name
                and discovery_panel(android) is None
                and android.find('pair.skip_title') is None)

    if ready():
        return
    android.log('ready-check', '现场不是目标眼镜首页，先就地修复')
    try:
        HomeDevicePage(android).home()
    except (TestBlocked, WaitTimeout) as exc:
        android.log('ready-check-reset', '就地修复失败，解绑重置：' + str(exc).splitlines()[0][:120])
        reset_binding(android)
    else:
        if ready():
            android.log('ready-check', '就地修复后已回到目标首页')
            return
        android.log('ready-check-reset', '修复后仍不是目标首页，解绑重置')
        reset_binding(android)
    if not ready():
        android.capture('ready-check-failed')
        raise TestBlocked('用例前置无法恢复到目标眼镜首页（已尝试就地修复与解绑重置）。')


def reset_binding(android):
    """解绑后等 60 秒冷却再重新绑定目标眼镜（用例前的兜底重置）。"""
    from .errors import TestBlocked, WaitTimeout
    from .home_device import HomeDevicePage

    page = HomeDevicePage(android)
    try:
        page.home()
        if page._bound_names():
            page.unbind()
            android.log('pair-cooldown', '重置绑定前等待 60 秒冷却')
            time.sleep(60)
    except (TestBlocked, WaitTimeout) as exc:
        android.capture('reset-unbind-failed')
        android.log('reset-unbind-failed', str(exc).splitlines()[0][:120])
    prepare_business(android, force=True, reset=False)


def prepare_login(android):
    """配对/引导用例专用前置：只恢复测试账号登录，不绑定、不解绑、不跳过引导。

    强制重装后账号状态会被清空，而配对/引导用例必须自己控制绑定与引导状态，
    不能走 ``prepare_business`` 的自动绑定。这里只补登录这一环，避免批次开头
    的 PAIR/UG 撞上登录页后退回桌面。已经处于配对/引导/首页等自管状态时直接放行。
    """
    from .auth import AuthPage
    from .errors import TestBlocked
    from .pairing import discovery_panel

    android.ensure_foreground()
    auth = AuthPage(android)

    def self_managed_state():
        # 这些页面要么已经登录，要么必须保留给用例自己建立前置状态。
        # 引导内页（如 1/13 的「Press the top button」）只有 Skip / tvPageCount，
        # 没有 Begin 或 Explore Glasses 标题，必须单独识别，不能被账号页恢复打断。
        tutorial_activity = android.context['config'].get('pairing', {}).get('tutorial_activity', '')
        # 设备管理页（MyDevicesActivity）同样属于已登录状态：设备切换配对用例
        # （H-DM_033/034/035）会自己从这里 Add Device 进入配对流程，前置若把它
        # 拉去账号页，auth.home() 会等不到账号页控件而超时。
        current_activity = android.driver.current_activity or ''
        return (discovery_panel(android) is not None
                or bool(tutorial_activity and current_activity.endswith(tutorial_activity))
                or current_activity.endswith('MyDevicesActivity')
                or any(android.find(key) for key in (
                    'pair.add', 'pair.home_title', 'pair.tutorial_begin',
                    'pair.tutorial_title', 'pair.skip', 'pair.models_title',
                    'pair.prepare_title', 'pair.searching', 'pair.results')))

    if self_managed_state():
        android.log('login-precondition', '已处于配对/引导/首页，保留用例自管状态')
        return

    if auth.has('tv_login_by_email'):
        android.log('login-precondition', '检测到登录入口，统一恢复测试账号（不改绑定状态）')
        auth.login_for_pairing()
    else:
        # 桌面或未知二级页：由 AuthPage.home 负责把 APP 拉回账号页并完成登录。
        android.log('login-precondition', '账号状态未知，经账号页确认后恢复登录')
        auth.home()
        if auth.el('hint').text != auth.email:
            if os.environ.get('GLASSES_ALLOW_ANY_ACCOUNT') != '1':
                raise TestBlocked(f'当前账号不是指定测试账号：{auth.el("hint").text}；不自动切换账号。')
            android.log('login-precondition',
                        '账号与配置不一致，按 GLASSES_ALLOW_ANY_ACCOUNT 放行：' + auth.el('hint').text)

    android.wait(lambda: self_managed_state() or auth.all('tabIcon') or auth.has('tv_login_by_email'),
                 '登录完成后回到主流程', 20)
    if auth.has('tv_login_by_email'):
        raise TestBlocked('统一登录前置执行后仍停留在登录页。')

    # auth.home() 可能把页面停在“我的”；回到首页入口即可，后续绑定仍由用例自己完成。
    if not self_managed_state():
        tabs = auth.all('tabIcon')
        if tabs:
            tabs[0].click()
            android.wait(lambda: self_managed_state() or bool(auth.all('tabIcon')),
                         '从账号页回到首页入口', 12)
    android.capture('login-precondition-ready')
    android.log('login-precondition-ready', '测试账号已登录，绑定与引导状态未改动')


def _importing_titles(gallery):
    return [e.text.strip() for e in gallery.all('status_title_tv')
            if 'importing' in e.text.strip().lower()]


def _recover_stuck_import(android, gallery, why):
    """APP 的媒体传输会卡在 Importing x/y 且不再前进：自身不超时、不报错。

    2026-12-09 夜间轮次实测：卡在 1/2 三十分钟以上，App 一直显示 Importing，
    没有可点的 Retry，logcat 也不再打 singleFileProgress。重启 APP 能清掉僵死
    任务（当场验证有效），这里给一次恢复机会，避免一条卡死把后续十几条拖成
    BLOCKED。返回是否已恢复到空闲首页。
    """
    android.capture('import-idle-stuck')
    # 僵死导入是 APP 缺陷：即使靠重启恢复继续，也要落到 bug 清单，不能被静默抹掉。
    titles = [e.text.strip() for e in gallery.all('status_title_tv')]
    progress = [e.text.strip() for e in gallery.all('status_progress_tv')]
    try:
        import json
        from pathlib import Path
        entry = {
            'time': time.strftime('%Y-%m-%d %H:%M:%S'),
            'case': '(前置)遗留导入僵死',
            'expected': '媒体导入应完成，或给出失败态与可重试入口',
            'actual': '首页停在 %s，进度 %s，无 Retry、APP 未超时（%s）'
                      % (' | '.join(titles) or '无标题', ' | '.join(progress) or '无进度', why),
            'note': '前置重启 APP 清理后继续；该缺陷不计入当前用例',
        }
        path = Path('runs/bugs.jsonl')
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + '\n')
        android.log('import-stall-bug', entry)
    except Exception as exc:
        android.log('import-stall-bug-failed', str(exc).splitlines()[0][:120])
    android.log('import-idle-restart', why)
    try:
        android.restart()
    except Exception as exc:
        android.log('import-idle-restart-failed', str(exc).splitlines()[0][:120])
        return False
    gallery.open_home()
    return not _importing_titles(gallery)


def ensure_import_idle(android):
    """业务用例前置：确认首页没有 Importing 进度且待导入通知归零。

    上一条用例若在导入中途被中断，首页会遗留 ``Importing x/y`` 进度或待导入
    通知；后续用例（尤其是设置时长弹窗）会被导入卡片遮挡而级联失败。这里在
    每条业务用例开始前：先等待遗留导入结束，仍有待导入媒资则先导入清空，
    最后确认首页干净。清不掉时抛 TestBlocked（记为 BLOCKED，而非级联 FAIL）。

    等待上限按用例超时动态缩放，最多占用用例预算的一定比例，避免前置把短
    用例（如 120 秒的 Cam_000）整体拖超时。
    """
    from .errors import TestBlocked, WaitTimeout
    from .gallery import GalleryPage

    wait, recheck, clear_timeout = _import_budget()
    android.log('import-idle-budget', {'wait': wait, 'recheck': recheck, 'clear': clear_timeout})
    gallery = GalleryPage(android)
    # open_home 内部已恢复登录/绑定并返回首页，无需再单独调用 HomeDevicePage.home。
    gallery.open_home()

    titles = _importing_titles(gallery)
    if titles:
        android.log('import-idle-wait', '首页存在遗留导入进度：' + ' | '.join(titles))
        try:
            android.wait(lambda: not _importing_titles(gallery),
                         '前置：等待遗留导入完成', wait, handle_popups=False)
        except WaitTimeout:
            # 导入长时间不结束（上一用例遗留的僵死任务）：先重启 APP 清一次；
            # 仍卡住才判阻塞，避免一条僵死导入把后续十几条用例全拖成 BLOCKED。
            android.capture('import-idle-timeout')
            if not _recover_stuck_import(android, gallery, '遗留导入超过 %s 秒未完成' % wait):
                titles = _importing_titles(gallery)
                raise TestBlocked('首页遗留导入在 ' + str(wait) + ' 秒内未完成，重启 APP 后仍在导入：'
                                  + ' | '.join(titles))

    # 导入进度结束后复查一次页面（导入完成会重绘通知卡片）。
    gallery.open_home()
    remaining = _importing_titles(gallery)
    if remaining:
        try:
            android.wait(lambda: not _importing_titles(gallery),
                         '前置：复查遗留导入完成', recheck, handle_popups=False)
        except WaitTimeout:
            android.capture('import-idle-recheck-timeout')
            raise TestBlocked('复查时首页导入仍未结束：' + ' | '.join(_importing_titles(gallery)))

    count = gallery.pending_count_or_zero('home')
    if count:
        android.log('import-idle-clear', f'前置先行导入清空 {count} 条遗留待导入媒资')
        try:
            gallery.import_from('home', timeout=clear_timeout)
        except Exception as exc:
            android.capture('import-idle-clear-failed')
            if not _recover_stuck_import(android, gallery, '前置清空导入失败：' + str(exc).splitlines()[0]):
                raise TestBlocked('前置导入清空遗留媒资失败：' + str(exc).splitlines()[0]) from None
            # 重启后僵死任务已清掉，剩余待导入媒资再导一次；仍失败才算阻塞。
            if gallery.pending_count_or_zero('home'):
                try:
                    gallery.import_from('home', timeout=clear_timeout)
                except Exception as retry_exc:
                    android.capture('import-idle-clear-retry-failed')
                    raise TestBlocked('重启 APP 后重新导入仍失败：'
                                      + str(retry_exc).splitlines()[0]) from None
        count = gallery.pending_count_or_zero('home')
        if count:
            raise TestBlocked(f'前置导入后首页仍有 {count} 条待导入媒资，未达到归零。')
    android.log('import-idle-ready', '首页无 Importing 进度、待导入通知归零')
