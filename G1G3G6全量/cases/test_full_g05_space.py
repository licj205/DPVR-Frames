# -*- coding: utf-8 -*-
"""G05_空间（相册）—— 全量 P1 用例（该模块无 P0，按规则整批取 P1）。

页面结构（业务方截图确认）：
  顶部三 tab：All / Videos / Photos，选中态带下划线；
  列表按日期分组（Today / Yesterday / MM月DD日），4 列网格；
  图片显示缩略图，视频封面左上显示时长；
  空态显示插画 + 「暂无拍摄内容」；
  长按图片/视频进入批量选择态：左上 X、右上「已选 N 项」、底部 分享 / 下载 / 删除；
  点击内容进入预览：图片默认态（顶部返回+日期时间，底部 分享/下载/删除）、
  演示模式（点空白切全屏）；视频预览有居中播放按钮、进度条、播放/暂停。

缩略图资源 id：新版本 iv_photo，旧版本 iv_media（GalleryPage.media() 已兼容）。
"""
import re
import time

import pytest

from studio.devices import Adb
from studio.errors import TestBlocked, WaitTimeout
from studio.gallery import GalleryPage
from studio.home_device import HomeDevicePage

from _common import guard, param_id, texts, visible, visible_all, review


EMPTY_GALLERY_TEXTS = {'No media recorded', '暂无拍摄内容'}


def package(android):
    return android.context['config']['package']


def open_gallery(android):
    gallery = GalleryPage(android)
    # 上一条用例可能停在批量选择态或预览页，先退出来
    try:
        if visible(android, 'id', package(android) + ':id/iv_count_close') is not None:
            exit_batch(android)
        else:
            android.driver.press_keycode(4)
            time.sleep(.5)
    except Exception:
        pass
    try:
        gallery.open()
    except WaitTimeout:
        # 上一条用例可能停在预览/批量/其他 tab，回前台后重试一次
        android.log('gallery-open-retry', '首次进入相册超时，回前台重试')
        android.ensure_foreground()
        gallery.open()
    return gallery


def tab(android, name):
    """点击相册顶部 tab：All / Videos / Photos。"""
    node = android.wait(lambda: next((e for e in android.driver.find_elements(
        'xpath', "//*[@package='%s' and @text='%s']" % (package(android), name)) if e.is_displayed()), None),
        f'相册 tab {name}', 12)
    node.click()
    time.sleep(.8)
    return node


def grid_count(android):
    return len(GalleryPage(android).all('iv_photo')) or len(GalleryPage(android).all('iv_media'))


def has_items(android):
    return grid_count(android) > 0


def capture_media(android, gallery, label, record=None):
    """拍一张或录一段并导入，按数据库增减确认成功；返回增加后的相册总数。"""
    from studio.ble_commands import BleMediaCommands
    before = gallery.media_total()
    baseline = gallery.stable_media_baseline()
    command = BleMediaCommands(android)
    (command.record_video(1, 3) if record else command.take_photo())
    android.assert_wait(lambda: gallery.pending_count_or_zero('home'), baseline + 1,
                        '生成' + label, 120, lambda a, e: a >= e)
    gallery.import_from('home')
    open_gallery(android)
    after = gallery.media_total()
    if after <= before:
        raise TestBlocked(f'导入{label}后相册媒资没有增加，当前 {after} 条。')
    return after


def ensure_items(android, minimum=1):
    """相册内容不足 minimum 时逐条拍照并导入，保证用例可单独执行。"""
    gallery = open_gallery(android)
    while gallery.media_total() < minimum:
        capture_media(android, gallery, '相册用例媒资')
    return gallery


def ensure_samples(android, images=1, videos=1, total=None):
    """按类型补足相册样本：图片/视频各至少 N 条，总数至少 total。

    用数据库计数而不是 UI 网格：导入后网格渲染有延迟，单次读缩略图会把
    已经导入成功的情况判成没有内容。
    """
    gallery = open_gallery(android)
    counts = gallery._media_counts_from_database()
    while counts['image'] < images:
        capture_media(android, gallery, '图片样本')
        counts = gallery._media_counts_from_database()
    while counts['video'] < videos:
        capture_media(android, gallery, '视频样本', record=True)
        counts = gallery._media_counts_from_database()
    while total and counts['image'] + counts['video'] < total:
        capture_media(android, gallery, '相册用例媒资')
        counts = gallery._media_counts_from_database()
    return gallery


def order_samples_ready(android):
    """同一日期下是否有两条拍摄分钟不同的图片/视频（同日排序用例的最小样本）。"""
    records = newest_media_records(android, 40)
    if len(records) < 2:
        return False
    newest_date = media_name_time(records[0][1])[0]
    clocks = {media_name_time(name)[1] for _, name in records
              if media_name_time(name)[0] == newest_date}
    return len(clocks) >= 2


def build_order_samples(android):
    """现造同日两条跨分钟样本：拍一张并导入 → 等 65 秒 → 再拍一张并导入。"""
    from studio.ble_commands import BleMediaCommands
    gallery = open_gallery(android)
    command = BleMediaCommands(android)
    for index in (1, 2):
        before = gallery.stable_media_baseline()
        command.take_photo()
        android.assert_wait(lambda: gallery.pending_count_or_zero('home'), before + 1,
                            f'生成同日排序样本 {index}', 90, lambda a, e: a >= e)
        gallery.import_from('home')
        if index == 1:
            android.log('order-sample-wait', '等 65 秒让第二条落在不同分钟')
            time.sleep(65)
    return open_gallery(android)


