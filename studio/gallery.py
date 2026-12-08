"""G 系列相册、媒资导入和空间用例的公共页面动作。"""
import os
import re
import sqlite3
import tempfile
import io
import shutil
import time
from .errors import TestBlocked, WaitTimeout


class ImportStalled(AssertionError):
    """导入长时间没有新进度：按产品缺陷收尾，不无限等待，也不拖累后续用例。"""


class GalleryPage:
    # 眼镜通过 BLE 周期上报的媒资计数；Frame G1/G3/G6 至少出现以下三种日志。
    # UI 首页通知会滞后于这些上报，读基线必须以眼镜真实计数为准。
    REPORTED_COUNT_LINE = re.compile(
        r'(?:qc media imageCount|unified mediaCount=GlassesMediaCount|data=\{"count")')
    # 兼容三种写法：``imageCount = 3``、``imageCount=3``、JSON 的 ``"imageCount":3``。
    REPORTED_COUNT_FIELD = {
        'image': re.compile(r'imageCount"?\s*[=:]\s*(\d+)'),
        'video': re.compile(r'videoCount"?\s*[=:]\s*(\d+)'),
        'record': re.compile(r'recordCount"?\s*[=:]\s*(\d+)'),
    }

    def __init__(self, android):
        self.a = android
        self.d = android.driver
        self.package = android.context['config']['package']
        # 最近一次导入实际耗时（秒），供用例记录/复核导入速度。
        self.last_import_seconds = None

    def all(self, resource):
        from selenium.common.exceptions import StaleElementReferenceException
        for attempt in range(3):
            try:
                return [e for e in self.d.find_elements('id', self.package + ':id/' + resource)
                        if e.is_displayed()]
            except StaleElementReferenceException:
                if attempt == 2:
                    raise
        return []

    def one(self, resource, label=None, timeout=12):
        def visible():
            found = self.all(resource)
            if len(found) > 1:
                raise AssertionError(f'{resource} 匹配不唯一。')
            return found[0] if found else None
        return self.a.wait(visible, label or resource, timeout)

    # 相册页的稳定标记：顶部 All/Videos/Photos 容器和筛选头在列表滚动后仍在；
    # gallery_title 会被上一次的滚动位置顶出屏幕，不能单独作为「已进入相册」的判据。
    GALLERY_MARKERS = ('gallery_tab_container', 'gallery_filter_header', 'gallery_title')

    def gallery_visible(self):
        return any(self.all(name) for name in self.GALLERY_MARKERS)

    def _wait_gallery(self, timeout):
        try:
            self.a.wait(self.gallery_visible, 'Gallery 相册页', timeout)
            return True
        except WaitTimeout:
            return False

    def _enter_by_tab_label(self, timeout):
        """按底部 tab 的无障碍描述进入相册；Frame 该 tab 的 content-desc 就是 Gallery。

        相册页在各产品底部导航的位置不同（参考框架 tab[1]、Frame tab[2]），
        按描述点击不依赖顺序，也避免硬编码索引点错到 AI 页。
        """
        for label in ('Gallery', '空间', '相册'):
            nodes = [e for e in self.d.find_elements('xpath', f'//*[@content-desc={label!r}]')
                     if e.is_displayed()]
            if len(nodes) == 1:
                nodes[0].click()
                return self._wait_gallery(timeout)
        return False

    def open(self):
        self.a.ensure_foreground()
        # 空间用例也需要自行恢复绑定首页，不能依赖上一条媒资或引导用例的结束页。
        from .home_device import HomeDevicePage
        HomeDevicePage(self.a).home()
        tabs = []
        for _ in range(4):
            tabs = [e for e in self.all('tabIcon') if e.is_enabled()]
            if tabs:
                break
            self.d.press_keycode(4)
        if not tabs:
            raise TestBlocked('未显示底部导航，请先完成首次引导。')
        if len(tabs) < 2:
            raise TestBlocked('未显示相册入口，请先完成首次引导。')
        entered = self.gallery_visible() or self._enter_by_tab_label(10)
        # 按描述找不到相册 tab 时退回逐个点击；每点一个必须等页面渲染完再判断。
        # 原来固定 sleep 0.4 秒就检查标题，相册页稍慢就落到下一个 tab（Settings），
        # 整批 G05 被误判成「进不去相册」。
        for index in range(len(tabs)):
            if entered:
                break
            current = [e for e in self.all('tabIcon') if e.is_enabled()]
            if index >= len(current):
                break
            current[index].click()
            entered = self._wait_gallery(6)
        if not entered:
            raise TestBlocked(f'底部 {len(tabs)} 个 tab 逐个点击后仍未进入 Gallery 相册页。')
        # 相册标题可能被上次滚动位置顶出屏幕，回到顶部再断言。
        for _ in range(6):
            if self.all('gallery_title'):
                break
            size = self.d.get_window_size()
            self.d.swipe(size['width'] // 2, int(size['height'] * .30),
                         size['width'] // 2, int(size['height'] * .82), 300)
        title = self.one('gallery_title', 'Gallery 页面')
        assert title.text == 'Gallery', f'相册页标题不符：{title.text!r}'
        return self

    def open_home(self):
        """回到首页，以便读取首页的待导入卡片。"""
        self.a.ensure_foreground()
        # 与首页类用例保持一致：未绑定时先执行可恢复的配对准备。
        from .home_device import HomeDevicePage
        home = HomeDevicePage(self.a)
        home.home()
        tabs = []
        for _ in range(4):
            tabs = [e for e in self.all('tabIcon') if e.is_enabled()]
            if tabs:
                break
            self.d.press_keycode(4)
        if not tabs:
            raise TestBlocked('未显示首页入口，请先完成首次引导。')
        tabs[0].click()
        self.one('devices_title', '首页')
        if self.a.context['config'].get('model') == 'G7' and not self.all('status_title_tv'):
            # G7 从设置返回后会保留首页滚动位置。先恢复顶部，再判断是否有待导入媒资。
            self.a.wait(lambda: bool(self.all('status_title_tv')) or not home.scroll_home('up', .9),
                        '恢复 G7 首页待导入通知区域', 12)
        return self

    def import_card(self):
        # 当前版本首页和空间页均使用状态通知卡片；旧版本空间页使用 import_file。
        status = self.all('status_title_tv')
        if len(status) > 1:
            raise AssertionError('待导入媒资通知匹配不唯一。')
        if status:
            if 'connection failed' in status[0].text.lower():
                raise AssertionError('APP 显示眼镜连接失败，媒资导入未完成；请检查蓝牙回连。')
            return status[0]
        cards = self.all('import_file')
        if len(cards) > 1:
            raise AssertionError('待导入媒资卡片匹配不唯一。')
        return cards[0] if cards else None

    def require_import_card(self):
        card = self.import_card()
        if not card:
            raise TestBlocked('眼镜没有待导入媒资；请准备图片、视频、录音后重试。')
        button = self.one('status_action_btn' if self.all('status_title_tv') else 'import_btn', '导入按钮')
        if not button.is_enabled():
            raise TestBlocked('待导入媒资卡片存在，但导入按钮不可用。')
        return card, button

    @staticmethod
    def _card_text(card):
        values = [card.text.strip()]
        values += [e.text.strip() for e in card.find_elements('xpath', './/*[@text]')]
        return [value for value in values if value]

    def import_count(self):
        """读取待导入卡片上的媒资数；格式不明确时不猜测。"""
        card, _ = self.require_import_card()
        values = self._card_text(card)
        # 当前版本在 tv_import_title/tv_import_subtitle 中显示单个待导入数量。
        numbers = {int(value) for text in values
                   for value in re.findall(r'(?<!\d)(\d+)(?!\d)', text)}
        if len(numbers) != 1:
            raise TestBlocked('无法从待导入卡片唯一解析媒资数量：' + ' | '.join(values))
        return numbers.pop()

    def pending_count_on(self, surface):
        if surface == 'home':
            self.open_home()
            return self.home_import_count()
        elif surface == 'gallery':
            self.open()
            titles = [e.text.strip() for e in self.all('status_title_tv')]
            if any('importing' in title.lower() for title in titles):
                self.a.assert_wait(
                    lambda: any('importing' in e.text.lower() for e in self.all('status_title_tv')),
                    False, '前一批媒资导入进度仍未完成：' + ' | '.join(titles), 300)
                self.open()
        else:
            raise ValueError('surface 仅支持 home 或 gallery。')
        return self.import_count()

    def home_import_count(self):
        """首页通知使用 status_title_tv，例如 ``Found 13 Items``。"""
        notices = self.all('status_title_tv')
        if len(notices) != 1:
            raise TestBlocked('首页没有待导入媒资通知。')
        values = re.findall(r'(?<!\d)(\d+)(?!\d)', notices[0].text)
        if len(values) != 1:
            raise TestBlocked('无法从首页媒资通知解析数量：' + notices[0].text)
        return int(values[0])

    def assert_pending_counts(self, expected):
        """首页与空间页展示的待导入数量必须一致且等于 expected。"""
        home = self.pending_count_or_zero('home')
        assert home == expected, f'首页待导入媒资数量不符：期望 {expected}，实际 {home}；请检查拍摄同步或重启后通知恢复。'
        self.open()
        if not self.import_card():
            # 已确认首页通知存在时，Gallery 缺少卡片是 APP 检查失败，不能写成
            # “待导入媒资未准备”的跳过，从而掩盖产品行为。
            raise AssertionError('首页已有待导入媒资通知，但 Gallery 页面未显示待导入卡片或导入入口。')
        gallery = self.import_count()
        actual = {'home': home, 'gallery': gallery}
        assert actual == {'home': expected, 'gallery': expected}, (
            f'待导入媒资数量不符：期望 {expected}，实际首页 {actual["home"]}、空间页 {actual["gallery"]}。')
        self.a.log('pending-media-count', actual)

    def pending_count_or_zero(self, surface):
        if surface == 'home':
            self.open_home()
            if not self.all('status_title_tv'):
                return 0
            try:
                return self.home_import_count()
            except TestBlocked:
                # 非媒资通知和同步中的空通知均不能作为媒资前置失败。
                return 0
        elif surface == 'gallery':
            self.open()
            titles = [e.text.strip() for e in self.all('status_title_tv')]
            if any('importing' in title.lower() for title in titles):
                self.a.assert_wait(
                    lambda: any('importing' in e.text.lower() for e in self.all('status_title_tv')),
                    False, '前一批媒资导入仍在进行：' + ' | '.join(titles), 300)
                self.open()
        else:
            raise ValueError('surface 仅支持 home 或 gallery。')
        if not self.import_card():
            return 0
        try:
            return self.import_count()
        except TestBlocked:
            return 0

    def pending_count_here(self, surface):
        """只读当前页面的待导入数量，不再重复导航；用于录制后轮询。"""
        if surface == 'home':
            notices = self.all('status_title_tv')
            if len(notices) > 1:
                raise TestBlocked('首页待导入通知匹配不唯一。')
            if not notices:
                return 0
            text = notices[0].text.strip()
            if 'connection failed' in text.lower():
                raise AssertionError('APP 显示眼镜连接失败：' + text)
            values = re.findall(r'(?<!\d)(\d+)(?!\d)', text)
            return int(values[0]) if len(values) == 1 else 0
        if surface == 'gallery':
            titles = [e.text.strip() for e in self.all('status_title_tv')]
            if any('importing' in title.lower() for title in titles):
                return 0
            if not self.import_card():
                return 0
            try:
                return self.import_count()
            except TestBlocked:
                return 0
        raise ValueError('surface 仅支持 home 或 gallery。')

    def _read_reported_counts(self):
        """从 logcat 读取眼镜最近一次上报的 image/video/record 计数。

        UI 待导入通知会滞后于 BLE 上报；基线必须取眼镜真实计数。三种日志格式
        字段写法不同，按字段名分别解析，避免依赖字段出现顺序。
        """
        phone = self.a.context.get('phone')
        if not phone:
            return None
        from .devices import Adb
        try:
            log = Adb().run('-s', phone, 'logcat', '-d', '-v', 'threadtime', '-t', '4000', timeout=40)
        except Exception as exc:
            self.a.log('reported-media-read-error', str(exc).splitlines()[0])
            return None
        for line in reversed(log.splitlines()):
            if not self.REPORTED_COUNT_LINE.search(line):
                continue
            values = {}
            for key, pattern in self.REPORTED_COUNT_FIELD.items():
                match = pattern.search(line)
                if not match:
                    break
                values[key] = int(match.group(1))
            if len(values) == len(self.REPORTED_COUNT_FIELD):
                return values
        return None

    TRANSFER_PROGRESS_LINE = re.compile(r'MediaTransferProgress:.*singleFileProgress=([\d.]+)')

    def transfer_progress(self):
        """APP 日志里的导入进度（MediaTransferProgress.singleFileProgress）；读不到返回 None。"""
        phone = self.a.context.get('phone')
        if not phone:
            return None
        from .devices import Adb
        try:
            log = Adb().run('-s', phone, 'logcat', '-d', '-v', 'threadtime', '-t', '200',
                            '-s', 'HomeViewModel', timeout=20)
        except Exception as exc:
            self.a.log('transfer-progress-read-error', str(exc).splitlines()[0][:120])
            return None
        value = None
        for line in log.splitlines():
            match = self.TRANSFER_PROGRESS_LINE.search(line)
            if match:
                value = float(match.group(1))
        return value

    def reported_media_total(self):
        """眼镜上报的三类媒资总数；读不到返回 None。"""
        counts = self._read_reported_counts()
        return None if counts is None else sum(counts.values())

    def stable_media_baseline(self, timeout=30, stable_polls=2, interval=1.0):
        """等待眼镜上报计数稳定后返回待导入媒资总数，用作 baseline。

        历史遗留媒资在 APP 启动时由眼镜上报，可能比首页通知早若干毫秒出现；
        直接读 UI 会拿到 0 并让后续 baseline+1 判定全部超时。这里读 logcat 中
        眼镜上报的真实计数，要求连续两次一致以避开同步中的中间值；确实读不到
        上报时回退到 UI 待导入数量，保证无眼镜上报的环境仍可运行。
        """
        deadline = time.monotonic() + timeout
        last = None
        streak = 0
        while time.monotonic() < deadline:
            counts = self._read_reported_counts()
            if counts:
                total = sum(counts.values())
                self.a.log('reported-media-counts', counts)
                if total == last:
                    streak += 1
                else:
                    last, streak = total, 1
                if streak >= stable_polls:
                    self.a.log('media-baseline', {'source': 'glasses-reported', 'total': total})
                    return total
            time.sleep(interval)
        fallback = self.pending_count_or_zero('home')
        self.a.log('media-baseline', {'source': 'ui-fallback', 'total': fallback})
        return fallback

    def _unscrolled_count(self, container, item, label):
        root = self.one(container, label)
        if root.get_attribute('scrollable') == 'true':
            raise TestBlocked(f'{label}可滚动，当前版本无法可靠读取全部媒资数。')
        return len(self.all(item))

    def _media_counts_from_database(self):
        """以 APP 的 file_metadata 记录作为跨页媒资总数的唯一来源。"""
        from .devices import Adb
        phone = self.a.context.get('phone')
        if not phone:
            raise TestBlocked('缺少手机序列号，无法读取媒资数据库。')
        try:
            adb = Adb()
            with tempfile.TemporaryDirectory() as directory:
                path = os.path.join(directory, 'nova_app_database')
                for suffix in ('', '-wal', '-shm'):
                    try:
                        data = adb.run('-s', phone, 'exec-out', 'run-as', self.package,
                                       'cat', 'databases/nova_app_database' + suffix, binary=True)
                    except Exception:
                        if suffix == '':
                            raise
                        continue
                    with open(path + suffix, 'wb') as file:
                        file.write(data)
                database = sqlite3.connect(path)
                rows = database.execute(
                    'select file_type, count(*) from file_metadata group by file_type'
                ).fetchall()
                database.close()
        except Exception as error:
            raise TestBlocked('无法读取 APP 媒资数据库：' + str(error)) from error
        result = dict(rows)
        return {'image': result.get('image', 0), 'video': result.get('video', 0),
                'audio': result.get('audio', 0)}

    def media_records(self):
        """读取 APP 已导入媒资的数据库行，用于确认删除后的媒资已不在 APP 内。"""
        return set(self._media_query('select rowid, file_type from file_metadata'))

    def media_total(self):
        """相册口径的媒资总数（图片+视频，不含录音）。"""
        counts = self._media_counts_from_database()
        return counts['image'] + counts['video']

    def imported_files(self, kind):
        """返回指定种类已导入的文件，以数据库行 ID 追踪本次新增媒资。"""
        return dict(self._media_query(
            'select rowid, path from file_metadata where file_type = ?', (kind,)))

    def _media_query(self, query, parameters=()):
        from .devices import Adb
        phone = self.a.context.get('phone')
        if not phone:
            raise TestBlocked('缺少手机序列号，无法读取 APP 媒资数据库。')
        try:
            adb = Adb()
            with tempfile.TemporaryDirectory() as directory:
                path = os.path.join(directory, 'nova_app_database')
                for suffix in ('', '-wal', '-shm'):
                    try:
                        data = adb.run('-s', phone, 'exec-out', 'run-as', self.package,
                                       'cat', 'databases/nova_app_database' + suffix, binary=True)
                    except Exception:
                        if suffix == '':
                            raise
                        continue
                    with open(path + suffix, 'wb') as file:
                        file.write(data)
                database = sqlite3.connect(path)
                try:
                    return database.execute(query, parameters).fetchall()
                finally:
                    database.close()
        except Exception as error:
            raise TestBlocked('无法读取 APP 媒资数据库：' + str(error)) from error

    def phone_album_rows(self, kind):
        """读取手机相册 MediaStore 的媒体 ID；下载校验必须基于真实新增文件。"""
        if kind not in ('image', 'video'):
            raise ValueError('kind 仅支持 image 或 video。')
        from .devices import Adb
        phone = self.a.context.get('phone')
        if not phone:
            raise TestBlocked('缺少手机序列号，无法读取手机相册。')
        uri = 'content://media/external/images/media' if kind == 'image' else 'content://media/external/video/media'
        try:
            output = Adb().shell(phone, 'content', 'query', '--uri', uri, '--projection', '_id')
        except Exception as error:
            raise TestBlocked('无法读取手机相册 MediaStore：' + str(error)) from error
        return {int(value) for value in re.findall(r'_id=(\d+)', output)}

    def phone_album_count(self, kind):
        return len(self.phone_album_rows(kind))

    def gallery_media_count(self):
        self.open()
        counts = self._media_counts_from_database()
        return {'image': counts['image'], 'video': counts['video'],
                'total': counts['image'] + counts['video']}

    def recorder_media_count(self):
        from .home_device import home_card_label
        self.open_home()
        label = home_card_label('录音机')
        recorder = [e for e in self.all('tv_grid_title') if e.text == label]
        if len(recorder) != 1:
            raise TestBlocked(f'首页未唯一找到录音机入口（{label}）。')
        recorder[0].click()
        # 空录音机和有录音机列表的容器不同；数量以数据库为准，不依赖列表容器。
        self.a.wait(lambda: not self.all('devices_title'), '进入录音机', 12)
        try:
            return self._media_counts_from_database()['audio']
        finally:
            self.d.press_keycode(4)
            self.a.wait(lambda: self.all('devices_title'), '从录音机返回首页', 12)

    def imported_totals(self):
        """图片加视频在空间页统计，录音在首页 Recorder 统计。"""
        gallery = self.gallery_media_count()
        recorder = self.recorder_media_count()
        result = dict(gallery, recorder=recorder, total=gallery['total'] + recorder)
        self.a.log('imported-media-total', result)
        return result

    def import_from(self, surface, timeout=1800):
        """在指定入口导入，并返回导入前卡片显示的真实数量。"""
        started = time.monotonic()
        before = self.pending_count_on(surface)
        statuses = self.all('status_title_tv')
        if statuses and any('importing' in e.text.lower() for e in statuses):
            # 前一轮导入尚在进行时，APP 只显示进度，不提供按钮；等待现有任务完成。
            self.a.log('import-already-running', {'surface': surface, 'count': before})
        else:
            button = self.one('status_action_btn' if statuses else 'import_btn', '导入按钮')
            if not button.is_enabled():
                raise TestBlocked('待导入媒资卡片存在，但导入按钮不可用。')
            button.click()
            if self.a.context['config'].get('model') == 'Nova':
                from .nova import accept_media_hotspot
                accept_media_hotspot(self.a)
        if self.all('status_title_tv'):
            # Some builds leave the card at "Found ... / Import" after a tap.
            # Retry that idle button once; never tap while an import is active.
            deadline = time.monotonic() + min(timeout, 45)
            while self.all('status_title_tv') and time.monotonic() < deadline:
                time.sleep(2)
            idle = [e for e in self.all('status_action_btn')
                    if e.is_enabled() and e.text.strip() == 'Import']
            titles = [e.text.strip() for e in self.all('status_title_tv')]
            if titles and idle and not any('importing' in title.lower() for title in titles):
                self.a.capture('import-idle-retry')
                self.a.log('import-retry', {'surface': surface, 'titles': titles})
                idle[0].click()
                if self.a.context['config'].get('model') == 'Nova':
                    from .nova import accept_media_hotspot
                    accept_media_hotspot(self.a)
            reconnect_attempted = False
            reconnect_started = 0.0
            def import_notice_remains():
                nonlocal reconnect_attempted, reconnect_started
                titles = [e.text.strip() for e in self.all('status_title_tv')]
                if any('connection failed' in title.lower() for title in titles):
                    if reconnect_attempted:
                        if time.monotonic() - reconnect_started > 25:
                            raise AssertionError('点击 Retry 后 APP 仍提示眼镜连接失败：' + ' | '.join(titles))
                        return True
                    retry = [e for e in self.all('status_action_btn')
                             if e.is_enabled() and e.text.strip().lower() == 'retry']
                    if len(retry) != 1:
                        raise AssertionError('APP 提示眼镜连接失败，但未显示唯一 Retry 按钮：' + ' | '.join(titles))
                    self.a.capture('import-connection-failed-before-retry')
                    retry[0].click()
                    reconnect_attempted = True
                    reconnect_started = time.monotonic()
                    self.a.log('import-connection-retry', {'surface': surface, 'status': titles})
                return bool(titles)
            try:
                self.wait_import_finished(import_notice_remains, started, timeout)
            except AssertionError as exc:
                titles = [e.text.strip() for e in self.all('status_title_tv')]
                progress = [e.text.strip() for e in self.all('status_progress_tv')]
                self.a.capture('import-not-completed')
                message = f'{exc}；结束时 APP 状态：{titles}，进度：{progress}。'
                # ImportStalled 要保留类型，用例层据此把「导入卡死」记成产品 BUG。
                raise (ImportStalled if isinstance(exc, ImportStalled) else AssertionError)(
                    message) from None
            self.a.log('import-duration', {'surface': surface,
                                           'seconds': round(self.last_import_seconds, 1)})
        else:
            self.a.assert_wait(lambda: bool(self.import_card()), False,
                               '空间页导入后待导入卡片仍存在', timeout)
        # 导入完成后，两个入口都不应继续显示同一批待导入媒资。
        self.open_home()
        self.a.assert_wait(lambda: bool(self.import_card()), False,
                           '首页导入完成后仍显示待导入媒资卡片', timeout)
        self.open()
        self.a.assert_wait(lambda: bool(self.import_card()), False,
                           '空间页导入完成后仍显示待导入媒资卡片', timeout)
        self.a.log('imported-media-count', {'surface': surface, 'count': before})
        return before

    def wait_import_finished(self, remains, started, timeout):
        """等首页导入卡片消失；导入进度还在涨就继续等，长时间没有新进度才判失败。

        真机实测 3 分钟视频的导入要 10 分钟量级（日志 singleFileProgress 稳定上涨
        到 61% 才被「时长 + 180 秒」的固定上限截断），按固定上限会把正常的慢传输
        判成失败，并把后续用例拖成 BLOCKED。这里改成看进度：只有进度停住不动才
        认为导入卡死；读不到进度日志的产品仍退回原来的固定上限。
        """
        # 慢传输不设总时长上限：只要进度还在涨就一直等（3 分钟视频实测要 10 分钟量级）。
        # 唯一的收尾条件是「连续 stall_timeout 秒完全没有新进度」，用来区分传输卡死，
        # 不是按秒数给导入设上限。
        stall_timeout = 180
        fixed_deadline = time.monotonic() + max(timeout, 60)
        last = None
        quiet_since = time.monotonic()
        round_index = 0
        while True:
            progress = self.transfer_progress()
            now = time.monotonic()
            if progress is None:
                if now >= fixed_deadline:
                    raise AssertionError(
                        f'首页导入后待导入通知仍存在（已等待 {now - started:.0f} 秒）')
            else:
                if progress != last:
                    last, quiet_since = progress, now
                if now - quiet_since >= stall_timeout:
                    self.a.capture('import-stalled')
                    self.a.log('import-stalled', {'elapsed': round(now - started, 1),
                                                  'stall_seconds': stall_timeout,
                                                  'last_progress': progress})
                    raise ImportStalled(
                        f'导入 {now - started:.0f} 秒仍未完成，且最近 {stall_timeout} 秒'
                        f'进度停在 {progress} 没有任何变化')
            # 慢传输要等十几分钟，UI 侧每 18 秒查一次即可：长时间每 3 秒抓 page_source
            # 会把 UiAutomator2 instrumentation 拖崩（12-08 复跑 Cam_041 就是这样掉的）。
            round_index += 1
            if round_index % 3 == 0:
                if self.a.popups.handle():
                    continue
                if not remains():
                    self.last_import_seconds = time.monotonic() - started
                    return
            time.sleep(6)

    def media(self, minimum=1):
        # 当前 APP 的空间缩略图使用 iv_photo；旧版本使用 iv_media。
        items = self.all('iv_photo') or self.all('iv_media')
        if len(items) < minimum:
            # 空间用例单独执行时，自动生成并导入最小测试媒资，不能依赖媒资导入模块已运行。
            from .ble_commands import BleMediaCommands
            before = self.stable_media_baseline()
            BleMediaCommands(self.a).take_photo()
            self.a.assert_wait(lambda: self.pending_count_or_zero('home'), before + 1,
                               '生成空间用例后首页待导入媒资数量', 60,
                               lambda actual, expected: actual >= expected)
            self.import_from('home')
            self.open()
            items = self.all('iv_photo') or self.all('iv_media')
        if len(items) < minimum:
            raise AssertionError(f'已生成并导入测试媒资，但相册期望至少 {minimum} 个，实际 {len(items)} 个。')
        return items

    def preview_first(self):
        self.media()[0].click()
        self.a.wait(self.preview_ready,
                    '媒体预览页', 12)

    def preview_ready(self):
        # 当前版本图片详情使用 iv_detail/vp_footer；旧版和视频详情保留原有标识。
        return (self.all('iv_detail') or self.all('vp_footer') or self.all('media_actions')
                or self.all('playerView') or self.all('play_btn'))

    def preview(self, kind):
        """打开指定类型媒资；缺少时先创建并导入一条，保证用例可单独执行。"""
        if kind not in ('image', 'video'):
            raise ValueError('kind 仅支持 image 或 video。')
        self.open()
        for index in range(len(self.media())):
            for attempt in range(2):
                self.media()[index].click()
                try:
                    self.a.wait(self.preview_ready, '媒体预览页', 12)
                    break
                except WaitTimeout:
                    if attempt:
                        raise
                    self.a.log('gallery-preview-retry', {'index': index})
            is_video = bool(self.all('playerView') or self.all('play_btn'))
            if (kind == 'video') == is_video:
                return
            self.d.press_keycode(4)
            self.one('gallery_title', '返回 Gallery 页面', 12)
        from .ble_commands import BleMediaCommands
        before = self.stable_media_baseline()
        command = BleMediaCommands(self.a)
        (command.take_photo if kind == 'image' else command.record_video)()
        self.a.assert_wait(lambda: self.pending_count_or_zero('home'), before + 1,
                           '生成空间用例后首页待导入媒资数量', 60,
                           lambda actual, expected: actual >= expected)
        self.import_from('home')
        self.preview(kind)

    def preview_latest(self, kind):
        """按详情页实际类型打开媒资，不依赖新版 Gallery 不稳定的缩略图排序。"""
        self.preview(kind)

    def action(self, resource, label):
        resources = (resource,) if isinstance(resource, str) else resource
        button = self.a.wait(lambda: next((item for name in resources for item in self.all(name)), None), label, 12)
        if not button.is_enabled():
            raise TestBlocked(f'{label} 不可用。')
        button.click()

    def require_delete_permission(self):
        # 删除用例在本条内新建媒资并在结束时验证删除结果，可自动执行。
        return

    def confirm_delete(self, also_phone=False):
        self.require_delete_permission()
        self.action(('ll_activity_delete', 'll_delete'), '删除')
        # 勾选框会保留上一次的选择：12-07 批次里 SPACE_017（also_phone=True）勾过之后，
        # 紧接着的 SPACE_030（also_phone=False）日志仍是 deleteGallery=true，手机相册被一起删了。
        # 所以每次都按参数显式对齐，不能依赖对话框的默认状态。
        checkbox = self.one('delete_radiobutton', '同时从手机相册删除')
        if (checkbox.get_attribute('checked') == 'true') != also_phone:
            checkbox.click()
        confirm = self.a.wait(lambda: next((e for e in self.all('tv_confirm') if e.text), None), '确认删除按钮', 10)
        confirm.click()
        self.a.assert_wait(lambda: bool(self.all('tv_confirm')), False, '删除确认弹窗是否仍显示', 15)

    def delete_current_and_assert_absent(self, also_phone=False):
        """删除当前预览媒资，并确认 APP 数据库中恰好少一条记录。"""
        before = self.media_records()
        if not before:
            raise TestBlocked('APP 中没有可删除媒资。')
        self.confirm_delete(also_phone)
        self.a.assert_wait(lambda: len(self.media_records()), len(before) - 1,
                           '删除后 APP 媒资数量', 30)
        after = self.media_records()
        removed = before - after
        if len(removed) != 1:
            raise AssertionError(f'删除后 APP 媒资记录变化异常：删除前 {len(before)}，删除后 {len(after)}。')
        self.a.log('app-media-removed', {'record': next(iter(removed)), 'also_phone': also_phone})

    def clear_media(self, also_phone=False):
        """删除 APP 相册里的全部媒资，返回删除条数；供需要空相册的用例自建前置。

        预览页删除后直接停在下一条（2026-12-08 真机确认），所以一次进预览可以连删
        当前列表里的条目；删满一屏仍在预览页时按返回回列表再取下一屏。媒资条数以
        APP 数据库为准。这里不能走 media()/preview_first()：相册刚删空时它们会为
        补足数量再拍一张并导入，空相册又被填上。
        """
        self.open()
        for node in self.d.find_elements('xpath', "//*[@package='%s' and @text='All']" % self.package):
            if node.is_displayed():
                node.click()
                time.sleep(.6)
                break
        before = self.media_total()
        counts = self._media_counts_from_database()
        if before:
            self.a.capture('gallery-before-clear')
        removed = 0
        # 一次进预览只能连删当前列表里的条目：删满一屏后仍停在预览页，要回列表取下一屏。
        # removed 上限兜底「确认框关掉了但没真删」，避免外层 while 空转到用例超时。
        while counts['image'] + counts['video'] and removed <= before + 4:
            items = self.all('iv_photo') or self.all('iv_media')
            if not items:
                if not self.preview_ready():
                    break
                self.d.press_keycode(4)
                time.sleep(.8)
                try:
                    items = self.a.wait(lambda: self.all('iv_photo') or self.all('iv_media'),
                                        '返回相册列表', 12)
                except WaitTimeout:
                    break
            items[0].click()
            self.a.wait(self.preview_ready, '媒体预览页', 12)
            for _ in range(len(items)):
                self.confirm_delete(also_phone)
                removed += 1
                counts = self._media_counts_from_database()
                if not counts['image'] + counts['video']:
                    break
                try:
                    self.a.wait(self.preview_ready, '删除后预览下一条媒资', 6)
                except WaitTimeout:
                    break
        counts = self._media_counts_from_database()
        if counts['image'] + counts['video']:
            raise AssertionError(
                f"清空相册后仍有 {counts['image']} 张图片、{counts['video']} 个视频。")
        self.a.log('clear-media', {'before': before, 'removed': removed, 'also_phone': also_phone})
        return removed

    def current_media(self, kind):
        """按预览页日期/时间定位当前媒资；不在预览页或无法唯一匹配时返回 None。"""
        dates = self.all('date_tv')
        times = self.all('time_tv')
        if len(dates) != 1 or len(times) != 1:
            return None
        date_text = dates[0].text.strip()
        time_text = times[0].text.strip()
        date_match = re.search(r'(\d{1,2})/(\d{1,2})$', date_text)
        time_match = re.search(r'(\d{1,2}):(\d{2})$', time_text)
        if not date_match or not time_match:
            self.a.log('preview-media-unmatched', {'date': date_text, 'time': time_text})
            return None
        expected = (int(date_match[1]), int(date_match[2]),
                    int(time_match[1]), int(time_match[2]))
        matched = []
        for rowid, path, uri in self._media_query(
                'select rowid, path, uri from file_metadata where file_type = ?', (kind,)):
            stamp = re.search(r'(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})', path or '')
            if not stamp:
                continue
            actual = (int(stamp[2]), int(stamp[3]), int(stamp[4]), int(stamp[5]))
            if actual == expected:
                matched.append({'rowid': rowid, 'path': path, 'uri': uri})
        if len(matched) != 1:
            self.a.log('preview-media-unmatched',
                       {'date': date_text, 'time': time_text, 'matched': len(matched)})
            return None
        return matched[0]

    def download_and_assert_phone_added(self, kind):
        """下载当前媒资，返回 MediaStore 中唯一新增的真实文件 ID。

        已保存过的媒资再下载时 APP 只命中已有 MediaStore 行并仍提示 Saved to Gallery，
        手机相册不会新增；必须先确认当前预览的是未保存媒资。
        """
        source = getattr(self, 'download_source', None)
        if source is None:
            current = self.current_media(kind)
            source = current['path'] if current else None
        if source:
            self.require_unsaved_files([source])
        before = self.phone_album_rows(kind)
        self.download()
        self.a.assert_wait(lambda: len(self.phone_album_rows(kind) - before), 1,
                           f'下载后手机相册新增{kind}数量', 20)
        added_id = next(iter(self.phone_album_rows(kind) - before))
        self.a.log('phone-album-added', {'kind': kind, 'before': len(before), 'id': added_id})
        return added_id

    def require_unsaved_files(self, paths):
        records = self._media_query('select path, uri from file_metadata')
        saved = {path for path, uri in records if uri and str(uri).startswith('content://media/')}
        repeated = saved.intersection(paths)
        if repeated:
            raise TestBlocked('所选媒资已保存到手机相册，需准备未下载的新媒资：' + '、'.join(sorted(repeated)))

    def _watermark_text(self, image, label, video=False):
        try:
            import pytesseract
        except ImportError as error:
            raise TestBlocked('缺少图片 OCR 依赖，无法校验水印。') from error
        executable = os.environ.get('TESSERACT_CMD') or shutil.which('tesseract')
        if not executable:
            raise TestBlocked('未找到 Tesseract；请将 tesseract.exe 加入系统 PATH，或设置 TESSERACT_CMD。')
        pytesseract.pytesseract.tesseract_cmd = executable
        width, height = image.size
        # 图片在相册中可能带 EXIF 旋转，水印可能落在显示上方或下方；仅扫描两端以避免画面正文误判。
        regions = [(0, int(height * .72), width, height), (0, 0, width, int(height * .28))]
        if label == 'system-share-sheet':
            # 系统分享弹窗的预览位置因手机而异：小米水印在约 48%，三星在 54%–67%。
            regions.extend((0, int(height * top), int(width * .7), int(height * bottom))
                           for top, bottom in ((.46, .51), (.54, .67)))
        if video:
            # 播放器对不同宽高比视频留黑边，水印高度并不固定。
            regions = [(0, int(height * top), int(width * .38), int(height * (top + .06)))
                       for top in (.55, .59, .63, .67)]
        texts = []
        for region in regions:
            crop = image.crop(region)
            # 原图通常已是 4K；限制 OCR 输入宽度，避免长时间没有 Appium 指令而会话超时。
            if video or (label == 'system-share-sheet' and region[1] in
                         (int(height * .46), int(height * .54))):
                crop = crop.resize((crop.width * 4, crop.height * 4))
            elif crop.width < 1600:
                crop = crop.resize((crop.width * 2, crop.height * 2))
            elif crop.width > 4000:
                crop = crop.resize((4000, max(1, int(crop.height * 4000 / crop.width))))
            texts += [pytesseract.image_to_string(crop, config=f'--psm {mode}').lower() for mode in (6, 11)]
        compact = ''.join(re.sub(r'[^a-z]', '', value) for value in texts)
        # VisionRay 水印关键词是 vision（分享弹窗缩小时兜底 ionray）；
        # Frame 水印是 DPVR 品牌，OCR 会把 "DPVR 2026.11.26" 读成 dpvr/dpv，用 dpvr 匹配。
        is_frame = self.a.context['config'].get('product') == 'Frame'
        marker_found = ('dpvr' in compact if is_frame else 'vision' in compact) or (
            label == 'system-share-sheet' and 'ionray' in compact)
        if video and not marker_found:
            from PIL import ImageChops, ImageOps
            # 浅色场景上的半透明白字会被普通 OCR 漏读。只保留低饱和度的
            # 高亮笔画，并在视频画面下半部逐带查找，避免依赖固定画幅。
            for top in (.56, .58, .6026, .62, .64, .66):
                crop = image.crop((0, int(height * top), int(width * .278),
                                   int(height * (top + .0342))))
                _, saturation, value = crop.convert('HSV').split()
                pale = saturation.point(lambda pixel: 255 if pixel <= 60 else 0)
                bright = value.point(lambda pixel: 255 if pixel >= 210 else 0)
                letters = ImageChops.multiply(pale, bright)
                letters = letters.resize((letters.width * 4, letters.height * 4))
                candidate = pytesseract.image_to_string(letters, config='--psm 11').lower()
                normalized = re.sub(r'[^a-z]', '', candidate)
                texts.append(candidate)
                markers = ('dpvr',) if is_frame else ('vision', 'ionray', 'nsray', 'nfsray')
                if any(word in normalized for word in markers):
                    marker_found = True
                    break
            if not marker_found:
                # G7 的半透明灰字在浅色画面上 OCR 会把 VISIONRAY 读成
                # VIRRNRAY。对视频左下角窄带增强对比度后，只接受 VI…RAY。
                for top in (.595, .62, .63):
                    crop = image.crop((0, int(height * top), int(width * .38),
                                       int(height * (top + .035))))
                    gray = ImageOps.autocontrast(ImageOps.grayscale(crop))
                    for candidate_image in (gray, ImageOps.invert(gray)):
                        candidate_image = candidate_image.resize((candidate_image.width * 3,
                                                                   candidate_image.height * 3))
                        candidate = pytesseract.image_to_string(candidate_image, config='--psm 7').lower()
                        texts.append(candidate)
                        normalized = re.sub(r'[^a-z]', '', candidate)
                        if ('dpvr' in normalized if is_frame else re.search(r'vi[a-z]{2,7}ray', normalized)):
                            marker_found = True
                            break
                    if marker_found:
                        break
        if not marker_found:
            self.a.capture(label + '-watermark-not-found')
            raise AssertionError(label + ' 未识别到 DPVRFrames 水印：' + ' | '.join(value.strip() for value in texts))
        self.a.log('watermark-ocr', {'source': label, 'text': texts})

    def assert_downloaded_image_watermark(self, media_id):
        """直接读取下载后新增的手机相册图片，不检查 APP 详情页。"""
        from PIL import Image
        from .devices import Adb
        phone = self.a.context.get('phone')
        uri = f'content://media/external/images/media/{media_id}'
        try:
            data = Adb().run('-s', phone, 'exec-out', 'content', 'read', '--uri', uri, binary=True, timeout=60)
            image = Image.open(io.BytesIO(data)).convert('RGB')
        except Exception as error:
            raise TestBlocked('无法读取下载后的手机相册图片：' + str(error)) from error
        self._watermark_text(image, 'downloaded-phone-album-image')

    def assert_share_sheet_watermark(self):
        """系统分享弹窗展示的是待分享图片，直接校验该弹窗预览中的水印。"""
        from PIL import Image
        image = Image.open(io.BytesIO(self.d.get_screenshot_as_png())).convert('RGB')
        self._watermark_text(image, 'system-share-sheet')

    def download(self):
        original = self.d.get_settings()
        try:
            self.d.update_settings({'enableMultiWindows': True, 'waitForIdleTimeout': 0})
            self.action('ll_download', '下载')

            def saved():
                from xml.etree import ElementTree as ET
                texts = {node.get('text', '').strip().casefold()
                         for node in ET.fromstring(self.d.page_source).iter()}
                if texts & {'save to gallery', 'saved to gallery', '已保存至相册'}:
                    self.a.log('download-saved-to-gallery', True)
                    return True
                # 先检查 toast，再处理权限，避免成功提示被后续截图耗时错过。
                self.a.popups.handle()
                return False

            self.a.wait(saved, '相册权限处理后显示 Save to Gallery', 60, handle_popups=False)
        finally:
            self.d.update_settings({key: original[key] for key in
                                    ('enableMultiWindows', 'waitForIdleTimeout') if key in original})

    def share(self):
        self.action('ll_share', '分享')
        self.a.assert_wait(lambda: self.d.current_package != self.package, True, '系统分享面板打开状态', 12)

    def assert_visionray_watermark(self, video=False):
        """OCR 校验 APP 视频详情页渲染的左下角水印。"""
        from PIL import Image
        self._watermark_text(Image.open(io.BytesIO(self.d.get_screenshot_as_png())).convert('RGB'),
                             'media-detail', video=video)

    def imported_video_durations(self):
        """已导入视频的 {rowid: 秒}；时长取 file_metadata.duration（毫秒），读不到退回 video_duration。"""
        rows = self._media_query(
            'select rowid, duration, video_duration from file_metadata where file_type = ?',
            ('video',))
        result = {}
        for rowid, duration, video_duration in rows:
            milliseconds = duration or video_duration
            result[rowid] = milliseconds / 1000 if milliseconds else None
        return result

    def assert_new_video_duration(self, before_ids, expected_seconds, tolerance=5, timeout=90):
        """校验本次录制新增视频的真实时长，只认 file_metadata 的新增行。

        卡片上的 mm:ss 是从整页文本里扫出来的，历史上同长度的视频也会命中；
        这里用导入前后的 rowid 差集锁定本次文件，时长以数据库毫秒值为准。
        """
        deadline = time.monotonic() + timeout
        known = set(before_ids)
        while True:
            durations = self.imported_video_durations()
            new_rows = {rowid: seconds for rowid, seconds in durations.items() if rowid not in known}
            readable = {rowid: seconds for rowid, seconds in new_rows.items() if seconds is not None}
            if len(new_rows) > 1:
                # 多出来的可能是上一条残留的待导入媒资，无法归属本次录制，按前提不满足记阻塞。
                raise TestBlocked(
                    f'本次录制应只新增 1 条视频，实际新增 {len(new_rows)} 条：{sorted(new_rows)}；'
                    '无法确认哪一条属于本次录制。')
            if len(readable) == 1:
                break
            if time.monotonic() >= deadline:
                raise AssertionError(
                    f'等待 {timeout} 秒后仍读不到本次新增视频的时长（新增行 {sorted(new_rows)}，'
                    f'导入前已有 {len(known)} 条）。')
            time.sleep(3)
        rowid, seconds = next(iter(readable.items()))
        assert abs(seconds - expected_seconds) <= tolerance, (
            f'本次录像文件时长 {seconds:.2f} 秒，期望 {expected_seconds}±{tolerance} 秒。')
        self.a.log('video-duration-row', {'rowid': rowid, 'seconds': round(seconds, 2),
                                          'expected': expected_seconds})
        return seconds

    def assert_latest_video_duration(self, expected_seconds, tolerance=5, timeout=900):
        """等待传输和缩略图刷新，读取视频卡片显示的 mm:ss。"""
        import time
        deadline = time.monotonic() + timeout
        durations = []
        while True:
            self.open()
            values = [e.text.strip() for e in self.d.find_elements(
                'xpath', f"//*[@package='{self.package}' and @text]") if e.is_displayed()]
            durations = []
            for value in values:
                if re.fullmatch(r'\d{1,2}:\d{2}', value):
                    minute, second = map(int, value.split(':'))
                    durations.append((minute * 60 + second, value))
            matches = [(seconds, value) for seconds, value in durations
                       if abs(seconds - expected_seconds) <= tolerance]
            if matches:
                break
            if time.monotonic() >= deadline:
                raise AssertionError(
                    f'等待 {timeout} 秒后视频缩略图仍未显示 {expected_seconds}±{tolerance} 秒；'
                    f'实际时长：{[value for _, value in durations]}。')
            time.sleep(min(10, max(0, deadline - time.monotonic())))
        actual, shown = matches[0]
        self.a.log('video-thumbnail-duration', {'actual': actual, 'shown': shown, 'expected': expected_seconds})

    def play_pause(self):
        from .devices import Adb
        from .errors import WaitTimeout
        phone = self.a.context['phone']
        duration = self.one('total_time_tv', '视频总时长').text
        assert duration != '00:00', f'视频总时长无效：{duration}。'
        play = self.one('play_btn', '播放视频')
        screen = self.d.get_window_size()
        # 播放入口位于画面中央，播放后的暂停键则位于底部控制栏左侧。
        # 控制栏自动隐藏时，第一次点此位置只会显示控制栏。
        pause = (int(screen['width'] * .075), int(screen['height'] * .855))

        def playing_events(since):
            # 仅取播放器 tag；全量 logcat 的最新行数可能在视频播放期间把开始事件挤掉。
            output = Adb().run('-s', phone, 'logcat', '-d', '-v', 'epoch', '-s', 'NovaPlayerView:D')
            return [(float(stamp), state) for stamp, state in re.findall(
                r'(\d+\.\d+)\s+\d+\s+\d+\s+D NovaPlayerView: onIsPlayingChanged: isPlaying = (true|false)',
                output) if float(stamp) >= since]

        def current_seconds():
            element = self.one('cur_time_tv', '视频已播时间')
            match = re.match(r'(\d+):(\d{2})', (element.text or '').strip())
            return int(match.group(1)) * 60 + int(match.group(2)) if match else 0

        started = float(Adb().shell(phone, 'date', '+%s'))
        start_seconds = current_seconds()
        play.click()
        # 主判据：播放器上报 isPlaying=true（真机确认 17 秒短视频也能正常播放）。
        # 已播时间标签只在控制栏常驻时刷新，收起后回到 00:00，不能单独作为判据。
        try:
            self.a.wait(lambda: any(state == 'true' for _, state in playing_events(started)),
                        '视频实际开始播放', 20)
        except WaitTimeout:
            end_seconds = self.a.wait(
                lambda: (lambda v: v if v > start_seconds + 1 else None)(current_seconds()),
                '视频已播时间前进', 8)
            self.a.log('video-progress-fallback', {'start': start_seconds, 'playing': end_seconds})
        self.a.capture('video-playing')

        # 播放中 UIAutomator 查询可能直到视频结束才返回，因此按屏幕比例点暂停键。
        pause_requested = float(Adb().shell(phone, 'date', '+%s'))
        for attempt in range(3):
            Adb().shell(phone, 'input', 'tap', str(pause[0]), str(pause[1]))
            try:
                self.a.wait(lambda: any(state == 'false' for _, state in playing_events(pause_requested)),
                            '视频实际暂停', 4)
                break
            except WaitTimeout:
                if attempt == 2:
                    raise
        # 新版播放器底部控制栏使用 play_btn_small；旧版仍可能使用 play_btn。
        if not (self.all('play_btn_small') or self.all('play_btn')):
            raise AssertionError('播放器已上报暂停事件，但暂停后的播放按钮未显示。')
        self.a.log('video-play-pause', {'duration': duration, 'pause_tap': pause,
                                        'events': playing_events(started)})

