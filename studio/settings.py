"""AI、拍摄及系统设置的最小公共页面动作。"""
import time
from .errors import TestBlocked, WaitTimeout
from .home_device import HomeDevicePage
from io import BytesIO


class SettingsPage:
    def __init__(self, android):
        self.a = android
        self.home = HomeDevicePage(android)
        self.package = self.home.package

    def ai(self):
        self.home.setting('DP AI')
        self.home.assert_page('DP AI Settings', 'Voice Type')

    def ai_from_history(self):
        """必须从 AI 对话记录页右上角设置进入，不能绕过入口直达设置页。"""
        self.home.home()
        # 当前版本以首页 DP AI 卡片承载对话记录，旧版本则显示 AI Conversation History。
        labels = ('AI Conversation History', 'AI Chat History', 'AI Conversation', 'AI Chat', 'DP AI')
        entries = [e for e in self.a.driver.find_elements('id', self.package + ':id/tv_grid_title')
                   if e.is_displayed() and e.text in labels]
        if not entries:
            raise TestBlocked('首页未找到 AI 对话记录入口。')
        if len(entries) != 1:
            raise AssertionError(f'AI 对话记录入口不唯一：{[e.text for e in entries]}。')
        entries[0].click()
        setting = self.a.wait(lambda: next((e for e in self.a.driver.find_elements('xpath',
            f"//*[@package='{self.package}' and (contains(@resource-id, 'setting') or @content-desc='Settings')]")
            if e.is_displayed() and e.is_enabled()), None), 'AI 对话记录页右上角设置按钮', 12)
        setting.click()
        self.home.assert_page('DP AI Settings', 'Voice Type')

    def capture(self):
        # Frame 把拍摄/通用设置平铺在同一页，没有单独的 Capture 子页。
        self.home.setting('Capture')
        self.home.text_any('Capture Settings', '拍摄设置')
        self.home.text_any('Photo Watermark', '照片水印')

    def system(self):
        self.home.setting('System Settings')
        if self.a.context['config'].get('product') == 'Frame':
            # Frame 的 Setting 页把 Capture/General 两分区平铺在同一页，
            # 标题为 'Setting'（不是 VisionRay 的 'System Settings'），
            # 因此不能用 assert_system_info() 找 'System Settings'。
            self.home.text_any('Setting', '设置')
            self.home.text_any('General Settings', '通用设置')
            self.a.capture('system-settings')
        else:
            self.home.assert_system_info()

    def one(self, resource):
        found = [e for e in self.a.driver.find_elements('id', self.package + ':id/' + resource) if e.is_displayed()]
        if len(found) != 1:
            raise AssertionError(f'{resource} 应唯一显示，实际 {len(found)} 项。')
        return found[0]

    def is_on(self, control):
        # 新版 Compose Switch 的 checkable/checked 恒为 false，以 selected 反映状态。
        if control.get_attribute('checked') == 'true' or control.get_attribute('selected') == 'true':
            return True
        # 当前 Capture 页面开关未暴露可访问状态，读取白色滑块位于控件左/右半边的位置。
        try:
            from PIL import Image
            image = Image.open(BytesIO(self.a.driver.get_screenshot_as_png())).convert('RGB')
            rect = control.rect
            middle = int(rect['x'] + rect['width'] / 2)
            y0, y1 = int(rect['y']), int(rect['y'] + rect['height'])
            pixels = image.load()
            left = right = 0
            for y in range(y0, y1, 2):
                for x in range(int(rect['x']), int(rect['x'] + rect['width']), 2):
                    red, green, blue = pixels[x, y]
                    if red > 225 and green > 225 and blue > 225:
                        if x < middle:
                            left += 1
                        else:
                            right += 1
            return right > left
        except Exception as error:
            raise TestBlocked('无法读取开关图形状态：' + str(error)) from error

    def on(self, resource):
        control = self.one(resource)
        if not self.is_on(control):
            control.click()
        self.a.assert_wait(lambda: self.switch_state(resource), True, resource + ' 开关状态', 8)

    def off(self, resource):
        control = self.one(resource)
        if self.is_on(control):
            control.click()
        self.a.assert_wait(lambda: self.switch_state(resource), False, resource + ' 开关状态', 8)

    def switch_state(self, resource):
        found = [e for e in self.a.driver.find_elements('id', self.package + ':id/' + resource)
                 if e.is_displayed()]
        if len(found) > 1:
            raise AssertionError(f'{resource} 匹配不唯一。')
        return self.is_on(found[0]) if found else None

    def toggle_round_trip(self, resource):
        control = self.one(resource)
        original = self.is_on(control)
        control.click()
        self.a.assert_wait(lambda: self.switch_state(resource), not original,
                           resource + ' 切换后开关状态', 8)
        self.one(resource).click()
        self.a.assert_wait(lambda: self.switch_state(resource), original,
                           resource + ' 恢复后开关状态', 8)

    def toggle_labeled(self, labels):
        """按设置文案定位开关，兼容不同版本的 wake-up 资源 ID。"""
        label = next((self.home.text(value, 3) for value in labels
                      if any(e.is_displayed() and e.text == value for e in self.a.driver.find_elements('xpath',
                          f"//*[@package='{self.package}' and @text]"))), None)
        if not label:
            raise TestBlocked('未找到设置项：' + ' / '.join(labels))
        # 新版 DP AI 暴露专用开关资源；优先读取滑块真实位置，不能用页面元素列表的
        # selected 变化判断，因为 Compose View 的 selected 始终为 false。
        direct = [e for e in self.a.driver.find_elements('id', self.package + ':id/voice_wakeup_switch')
                  if e.is_displayed()]
        if len(direct) == 1:
            control = direct[0]
            original = self.is_on(control)
            control.click()
            self.a.assert_wait(lambda: self.is_on(self.one('voice_wakeup_switch')), not original,
                               '语音唤醒切换后开关状态', 8)
            self.one('voice_wakeup_switch').click()
            self.a.assert_wait(lambda: self.is_on(self.one('voice_wakeup_switch')), original,
                               '语音唤醒恢复后开关状态', 8)
            return
        # 旧版 UiAutomator2 不能稳定从文本节点向上查找父节点；开关位于同一行右侧。
        rect = label.rect
        x, y = int(self.a.driver.get_window_size()['width'] * .88), int(rect['y'] + rect['height'] / 2)
        def states():
            controls = [e for e in self.a.driver.find_elements(
                'xpath', f"//*[@package='{self.package}' and @clickable='true' and @resource-id]") if e.is_displayed()]
            return [(e.get_attribute('resourceId'), e.get_attribute('selected')) for e in controls]
        before = states()
        self.a.driver.execute_script('mobile: clickGesture', {'x': x, 'y': y})
        self.a.assert_wait(lambda: states() != before, True, '语音唤醒开关切换结果', 8)
        self.a.driver.execute_script('mobile: clickGesture', {'x': x, 'y': y})

    def tutorial(self, title):
        item = self.home.text(title)
        rect = item.rect
        self.a.driver.execute_script('mobile: clickGesture', {'x': int(rect['x'] + rect['width'] / 2),
                                                               'y': int(rect['y'] + rect['height'] / 2)})
        self.a.wait(lambda: any(e.is_displayed() and e.text.strip()
                                for e in self.a.driver.find_elements('xpath', '//*[@text]')),
                    title + ' 教程内容', 12)
        self.a.driver.press_keycode(4)
        self.home.text('DP AI Settings', 12)

    def choose_voice(self, value):
        self.one('cl_speaker').click()
        choice = self.a.wait(lambda: next((e for e in self.a.driver.find_elements('xpath',
            f"//*[@package='{self.package}' and @text='{value}']") if e.is_displayed()), None), value, 10)
        choice.click()
        # 新版音色选择为独立确认弹窗；选择后必须确认，才会返回 AI 设置页。
        confirm = self.a.wait(lambda: next((e for e in self.a.driver.find_elements(
            'id', self.package + ':id/tv_confirm') if e.is_displayed() and e.is_enabled()), None),
            '确认音色选择', 8)
        confirm.click()
        self.a.assert_wait(lambda: self.one('tv_speaker').text, value, '音色选择结果', 10)

    def _visible_scrolled(self, resource):
        """滚动到控件进入视口后返回；Frame 的时长/系统项在 Setting 页滚动区底部。"""
        control = None
        for _ in range(9):
            found = [e for e in self.a.driver.find_elements('id', self.package + ':id/' + resource)
                     if e.is_displayed()]
            if len(found) == 1:
                control = found[0]
                break
            size = self.a.driver.get_window_size()
            self.a.driver.swipe(size['width'] // 2, int(size['height'] * .80),
                                size['width'] // 2, int(size['height'] * .30), 400)
            time.sleep(0.4)
        if control is None:
            raise AssertionError(f'{resource} 滚动后仍未进入视口。')
        return control

    def _duration_hint(self, resource):
        """读取该时长行容器内的 tv_hint，避免同页其它时长（video/recording）干扰。"""
        found = self.a.driver.find_elements('xpath',
            f"//*[@resource-id='{self.package}:id/{resource}']//*[@resource-id='{self.package}:id/tv_hint']")
        return found[0].text.strip() if found else None

    def current_duration(self, resource):
        """读取时长行当前显示的档位文案，例如 15S / 9Min。"""
        return self._duration_hint(resource)

    def _duration_options(self):
        return [e for e in self.a.driver.find_elements('id', self.package + ':id/tv_label')
                if e.is_displayed()]

    def _selected_duration(self):
        """弹窗内当前选中档位（以 selected 属性为准，不依赖行内 hint）。"""
        return next((e.text.strip() for e in self._duration_options()
                     if e.get_attribute('selected') == 'true'), None)

    def set_duration(self, resource, expected):
        control = self._visible_scrolled(resource)
        control.click()
        # 时长行的 hint 在新版 UI 可能折叠/被同页其它时长干扰，判当前值一律以
        # 弹窗内 selected 态为准：已选中目标则直接关闭弹窗，避免误点已选项导致弹窗不关。
        selected = self.a.wait(lambda: self._selected_duration() is not None,
                               resource + ' 时长弹窗', 10)
        if selected != expected:
            option = self.a.wait(lambda: next((e for e in self._duration_options()
                                               if e.text.strip() == expected), None), expected, 10)
            option.click()

        def applied():
            """选中生效判定。

            真机两种行为都有：有的版本点完保持弹窗、selected 属性可见；有的版本
            点完立即关闭弹窗，只能读时长行的 tv_hint。两者任一成立即算设置成功。
            """
            if self._selected_duration() == expected:
                return True
            return not self._duration_options() and self.current_duration(resource) == expected

        self.a.wait(applied, resource + ' 选中 ' + expected, 10)
        # 弹窗仍在时（点已选中项不会自动关）主动关闭后再返回。
        if self._duration_options():
            self.a.driver.back()
        self.a.wait(lambda: not self._duration_options(), resource + ' 时长弹窗关闭', 10)

    def confirm(self, resource, success):
        control = None
        for _ in range(7):
            found = [e for e in self.a.driver.find_elements('id', self.package + ':id/' + resource) if e.is_displayed()]
            if len(found) == 1:
                control = found[0]
                bounds = control.rect
                screen = self.a.driver.get_window_size()
                # 底部控件可能只露出一截，中心落在系统导航区时 click 不生效。
                if bounds['y'] + bounds['height'] / 2 < screen['height'] * .9:
                    break
            size = self.a.driver.get_window_size()
            self.a.driver.swipe(size['width'] // 2, int(size['height'] * .78),
                                size['width'] // 2, int(size['height'] * .30), 400)
        if not control:
            raise AssertionError(f'{resource} 未出现在系统设置页。')
        if control.rect['y'] + control.rect['height'] / 2 >= self.a.driver.get_window_size()['height'] * .9:
            raise AssertionError(f'{resource} 仍被底部导航区遮挡，停止点击。')
        self.a.log('settings-confirm-click', {'resource': resource, 'bounds': control.rect, 'count': 1})
        control.click()
        try:
            button = self.a.wait(lambda: next((e for e in self.a.driver.find_elements('xpath',
                "//*[@text='OK' or @text='Confirm']") if e.is_displayed() and e.is_enabled()), None), '确认按钮', 10)
        except WaitTimeout as exc:
            raise AssertionError(f'点击 {resource} 后 APP 未显示确认按钮；请核对系统设置页响应。') from exc
        button.click()
        if success:
            # Android Toast 属于系统窗口，不带 APP package；限定包名会漏掉真实成功提示。
            from xml.etree import ElementTree as ET
            self.a.wait(lambda: any(node.get('text') == success
                                    for node in ET.fromstring(self.a.driver.page_source).iter()),
                        success, 20, handle_popups=False)

    def factory_reset(self):
        self.confirm('factory_reset', 'Factory reset successful')