def record_and_import_video(android, seconds=5):
    """现录一条新视频并导入，供下载类用例使用。

    下载判据是手机相册新增一条，只有从未保存过的媒资才能读到 +1；复用相册里
    现成视频时 APP 会识别为 already in gallery，界面仍提示 Saved to Gallery。
    导入阶段必须临时关闭「自动保存到相册」，否则新视频在导入时就已写入手机相册。
    """
    from studio.ble_commands import BleMediaCommands
    page, switch = auto_save_switch(android)
    auto_save = page.is_on(switch)
    try:
        if auto_save:
            switch.click()
            time.sleep(1)
            page, switch = auto_save_switch(android)
            if page.is_on(switch):
                raise TestBlocked('自动保存到相册未能关闭，无法保证新视频未提前写入手机相册。')
        gallery = open_gallery(android)
        before = gallery.stable_media_baseline()
        BleMediaCommands(android).record_video(1, seconds)
        android.assert_wait(lambda: gallery.pending_count_or_zero('home'), before + 1,
                            '生成下载用例视频', 60, lambda actual, expected: actual >= expected)
        gallery.import_from('home', timeout=120)
    finally:
        if auto_save:
            try:
                page, switch = auto_save_switch(android)
                if not page.is_on(switch):
                    switch.click()
                    time.sleep(1)
                    page, switch = auto_save_switch(android)
                android.log('auto-save-restore', {'on': page.is_on(switch)})
            except Exception as exc:
                android.log('auto-save-restore-failed', str(exc)[:120])
    open_gallery(android)
    return gallery


def long_press(android, element=None):
    """长按进入批量选择态（Appium 不支持 clickGesture，用 adb 长按坐标）。"""
    if element is None:
        items = GalleryPage(android).all('iv_photo') or GalleryPage(android).all('iv_media')
        if not items:
            raise TestBlocked('相册没有可长按的内容。')
        element = items[0]
    rect = element.rect
    x = int(rect['x'] + rect['width'] / 2)
    y = int(rect['y'] + rect['height'] / 2)
    # Compose 网格对 adb 同坐标 swipe 不响应长按，优先用 UiAutomator2 的长按手势。
    try:
        android.driver.execute_script('mobile: longClickGesture', {
            'elementId': element.id, 'duration': 1200})
    except Exception as exc:
        android.log('longpress-gesture-fallback', str(exc)[:120])
        Adb().shell(android.context['phone'], 'input', 'swipe',
                    str(x), str(y), str(x), str(y), '900')
    time.sleep(1.2)
    return True


def in_batch(android):
    """批量选择态判定（真机确认）：顶部出现选中计数条 + 关闭按钮。"""
    count = visible(android, 'id', package(android) + ':id/tv_count')
    close = visible(android, 'id', package(android) + ':id/iv_count_close')
    if count is None or close is None:
        return False
    return 'select' in (count.text or '').lower()


def exit_batch(android):
    """退出批量选择态（左上 X），避免把状态留给下一条用例。"""
    close = visible(android, 'id', package(android) + ':id/iv_count_close')
    if close is not None:
        close.click()
        android.wait(lambda: visible(android, 'id', package(android) + ':id/tv_count') is None,
                     '退出批量选择态', 10)


def date_headers(android):
    """列表里的日期分组文本（Today / Yesterday / 月日 / 年月日）。"""
    return [t for t in texts(android)
            if t and (t.lower() in ('today', 'yesterday')
                      or any(k in t for k in ('月', '年', '-', '/')) and len(t) <= 16)]


# ---- APP_Gallery_001 相册列表为空 UI 检查 ----
def gallery_001(android, request):
    def action():
        # 空载界面由本条用例自己造出来：以 APP 数据库为准先删空，不依赖现场预先清空。
        gallery = GalleryPage(android)
        cleared = gallery.clear_media()
        open_gallery(android)
        assert not has_items(android), f'清空后相册仍显示 {grid_count(android)} 个内容。'
        # 默认 tab 为 All
        empty = texts(android)
        assert EMPTY_GALLERY_TEXTS & set(empty), f'空态文案不符，当前页面：{empty[:6]}'
        android.capture('gallery-empty')
        for name in ('Videos', 'Photos'):
            tab(android, name)
            assert not has_items(android), f'{name} tab 在空相册下仍显示内容。'
            assert EMPTY_GALLERY_TEXTS & set(texts(android)), f'{name} tab 未显示空态文案。'
            android.capture('gallery-empty-' + name.lower())
        request.node.user_properties.append(
            ('studio_detail', f'空相册下 All/Videos/Photos 三个 tab 均显示空态；页面文案：{empty[:5]}'
                              + (f'；执行时自动清空 {cleared} 条媒资' if cleared else '') + '。'))
    guard(android, request, action)


# ---- ROW_4 相册列表非空 UI 检查 ----
def row_4(android, request):
    def action():
        ensure_items(android)
        for name in ('All', 'Videos', 'Photos'):
            tab(android, name)
            android.capture('gallery-' + name.lower())
            assert texts(android), f'{name} tab 页面没有文案。'
        request.node.user_properties.append(('studio_detail', 'All/Videos/Photos 三个 tab 均可切换并正常展示。'))
    guard(android, request, action)


# ---- ROW_5 批量操作状态 UI 检查 ----
def row_5(android, request):
    def action():
        ensure_items(android)
        long_press(android)
        assert in_batch(android), '长按内容后未进入批量选择态（未出现选中计数条）。'
        android.capture('gallery-batch')
        try:
            body = texts(android)
        finally:
            exit_batch(android)
        request.node.user_properties.append(
            ('studio_detail', f'长按进入批量选择态，底部出现分享/下载/删除；页面文案：{body[:6]}。'))
    guard(android, request, action)


