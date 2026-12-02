"""G 系列配对页面；仅由真实断言决定用例结果。"""
import re
import time
from .errors import TestBlocked, WaitTimeout


class BindingReturnedToModels(AssertionError):
    pass


def discovery_panel(android):
    config = android.context['config']
    # Frame 的 G1/G3/G6 共用"附近设备"入口，Add Device 直接打开卡片弹窗，
    # 没有独立的型号列表步骤；与参考框架的 G5/G7 走同一路径。
    if config.get('product') != 'Frame' and config.get('model') not in {'G5', 'G7'}:
        return None
    panels = [item for item in android.driver.find_elements('id', config['package'] + ':id/discovery_panel')
              if item.is_displayed()]
    return panels[0] if len(panels) == 1 else None


class PairingPage:
    def __init__(self, android):
        self.a = android
        self.options = android.context['config']['pairing']
        self._binding_failed_seen = False
        self.require_model_list = False
        self.clear_bound_model = False

    def _swipe_models(self, upward):
        try:
            size = self.a.driver.get_window_size()
            x = int(size['width'] * .50)
            start, end = (.28, .78) if upward else (.78, .28)
            self.a.driver.swipe(x, int(size['height'] * start), x,
                                int(size['height'] * end), 500)
        except (KeyError, TypeError):
            self.a.driver.execute_script('mobile: scrollGesture',
                                         {'direction': 'up' if upward else 'down', 'percent': .75})
        time.sleep(.3)

    def _model_names(self):
        """Read the complete model list, including items outside the viewport."""
        names = set()
        # Android retains the previous scroll offset when revisiting this page.
        self._scroll_models_top()
        for _ in range(self.options.get('max_scrolls', 12) + 1):
            visible = tuple(e.text for e in self.a.driver.find_elements(
                'id', self.options['model_label_id']) if e.is_displayed())
            names.update(visible)
            self._swipe_models(False)
            after = tuple(e.text for e in self.a.driver.find_elements(
                'id', self.options['model_label_id']) if e.is_displayed())
            if after == visible:
                break
        return names

    def _scroll_models_top(self):
        for _ in range(self.options.get('max_scrolls', 12)):
            before = tuple(e.text for e in self.a.driver.find_elements(
                'id', self.options['model_label_id']) if e.is_displayed())
            self._swipe_models(True)
            after = tuple(e.text for e in self.a.driver.find_elements(
                'id', self.options['model_label_id']) if e.is_displayed())
            if after == before:
                break

    def enable_g_series_models(self, *, open_models=None, close_models=None):
        """按新版 UI 的隐藏入口启用 G1/G3/G6 型号。"""
        a = self.a
        package = a.context['config']['package']
        # 隐藏入口是开关；先检查，避免下一条配对用例把已显示的型号再次隐藏。
        def close_empty_models():
            a.driver.press_keycode(4)
            a.wait(lambda: a.find('pair.add'), '从型号页返回 Add Device 首页', 12)

        open_models = open_models or self.open_model_list
        close_models = close_models or close_empty_models
        open_models()
        names = self._model_names()
        close_models()
        if {'DPVR G1', 'DPVR G3', 'DPVR G6'} <= names:
            a.log('enable-g-series-models', 'already visible')
            return
        for attempt in range(1, 4):
            tabs = [e for e in a.driver.find_elements('id', package + ':id/tabIcon') if e.is_displayed()]
            if len(tabs) < 3:
                raise TestBlocked('无法返回含“我的”入口的首页，不能启用 G 系列隐藏型号。')
            tabs[-1].click()
            a.element('my.about', 12).click()
            # APP 首击只初始化计时器；后续 10 次、且相邻不足一秒才会切换 G 系列。
            button = a.wait(lambda: next((e for e in a.driver.find_elements('id', package + ':id/tv_version')
                                          if e.is_displayed() and e.text in ('DPVR Frames', 'DPVRFrames')), None),
                            'DPVR Frames 版本入口', 10)
            for _ in range(11):
                button.click()
                time.sleep(.15)
            a.driver.press_keycode(4)
            a.wait(lambda: [e for e in a.driver.find_elements('id', package + ':id/tabIcon') if e.is_displayed()],
                   '从 About App 返回我的页面', 12)
            tabs = [e for e in a.driver.find_elements('id', package + ':id/tabIcon') if e.is_displayed()]
            tabs[0].click()
            open_models()
            names = self._model_names()
            a.log('enable-g-series-models', {'attempt': attempt, 'visible': sorted(names)})
            close_models()
            if {'DPVR G1', 'DPVR G3', 'DPVR G6'} <= names:
                return
        raise TestBlocked('连续 3 次开启隐藏型号后仍未显示 DPVR G1/G3/G6；最后可选：' +
                          ('、'.join(sorted(names)) if names else '无'))

    def disable_g_series_models(self, *, open_models=None, close_models=None):
        """关闭隐藏型号开关，让 Add Device 回到附近设备轮播入口。"""
        a = self.a
        package = a.context['config']['package']
        g_labels = {'DPVR G1', 'DPVR G3', 'DPVR G6'}

        def close_empty_models():
            a.driver.press_keycode(4)
            a.wait(lambda: a.find('pair.add'), '从型号页返回 Add Device 首页', 12)

        open_models = open_models or self.open_model_list
        close_models = close_models or close_empty_models
        open_models()
        names = self._model_names()
        close_models()
        if not (names & g_labels):
            a.log('disable-g-series-models', 'already hidden')
            return
        for attempt in range(1, 4):
            tabs = [e for e in a.driver.find_elements('id', package + ':id/tabIcon') if e.is_displayed()]
            if len(tabs) < 3:
                raise TestBlocked('无法返回含“我的”入口的首页，不能关闭 G 系列隐藏型号。')
            tabs[-1].click()
            a.element('my.about', 12).click()
            button = a.wait(lambda: next((e for e in a.driver.find_elements('id', package + ':id/tv_version')
                                          if e.is_displayed() and e.text in ('DPVR Frames', 'DPVRFrames')), None),
                            'DPVR Frames 版本入口', 10)
            for _ in range(11):
                button.click()
                time.sleep(.15)
            a.driver.press_keycode(4)
            a.wait(lambda: [e for e in a.driver.find_elements('id', package + ':id/tabIcon') if e.is_displayed()],
                   '从 About App 返回我的页面', 12)
            tabs = [e for e in a.driver.find_elements('id', package + ':id/tabIcon') if e.is_displayed()]
            tabs[0].click()
            open_models()
            names = self._model_names()
            a.log('disable-g-series-models', {'attempt': attempt, 'visible': sorted(names)})
            close_models()
            if not (names & g_labels):
                return
        raise TestBlocked('连续 3 次关闭隐藏型号后仍显示 G1/G3/G6；最后可选：' +
                          ('、'.join(sorted(names)) if names else '无'))

    def open_model_list(self):
        """G7 与 G1/G3/G6 共用 Add Device 的登录前置。"""
        a = self.a
        package = a.context['config']['package']
        self.ensure_english_from_home()
        a.click('pair.add')
        destination = a.wait(lambda: 'discovery' if discovery_panel(a) is not None else
                             ('models' if a.find('pair.models_title') else
                             ('login' if any(e.is_displayed() for e in a.driver.find_elements(
                                 'id', package + ':id/tv_login_by_email')) else None)),
                             '型号列表或登录入口', 12)
        if destination == 'discovery':
            return
        if destination == 'login':
            from .auth import AuthPage
            AuthPage(a).login_for_pairing()

            def return_from_login():
                if discovery_panel(a) is not None or a.find('pair.models_title'):
                    return 'pairing'
                if a.find('pair.add'):
                    return 'home'
                tabs = [e for e in a.driver.find_elements('id', package + ':id/tabIcon')
                        if e.is_displayed()]
                if tabs:
                    tabs[0].click()
                    return 'home'
                return None

            # 登录和首次授权会重绘导航。把定位和点击放在同一个等待里，
            # 元素失效时由 Android.wait 重新读取页面。
            if a.wait(return_from_login, '登录后恢复首页或配对页', 12) == 'pairing':
                return
            destination = a.wait(lambda: 'pairing' if discovery_panel(a) is not None or a.find('pair.models_title')
                                 else 'add' if a.find('pair.add') else 'bound' if a.find('pair.home_title') else None,
                                 '登录后返回 Add Device 或已绑定首页', 12)
            if destination == 'pairing':
                return
            if destination == 'bound':
                # 登录账号可能恢复云端已绑定设备；本用例需要从空设备页重新配对。
                from .home_device import HomeDevicePage
                HomeDevicePage(a).unbind()
                a.wait(lambda: a.find('pair.add'), '登录后返回 Add Device 首页', 12)
            a.click('pair.add')
        if a.context['config'].get('model') == 'G7':
            a.wait(lambda: discovery_panel(a) is not None or a.find('pair.models_title'),
                   '附近设备卡片或型号列表', 12)
        else:
            a.element('pair.models_title', 12)

    def ensure_english_from_home(self):
        """新手机随系统语言显示中文时，先通过 APP 设置切到英文。"""
        a = self.a
        package = a.context['config']['package']
        source = a.driver.page_source
        if not isinstance(source, str) or '添加设备' not in source:
            return
        tabs = [e for e in a.driver.find_elements('id', package + ':id/tabIcon') if e.is_displayed()]
        if len(tabs) < 3:
            return
        tabs[-1].click()
        titles = [e for e in a.driver.find_elements('id', package + ':id/title') if e.is_displayed()]
        if any(e.text == '我的账户' for e in titles):
            about = next((e for e in titles if e.text == '关于App'), None)
            if not about:
                raise TestBlocked('APP 为中文，但未找到“关于App”语言设置入口。')
            about.click()
            language = a.wait(lambda: next((e for e in a.driver.find_elements('xpath',
                f'//*[@resource-id="{package}:id/language" or '
                f'(@package="{package}" and @text="语言")]') if e.is_displayed()), None),
                '关于App中的语言入口', 12)
            language.click()
            english = a.wait(lambda: next((e for e in a.driver.find_elements('xpath',
                f'//*[@package="{package}" and @text="English"]') if e.is_displayed()), None),
                'English 语言选项', 12)
            english.click()
            a.log('app-language', 'English selected')
            for _ in range(3):
                tabs = [e for e in a.driver.find_elements('id', package + ':id/tabIcon') if e.is_displayed()]
                if tabs:
                    break
                a.driver.press_keycode(4)
            tabs = a.wait(lambda: [e for e in a.driver.find_elements(
                'id', package + ':id/tabIcon') if e.is_displayed()], '语言切换后首页导航', 15)
            tabs[-1].click()
            a.wait(lambda: next((e for e in a.driver.find_elements('id', package + ':id/title')
                                 if e.is_displayed() and e.text == 'Account'), None),
                   'APP 已切换英文', 12)
        tabs = [e for e in a.driver.find_elements('id', package + ':id/tabIcon') if e.is_displayed()]
        tabs[0].click()
        a.wait(lambda: a.find('pair.add'), '语言校正后返回 Add Device 首页', 12)

    def select_model(self, label, retry=True):
        a = self.a
        a.element('pair.models_title')
        # Always search from the top; the view can reopen at its previous offset.
        self._scroll_models_top()
        labels = {label, label.removeprefix('DPVR ')}
        seen = set()
        for attempt in range(self.options['max_scrolls'] + 1):
            # 每次滚动后重新定位，列表增加型号不会改变选择逻辑。
            elements = a.driver.find_elements('id', self.options['model_label_id'])
            visible = [e for e in elements if e.is_displayed()]
            matches = [e for e in visible if e.text in labels]
            if len(matches) > 1:
                raise AssertionError('型号名称重复：' + label)
            if matches:
                selected = matches[0].text
                matches[0].click()
                a.log('select-model', selected)
                return
            signature = tuple(e.text for e in visible)
            if signature in seen:
                break
            seen.add(signature)
            if attempt == self.options['max_scrolls']:
                break
            try:
                size = a.driver.get_window_size()
                # 1.2.38 的型号页由 rvDeviceList 承载，旧版 scrollContent 已不存在；
                # 使用真实触点滑动可兼容两版页面。
                a.driver.swipe(int(size['width'] * .50), int(size['height'] * .78),
                               int(size['width'] * .50), int(size['height'] * .28), 500)
            except (KeyError, TypeError):
                # 保留无真实窗口的测试驱动兼容性。
                a.driver.execute_script('mobile: scrollGesture', {'direction': 'down', 'percent': .75})
            time.sleep(.3)
        a.capture('model-not-found')
        available = sorted({e.text for e in a.driver.find_elements('id', self.options['model_label_id'])
                            if e.is_displayed() and e.text})
        g_labels = {'DPVR G1', 'DPVR G3', 'DPVR G6', 'G1', 'G3', 'G6'}
        if retry and labels & g_labels:
            a.log('model-missing', {'target': label, 'available': available})
            a.driver.press_keycode(4)
            a.wait(lambda: a.find('pair.add'), '从型号页返回 Add Device 首页', 12)
            a.click('pair.add')
            return self.select_model(label, retry=False)
        raise TestBlocked('当前 APP 型号列表未提供 ' + ' / '.join(sorted(labels)) + '；实际可选：' +
                          ('、'.join(available) if available else '无'))

    def prepare_add_device(self):
        a = self.a
        a.ensure_foreground()
        # APP 可能保留在上一条的搜索弹窗、相册等二级页；先回到可识别入口。
        for _ in range(4):
            if a.find('pair.add') or a.find('pair.home_title') or a.find('pair.tutorial_title'):
                break
            tabs = [e for e in a.driver.find_elements('id',
                    a.context['config']['package'] + ':id/tabIcon') if e.is_displayed()]
            if tabs:
                tabs[0].click()
                time.sleep(.3)
                continue
            a.driver.press_keycode(4)
            time.sleep(.3)
        if not (a.find('pair.add') or a.find('pair.home_title') or a.find('pair.tutorial_title')):
            from .home_device import HomeDevicePage
            HomeDevicePage(a).home()
        try:
            a.wait(lambda: a.find('pair.add') or a.find('pair.home_title') or a.find('pair.tutorial_title'),
                   'APP 启动后识别配对前提页面', 20)
        except WaitTimeout as exc:
            raise TestBlocked('APP 已打开，但未找到未绑定首页入口。当前页面：' +
                              a.driver.current_activity + '；请检查登录状态、页面或遮挡弹窗。') from exc
        if not a.find('pair.add'):
            # 配对用例必须能够独立运行。已绑定不是外部阻塞条件，先走 APP 的
            # 正常解绑流程，再重新识别 Add Device 首页。
            from .home_device import HomeDevicePage
            page = HomeDevicePage(a)
            if self.clear_bound_model:
                remaining = True
                removed = set()
                while remaining:
                    page.home(require_target=False)
                    names = page._bound_names()
                    if len(names) != 1 or names[0] in removed or not re.fullmatch(
                            a.context['config']['name_pattern'], names[0], re.I):
                        model = a.context['config']['model']
                        raise TestBlocked(f'配对前无法安全清理当前 {model} 绑定：首页显示 {names}。')
                    removed.add(names[0])
                    remaining = page.unbind(require_empty=False, allow_discovery=True)
            elif a.context['config'].get('model') == 'G5':
                page.unbind(allow_discovery=True)
            else:
                page.unbind()
            a.wait(lambda: discovery_panel(a) is not None or a.find('pair.add'), '自动解绑后显示添加设备入口', 20)
            # APP 在刚解绑后立即重绑会显示“Please wait a minute and retry”。
            a.log('pair-cooldown', '解绑后等待 60 秒再搜索')
            time.sleep(60)
            a.ensure_foreground()
            a.wait(lambda: discovery_panel(a) is not None or a.find('pair.add'), '解绑等待后恢复添加设备入口', 20)
        a.capture('unbound-home')

    def prepare_model_search(self):
        a = self.a
        if discovery_panel(a) is None and not (self.require_model_list and a.find('pair.models_title')):
            self.prepare_add_device()
            if discovery_panel(a) is None:
                self.open_model_list()
        if discovery_panel(a) is not None:
            if not self.require_model_list:
                return
            self.cancel_discovery()
            if not a.find('pair.models_title'):
                self.open_model_list()
            if discovery_panel(a) is not None:
                a.capture('expected-model-list-got-discovery')
                raise AssertionError('取消附近设备后再次点击 Add Device，APP 仍打开附近设备，未显示型号选择页。')
        self.select_model(self.options['model_label'], retry=False)
        a.element('pair.prepare_title')
        a.capture('pairing-ready')

    def prepare_search(self):
        a = self.a
        self.prepare_model_search()
        if discovery_panel(a) is not None:
            a.capture('search-started')
            return
        a.click('pair.next')
        a.wait(lambda:a.find('pair.searching') or a.find('pair.results'), '搜索弹窗', 12)
        a.capture('search-started')

    def bind(self):
        a = self.a
        if discovery_panel(a) is not None:
            return self.bind_discovered()
        name = a.context['glasses_name']
        pairing_prompts_before = a.popups.pairing_accepted
        last_scroll = 0.0
        scroll_count = 0
        def target():
            nonlocal last_scroll, scroll_count
            found = [e for e in a.driver.find_elements('id', self.options['device_name_id'])
                     if e.is_displayed() and e.text == name]
            if len(found) > 1:
                raise TestBlocked('搜索到多个同名设备，无法唯一确认本轮眼镜。')
            if found:
                return found[0]
            if scroll_count < 6 and time.monotonic() - last_scroll >= 2:
                lists = [e for e in a.driver.find_elements('id', a.context['config']['package'] + ':id/recycler_devices')
                         if e.is_displayed()]
                if len(lists) == 1:
                    rect = lists[0].rect
                    x = int(rect['x'] + rect['width'] / 2)
                    a.driver.swipe(x, int(rect['y'] + rect['height'] * .8),
                                   x, int(rect['y'] + rect['height'] * .25), 450)
                    scroll_count += 1
                    last_scroll = time.monotonic()
                    a.log('pair-search-scroll', {'target': name, 'count': scroll_count})
            return None
        try:
            device = a.wait(target, '搜索目标眼镜 ' + name, self.options['search_timeout'])
        except WaitTimeout:
            retry = [e for e in a.driver.find_elements('xpath', "//*[@text='Retry']")
                     if e.is_displayed() and e.is_enabled()]
            source = a.driver.page_source
            if len(retry) != 1 or "Couldn't find" not in source:
                raise
            a.log('pair-search-retry', name)
            retry[0].click()
            scroll_count = 0
            last_scroll = 0.0
            try:
                device = a.wait(target, '重搜目标眼镜 ' + name, self.options['search_timeout'])
            except WaitTimeout as exc:
                raise TestBlocked(f'APP 连续两次搜索不到目标眼镜 {name}；请确认眼镜仍处于可被发现状态。') from exc
        a.capture('target-found')
        a.popups.pairing_active = True
        try:
            # 截图可能引起列表刷新，点击前再次通过名称定位。
            a.wait(target, '重新定位目标眼镜', 5).click()
            a.log('bind', name)
            try:
                self.finish_binding(pairing_prompts_before)
            except AssertionError:
                if not a.find('pair.binding_failed'):
                    raise
                self._binding_failed_seen = True
                message = [e.text for e in a.driver.find_elements('id',
                    a.context['config']['package'] + ':id/tv_message') if e.is_displayed()]
                buttons = [e for e in a.driver.find_elements('id',
                    a.context['config']['package'] + ':id/btn_primary') if e.is_displayed()]
                retry = [e for e in buttons if e.text == 'Retry']
                if len(retry) != 1:
                    if len(buttons) == 1 and buttons[0].text == 'OK':
                        buttons[0].click()
                    raise AssertionError('APP 绑定失败：' +
                                         ('；'.join(message) if message else '未提供具体原因'))
                # 仅对实际显示 Retry 的弹窗按 APP 提示等待一分钟后重试。
                a.log('pair-retry', 'Binding Failed 后等待 70 秒')
                time.sleep(70)
                retry[0].click()
                next_step = a.wait(lambda: target() or self.on_tutorial() or self.on_target_home(),
                                   '重试后搜索或绑定目标眼镜 ' + name, self.options['search_timeout'])
                if next_step is not True:
                    next_step.click()
                self.finish_binding(pairing_prompts_before)
            a.log('bluetooth-prompt-count', a.popups.pairing_accepted)
        finally:
            a.popups.pairing_active = False

    def center_discovered(self, name, *, alternate=False):
        a = self.a
        package = a.context['config']['package']
        moves = 0
        last_move = 0.0

        def centered_target():
            nonlocal moves, last_move
            panel = discovery_panel(a)
            if panel is None:
                return None
            carousel = panel.find_elements('id', package + ':id/device_carousel')
            names = [item for item in panel.find_elements('id', package + ':id/device_name')
                     if item.is_displayed() and item.text and (item.text != name if alternate else item.text == name)]
            if not alternate and len(names) > 1:
                raise TestBlocked(f'附近设备列表中有多台同名眼镜：{name}。')
            if len(carousel) != 1:
                return None
            rect = carousel[0].rect
            center = rect['x'] + rect['width'] / 2
            if names:
                offsets = [position['x'] + position['width'] / 2 - center
                           for position in (item.rect for item in names)]
                offset = min(offsets, key=abs)
                if abs(offset) < rect['width'] * .12:
                    return panel
            if moves < 10 and time.monotonic() - last_move >= 1:
                leftward = offset > 0 if names else moves < 5
                left = int(rect['x'] + rect['width'] * .20)
                right = int(rect['x'] + rect['width'] * .80)
                y = int(rect['y'] + rect['height'] * .45)
                a.driver.swipe(right if leftward else left, y, left if leftward else right, y, 420)
                moves += 1
                last_move = time.monotonic()
                a.log('pair-discovery-swipe', {'direction': 'left' if leftward else 'right', 'target': name})
            return None

        label = f'搜索 {name} 以外的附近眼镜' if alternate else '搜索目标眼镜 ' + name
        return a.wait(centered_target, label, self.options['search_timeout'])

    def bind_discovered(self, before_pair=None):
        a = self.a
        name = a.context['glasses_name']
        self.center_discovered(name)
        a.capture('target-found')
        panel = self.center_discovered(name)
        if before_pair:
            before_pair(panel)
            self.center_discovered(name)
        button = self.discovery_action('pair', 'Pair')
        prompts_before = a.popups.pairing_accepted
        a.popups.pairing_active = True
        try:
            button.click()
            a.log('bind', name)
            self.finish_binding(prompts_before)
        finally:
            a.popups.pairing_active = False

    def discovery_action(self, resource, label):
        panel = discovery_panel(self.a)
        assert panel is not None, '当前未显示附近设备弹窗。'
        package = self.a.context['config']['package']
        buttons = [item for item in panel.find_elements('id', package + ':id/' + resource)
                   if item.is_displayed() and item.is_enabled() and item.text == label]
        assert len(buttons) == 1, f'附近设备弹窗未显示唯一可用的 {label}。'
        return buttons[0]

    def cancel_discovery(self):
        self.discovery_action('cancel', 'Cancel').click()
        self.a.wait(lambda: discovery_panel(self.a) is None, '附近设备弹窗消失', 15)


    def finish_binding(self, pairing_prompts_before=0):
        a = self.a
        def binding_result():
            if a.find('pair.binding_failed'):
                a.capture('binding-failed')
                raise AssertionError('APP 提示 Binding Failed。')
            return self.on_tutorial() or (self.options.get('skip_tutorial') and self.on_target_home())
        a.wait(binding_result,
               '绑定后进入使用引导或所选跳过路径的首页', self.options['bind_timeout'])
        a.capture('binding-page-observed')
        if self.options.get('skip_tutorial') and self.on_tutorial():
            # 旧版 APP 可能先显示引导页，数秒后才弹 Android 蓝牙配对框。
            # 先处理配对框，再点 Skip，避免确认框打断跳过流程并退回型号页。
            started = time.monotonic()
            grace = self.options['optional_observation_seconds']
            def pairing_settled():
                if a.find('pair.models_title'):
                    raise BindingReturnedToModels('蓝牙配对确认期间返回型号选择页，目标眼镜绑定未完成。')
                return (a.popups.pairing_accepted > pairing_prompts_before
                        or time.monotonic() - started >= grace)
            a.wait(pairing_settled, '引导页蓝牙配对确认或等待已配对设备', grace + 1)
            a.click('pair.skip')
            a.element('pair.skip_title')
            a.click('pair.skip_confirm')
            # On some G7 builds the first confirmation tap leaves the dialog
            # visible. Confirm its actual dismissal before waiting for Home.
            for _ in range(2):
                if not a.find('pair.skip_title'):
                    break
                a.click('pair.skip_confirm')
            if a.find('pair.skip_title'):
                raise AssertionError('跳过引导确认框仍未关闭，无法确认绑定完成。')
            def bound_home():
                if a.find('pair.models_title'):
                    raise BindingReturnedToModels('跳过引导后返回型号选择页，目标眼镜绑定未完成。')
                return self.on_target_home()
            a.wait(bound_home, '跳过引导后显示目标眼镜首页', 15)
        self.observe_late_pairing()
        a.capture('binding-success')

    def on_tutorial(self):
        a = self.a
        return (a.driver.current_activity == self.options['tutorial_activity']
                and a.find('pair.tutorial_title') and a.find('pair.tutorial_begin'))

    def on_target_home(self):
        a = self.a
        if a.driver.current_activity != self.options['home_activity'] or not a.find('pair.home_title'):
            return False
        if a.context['config'].get('model') in {'G5', 'G7'}:
            from .home_device import HomeDevicePage
            return HomeDevicePage(a)._bound_names().count(a.context['glasses_name']) == 1
        if a.context['config'].get('product') == 'Frame':
            # Frame 首页眼镜名用 devices_title（即 pair.home_title），
            # 不是搜索结果页的 tv_device_name；用后者会永远匹配不到。
            title = a.find('pair.home_title')
            return title is not None and title.text == a.context['glasses_name']
        matches = [e for e in a.driver.find_elements('id', self.options['device_name_id'])
                   if e.is_displayed() and e.text == a.context['glasses_name']]
        return len(matches) == 1

    def observe_late_pairing(self):
        a = self.a
        started = time.monotonic()
        required = self.options.get('require_pairing_prompt', True)
        late_tutorial_skipped = False
        a.log('observe-late-pairing', {'required': required, 'timeout': self.options['late_popup_timeout']})
        def complete():
            nonlocal late_tutorial_skipped
            if self.options.get('skip_tutorial') and self.on_tutorial():
                # 系统蓝牙确认可能让 APP 重新显示引导；按本轮配置再次跳过。
                if not late_tutorial_skipped:
                    a.click('pair.skip')
                    a.element('pair.skip_title')
                    a.click('pair.skip_confirm')
                    late_tutorial_skipped = True
                    a.log('skip-late-tutorial', 'after-bluetooth-pairing')
                return False
            on_tutorial = self.on_target_home() if self.options.get('skip_tutorial') else self.on_tutorial()
            elapsed = time.monotonic() - started
            if a.popups.pairing_accepted:
                return on_tutorial and elapsed >= 5
            # Android 对已经配对的设备不会再次弹系统确认框；目标页面稳定即可完成。
            return on_tutorial and elapsed >= self.options['optional_observation_seconds']
        a.wait(complete, '确认延迟蓝牙配对弹窗并到达本轮指定页面', self.options['late_popup_timeout'])

    def run(self):
        self.prepare_search()
        try:
            self.bind()
        except (AssertionError, WaitTimeout):
            if not self._binding_failed_seen:
                raise
            # APP 已明确返回 Binding Failed，单纯等待后重试仍可能沿用
            # 手机端残留的 BLE 会话；仅此时重置手机蓝牙并重启 APP，再搜索一次。
            from .devices import Adb
            phone = self.a.context['phone']
            adb = Adb()
            self.a.log('pair-recovery', 'Binding Failed 后重置手机蓝牙与 APP，再搜索目标眼镜')
            try:
                adb.shell(phone, 'cmd', 'bluetooth_manager', 'disable')
                time.sleep(3)
            finally:
                adb.shell(phone, 'cmd', 'bluetooth_manager', 'enable')
            time.sleep(3)
            self.a.restart()
            self._binding_failed_seen = False
            self.prepare_search()
            self.bind()
