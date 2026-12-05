"""眼镜调试页媒体命令。每次调用只点击一次，不自动重发。"""
import time
import math
import re
from .errors import TestBlocked
from .home_device import HomeDevicePage


class DurationSettingMissing(TestBlocked):
    pass


VIDEO_DURATION_OPTIONS = ('15S', '30S', '1Min', '3Min', '9Min', '12Min')


class BleMediaCommands:
    ACTIVITY = 'com.dpvr.android.settings.activity.BleKTClientActivity'
    CLICK_INTERVAL_SECONDS = 3
    BUTTONS = {
        'take_photo': ('btn_start_photo', '拍照'),
        'start_video': ('btn_start_video', '开始录像'),
        'stop_video': ('btn_stop_video', '停止录像'),
        'start_audio': ('btn_start_audio', '开始录音'),
        'stop_audio': ('btn_stop_audio', '停止录音'),
    }

    def __init__(self, android):
        config = android.context['config']
        if (config.get('product'), config.get('model')) not in (
                ('Frame', 'G1'), ('Frame', 'G3'), ('Frame', 'G6')):
            raise TestBlocked('BLE 媒体命令仅适用于 Frame 下的 G1/G3/G6。')
        self.a = android
        self.package = config['package']
        self._last_click_at = None

    def _find(self, resource):
        found = [e for e in self.a.driver.find_elements('id', self.package + ':id/' + resource)
                 if e.is_displayed()]
        if len(found) > 1:
            raise AssertionError(f'{resource} 匹配不唯一，停止操作。')
        return found[0] if found else None

    def _permission_screen(self):
        return any(e.is_displayed() and e.text == 'Permission' for e in self.a.driver.find_elements(
            'id', self.package + ':id/title_tv'))

    def _enable_media_permissions(self):
        a = self.a
        for label in ('Photos', 'Microphone'):
            xpath = f"//*[@resource-id='{self.package}:id/title' and @text='{label}']/parent::*"
            def row():
                matches = [e for e in a.driver.find_elements('xpath', xpath) if e.is_displayed()]
                if len(matches) > 1:
                    raise AssertionError(f'Permission 页面 {label} 权限行不唯一，无法完成前置设置。')
                return matches[0] if matches else None
            current = a.wait(row, f'{label} 权限行', 10)
            def enabled():
                item = row()
                return item and any(e.is_displayed() and e.text == 'ON' for e in item.find_elements(
                    'id', self.package + ':id/status_text'))
            if not enabled():
                current.click()
                a.wait(enabled, f'{label} 权限开启', 25)
                a.log('enable-media-permission', label)

    def open(self, action=None):
        """进入 我的 → BLE_COMMAND_TEST，必要时上滑一次显示媒体按钮。"""
        a = self.a
        a.ensure_foreground()
        if self._permission_screen():
            self._enable_media_permissions()
            a.driver.press_keycode(4)
        for attempt in range(2):
            if a.driver.current_activity == self.ACTIVITY:
                break
            for _ in range(6):
                a.popups.handle()
                tabs = [e for e in a.driver.find_elements('id', self.package + ':id/tabIcon')
                        if e.is_displayed()]
                if tabs:
                    tabs[-1].click()
                    HomeDevicePage(a).text('BLE_COMMAND_TEST').click()
                    break
                a.driver.back()
                time.sleep(.5)
            else:
                raise TestBlocked('无法返回底部导航，请先完成首次引导或配对页面。')
            def command_page():
                if self._permission_screen():
                    return 'permission'
                return 'ready' if a.driver.current_activity == self.ACTIVITY else None
            destination = a.wait(command_page, 'BLE_COMMAND_TEST 或权限页面', 15)
            if destination == 'ready':
                break
            if attempt:
                raise AssertionError('已开启 Photos 和 Microphone 权限并重试，但 APP 仍返回 Permission 页面，无法进入 BLE_COMMAND_TEST。')
            self._enable_media_permissions()
            a.driver.press_keycode(4)
        required = ((self.BUTTONS[action],) if action else tuple(self.BUTTONS.values()))
        if not all(self._find(resource) for resource, _ in required):
            size = a.driver.get_window_size()
            scroll = self._find('sv') if a.context['config'].get('model') in ('G5', 'G7') else None
            area = scroll.rect if scroll else {'x': 0, 'y': 0, **size}
            # 长调试页可能保留上次滚动位置。拍照入口在录像入口上方，
            # 先回到顶部再向下搜索，避免只往下滑而误报按钮缺失。
            for start, end in ((.30, .78), (.78, .30)):
                for _ in range(5):
                    if all(self._find(resource) for resource, _ in required):
                        break
                    x = int(area['x'] + area['width'] * .5)
                    a.driver.swipe(x, int(area['y'] + area['height'] * start),
                                   x, int(area['y'] + area['height'] * end), 600)
                if all(self._find(resource) for resource, _ in required):
                    break
        if not all(self._find(resource) for resource, _ in required):
            missing = [label for resource, label in required if not self._find(resource)]
            a.capture('ble-media-buttons-missing')
            raise AssertionError(f'BLE_COMMAND_TEST 页面未提供 {"、".join(missing)} 按钮；'
                                 '已从顶部到底部搜索，请核对当前型号的媒体命令。')
        a.wait(lambda: all(self._find(resource) for resource, _ in required),
               self.BUTTONS[action][1] + '按钮可见' if action else '拍照、录像、录音按钮可见', 10)
        return self

    def _click(self, action):
        self.open(action)
        resource, label = self.BUTTONS[action]
        button = self.a.wait(lambda: self._find(resource), label, 10)
        if button.text != label or not button.is_enabled():
            raise TestBlocked(f'{label} 按钮文案不符或不可用。')
        # 点击放在等待/重试循环之外，避免重复拍摄或重复开始录制。
        if self._last_click_at is not None:
            time.sleep(max(0, self.CLICK_INTERVAL_SECONDS - (time.monotonic() - self._last_click_at)))
        button.click()
        self._last_click_at = time.monotonic()
        self.a.log('ble-media-click', action)

    @staticmethod
    def _count(count):
        if type(count) is not int or count < 1:
            raise ValueError('count 必须是正整数。')

    def take_photo(self, count=1):
        self._count(count)
        for index in range(count):
            self._click('take_photo')
            if index + 1 < count:
                time.sleep(1)

    @staticmethod
    def _seconds(text):
        match = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(Min|分钟|秒|s)\s*', text, re.I)
        if not match:
            raise TestBlocked('无法识别设置时长：' + text)
        return float(match[1]) * (60 if match[2].lower() in ('min', '分钟') else 1)

    def _duration_row(self, label):
        xpath = (f"//*[@resource-id='{self.package}:id/tv_title' and @text='{label}']"
                 "/parent::*")
        for _ in range(5):
            rows = [e for e in self.a.driver.find_elements('xpath', xpath) if e.is_displayed()]
            if len(rows) == 1:
                return rows[0]
            if len(rows) > 1:
                raise TestBlocked('时长设置行不唯一：' + label)
            size = self.a.driver.get_window_size()
            self.a.driver.swipe(int(size['width']*.5), int(size['height']*.78),
                                int(size['width']*.5), int(size['height']*.3), 500)
        raise DurationSettingMissing('未找到时长设置：' + label)

    def _read_duration(self, label):
        hints = self._duration_row(label).find_elements('id', self.package + ':id/tv_hint')
        if not hints:
            return None  # 尚未选择时长时新版 APP 不创建 tv_hint。
        if len(hints) != 1:
            raise TestBlocked('无法唯一读取当前时长：' + label)
        return self._seconds(hints[0].text)

    def _ensure_duration(self, kind, duration):
        page, label = (('Capture', 'Video Duration') if kind == 'video'
                       else ('System Settings', 'Recording Duration'))
        self.a.ensure_foreground()
        if self.a.find('pair.add'):
            raise TestBlocked('请先连接目标眼镜，再校验录制时长。')
        HomeDevicePage(self.a).setting(page)
        try:
            current = self._read_duration(label)
        except DurationSettingMissing:
            if self.a.context['config']['model'] != 'G5' or kind != 'audio' or duration != 15:
                raise
            # G5 的系统设置没有录音时长，但调试页可手动开始和停止短录音。
            self.a.log('ble-duration', {'kind': kind, 'requested_seconds': duration,
                                        'limit_seconds': None, 'changed': False})
            return
        if current is not None and current >= duration:
            self.a.log('ble-duration', {'kind': kind, 'limit_seconds': current, 'changed': False})
            return
        self._duration_row(label).click()
        options = self.a.wait(lambda: [e for e in self.a.driver.find_elements(
            'id', self.package + ':id/tv_label') if e.is_displayed()], '时长选项', 10)
        maximum = 720 if kind == 'video' else 7200
        choices = [(self._seconds(e.text), e) for e in options]
        choices = [(seconds, e) for seconds, e in choices if duration <= seconds <= maximum]
        if not choices:
            if kind == 'video' and self.a.context['config'].get('model') == 'G7':
                # G7 restricts duration by video specification. The current
                # specification can expose only 15S/30S even though 1080p60
                # offers longer durations.
                self.a.driver.press_keycode(4)
                from .g7 import G7Page
                G7Page(self.a).set_video(1920, 1080, 60, duration)
                self.a.log('ble-duration', {'kind': kind, 'limit_seconds': duration,
                                            'changed': True, 'specification': '1080p60'})
                return
            raise TestBlocked(f'当前 APP 没有满足 {duration} 秒的{label}选项。')
        seconds, option = min(choices, key=lambda item: item[0])
        option.click()
        self.a.wait(lambda: not any(e.is_displayed() for e in self.a.driver.find_elements(
            'id', self.package + ':id/tv_label')), '时长选项关闭', 10)
        actual = self._read_duration(label)
        if actual is None or actual < duration:
            raise TestBlocked(f'时长设置未生效：需要 {duration} 秒，读回 {actual} 秒。')
        self.a.log('ble-duration', {'kind': kind, 'limit_seconds': actual, 'changed': True})

    def select_video_duration(self, label):
        """显式在 Capture Settings 的弹窗中选中指定档位，不沿用当前上限。

        _ensure_duration() 只保证上限够用；用户指定了档位时必须真正选中它，
        否则 APP 仍停留在旧档位，录像文件时长与界面预期不一致。
        """
        if label not in VIDEO_DURATION_OPTIONS:
            raise ValueError(f'未知的视频时长档位：{label}')
        from .settings import SettingsPage
        page = SettingsPage(self.a)
        page.capture()
        page.set_duration('video_duration', label)
        shown = page.current_duration('video_duration')
        if shown != label:
            raise TestBlocked(f'Video Duration 选择未生效：期望 {label}，实际 {shown}。')
        self.a.log('ble-video-duration-selected', {'label': label})
        return self

    def _hold(self, duration):
        deadline = time.monotonic() + duration
        while (remaining := deadline - time.monotonic()) > 0:
            time.sleep(min(remaining, 20))
            if time.monotonic() < deadline:
                # 只读保活，避免长录制超过 Appium newCommandTimeout。
                _ = self.a.driver.current_package

    def _record(self, kind, count, duration, *, before_start=None):
        self._count(count)
        maximum = 720 if kind == 'video' else 7200
        if (isinstance(duration, bool) or not isinstance(duration, (int, float))
                or not math.isfinite(duration) or not 0 < duration <= maximum):
            raise ValueError(f'duration 必须大于 0 且不超过 {maximum} 秒。')
        self._ensure_duration(kind, duration)
        for index in range(count):
            if before_start is not None:
                before_start()
            self._click('start_' + kind)
            try:
                self._hold(duration)
            finally:
                # 长录制后手机可能休眠；唤醒屏幕再按一次停止，避免重复开始录制。
                from .devices import Adb
                Adb().shell(self.a.context['phone'], 'input', 'keyevent', '224')
                self._click('stop_' + kind)
            self.a.log('ble-record-complete', {'kind': kind, 'index': index + 1, 'seconds': duration})
            if index + 1 < count:
                time.sleep(1)

    def record_video(self, count=1, duration=15, *, before_start=None):
        """录像 count 次，每次 duration 秒，最大 720 秒。"""
        self._record('video', count, duration, before_start=before_start)

    def record_audio(self, count=1, duration=15):
        """录音 count 次，每次 duration 秒，最大 7200 秒。"""
        self._record('audio', count, duration)

    AUTO_STOP_EXTRA_SECONDS = 10

    def start_video(self):
        """只点一次开始录像；不点停止，由眼镜按设定时长自动结束。返回点击时刻。"""
        self._click('start_video')
        return time.monotonic()

    def wait_video_auto(self, duration, extra=None):
        """等待眼镜按设定时长自动停止录制，期间只读保活。

        调试页的开始/停止按钮在录制前后都可点击，无法用按钮状态判断是否已停；
        调用方以“新增一条待导入媒资”作为真正结束的判据。
        """
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) or duration <= 0:
            raise ValueError('duration 必须为正数。')
        extra = self.AUTO_STOP_EXTRA_SECONDS if extra is None else extra
        if extra < 0:
            raise ValueError('extra 不能为负数。')
        total = duration + extra
        self.a.log('ble-video-auto-wait', {'duration': duration, 'extra': extra, 'total': total})
        self._hold(total)
        self.a.log('ble-video-auto-wait-done', {'duration': duration, 'waited': total})
        return self

    def record_video_auto(self, duration, extra=None):
        """点开始后按设定时长自动停止；返回后调用方应确认新增媒资。"""
        self.start_video()
        self.wait_video_auto(duration, extra)

    def stop_video(self):
        self._click('stop_video')

    def start_audio(self):
        self._click('start_audio')

    def stop_audio(self):
        self._click('stop_audio')