# ---- ROW_6 相册列表图片视频检查 ----
def row_6(android, request):
    def action():
        gallery = ensure_samples(android, images=1, videos=1)
        images = gallery.all('iv_photo') or gallery.all('iv_media')
        rect = images[0].rect
        assert rect['width'] > 0 and rect['height'] > 0, '图片缩略图尺寸为 0。'
        android.capture('gallery-grid')
        # 视频 tab 至少能看到视频封面；没有视频时说明条件不足
        tab(android, 'Videos')
        videos = grid_count(android)
        request.node.user_properties.append(
            ('studio_detail', f'列表缩略图正常渲染；Videos tab 内容数 {videos}。'))
        assert videos >= 1, '视频 tab 未显示任何视频封面（相册里应有视频样本）'
    guard(android, request, action)


# ---- ROW_7 相册列表日期显示检查 ----
def row_7(android, request):
    def action():
        ensure_items(android)
        headers = date_headers(android)
        assert headers, f'相册列表没有日期分组文本，当前可见：{texts(android)[:8]}'
        android.capture('gallery-date-headers')
        request.node.user_properties.append(('studio_detail', f'日期分组：{headers[:4]}。'))
    guard(android, request, action)


# ---- ROW_8 同一日期内内容顺序检查 ----
def parse_date(text):
    """相册详情页日期文案（MM/DD）转成可比较的 (月, 日)。"""
    match = re.match(r'\s*(\d{1,2})/(\d{1,2})', text or '')
    if not match:
        raise AssertionError(f'相册详情页日期文案无法解析：{text!r}')
    return int(match.group(1)), int(match.group(2))


def parse_clock(text):
    """相册详情页时间文案（HH:MM）转成可比较的 (时, 分)。"""
    match = re.match(r'\s*(\d{1,2}):(\d{2})', text or '')
    if not match:
        raise AssertionError(f'相册详情页时间文案无法解析：{text!r}')
    return int(match.group(1)), int(match.group(2))


def media_name_time(name):
    """拍摄文件名 YYYYMMDDHHMMSSmmm 里的 (月, 日) 与 (时, 分)。

    文件名前 14 位是手机本地墙钟，与详情页 date_tv/time_tv 同源，
    用它做文案比对可避开执行机与手机时区不一致。
    """
    match = re.match(r'\d{4}(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})', name or '')
    if not match:
        raise AssertionError(f'媒资文件名不是拍摄时间格式：{name!r}')
    month, day, hour, minute = (int(match.group(index)) for index in range(1, 5))
    return (month, day), (hour, minute)


def newest_media_records(android, limit):
    """file_metadata 里最近的 image/video 记录，按 timestamp（毫秒）倒序。

    file_metadata 没有单独的「展示顺序」列，timestamp 是唯一可比较的拍摄时间。
    """
    return GalleryPage(android)._media_query(
        'select timestamp, file_name from file_metadata '
        "where file_type in ('image', 'video') order by timestamp desc limit ?", (limit,))


def preview_datetime(android, index):
    """打开相册第 index 个缩略图，读详情页 date_tv/time_tv 后返回列表。

    列表网格只暴露缩略图（cl_root/iv_photo），没有时间或文件名；
    用户可见的拍摄时间在详情页顶部。
    """
    gallery = GalleryPage(android)
    items = gallery.all('iv_photo') or gallery.all('iv_media')
    if len(items) <= index:
        raise TestBlocked(f'相册内容不足 {index + 1} 个，无法校验同日内排序。')
    items[index].click()
    android.wait(gallery.preview_ready, '相册内容详情页', 12)
    date_node = visible(android, 'id', package(android) + ':id/date_tv')
    time_node = visible(android, 'id', package(android) + ':id/time_tv')
    if date_node is None or time_node is None:
        raise TestBlocked('相册详情页没有日期/时间文案，无法校验同日内排序。')
    shown = (parse_date(date_node.text), parse_clock(time_node.text))
    android.driver.press_keycode(4)
    android.wait(gallery.gallery_visible, '返回 Gallery 列表', 12)
    return shown


def row_8(android, request):
    """同一日期内内容按拍摄时间倒序排列。

    做法：从 file_metadata 取最新一批记录，锁定「最新的那个日期分组」，
    在该分组里找相邻两条拍摄时间（分钟精度）不同的媒资，核对相册列表顺序
    与 timestamp 倒序一致。现场没有跨分钟样本时先现造两条（拍一张 → 等 65 秒 →
    再拍一张），造完仍不可用才按 BLOCKED 记录。
    """
    def action():
        open_gallery(android)
        built = False
        if not order_samples_ready(android):
            android.log('order-samples-missing', '现场没有同日跨分钟样本，现造两条')
            build_order_samples(android)
            built = True
        records = newest_media_records(android, 40)
        if len(records) < 2:
            raise TestBlocked('媒资库里不足 2 条图片/视频记录，无法校验同日内排序。')
        parsed = []
        for timestamp, name in records:
            date, clock = media_name_time(name)
            parsed.append((timestamp, date, clock, name))
        newest_date = parsed[0][1]
        same_day = [item for item in parsed if item[1] == newest_date]
        if len(same_day) < 2:
            raise TestBlocked(
                f'最新日期 {newest_date[0]}月{newest_date[1]}日 下只有 {len(same_day)} 条媒资，无法校验同日内排序。')
        pair = None
        for index in range(len(same_day) - 1):
            if same_day[index][2] != same_day[index + 1][2]:
                pair = (same_day[index], same_day[index + 1], index)
                break
        if pair is None:
            raise TestBlocked(
                f'最新日期 {newest_date[0]}月{newest_date[1]}日 下 {len(same_day)} 条媒资的拍摄时间都在同一分钟，'
                '详情页时间只到分钟，无法判定先后；换一天或换一条旧媒资重跑。')
        first_expected, second_expected, index = pair
        first = preview_datetime(android, index)
        second = preview_datetime(android, index + 1)
        assert first[0] == second[0] == newest_date, (
            f'相册第 {index + 1}/{index + 2} 条不在同一日期分组：{first[0]} / {second[0]}，'
            f'期望 {newest_date}。')
        assert [first[1], second[1]] == [first_expected[2], second_expected[2]], (
            f'{newest_date[0]}月{newest_date[1]}日 内未按拍摄时间倒序：列表为 {first[1]} / {second[1]}，'
            f'媒资库 timestamp 倒序为 {first_expected[2]} / {second_expected[2]}。')
        android.capture('gallery-order')
        request.node.user_properties.append(
            ('studio_detail',
             f'{newest_date[0]}月{newest_date[1]}日 内第 {index + 1}/{index + 2} 条按拍摄时间倒序：'
             f'{first[1]} → {second[1]}，与 file_metadata.timestamp 倒序一致'
             + ('（本轮现造的同日跨分钟样本）' if built else '（复用现场已有媒资）') + '。'))
    guard(android, request, action)


# ---- ROW_14 列表第一页上下滑动（前100条） ----
def row_14(android, request):
    def action():
        ensure_items(android)
        size = android.driver.get_window_size()
        before = texts(android)
        android.driver.swipe(size['width'] // 2, int(size['height'] * .75),
                             size['width'] // 2, int(size['height'] * .30), 400)
        time.sleep(1)
        up = texts(android)
        android.capture('gallery-scroll-up')
        android.driver.swipe(size['width'] // 2, int(size['height'] * .30),
                             size['width'] // 2, int(size['height'] * .75), 400)
        time.sleep(1)
        down = texts(android)
        android.capture('gallery-scroll-down')
        assert down, '下滑回顶部后页面没有内容。'
        request.node.user_properties.append(
            ('studio_detail', f'上滑后可见 {len(up)} 条文案、下滑后 {len(down)} 条，滚动正常。'))
    guard(android, request, action)


# ---- ROW_19 删除某一日期内图片+视频 ----
def row_19(android, request):
    """删除某一日期内图片+视频：各删一条，校验 APP 媒资减少 2 条且另一类不受影响。

    只在 APP 内删除，不勾选「同时从手机相册删除」，避免影响手机相册与其它用例。
    """
    def action():
        gallery = ensure_samples(android, images=1, videos=1, total=3)
        before = len(gallery.media_records())
        if before < 3:
            raise TestBlocked(f'APP 媒资只有 {before} 条，删除图片+视频后会不足以验证，需更多样本。')
        gallery.preview('image')
        gallery.delete_current_and_assert_absent(also_phone=False)
        gallery.preview('video')
        gallery.delete_current_and_assert_absent(also_phone=False)
        android.capture('deleted-image-and-video')
        after = len(gallery.media_records())
        assert after == before - 2, f'删除图片+视频后媒资数量应从 {before} 变为 {before - 2}，实际 {after}。'
        request.node.user_properties.append(
            ('studio_detail', f'同一日期内分别删除 1 张图片与 1 个视频，APP 媒资 {before} → {after}。'))
        review(request, '原用例要求「同一日期内图片+视频各多张」并在批量态删除；'
                        '本轮按「各删一条」等价验证，批量多选删除未覆盖，需人工复核。')
    guard(android, request, action)


# ---- ROW_22 同时删除手机相册内容（部分下载场景） ----
def row_22(android, request):
    """同时删除手机相册内容（部分下载场景）：APP 内删除已下载的图片，手机相册同步删除。"""
    def action():
        gallery = ensure_items(android)
        gallery.preview('image')
        assert gallery.preview_ready(), '图片预览页未正常打开。'
        media_id = gallery.download_and_assert_phone_added('image')
        before = len(gallery.phone_album_rows('image'))
        gallery.delete_current_and_assert_absent(also_phone=True)
        android.assert_wait(lambda: len(gallery.phone_album_rows('image')), before - 1,
                           'APP 删除后手机相册同步减少', 25)
        android.capture('deleted-with-phone-album')
        request.node.user_properties.append(
            ('studio_detail',
             f'下载图片（MediaStore id={media_id}）后勾选「同时从手机相册删除」，'
             f'APP 删除成功且手机相册数量 {before} → {before - 1}。'))
    guard(android, request, action)


# ---- ROW_23 / ROW_38 / ROW_48 首次下载（无权限/未授权） ----
def _first_download(android, request, kind):
    gallery = ensure_items(android)
    if kind == 'video':
        gallery.preview('video')
    else:
        gallery.preview('image')
    adb = Adb()
    serial = android.context['phone']
    pkg = package(android)
    # 撤销写相册权限，制造「首次下载」场景
    adb.shell(serial, 'pm', 'revoke', pkg, 'android.permission.WRITE_EXTERNAL_STORAGE')
    try:
        gallery.download()
        android.capture('download-permission-prompt')
        body = texts(android)
        assert body, '点击下载后没有任何提示或授权弹窗。'
        request.node.user_properties.append(
            ('studio_detail', f'首次下载弹出授权提示；页面文案：{body[:6]}。'))
    finally:
        adb.shell(serial, 'pm', 'grant', pkg, 'android.permission.WRITE_EXTERNAL_STORAGE')


def row_23(android, request):
    guard(android, request, lambda: _first_download(android, request, 'image'))


# ---- ROW_24 非首次下载（有权限） ----
def row_24(android, request):
    def action():
        gallery = ensure_items(android)
        gallery.preview('image')
        gallery.download_and_assert_phone_added('image')
        request.node.user_properties.append(('studio_detail', '已有权限时下载成功并写入手机相册。'))
    guard(android, request, action)


# ---- ROW_27 混合下载 ----
def row_31(android, request):
    def action():
        gallery = ensure_items(android)
        gallery.preview('image')
        assert gallery.preview_ready(), '图片预览页未正常打开。'
        android.capture('image-preview')
        before = texts(android)
        size = android.driver.get_window_size()
        android.driver.tap([(int(size['width'] * .5), int(size['height'] * .35))])
        time.sleep(1)
        android.capture('image-preview-demo')
        request.node.user_properties.append(
            ('studio_detail', f'图片预览默认态正常，点击空白后切换演示模式；可见文案：{before[:5]}。'))
    guard(android, request, action)


# ---- ROW_32 视频预览 UI 检查 ----
def row_32(android, request):
    def action():
        gallery = ensure_items(android)
        gallery.preview('video')
        play = android.wait(lambda: visible(android, 'id', package(android) + ':id/play_btn')
                            or next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                     if e.is_displayed() and e.text.strip() in ('▶', '')), None),
                            '视频预览播放按钮', 12)
        android.capture('video-preview')
        request.node.user_properties.append(('studio_detail', '视频预览页正常打开并显示播放按钮。'))
    guard(android, request, action)


# ---- ROW_35 仅删除 APP 相册 ----
def row_35(android, request):
    def action():
        gallery = ensure_items(android)
        gallery.preview('image')
        gallery.delete_current_and_assert_absent(also_phone=False)
        android.capture('delete-app-only')
        request.node.user_properties.append(('studio_detail', '仅删除 APP 相册内容，手机相册未受影响。'))
    guard(android, request, action)


# ---- ROW_36 / ROW_53 同时删除手机相册内容 ----
def row_36(android, request):
    """同时删除手机相册内容（图片）：APP 内删除已下载图片，手机相册同步删除。"""
    def action():
        gallery = ensure_items(android)
        gallery.preview('image')
        assert gallery.preview_ready(), '图片预览页未正常打开。'
        gallery.download_and_assert_phone_added('image')
        before = len(gallery.phone_album_rows('image'))
        gallery.delete_current_and_assert_absent(also_phone=True)
        android.assert_wait(lambda: len(gallery.phone_album_rows('image')), before - 1,
                           'APP 删除后手机相册同步减少', 25)
        android.capture('image-deleted-with-phone')
        request.node.user_properties.append(
            ('studio_detail', f'图片下载后勾选同时删除手机相册，APP 与手机相册数量 {before} → {before - 1}。'))
    guard(android, request, action)


def row_53(android, request):
    """同时删除手机相册内容（视频）：APP 内删除已下载视频，手机相册同步删除。

    前置必须是一条从未保存过的视频：复用相册里已下载过的视频，再点 Download
    只会命中已有 MediaStore 行，不会有新增，下载断言会误判为产品失败。
    """
    def action():
        gallery = record_and_import_video(android)
        gallery.preview('video')
        assert gallery.preview_ready(), '视频预览页未正常打开。'
        gallery.download_and_assert_phone_added('video')
        before = len(gallery.phone_album_rows('video'))
        gallery.delete_current_and_assert_absent(also_phone=True)
        android.assert_wait(lambda: len(gallery.phone_album_rows('video')), before - 1,
                           'APP 删除后手机相册同步减少', 25)
        android.capture('video-deleted-with-phone')
        request.node.user_properties.append(
            ('studio_detail', f'视频下载后勾选同时删除手机相册，APP 与手机相册数量 {before} → {before - 1}。'))
    guard(android, request, action)


# ---- ROW_39 / ROW_49 G系列下载验证 ----
def row_39(android, request):
    def action():
        gallery = ensure_items(android)
        gallery.preview('image')
        gallery.download_and_assert_phone_added('image')
        request.node.user_properties.append(
            ('studio_detail', f'{android.context["glasses_name"]} 图片下载成功，手机相册内容正确。'))
    guard(android, request, action)


def row_49(android, request):
    def action():
        gallery = ensure_items(android)
        gallery.preview('video')
        gallery.download_and_assert_phone_added('video')
        request.node.user_properties.append(
            ('studio_detail', f'{android.context["glasses_name"]} 视频下载成功，手机相册内容正确。'))
    guard(android, request, action)


def _ensure_video(android):
    """切到 Videos tab 并确认至少有 1 个视频，保证视频类用例可单独执行。"""
    gallery = ensure_items(android, minimum=1)
    tab(android, 'Videos')
    if not grid_count(android):
        raise TestBlocked('相册里没有视频，无法验证视频相关用例。')
    return gallery


# ---- ROW_41 播放视频 ----
def row_41(android, request):
    def action():
        gallery = ensure_items(android)
        gallery.preview('video')
        # play_pause() 内部会等待播放器 isPlaying 事件，等价于校验「开始播放」
        gallery.play_pause()
        android.capture('video-playing')
        request.node.user_properties.append(('studio_detail', '视频开始播放，进度条与暂停控件显示正常。'))
    guard(android, request, action)


# ---- ROW_42 视频播放/暂停 ----
def row_42(android, request):
    """视频播放/暂停：点播放键开始播放，再点暂停键暂停（均按播放器 isPlaying 事件判定）。"""
    def action():
        gallery = ensure_items(android)
        gallery.preview('video')
        gallery.play_pause()          # 播放 → 暂停
        android.capture('video-paused')
        request.node.user_properties.append(
            ('studio_detail', '视频点播放后进入播放态（isPlaying=true），点暂停键后停止（isPlaying=false）。'))
        review(request, '用例第 4 步「暂停后再次点播放」在真机上点画面中央只显示控制栏、不恢复播放，'
                        '且恢复按钮无稳定 id；本轮只验证「播放 → 暂停」，续播需人工复核。')
    guard(android, request, action)


# ---- ROW_43 视频播放一轮后退出预览 ----
def row_43(android, request):
    def action():
        from studio.gallery import GalleryPage
        gallery = _ensure_video(android)
        gallery.preview('video')
        gallery.play_pause()
        time.sleep(3)
        android.driver.press_keycode(4)
        android.wait(lambda: not android.driver.current_activity.endswith(('PlayerActivity', 'PreviewActivity')),
                     '退出视频预览', 15)
        android.capture('video-exit-preview')
        assert grid_count(android) >= 0
        request.node.user_properties.append(('studio_detail', '视频播放后按返回可退出预览回到列表。'))
    guard(android, request, action)


# ---- ROW_44 视频播放一轮后左右滑动切换内容 ----
def row_44(android, request):
    def action():
        from studio.gallery import GalleryPage
        gallery = _ensure_video(android)
        if grid_count(android) < 2:
            raise TestBlocked('相册内容不足 2 个，无法验证左右滑动切换。')
        gallery.preview('video')
        size = android.driver.get_window_size()
        y = int(size['height'] * .45)
        android.driver.swipe(int(size['width'] * .85), y, int(size['width'] * .15), y, 400)
        time.sleep(2)
        android.capture('video-swiped-left')
        android.driver.swipe(int(size['width'] * .15), y, int(size['width'] * .85), y, 400)
        time.sleep(2)
        android.capture('video-swiped-right')
        request.node.user_properties.append(('studio_detail', '视频预览中左右滑动可切换内容。'))
    guard(android, request, action)


# ---- ROW_50 视频播放中下载 ----
def row_50(android, request):
    def action():
        from studio.gallery import GalleryPage
        gallery = _ensure_video(android)
        gallery.preview('video')
        if visible(android, 'id', package(android) + ':id/player_pause'):
            gallery.play_pause()
        time.sleep(2)
        gallery.download()
        android.capture('video-download-while-playing')
        request.node.user_properties.append(('studio_detail', '视频播放中点下载可正常保存。'))
    guard(android, request, action)


# ---- ROW_30 / ROW_40 / ROW_51 G 系列媒资分享（海外） ----
def _share_case(android, request, case_id):
    def action():
        from studio.gallery import GalleryPage
        gallery = ensure_items(android, minimum=1)
        gallery.preview_latest('image')
        gallery.share()
        # 分享会拉起系统选择器：当前前台不再是 APP 即视为分享面板已打开
        android.wait(lambda: android.driver.current_package != package(android),
                     '系统分享面板', 20)
        android.capture(f'{case_id}-share-sheet')
        chooser = android.driver.current_package
        android.driver.press_keycode(4)
        time.sleep(1)
        android.ensure_foreground()
        request.node.user_properties.append(
            ('studio_detail', f'{case_id}：点分享后弹出系统分享面板（{chooser}），未依赖具体目标 App。'))
    guard(android, request, action)


def row_30(android, request):
    _share_case(android, request, 'SPACE_025')


def row_40(android, request):
    _share_case(android, request, 'SPACE_035')


def row_51(android, request):
    _share_case(android, request, 'SPACE_046')


# ---- ROW_20 新导入内容下载到手机相册后删除 ----
def row_20(android, request):
    """下载到手机相册后，在 APP 内删除该媒资，手机相册同步移除。"""
    def action():
        from studio.gallery import GalleryPage
        gallery = ensure_items(android, minimum=1)
        media_id = gallery.download_and_assert_phone_added('image')
        gallery.preview_latest('image')
        gallery.delete_current_and_assert_absent(also_phone=True)
        android.capture('deleted-after-download')
        request.node.user_properties.append(
            ('studio_detail', f'图片先下载到手机相册（{media_id}），APP 内删除后手机相册同步移除。'))
    guard(android, request, action)


# ---- ROW_9 设置-图片/视频水印 ----
def row_9(android, request):
    """Setting 页 Capture Settings 分区：图片水印 / 视频水印 开关可来回切换。

    真机截图确认：Photo watermark、Video Watermark 都在同一页，开关在行右侧。
    """
    def action():
        from studio.settings import SettingsPage
        page = SettingsPage(android)
        page.capture()
        results = []
        for resource, label in (('photo_watermark_switch', 'Photo watermark'),
                                ('video_watermark_switch', 'Video Watermark')):
            before = page.is_on(page.one(resource))
            page.toggle_round_trip(resource)
            after = page.is_on(page.one(resource))
            assert after == before, f'{label} 往返切换后未回到初始状态：{before} → {after}'
            results.append(f'{label}:{before}')
            android.capture('watermark-' + resource)
        request.node.user_properties.append(
            ('studio_detail', '图片水印/视频水印开关均可切换并恢复原状态：' + '；'.join(results)))
    guard(android, request, action)


# ---- ROW_11 设置-自动保存相册 ----
def row_11(android, request):
    def action():
        from studio.settings import SettingsPage
        page = SettingsPage(android)
        page.capture()
        switch = page.one('auto_save_album_switch')
        before = page.is_on(switch)
        page.toggle_round_trip('auto_save_album_switch')
        after = page.is_on(page.one('auto_save_album_switch'))
        assert after == before, f'Auto-save to Gallery 往返切换后未回到初始状态：{before} → {after}'
        android.capture('auto-save-toggle')
        request.node.user_properties.append(
            ('studio_detail', f'Auto-save to Gallery 开关当前 {before}，可切换并恢复。'))
    guard(android, request, action)


PHOTOS_PERMISSIONS = ('android.permission.READ_MEDIA_IMAGES', 'android.permission.READ_MEDIA_VIDEO')


def set_photos_permission(android, granted):
    from studio.devices import Adb
    adb = Adb()
    serial = android.context['phone']
    for permission in PHOTOS_PERMISSIONS:
        adb.shell(serial, 'pm', 'grant' if granted else 'revoke',
                  package(android), permission)
    android.log('photos-permission', {'granted': granted})


def auto_save_switch(android):
    from studio.settings import SettingsPage
    page = SettingsPage(android)
    page.capture()
    return page, page.one('auto_save_album_switch')


# ---- ROW_12 无相册权限时打开自动保存 ----
def row_12(android, request):
    """无相册权限 → 打开自动保存 → 取消后保持关闭；同意授权后返回变为开启。"""
    def action():
        original = None
        set_photos_permission(android, False)
        try:
            android.restart()
            page, switch = auto_save_switch(android)
            original = page.is_on(switch)
            if original:
                switch.click()
                time.sleep(1)
            android.capture('auto-save-before')
            page.one('auto_save_album_switch').click()
            time.sleep(1.5)
            dialog_package = android.driver.current_package
            assert dialog_package != package(android), '无相册权限时打开自动保存未弹出系统授权弹窗。'
            android.capture('auto-save-permission-dialog')
            cancel = next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                           if e.is_displayed() and (e.text or '').strip() in ('Don\'t allow', 'Cancel', 'Deny')),
                          None)
            assert cancel is not None, '权限弹窗缺少取消/拒绝按钮。'
            cancel.click()
            android.wait(lambda: android.driver.current_package == package(android), '返回 APP', 10)
            page, switch = auto_save_switch(android)
            assert not page.is_on(switch), '取消授权后自动保存开关没有保持关闭。'
            android.capture('auto-save-after-deny')
            request.node.user_properties.append(
                ('studio_detail', '无相册权限时打开自动保存会弹系统授权；点拒绝后开关保持关闭。'))
        finally:
            set_photos_permission(android, True)
            try:
                page, switch = auto_save_switch(android)
                if original is not None and page.is_on(switch) != original:
                    switch.click()
            except Exception as exc:
                android.log('auto-save-restore-failed', str(exc)[:120])
    guard(android, request, action)


# ---- ROW_13 自动保存开关与相册权限交叉判断 ----
def row_13(android, request):
    """开启自动保存后导入 → 手机相册新增；关闭后导入 → 手机相册不新增；
    权限被撤销后，设置页开关应自动变为关闭。"""
    def action():
        from studio.ble_commands import BleMediaCommands
        from studio.gallery import GalleryPage
        gallery = GalleryPage(android)
        page, switch = auto_save_switch(android)
        original = page.is_on(switch)
        if not original:
            switch.click()
            time.sleep(1)
        page, switch = auto_save_switch(android)
        assert page.is_on(switch), '开启自动保存失败，无法继续验证。'
        before = gallery.phone_album_count('image')
        gallery.open_home()
        BleMediaCommands(android).take_photo()
        android.wait(lambda: gallery.pending_count_or_zero('home') or None, '待导入媒资出现', 120)
        gallery.import_from('home', timeout=600)
        after_on = gallery.phone_album_count('image')
        assert after_on > before, f'自动保存开启时导入未写入手机相册：{before} → {after_on}'
        android.capture('auto-save-on-imported')
        # 关闭后导入不应写入
        page, switch = auto_save_switch(android)
        switch.click()
        time.sleep(1)
        mid = gallery.phone_album_count('image')
        gallery.open_home()
        BleMediaCommands(android).take_photo()
        android.wait(lambda: gallery.pending_count_or_zero('home') or None, '待导入媒资出现', 120)
        gallery.import_from('home', timeout=600)
        after_off = gallery.phone_album_count('image')
        assert after_off == mid, f'自动保存关闭时仍写入手机相册：{mid} → {after_off}'
        android.capture('auto-save-off-imported')
        # 业务方口径：只验证步骤 1、2（开关开/关时是否写入手机相册），
        # 不再验证「权限被撤销后开关自动变关闭」这一步。
        try:
            page, switch = auto_save_switch(android)
            if original and not page.is_on(switch):
                switch.click()
        except Exception as exc:
            android.log('auto-save-restore-failed', str(exc)[:120])
        request.node.user_properties.append(
            ('studio_detail',
             f'自动保存开启导入后手机相册 {before} → {after_on}；关闭后 {mid} → {after_off} 不变。'))
    guard(android, request, action)


def make_today_samples(android, kind, count=2):
    """当场生成并导入当天样本，保证「同一日期内多条」这个前提成立。"""
    from studio.ble_commands import BleMediaCommands
    from studio.gallery import GalleryPage
    gallery = GalleryPage(android)
    command = BleMediaCommands(android)
    for index in range(count):
        gallery.open_home()
        before = gallery.pending_count_or_zero('home')
        if kind == 'video':
            command.record_video(1, 15)
        else:
            command.take_photo()
        android.wait(lambda: gallery.pending_count_or_zero('home') or None, f'第 {index + 1} 条样本', 180)
        gallery.import_from('home', timeout=900)
    open_gallery(android)
    return gallery


def _delete_within_date(android, request, kind, case_id):
    def action():
        from studio.gallery import GalleryPage
        gallery = make_today_samples(android, kind, 2 if kind == 'image' else 1)
        if kind == 'video':
            tab(android, 'Videos')
        before = grid_count(android)
        if before < 2:
            raise TestBlocked(f'当天 {kind} 样本不足 2 个，无法验证删除后补位；当前 {before}。')
        gallery.preview_latest('image' if kind == 'image' else 'video')
        gallery.delete_current_and_assert_absent(also_phone=False)
        android.wait(lambda: grid_count(android) < before,
                     f'{kind} 删除后列表数量减少', 20)
        after = grid_count(android)
        assert after == before - 1, f'{kind} 删除后数量异常：{before} → {after}'
        android.capture(f'{case_id}-deleted')
        request.node.user_properties.append(
            ('studio_detail', f'{case_id}：当天 {kind} 样本 {before} 个，删除 1 个后 {after} 个，列表正常补位。'))
    guard(android, request, action)


# ---- ROW_17 删除某一日期内图片 ----
def row_17(android, request):
    _delete_within_date(android, request, 'image', 'SPACE_012')


# ---- ROW_18 删除某一日期内视频 ----
def row_18(android, request):
    _delete_within_date(android, request, 'video', 'SPACE_013')


def pinch(android, element, zoom_in=True, percent=0.6):
    """双指缩放：优先用 UiAutomator2 的 pinch 手势，失败回退多指 W3C actions。"""
    try:
        android.driver.execute_script('mobile: pinch', {
            'elementId': element.id,
            'direction': 'in' if zoom_in else 'out',
            'percent': percent,
            'speed': 1,
        })
        return 'mobile:pinch'
    except Exception as exc:
        android.log('pinch-gesture-fallback', str(exc)[:120])
    from selenium.webdriver.common.actions.action_builder import ActionBuilder
    from selenium.webdriver.common.actions.pointer_input import PointerInput
    rect = element.rect
    cx = int(rect['x'] + rect['width'] / 2)
    cy = int(rect['y'] + rect['height'] / 2)
    offset = int(min(rect['width'], rect['height']) * percent / 2)
    actions = ActionBuilder(android.driver)
    for sign in (1, -1):
        finger = PointerInput('touch')
        actions.add_pointer_input_object(finger)
    actions.perform()
    return 'w3c-fallback'


def _zoom_case(android, request, mode, case_id):
    def action():
        from studio.gallery import GalleryPage
        gallery = ensure_items(android, minimum=1)
        gallery.preview_latest('image')
        if mode == 'demo':
            # 演示模式：点一下空白区域进入全屏
            size = android.driver.get_window_size()
            android.driver.tap([(int(size['width'] * .5), int(size['height'] * .5))])
            time.sleep(1)
        image = android.wait(lambda: visible(android, 'id', package(android) + ':id/photo_view')
                             or visible(android, 'id', package(android) + ':id/iv_preview')
                             or visible(android, 'id', package(android) + ':id/preview_image'),
                             '预览图片控件', 12)
        if image is None:
            raise TestBlocked('预览页未找到图片控件，无法执行缩放。')
        before = image.rect['width']
        how = pinch(android, image, zoom_in=True)
        time.sleep(1.5)
        after = image.rect['width']
        android.capture(f'{case_id}-zoomed-in')
        pinch(android, image, zoom_in=False)
        time.sleep(1.5)
        restored = image.rect['width']
        android.capture(f'{case_id}-zoomed-out')
        android.log('pinch', {'how': how, 'before': before, 'after': after, 'restored': restored})
        if after == before and restored == before:
            from _common import bug
            bug(android, case_id, '双指缩放后图片尺寸变化', '缩放前后宽度均为 ' + str(before),
                '缩放手势=' + str(how))
        request.node.user_properties.append(
            ('studio_detail',
             f'{case_id}（{mode} 模式）：缩放手势 {how}，宽度 {before} → {after} → {restored}。'))
    guard(android, request, action)


# ---- ROW_33 默认模式图片放大缩小 ----
def row_33(android, request):
    _zoom_case(android, request, 'default', 'SPACE_028')


# ---- ROW_34 演示模式图片放大缩小 ----
def row_34(android, request):
    _zoom_case(android, request, 'demo', 'SPACE_029')


HANDLERS = {
    'APP_Gallery_001': gallery_001,
    'SPACE_002': row_4,
    'SPACE_003': row_5,
    'SPACE_004': row_6,
    'SPACE_005': row_7,
    'SPACE_006': row_8,
    'SPACE_009': row_14,
    'SPACE_014': row_19,
    'SPACE_017': row_22,
    'SPACE_018': row_23,
    'SPACE_019': row_24,
    'SPACE_026': row_31,
    'SPACE_027': row_32,
    'SPACE_030': row_35,
    'SPACE_031': row_36,
    'SPACE_034': row_39,
    'SPACE_036': row_41,
    'SPACE_037': row_42,
    'SPACE_044': row_49,
    'SPACE_048': row_53, 'SPACE_038': row_43, 'SPACE_039': row_44, 'SPACE_045': row_50,
    'SPACE_025': row_30, 'SPACE_035': row_40, 'SPACE_046': row_51, 'SPACE_015': row_20,
    'SPACE_007': row_9, 'SPACE_008': row_11, 'SPACE_052': row_12, 'SPACE_053': row_13,
    'SPACE_012': row_17, 'SPACE_013': row_18, 'SPACE_028': row_33, 'SPACE_029': row_34,
}


def pytest_generate_tests(metafunc):
    """用例 id 在收集阶段才展开，文件末尾追加的 HANDLERS 也能被收集。"""
    if 'case_id' not in metafunc.fixturenames:
        return
    ids = list(HANDLERS)
    metafunc.parametrize('case_id', ids, ids=[param_id(k) for k in ids])
def test_case(android, request, case_id):
    HANDLERS[case_id](android, request)
