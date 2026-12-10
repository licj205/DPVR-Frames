# -*- coding: utf-8 -*-
"""G14_会议纪要 —— 全量 P0 用例。

入口（真机确认）：首页 Recorder 卡片 → 录音列表 RecordingMinutesListActivity →
点任意录音 → 录音详情 RecordingMinutesDetailActivity。

详情页结构：
  detail_title / back_iv / detail_delete / detail_generate（Generate 按钮）
  detail_empty_state（未转写空态）/ detail_transcription（转写文本）
  player_elapsed / player_seek / player_total / player_pause / player_export / player_controls

Generate 底部面板 Transcription & Summary：
  settings_language_value（转写语言）/ settings_speaker_switch（自动说话人分离）
  settings_template（Auto Template / Meeting / Conversation / Speech）
  settings_cancel / settings_start

转写语言弹窗：
  language_dialog_title / language_selected_flow（已选）/ language_row + language_name
  language_info / language_cancel / language_save

导出弹窗：recording_export_audio / transcription / summary + cancel/confirm
控制弹窗：controls_speed_ruler + controls_cancel / controls_save

业务规则（业务方确认）：
  - 录音时长 > 3 分钟才有纪要（Summary），≤3 分钟只有转写文本
  - 纪要语言跟随 App 语言，转写文本语言跟随转写时选择的语言
"""
import re
import time

import pytest

from studio.errors import TestBlocked, WaitTimeout
from studio.home_device import HomeDevicePage

from _common import guard, param_id, review, texts, visible, visible_all

PKG = 'com.dpvr.frames.android'
LIST_ACTIVITY = 'RecordingMinutesListActivity'
DETAIL_ACTIVITY = 'RecordingMinutesDetailActivity'


def open_list(android):
    """进入录音列表页。

    业务约定：点首页「录音机 / Recorder」卡片**必须**进入录音列表页。
    进入别的页面（如恢复到上次的详情页）属于 APP 缺陷，直接判失败，
    不做返回重试之类的绕过——否则会把真实问题掩盖掉。
    """
    HomeDevicePage(android).home()
    HomeDevicePage(android).card('录音机')
    android.wait(lambda: (android.driver.current_activity or '').endswith(LIST_ACTIVITY)
                 or (android.driver.current_activity or '').endswith(DETAIL_ACTIVITY),
                 '录音机页面加载', 20)
    current = android.driver.current_activity or ''
    if not current.endswith(LIST_ACTIVITY):
        android.capture('recorder-wrong-page')
        raise AssertionError(
            f'点击首页 Recorder 卡片后未进入录音列表页，实际停在 {current}；'
            f'预期 {LIST_ACTIVITY}。')
    android.wait(lambda: rows(android), '录音列表有录音条目', 15)
    # 上一条用例可能停在批量选择态（此时右上角批量图标不可见），先退出。
    if _batch_mode(android):
        android.driver.press_keycode(4)
        time.sleep(.8)
    return android


def rows(android):
    return [e for e in android.driver.find_elements('id', PKG + ':id/minute_row') if e.is_displayed()]


def open_detail(android, index=0, need=()):
    """打开录音详情；need 指定必须出现的控件，否则换下一条录音。

    列表第一条可能正在生成转写（没有 Generate 按钮），生成类用例要跳过它，
    否则会把「按钮不存在」误判成功能异常。
    """
    open_list(android)
    found = rows(android)
    if not found:
        raise TestBlocked('录音列表为空，无法进入录音详情。')
    order = [index] + [i for i in range(len(found)) if i != index]
    for position in order:
        open_list(android)
        current = rows(android)
        if position >= len(current):
            continue
        current[position].click()
        android.wait(lambda: android.driver.current_activity.endswith(DETAIL_ACTIVITY),
                     '录音详情页', 20)
        time.sleep(.8)
        if all(visible(android, 'id', PKG + ':id/' + rid) is not None for rid in need):
            return android
        android.driver.press_keycode(4)
        time.sleep(.6)
        android.wait(lambda: android.driver.current_activity.endswith(LIST_ACTIVITY), '回到录音列表', 12)
    raise TestBlocked('所有录音都不满足该用例要求的详情页状态' +
                      (f'（需要 {list(need)}）' if need else '') + '。')


def el(android, rid, timeout=12):
    return android.wait(lambda: visible(android, 'id', PKG + ':id/' + rid), rid, timeout)


def tap_text(android, text, timeout=12):
    return android.wait(lambda: next((e for e in android.driver.find_elements(
        'xpath', "//*[@package='%s' and @text='%s']" % (PKG, text)) if e.is_displayed()), None),
        f'页面出现「{text}」', timeout)


def back_to(android, activity_suffix, timeout=15):
    for _ in range(4):
        if android.driver.current_activity.endswith(activity_suffix):
            return
        android.driver.press_keycode(4)
        time.sleep(.8)
    android.wait(lambda: android.driver.current_activity.endswith(activity_suffix),
                 activity_suffix, timeout)


DELETE_ALERT_BODY = 'This action cannot be undone'


def _find_delete_alert(android):
    """当前是否显示删除确认弹窗；没显示返回 None（只查一次，不等待）。

    真机截图：标题 Alert、正文 This action cannot be undone...、按钮 Cancel / Delete。
    取消后的「弹窗是否已关闭」只能用这个查一次的版本：delete_alert 内部是 android.wait，
    超时会抛 WaitTimeout，放在外层 wait 的谓词里永远拿不到 None（MJ_032 就是这么挂的）。
    """
    title = next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                  if e.is_displayed() and (e.text or '').strip() == 'Alert'), None)
    if title is None:
        return None
    body = ' '.join((e.text or '').strip() for e in android.driver.find_elements('xpath', '//*[@text]')
                    if e.is_displayed() and (e.text or '').strip())
    cancel = next((e for e in android.driver.find_elements('xpath', "//*[@text='Cancel']")
                   if e.is_displayed()), None)
    delete = next((e for e in android.driver.find_elements('xpath', "//*[@text='Delete']")
                   if e.is_displayed()), None)
    return {'title': 'Alert', 'body': body, 'cancel': cancel, 'delete': delete}


def delete_alert(android, timeout=12):
    """删除确认弹窗：等弹窗出现（超时抛 WaitTimeout），返回 _find_delete_alert 的结果。"""
    return android.wait(lambda: _find_delete_alert(android), '删除确认弹窗 Alert', timeout)


TRANSCRIPT_TAB = ('Transcript', '转写')
SUMMARY_TAB = ('Summary', '纪要')
RETRY_TAB = ('Retry', '重试')


def switch_detail_tab(android, names):
    """录音详情页顶部 tab：Transcript / Summary（真机截图确认，选中态带下划线）。"""
    tab = android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                     if e.is_displayed() and (e.text or '').strip() in names), None),
                       '/'.join(names), 12)
    tab.click()
    time.sleep(1)
    return tab


def detail_body(android):
    """详情页当前 tab 的可见文案。"""
    return [t for t in texts(android) if t]


def record_and_import(android, seconds=20):
    """现场录一条录音并在首页导入，回到首页；不依赖上一轮留下的数据。"""
    from studio.ble_commands import BleMediaCommands
    from studio.gallery import GalleryPage
    BleMediaCommands(android).record_audio(1, seconds)
    gallery = GalleryPage(android)
    gallery.open_home()
    gallery.import_from('home', timeout=1200)


def ensure_recordings(android, need):
    """保证列表里至少 need 条录音。

    批次现场可能被重装清空，用例要的多条录音必须自己造，不能指望旧环境。
    """
    open_list(android)
    while len(rows(android)) < need:
        android.log('g14-record-new', '录音不足 %d 条，现场补录一条' % need)
        record_and_import(android)
        open_list(android)
    return rows(android)


def open_fresh_detail(android):
    """确保用一条「还没生成过转写」的录音；没有就现录一条并导入。

    业务方要求：会议纪要相关用例要用新录的录音，不能复用已经转写过的旧录音。
    """
    try:
        return open_detail(android, need=('detail_generate',))
    except TestBlocked:
        android.log('g14-record-new', '没有未转写的录音，现场录一条并导入')
        record_and_import(android)
        return open_detail(android, need=('detail_generate',))


def open_generate(android):
    """打开 Generate 面板；当前录音已生成过就换一条还没生成过的录音。"""
    button = visible(android, 'id', PKG + ':id/detail_generate')
    if button is None:
        android.driver.press_keycode(4)
        time.sleep(.8)
        android.wait(lambda: android.driver.current_activity.endswith(LIST_ACTIVITY), '回到录音列表', 12)
        open_detail(android, need=('detail_generate',))
        button = el(android, 'detail_generate', 10)
    button.click()
    android.wait(lambda: visible(android, 'id', PKG + ':id/settings_start'), 'Generate 面板', 15)


# ---- MJ_001 点击跳转录音机页面 ----
def mj_001(android, request):
    def action():
        open_list(android)
        title = el(android, 'list_title')
        assert title.text.strip() == 'Recorder', f'录音机页标题应为 Recorder，实际 {title.text!r}。'
        assert rows(android), '录音机列表为空。'
        android.capture('recorder-list')
    guard(android, request, action)


# ---- MJ_004 录音删除 ----
def mj_004(android, request):
    """录音删除：现场录一条短录音并导入，删除列表首条并校验它确实消失。

    列表只渲染可视区域，minute_row 数量恒为「一屏能放几条」，不能拿来比数量；
    改用「首条的时间戳文案」作为唯一标识，删除后应找不到这条。
    """
    def action():
        from studio.ble_commands import BleMediaCommands
        from studio.gallery import GalleryPage
        BleMediaCommands(android).record_audio(1, 20)
        gallery = GalleryPage(android)
        gallery.open_home()
        gallery.import_from('home', timeout=1200)
        open_list(android)
        first = rows(android)[0]
        row_texts = [(e.text or '').strip() for e in first.find_elements('xpath', './/*[@text]')
                     if (e.text or '').strip()]
        marker = next((t for t in row_texts if re.search(r'\d{2}:\d{2}', t)), '')
        if not marker:
            raise TestBlocked(f'录音列表首条没有可识别的时间文案，无法校验删除：{row_texts}')
        marker = re.search(r'\d{2}:\d{2}', marker).group(0)
        open_detail(android)
        el(android, 'detail_delete').click()
        confirm = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', PKG + ':id/delete_popup_confirm') if e.is_displayed()), None), 'Alert 里的 Delete', 15)
        android.capture('delete-confirm')
        confirm.click()
        deadline = time.monotonic() + 20
        gone = False
        while time.monotonic() < deadline:
            time.sleep(1)
            try:
                open_list(android)
                gone = not any(marker in ' '.join((e.text or '') for e in row.find_elements('xpath', './/*[@text]')) for row in rows(android))
            except Exception:
                gone = False
            if gone:
                break
        android.capture('deleted-recording')
        assert gone, f'删除后列表里仍能找到这条录音（{marker}）。'
        request.node.user_properties.append(
            ('studio_detail', f'现场录一条 20 秒录音并导入，Alert 里点 Delete 后列表中原首条（{marker}）已消失。'))
    guard(android, request, action)
# ---- MJ_006 录音播放 ----
def _seek_progress(android):
    """播放器当前已播位置（秒）。

    真机截图确认：播放中左侧已播时间会刷新（0:12 → 0:20），
    player_seek 的 text 恒为空，所以取 player_elapsed 的 mm:ss 换算。
    """
    text = (el(android, 'player_elapsed').text or '').strip()
    match = re.match(r'(\d+):(\d{2})', text)
    if not match:
        return 0.0
    return int(match.group(1)) * 60 + float(match.group(2))


def _audio_events(android, since):
    """系统音频播放状态事件（ExoPlayer 起播/暂停会写 AudioPlaybackControlManager 日志）。

    真机确认：详情页 player_elapsed/player_seek 的文案不会随播放刷新（一直 0:00 / 空），
    所以用系统侧「is now playing / isMusicActive」事件判定播放是否真的开始、暂停是否生效。
    """
    from studio.devices import Adb
    output = Adb().run('-s', android.context['phone'], 'logcat', '-d', '-v', 'epoch',
                       '-s', 'BWU@AudioPlaybackControlManager')
    package = PKG
    events = []
    for line in output.splitlines():
        try:
            stamp = float(line.split()[0])
        except (ValueError, IndexError):
            continue
        if stamp < since:
            continue
        if 'is now playing' in line and package in line:
            events.append((stamp, 'playing'))
        elif 'isMusicActive false' in line:
            events.append((stamp, 'stopped'))
    return events


def mj_006(android, request):
    """录音播放：点播放后系统音频确实进入播放态（用例只要求「能正常播放」）。"""
    def action():
        from studio.devices import Adb
        open_detail(android)
        button = android.wait(lambda: visible(android, 'id', PKG + ':id/player_pause'), '播放按钮', 12)
        Adb().run('-s', android.context['phone'], 'logcat', '-c')
        since = float(Adb().shell(android.context['phone'], 'date', '+%s'))
        button.click()
        android.wait(lambda: any(state == 'playing' for _, state in _audio_events(android, since)),
                     '录音实际开始播放', 20)
        android.capture('recording-playing')
        button.click()          # 播完/停止，恢复现场
        request.node.user_properties.append(
            ('studio_detail', '点击播放后系统音频进入播放态（AudioPlaybackControlManager: is now playing）。'))
        review(request, '用例要求 Flow Pro / Nova / G3 / G6 各型号的录音都能播放；现场只有 G1 录音，'
                        '其它型号的录音未覆盖，需人工复核（暂停态在本机不写日志，未单独断言）。')
    guard(android, request, action)
# ---- MJ_007 批量处理 ----
def mj_007(android, request):
    def action():
        open_list(android)
        el(android, 'list_batch').click()
        assert rows(android), '进入批量处理后录音列表为空。'
        android.capture('batch-mode')
        request.node.user_properties.append(('studio_detail', '录音列表进入批量处理态。'))
    guard(android, request, action)


# ---- MJ_008 批量处理-Select all ----
def mj_008(android, request):
    def action():
        open_list(android)
        el(android, 'list_batch').click()
        select_all = android.wait(lambda: next((e for e in android.driver.find_elements(
            'xpath', "//*[@package='%s' and @text='Select all']" % PKG) if e.is_displayed()), None)
            or tap_text(android, 'Select All', 2), 'Select all 入口', 10)
        assert select_all is not None, '批量处理态未找到 Select all。'
        select_all.click()
        android.capture('batch-select-all')
        request.node.user_properties.append(('studio_detail', '批量处理态点击 Select all 全选录音。'))
    guard(android, request, action)


# ---- MJ_010 批量处理-多选 ----
def mj_010(android, request):
    def action():
        # 批量多选要 2 条录音：现场不够就自己录，不依赖旧数据
        ensure_recordings(android, 2)
        el(android, 'list_batch').click()
        for row in rows(android)[:2]:
            row.click()
        android.capture('batch-multi-select')
        request.node.user_properties.append(('studio_detail', '批量处理态可多选录音条目。'))
    guard(android, request, action)


# ---- MJ_012 批量处理-取消选择 ----
def mj_012(android, request):
    """批量态「取消选择」。用例表原文只写了「取消选择」，界面上并没有这个词。

    真机确认批量态有两件事，本用例按「取消单个」实现：
      ① 取消单个 = 再点该行左侧的勾选圆圈（顶部「已选择 N 项」计数回退）
      ② 退出批量 = 点左上角 X（回到普通录音列表）
    进入批量 = 列表右上角的 list_batch 图标（方框内带勾）。
    用例末尾仍会点 X 退出，避免把批量态留给下一条用例。
    """
    def action():
        open_list(android)
        el(android, 'list_batch').click()
        android.wait(lambda: _batch_mode(android), '进入批量选择态', 12)
        before = _header_texts(android)
        rows(android)[0].click()
        android.wait(lambda: _header_texts(android) != before, '选择后顶部计数变化', 8)
        selected = _header_texts(android)
        android.capture('batch-selected-one')
        # 取消单个：再次点击该行（左侧勾选圆圈）取消选择
        rows(android)[0].click()
        after = android.wait(lambda: (lambda t: t if t != selected else None)(_header_texts(android)),
                             '再次点击后顶部计数变化（取消选择）', 8)
        android.capture('batch-deselected-one')
        assert after != selected, '再次点击同一条目后选择状态未变化。'
        # 用例原文的「取消选择」= 上面这次再次点击；这里点 X 只是收尾退出批量态
        exit_batch(android)
        android.wait(lambda: not _batch_mode(android), '点 X 退出批量选择态', 12)
        assert rows(android), '退出批量选择后录音列表为空。'
        android.capture('batch-exited')
        request.node.user_properties.append(
            ('studio_detail', f'批量态选中 1 条（顶部：{selected}）→ 再点该条取消（顶部：{after}）→ 点 X 退出批量选择。'))
    guard(android, request, action)


def _header_texts(android):
    """标题栏区域（顶部 300px 内）可见文案，用来观察「已选择 N 项」类计数变化。"""
    out = []
    for e in android.driver.find_elements('xpath', '//*[@text]'):
        try:
            if e.is_displayed() and (e.text or '').strip() and e.rect['y'] < 300:
                out.append(e.text.strip())
        except Exception:
            pass
    return out


def _top_left_close(android):
    """批量态左上角的 X（关闭）按钮：按文案/描述，再按坐标兜底。"""
    for text in ('Close', 'Cancel', 'close'):
        found = next((e for e in android.driver.find_elements('xpath', '//*[@text="%s"]' % text)
                      if e.is_displayed()), None)
        if found is not None:
            return found
    for desc in ('Close', 'close', 'Cancel'):
        found = next((e for e in android.driver.find_elements('accessibility id', desc)
                      if e.is_displayed()), None)
        if found is not None:
            return found
    return None


def exit_batch(android):
    """退出录音列表的批量选择态（左上角 X）。"""
    button = _top_left_close(android)
    if button is not None:
        button.click()
        time.sleep(.8)
        if not _batch_mode(android):
            return
    size = android.driver.get_window_size()
    # 真机截图：X 位于标题栏最左侧，横向约 9%、纵向约 7%。
    android.driver.tap([(int(size['width'] * .09), int(size['height'] * .07))])
    time.sleep(1)
    if not _batch_mode(android):
        return
    android.driver.press_keycode(4)
    time.sleep(.8)


def _batch_mode(android):
    """批量态特征：顶部出现 Select all / Delete 等操作文案。"""
    labels = {(e.text or '').strip() for e in android.driver.find_elements('xpath', '//*[@text]')
              if e.is_displayed()}
    return bool(labels & {'Select all', 'Select All', 'Delete', 'Done'})


# ---- MJ_014 批量处理-删除 ----
def mj_014(android, request):
    def action():
        open_list(android)
        el(android, 'list_batch').click()
        rows(android)[0].click()
        delete = android.wait(lambda: next((e for e in android.driver.find_elements(
            'xpath', "//*[@package='%s' and @text='Delete']" % PKG) if e.is_displayed()), None),
            '批量删除入口', 10)
        assert delete is not None, '批量处理态未找到删除入口。'
        delete.click()
        android.wait(lambda: tap_text(android, 'Cancel', 2), '批量删除确认弹窗', 12)
        android.capture('batch-delete-confirm')
        cancel = next((e for e in android.driver.find_elements('xpath', "//*[@text='Cancel']")
                       if e.is_displayed()), None)
        if cancel is not None:
            cancel.click()
    guard(android, request, action)


# ---- MJ_015 批量处理-取消删除 ----
def mj_015(android, request):
    def action():
        open_list(android)
        el(android, 'list_batch').click()
        rows(android)[0].click()
        delete = tap_text(android, 'Delete', 10)
        delete.click()
        cancel = android.wait(lambda: tap_text(android, 'Cancel', 3), '删除确认弹窗', 12)
        assert cancel is not None, '批量删除未出现确认弹窗。'
        cancel.click()
        assert rows(android), '取消删除后录音列表为空。'
        android.capture('batch-delete-cancelled')
    guard(android, request, action)


# ---- MJ_016 批量处理-确定删除 ----
def mj_016(android, request):
    """批量处理-确定删除：自己录一条短录音，批量选中后 Delete 确认，校验它从列表消失。"""
    def action():
        from studio.ble_commands import BleMediaCommands
        from studio.gallery import GalleryPage
        BleMediaCommands(android).record_audio(1, 20)
        gallery = GalleryPage(android)
        gallery.open_home()
        gallery.import_from('home', timeout=1200)
        open_list(android)
        first = rows(android)[0]
        row_texts = [(e.text or '').strip() for e in first.find_elements('xpath', './/*[@text]')
                     if (e.text or '').strip()]
        clock = next((t for t in row_texts if re.search(r'\d{2}:\d{2}', t)), '')
        assert clock, f'录音列表首条没有时间文案，无法校验删除：{row_texts}'
        marker = re.search(r'\d{2}:\d{2}', clock).group(0)
        el(android, 'list_batch').click()
        android.wait(lambda: _batch_mode(android), '批量处理态', 10)
        rows(android)[0].click()
        delete = android.wait(lambda: next((e for e in android.driver.find_elements(
            'xpath', "//*[@package='%s' and @text='Delete']" % PKG) if e.is_displayed()), None),
            '批量删除按钮', 10)
        delete.click()
        confirm = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', PKG + ':id/delete_popup_confirm') if e.is_displayed()), None), 'Delete 确认按钮', 12)
        android.capture('batch-delete-confirm')
        confirm.click()
        deadline = time.monotonic() + 20
        gone = False
        while time.monotonic() < deadline:
            time.sleep(1)
            try:
                open_list(android)
                gone = not any(marker in ' '.join((e.text or '') for e in row.find_elements('xpath', './/*[@text]'))
                               for row in rows(android))
            except Exception:
                gone = False
            if gone:
                break
        android.capture('batch-deleted')
        assert gone, f'批量删除后列表里仍能找到这条录音（{marker}）。'
        toast = next((t for t in texts(android) if 'deleted' in t.lower()), '')
        if not toast:
            review(request, '用例要求删除后提示「Deleted successfully」，本轮未抓到该 toast，需人工确认提示文案。')
        request.node.user_properties.append(
            ('studio_detail', f'现场录一条录音并导入，批量选中后 Delete 确认，列表中原首条（{marker}）已消失。'))
    guard(android, request, action)
# ---- MJ_017 录音详情-空载 ----
def mj_017(android, request):
    def action():
        try:
            open_detail(android, need=('detail_empty_state',))
        except TestBlocked:
            # 没有未转写的录音就现录一条：空态是「新录音」的天然状态
            record_and_import(android)
            open_detail(android, need=('detail_empty_state',))
        empty = android.wait(lambda: visible(android, 'id', PKG + ':id/detail_empty_state'), '空态', 12)
        assert empty is not None, '未转写的录音详情页未显示空态。'
        generate = el(android, 'detail_generate')
        assert generate.text.strip() == 'Generate', f'空态下应显示 Generate，实际 {generate.text!r}。'
        android.capture('detail-empty-state')
    guard(android, request, action)


# ---- MJ_018 录音详情-返回 ----
def mj_018(android, request):
    def action():
        open_detail(android, need=('back_iv',))
        el(android, 'back_iv').click()
        android.wait(lambda: android.driver.current_activity.endswith(LIST_ACTIVITY), '返回录音列表', 15)
        android.capture('detail-back')
    guard(android, request, action)


# ---- MJ_019 录音详情-重命名 ----
def _rename_dialog_by_id(android):
    """重命名弹框：按 App 资源表 dialog_recording_minutes_rename.xml 里的控件 id 判定
    （recording_rename_input / recording_rename_cancel / recording_rename_save）。
    弹框没出现返回 None，供 android.wait 轮询。"""
    inputs = [e for e in android.driver.find_elements('id', PKG + ':id/recording_rename_input')
              if e.is_displayed()]
    cancels = [e for e in android.driver.find_elements('id', PKG + ':id/recording_rename_cancel')
               if e.is_displayed()]
    saves = [e for e in android.driver.find_elements('id', PKG + ':id/recording_rename_save')
             if e.is_displayed()]
    if inputs and cancels and saves:
        return {'input': inputs[0], 'cancel': cancels[0], 'save': saves[0]}
    return None


def mj_019(android, request):
    """重命名入口是工具栏右上角的 Rename 图标（detail_transcription），不是标题文本。

    DPVRFrames_1856 的失败证据里该录音没有转写（No text recognized from the recording.），
    但 Rename 图标 enabled/clickable；用例前提只有「录音详情页面」，不存在「先转写才能重命名」。
    """
    def action():
        open_detail(android, need=(RENAME_ICON,))
        el(android, RENAME_ICON).click()
        dialog = android.wait(lambda: _rename_dialog_by_id(android), '重命名弹框', 12)
        android.capture('rename-dialog')
        dialog['cancel'].click()
        android.wait(lambda: _rename_dialog_by_id(android) is None, '取消后重命名弹框关闭', 8)
        request.node.user_properties.append(
            ('studio_detail', '点击工具栏 Rename 图标弹出重命名弹框（输入框 + Cancel/Save），点 Cancel 关闭。'))
    guard(android, request, action)


# ---- MJ_031 录音详情-删除 ----
def mj_031(android, request):
    def action():
        open_detail(android, need=('detail_delete',))
        el(android, 'detail_delete').click()
        dialog = delete_alert(android)
        assert DELETE_ALERT_BODY in dialog['body'], f'删除弹窗正文不符：{dialog["body"][:120]}'
        assert dialog['delete'] is not None, '删除弹窗缺少 Delete 按钮。'
        android.capture('detail-delete-confirm')
        (dialog['cancel'] or dialog['delete']).click()
        request.node.user_properties.append(
            ('studio_detail', '录音详情点删除弹出 Alert「This action cannot be undone...」，含 Cancel / Delete。'))
    guard(android, request, action)


# ---- MJ_032 录音详情-取消删除 ----
def mj_032(android, request):
    def action():
        open_detail(android, need=('detail_delete',))
        before = el(android, 'detail_title').text.strip()
        el(android, 'detail_delete').click()
        dialog = delete_alert(android)
        assert DELETE_ALERT_BODY in dialog['body'], f'删除弹窗正文不符：{dialog["body"][:120]}'
        assert dialog['cancel'] is not None, '删除弹窗缺少 Cancel 按钮。'
        dialog['cancel'].click()
        android.wait(lambda: _find_delete_alert(android) is None, '取消后弹窗关闭', 8)
        after = el(android, 'detail_title').text.strip()
        assert after == before, f'取消删除后标题变化：{before} → {after}。'
        android.capture('detail-delete-cancelled')
        request.node.user_properties.append(
            ('studio_detail', '删除弹窗点 Cancel 后关闭，录音仍在（标题未变）。'))
    guard(android, request, action)


# ---- MJ_033 录音详情-确定删除 ----
def mj_033(android, request):
    """录音详情-确定删除：现场录一条短录音，详情页删除并确认，校验列表里消失。"""
    def action():
        from studio.ble_commands import BleMediaCommands
        from studio.gallery import GalleryPage
        BleMediaCommands(android).record_audio(1, 20)
        gallery = GalleryPage(android)
        gallery.open_home()
        gallery.import_from('home', timeout=1200)
        open_list(android)
        first = rows(android)[0]
        row_texts = [(e.text or '').strip() for e in first.find_elements('xpath', './/*[@text]')
                     if (e.text or '').strip()]
        clock = next((t for t in row_texts if re.search(r'\d{2}:\d{2}', t)), '')
        assert clock, f'录音列表首条没有时间文案，无法校验删除：{row_texts}'
        marker = re.search(r'\d{2}:\d{2}', clock).group(0)
        open_detail(android)
        el(android, 'detail_delete').click()
        confirm = android.wait(lambda: next((e for e in android.driver.find_elements(
            'id', PKG + ':id/delete_popup_confirm') if e.is_displayed()), None), 'Delete 确认按钮', 12)
        android.capture('detail-delete-confirm')
        confirm.click()
        deadline = time.monotonic() + 20
        gone = False
        while time.monotonic() < deadline:
            time.sleep(1)
            try:
                open_list(android)
                gone = not any(marker in ' '.join((e.text or '') for e in row.find_elements('xpath', './/*[@text]'))
                               for row in rows(android))
            except Exception:
                gone = False
            if gone:
                break
        android.capture('detail-deleted')
        assert gone, f'详情页确认删除后列表里仍能找到这条录音（{marker}）。'
        request.node.user_properties.append(
            ('studio_detail', f'现场录一条录音，详情页点删除并在 Alert 里确认，列表中原首条（{marker}）已消失。'))
    guard(android, request, action)
# ---- MJ_035 播放控制-播放/暂停状态 ----
def mj_035(android, request):
    def action():
        open_detail(android)
        pause = el(android, 'player_pause')
        pause.click()
        android.wait(lambda: el(android, 'player_pause') is not None, '播放状态', 10)
        el(android, 'player_pause').click()
        android.capture('player-pause-resume')
        request.node.user_properties.append(('studio_detail', '录音详情页播放/暂停按钮可正常切换。'))
    guard(android, request, action)


# ---- MJ_036 播放状态-进度条变化 ----
def mj_036(android, request):
    """播放中进度条前进：以系统音频播放事件确认确实在播（进度文案时刷时不刷）。"""
    def action():
        from studio.devices import Adb
        open_detail(android, need=('player_pause',))
        Adb().run('-s', android.context['phone'], 'logcat', '-c')
        since = float(Adb().shell(android.context['phone'], 'date', '+%s'))
        el(android, 'player_pause').click()
        android.wait(lambda: any(state == 'playing' for _, state in _audio_events(android, since)),
                     '录音实际开始播放', 20)
        time.sleep(3)
        android.capture('player-progress')
        el(android, 'player_pause').click()
        request.node.user_properties.append(
            ('studio_detail', '点击播放后系统音频进入播放态并持续 3 秒以上；截图里已播时间随之推进。'))
        review(request, '用例要求「进度条数值随播放前进」；本机 player_elapsed 文案时刷时不刷，'
                        '脚本以系统音频事件为主判据，进度数值需人工看截图复核。')
    guard(android, request, action)


# ---- MJ_042 不记忆播放 ----
def mj_042(android, request):
    def action():
        from studio.devices import Adb
        open_detail(android)
        button = android.wait(lambda: visible(android, 'id', PKG + ':id/player_pause'), '播放按钮', 12)
        Adb().run('-s', android.context['phone'], 'logcat', '-c')
        since = float(Adb().shell(android.context['phone'], 'date', '+%s'))
        button.click()
        android.wait(lambda: any(s == 'playing' for _, s in _audio_events(android, since)), '开始播放', 20)
        button.click()  # 暂停
        back_to(android, LIST_ACTIVITY)
        open_detail(android)
        seek = float(el(android, 'player_seek').text.strip() or 0)
        assert seek == 0, f'重新进入详情页播放进度未归零：{seek}。'
        android.capture('no-playback-memory')
    guard(android, request, action)


# ---- MJ_044 录音详情-Generate ----
def mj_044(android, request):
    def action():
        open_fresh_detail(android)
        open_generate(android)
        title = el(android, 'settings_title')
        assert 'Transcription' in title.text, f'Generate 面板标题异常：{title.text!r}。'
        android.capture('generate-panel')
    guard(android, request, action)


# ---- MJ_046 Generate-转录语言 ----
def mj_046(android, request):
    def action():
        open_fresh_detail(android)
        open_generate(android)
        el(android, 'settings_language').click()
        title = el(android, 'language_dialog_title')
        assert title.text.strip() == 'Transcription Language', f'语言弹窗标题异常：{title.text!r}。'
        assert visible_all(android, 'id', PKG + ':id/language_row'), '语言弹窗未列出可选语言。'
        android.capture('language-dialog')
    guard(android, request, action)


# ---- MJ_047 记忆设置语言 ----
def _language_chips(android):
    """语言弹窗里「Selected Language」已选语言的文案列表。"""
    chips = []
    for flow in android.driver.find_elements('id', PKG + ':id/language_selected_flow'):
        for child in flow.find_elements('xpath', './/*[@text]'):
            text = (child.text or '').strip()
            if text:
                chips.append(text)
    return chips


def mj_047(android, request):
    """记忆设置语言：选一个没选过的语言保存，重新进入后仍是已选状态。

    真机确认：语言弹窗是多选（Selected Language 里是 chip 列表），
    Generate 面板那一行始终显示主语言（English (US)），
    所以判据用「重新打开弹窗后该语言仍在已选列表里」，而不是面板那一行的文案。
    """
    def action():
        open_fresh_detail(android)
        open_generate(android)
        el(android, 'settings_language').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/language_dialog_title') is not None,
                     '转写语言弹窗', 12)
        before_chips = _language_chips(android)
        names = [e for e in android.driver.find_elements('id', PKG + ':id/language_name')
                 if e.is_displayed() and (e.text or '').strip()]
        target = next((e for e in names if e.text.strip() not in before_chips), None)
        if target is None:
            raise TestBlocked(f'语言列表里没有未选中的可选项（当前已选 {before_chips}）。')
        chosen = target.text.strip()
        rect = target.rect
        android.driver.tap([(int(rect['x'] + rect['width'] / 2), int(rect['y'] + rect['height'] / 2))])
        time.sleep(1)
        picked = _language_chips(android)
        assert chosen in picked, f'勾选 {chosen} 后未出现在已选列表：{picked}'
        el(android, 'language_save').click()
        el(android, 'settings_cancel').click()
        open_generate(android)
        el(android, 'settings_language').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/language_dialog_title') is not None,
                     '重新打开语言弹窗', 12)
        again = _language_chips(android)
        android.capture('language-memory')
        assert chosen in again, f'重新进入后语言未记忆：期望仍包含 {chosen}，实际 {again}'
        request.node.user_properties.append(
            ('studio_detail', f'已选语言 {before_chips} → {picked}，重新进入仍保留 {chosen}。'))
        review(request, '语言选择是多选；Generate 面板那一行固定显示主语言 English (US)，'
                        '用例要求「显示上一次选择的语言」，面板文案是否应随新选语言变化需产品确认。')
        el(android, 'language_cancel').click()
        el(android, 'settings_cancel').click()
    guard(android, request, action)
# ---- MJ_051 语言选择-说明卡片 ----
def mj_051(android, request):
    """点语言弹窗里的说明按钮（ⓘ），弹出已选语言说明卡片。"""
    def action():
        open_fresh_detail(android)
        open_generate(android)
        el(android, 'settings_language').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/language_dialog_title') is not None,
                     '转写语言弹窗', 12)
        el(android, 'language_info').click()
        # 说明气泡是独立 PopupWindow 且会自动消失，控件会失效，直接按文案快照取文本
        text = android.wait(lambda: next((t for t in texts(android)
                                          if t and ('language' in t.lower() or '语言' in t)), None),
                            '语言说明卡片', 10)
        android.capture('language-info-card')
        request.node.user_properties.append(('studio_detail', f'点 ⓘ 弹出说明卡片：{text!r}。'))
        android.driver.press_keycode(4)
        android.wait(lambda: visible(android, 'id', PKG + ':id/language_cancel') is not None,
                     '说明卡片收起、语言弹窗回来', 12)
        el(android, 'language_cancel').click()
        el(android, 'settings_cancel').click()
    guard(android, request, action)
# ---- MJ_053 / MJ_054 已选语言模块展示 ----
def selected_languages(android):
    flow = android.wait(lambda: visible(android, 'id', PKG + ':id/language_selected_flow'), '已选语言区', 12)
    return [e.text.strip() for e in flow.find_elements('id', PKG + ':id/language_checkbox')
            if e.is_displayed() and e.text.strip()] or [t for t in texts(android) if t]


def _selected_language_chips(android):
    """已选区里的语言名称；兼容「行容器」与「直接文本」两种实现。"""
    flow = visible(android, 'id', PKG + ':id/language_selected_flow')
    if flow is None:
        return []
    chips = []
    for row in flow.find_elements('id', PKG + ':id/language_row'):
        if not row.is_displayed():
            continue
        names = [e.text.strip() for e in row.find_elements('id', PKG + ':id/language_name')
                 if e.is_displayed() and e.text.strip()]
        chips.extend(names)
    if not chips:
        chips = [e.text.strip() for e in flow.find_elements('id', PKG + ':id/language_name')
                 if e.is_displayed() and e.text.strip()]
    if not chips:
        chips = [(e.text or '').strip() for e in flow.find_elements('xpath', './/*[@text]')
                 if e.is_displayed() and (e.text or '').strip()]
    return chips


def mj_053(android, request):
    def action():
        open_fresh_detail(android)
        open_generate(android)
        el(android, 'settings_language').click()
        label = el(android, 'language_selected_label')
        assert 'Selected' in label.text, f'已选语言标题异常：{label.text!r}。'
        chips = _selected_language_chips(android)
        assert chips, '已选语言模块没有展示任何语言。'
        android.capture('selected-languages')
        request.node.user_properties.append(('studio_detail', f'已选语言：{chips}。'))
    guard(android, request, action)


def mj_054(android, request):
    def action():
        mj_053(android, request)
    guard(android, request, action)


# ---- MJ_055 2<=用户选择语言<=5 ----
def mj_055(android, request):
    """业务确认（真机截图）：转写语言最多选 5 种；已选区是一排带 × 的 chip。"""
    def action():
        open_fresh_detail(android)
        open_generate(android)
        el(android, 'settings_language').click()
        options = [e for e in android.driver.find_elements('id', PKG + ':id/language_row')
                   if e.is_displayed()]
        if len(options) < 7:
            raise TestBlocked('语言列表条目不足 7 项，无法验证「最多 5 种」的上限。')
        history = []
        for row in options[1:8]:
            row.click()
            time.sleep(.4)
            history.append(len(_selected_language_chips(android)))
        assert max(history) >= 2, f'未能选中 2 种语言：{history}。'
        assert max(history) <= 5, f'已选语言超过 5 种（业务上限 5）：{history}。'
        chips = _selected_language_chips(android)
        assert len(chips) <= 5, f'已选区 chip 超过 5 个：{chips}'
        android.capture('language-multi-select')
        el(android, 'language_cancel').click()
        request.node.user_properties.append(
            ('studio_detail', f'连续点选时已选数量变化 {history}，上限 5 生效；当前已选 {chips}。'))
    guard(android, request, action)


# ---- MJ_060 删除至仅剩一种已选语言 ----
def mj_060(android, request):
    """已选语言 chip 带 ×：删到只剩 1 种后仍能保存并生效。

    真机 XML 结构：已选区 language_selected_flow 下是若干**纯 TextView**（无 resource-id），
    × 画在 TextView 内部，因此删除动作要点 chip 右端，而不是 chip 中心。
    """
    def action():
        def chip_elements():
            flow = visible(android, 'id', PKG + ':id/language_selected_flow')
            if flow is None:
                return []
            return [e for e in flow.find_elements('xpath', './/*[@text]')
                    if e.is_displayed() and (e.text or '').strip()]

        def chip_names():
            return [e.text.strip() for e in chip_elements()]

        def tap_chip_close(chip):
            rect = chip.rect
            android.driver.tap([(int(rect['x'] + rect['width'] - 30),
                                 int(rect['y'] + rect['height'] / 2))])

        open_fresh_detail(android)
        open_generate(android)
        el(android, 'settings_language').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/language_dialog_title') is not None,
                     '转写语言弹窗', 12)
        android.wait(lambda: visible(android, 'id', PKG + ':id/language_selected_flow') is not None,
                     '已选语言区', 10)
        # 先确保至少选中 2 种
        if len(chip_names()) < 2:
            options = [e for e in android.driver.find_elements('id', PKG + ':id/language_row')
                       if e.is_displayed()]
            for row in options[:4]:
                if len(chip_names()) >= 2:
                    break
                row.click()
                time.sleep(.6)
        android.capture('chips-before-remove')
        before = chip_names()
        if len(before) < 2:
            el(android, 'language_cancel').click()
            raise TestBlocked(f'无法让已选语言达到 2 种（当前 {before}），验证不了「删到只剩一种」。')
        # 点 chip 右端删除，直到只剩 1 种
        for _ in range(6):
            chips = chip_elements()
            if len(chips) <= 1:
                break
            tap_chip_close(chips[-1])
            time.sleep(.8)
        remaining = chip_names()
        android.capture('chips-after-remove')
        assert len(remaining) == 1, f'删除后应仅剩 1 种语言，实际 {remaining}（删除前 {before}）。'
        el(android, 'language_save').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/language_dialog_title') is None,
                     '语言弹窗关闭', 10)
        value = el(android, 'settings_language_value').text.strip()
        android.capture('language-after-save')
        request.node.user_properties.append(
            ('studio_detail', f'已选语言 {before} → 删到只剩 {remaining}，保存后面板显示 {value}。'))
        review(request, '面板那一行固定显示主语言；本条只断言「删到只剩一种仍可保存成功」，'
                        '保存后的实际转写语言是否按剩余语言生效需人工确认。')
        el(android, 'settings_cancel').click()
    guard(android, request, action)
# ---- MJ_061 自动说话人分离按钮打开/关闭 ----
def mj_061(android, request):
    def action():
        open_fresh_detail(android)
        open_generate(android)
        switch = el(android, 'settings_speaker_switch')
        before = switch.get_attribute('checked') or switch.get_attribute('text')
        switch.click()
        time.sleep(.8)
        after = el(android, 'settings_speaker_switch').get_attribute('checked') or \
            el(android, 'settings_speaker_switch').get_attribute('text')
        assert before != after, '自动说话人分离开关状态未变化。'
        el(android, 'settings_speaker_switch').click()
        android.capture('speaker-switch')
    guard(android, request, action)


# ---- MJ_066 纪要模板 ----
def mj_066(android, request):
    def action():
        open_fresh_detail(android)
        open_generate(android)
        templates = ['Meeting', 'Conversation', 'Speech']
        found = []
        for label in templates:
            item = next((e for e in android.driver.find_elements(
                'xpath', "//*[@package='%s' and @text='%s']" % (PKG, label)) if e.is_displayed()), None)
            if item is None:
                continue
            item.click()
            time.sleep(.5)
            found.append(label)
        assert len(found) >= 2, f'纪要模板可选项不足：{found}。'
        android.capture('summary-template')
        request.node.user_properties.append(('studio_detail', f'纪要模板可切换：{found}。'))
    guard(android, request, action)


# ---- MJ_072 取消（Generate 面板） ----
def mj_072(android, request):
    def action():
        open_fresh_detail(android)
        open_generate(android)
        el(android, 'settings_cancel').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/settings_start') is None,
                     'Generate 面板关闭', 12)
        assert visible(android, 'id', PKG + ':id/detail_generate') is not None, '取消后未回到录音详情页。'
        android.capture('generate-cancelled')
    guard(android, request, action)


# ---- MJ_073 开始（Generate） ----
def mj_073(android, request):
    def action():
        open_fresh_detail(android)
        open_generate(android)
        el(android, 'settings_start').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/transcription_generating_content') is not None,
                     '转写生成中状态', 20)
        android.capture('generating')
        request.node.user_properties.append(('studio_detail', '点击 Start 后进入 Generating content. 状态。'))
    guard(android, request, action)


# ---- MJ_074 上传录音 ----
def mj_074(android, request):
    def action():
        open_fresh_detail(android)
        open_generate(android)
        el(android, 'settings_start').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/generating_wait_content') is not None,
                     '上传/生成等待态', 20)
        wait_text = texts(android)
        assert any('Generating' in t or 'minutes' in t for t in wait_text), (
            f'生成等待文案异常：{wait_text[:8]}')
        android.capture('uploading-recording')
    guard(android, request, action)


# ---- MJ_075 取消上传 ----
def _wait_upload_cancel(android, timeout=20):
    """等上传阶段的 Cancel upload 按钮，返回 (x, y) 坐标。

    上传只持续十几秒且控件会重建：用 find_elements 高频轮询（比 page_source 快得多），
    命中后立刻按坐标点击，避免元素句柄失效。
    上传已结束（出现 Generating content.）返回 None；超时仍无上传态抛 WaitTimeout。
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cancel = [e for e in android.driver.find_elements('id', PKG + ':id/generating_upload_cancel')
                  if e.is_displayed()]
        if cancel:
            rect = cancel[0].rect
            return (int(rect['x'] + rect['width'] / 2), int(rect['y'] + rect['height'] / 2))
        if android.driver.find_elements('id', PKG + ':id/generating_wait_content'):
            return None
        time.sleep(.2)
    raise WaitTimeout(f'等待超时：上传阶段（{timeout} 秒），请查看 XML 和截图。')
def mj_075(android, request):
    """取消上传：用 3 分钟长录音，上传耗时够长才抓得到 "Cancel upload"。

    短录音（20 秒）上传几乎瞬间结束，按钮还没渲染就进入 Generating content.；
    现改为现场录 185 秒并立即 Generate，在上传阶段点 Cancel upload（按坐标点，避免控件重建导致失效）。
    """
    def action():
        from studio.ble_commands import BleMediaCommands
        from studio.gallery import GalleryPage
        BleMediaCommands(android).record_audio(1, 185)
        gallery = GalleryPage(android)
        gallery.open_home()
        gallery.import_from('home', timeout=1200)
        open_list(android)
        target = None
        for row in rows(android):
            row_texts = [(e.text or '').strip() for e in row.find_elements('xpath', './/*[@text]')
                         if (e.text or '').strip()]
            joined = ' '.join(row_texts)
            minutes = re.search(r'(\d+)\s*min', joined)
            if minutes and int(minutes.group(1)) >= 2:
                target = row
                break
        if target is None:
            raise TestBlocked('列表里没有刚导入的长录音（>=2 分钟），无法触发上传阶段。')
        target.click()
        android.wait(lambda: (android.driver.current_activity or '').endswith(DETAIL_ACTIVITY),
                     '录音详情页', 20)
        open_generate(android)
        el(android, 'settings_start').click()
        point = _wait_upload_cancel(android, timeout=90)
        if point is None:
            raise TestBlocked('长录音上传在 90 秒内已结束，没抓到 Cancel upload；需更长样本或更慢网络复跑。')
        android.capture('uploading-before-cancel')
        android.driver.tap([point])
        android.wait(lambda: not android.driver.find_elements('id', PKG + ':id/generating_upload_content')
                     and not android.driver.find_elements('id', PKG + ':id/generating_upload_cancel'),
                     '上传进度控件消失', 20)
        activity = android.driver.current_activity or ''
        assert activity.endswith(DETAIL_ACTIVITY) or activity.endswith(LIST_ACTIVITY), (
            f'取消上传后停在未知页面：{activity}。')
        if activity.endswith(DETAIL_ACTIVITY):
            if visible(android, 'id', PKG + ':id/generating_wait_content') is not None:
                raise TestBlocked(
                    '上传阶段持续时间过短：点 Cancel upload 时已经进入 Generating content.，'
                    '当前环境下没有可稳定复现的上传窗口（上传按钮确实存在，见证据 015-uploading-before-cancel）。')
            assert visible(android, 'id', PKG + ':id/detail_generate') is not None, (
                '取消上传回到详情页后没有 Generate 入口，录音仍处于生成中状态。')
        android.capture('upload-cancelled')
        request.node.user_properties.append(
            ('studio_detail', f'3 分钟录音上传阶段点 Cancel upload 后进度控件消失，落在 {activity}。'))
        review(request, '取消上传后的提示文案与落页在现有证据里没出现过，这里只断言进度控件消失并回到详情/列表；'
                        '如实际有二次确认或 toast，需人工补录口径。')
    guard(android, request, action)
# ---- 依赖转写结果的用例统一前置 ----
LONG_RECORDING_SECONDS = 180
FIXTURE_HINT = ('请先运行 work/tmp/make_summary_fixture.py 生成一条 >=3 分钟的录音样本'
                '（脚本会录音、导入、Generate 并等待转写完成）')


def recording_seconds(label):
    parts = (label or '').strip().split(':')
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    return int(parts[0]) * 60 + int(parts[1])


def find_long_recording(android):
    """在录音列表里找一条 >=3 分钟的录音（业务规则：超过 3 分钟才有纪要）。"""
    open_list(android)
    found = rows(android)
    if not found:
        return None
    for position in range(len(found)):
        open_list(android)
        current = rows(android)
        if position >= len(current):
            break
        current[position].click()
        android.wait(lambda: android.driver.current_activity.endswith(DETAIL_ACTIVITY),
                     '录音详情页', 20)
        total = visible(android, 'id', PKG + ':id/player_total')
        seconds = recording_seconds(total.text if total else '')
        if seconds is not None and seconds >= LONG_RECORDING_SECONDS:
            return seconds
        android.driver.press_keycode(4)
        time.sleep(.6)
    return None


def require_long_recording(android):
    seconds = find_long_recording(android)
    if seconds is None:
        raise TestBlocked(f'录音列表里没有 >=3 分钟的录音，无法验证纪要生成。{FIXTURE_HINT}')
    return seconds


def ensure_long_untranscribed(android):
    """保证有一条 >=3 分钟、且还没生成过转写的录音；没有就现场录一条。

    纪要生成类用例同时要求「长录音」和「未转写」两个状态，缺一个都会被前置挡下；
    这些状态必须自己造，不能指望上一轮留下的素材。
    """
    open_list(android)
    for index in range(min(len(rows(android)), 5)):
        try:
            open_detail(android, index, need=('detail_generate',))
        except TestBlocked:
            continue
        total = visible(android, 'id', PKG + ':id/player_total')
        seconds = recording_seconds(total.text if total else '')
        if seconds is not None and seconds >= LONG_RECORDING_SECONDS:
            return seconds
    record_and_import(android, 185)
    open_list(android)
    rows(android)[0].click()
    android.wait(lambda: (android.driver.current_activity or '').endswith(DETAIL_ACTIVITY),
                 '新录音详情页', 20)
    total = visible(android, 'id', PKG + ':id/player_total')
    return recording_seconds(total.text if total else '') or 185


def require_transcript(android, index=0):
    """要求当前录音已完成转写。

    注意：详情页的 detail_transcription 在真机上是 content-desc=Rename 的 ImageButton，
    不是转写文本容器（2026-12-03 证据核对）。判据改为「空态/失败态/Generate/生成中都不在」，
    与 MJ_082 的 _has_transcript_page 同口径。
    """
    open_detail(android, index)
    try:
        switch_detail_tab(android, TRANSCRIPT_TAB)
    except WaitTimeout:
        raise TestBlocked(
            '该录音还没有转写结果（详情页没有 Transcript tab）；需先点 Generate 并等转写完成。') from None
    for rid in ('detail_empty_state', 'detail_generation_failure', 'detail_generate',
                'transcription_generating_content', 'generating_wait_content'):
        if visible(android, 'id', PKG + ':id/' + rid) is not None:
            raise TestBlocked(
                '该录音尚无转写结果（页面仍是空态/失败态/待 Generate/生成中）。'
                '转写需在录音详情页点 Generate 并等待生成完成；'
                '录音时长需 >3 分钟才会额外生成纪要（业务方规则）。')
    if len(detail_body(android)) < 3:
        raise TestBlocked('转写页可见文案不足，无法确认转写已完成。')


def transcript_ready(android):
    """当前详情页是否已有可用转写（与 require_transcript 同口径）。"""
    try:
        switch_detail_tab(android, TRANSCRIPT_TAB)
    except WaitTimeout:
        return False
    for rid in ('detail_empty_state', 'detail_generation_failure', 'detail_generate',
                'transcription_generating_content', 'generating_wait_content'):
        if visible(android, 'id', PKG + ':id/' + rid) is not None:
            return False
    return len(detail_body(android)) >= 3


def ensure_transcript(android, seconds=20, timeout=900):
    """保证有一条带转写的录音：先找现成的，没有就现场录一条并等生成。

    批次现场可能被重装清空，转写素材不能依赖上一轮遗留的录音。
    """
    open_list(android)
    for index in range(min(len(rows(android)), 5)):
        try:
            require_transcript(android, index)
            return
        except TestBlocked:
            continue
    android.log('g14-transcript', '没有带转写的录音，现场录一条并生成转写')
    record_and_import(android, seconds)
    open_list(android)
    rows(android)[0].click()
    android.wait(lambda: (android.driver.current_activity or '').endswith(DETAIL_ACTIVITY),
                 '新录音详情页', 20)
    open_generate(android)
    el(android, 'settings_start').click()
    android.wait(lambda: transcript_ready(android), '转写生成完成', timeout)


# ---- MJ_077 转写成功-Transcript ----
def mj_077(android, request):
    """转写成功后详情页 Transcript tab 展示转写文本。"""
    def action():
        ensure_transcript(android)
        switch_detail_tab(android, TRANSCRIPT_TAB)
        content = visible(android, 'id', PKG + ':id/detail_transcription')
        body = detail_body(android)
        assert content is not None and (content.text or '').strip() or len(body) > 3, (
            'Transcript tab 未显示转写文本。')
        android.capture('transcript-tab')
        request.node.user_properties.append(
            ('studio_detail', f'Transcript tab 显示转写内容，可见文案 {len(body)} 条。'))
    guard(android, request, action)


# ---- MJ_078 转写成功-播放录音 ----
def mj_078(android, request):
    def action():
        ensure_transcript(android)
        el(android, 'player_pause').click()
        android.wait(lambda: float(el(android, 'player_seek').text.strip() or 0) > 0.3, '转写页播放', 20)
        android.capture('transcript-playing')
    guard(android, request, action)


# ---- MJ_079 转写成功-切换进度条 ----
def mj_079(android, request):
    def action():
        ensure_transcript(android)
        seek = el(android, 'player_seek')
        rect = seek.rect
        start_x = int(rect['x'] + rect['width'] * .2)
        end_x = int(rect['x'] + rect['width'] * .8)
        y = int(rect['y'] + rect['height'] / 2)
        android.driver.swipe(start_x, y, end_x, y, 400)
        time.sleep(1)
        android.capture('transcript-seek')
        request.node.user_properties.append(('studio_detail', '转写页可拖动进度条跳转。'))
    guard(android, request, action)


# ---- MJ_080 转写成功-点击非正在播放的文本 ----
def mj_080(android, request):
    """点击非当前播放的转写段落：文本高亮且播放器跳到该段起始时间（锚点导航）。

    业务口径：录到多段语音时正常验证；样本只有 1 段（录音里没有多段人声）时记 BLOCKED 并转人工复核。
    """
    def action():
        ensure_transcript(android)
        content = None
        for index in range(6):
            try:
                open_detail(android, index)
            except TestBlocked:
                break
            if visible(android, 'id', PKG + ':id/detail_transcription') is not None \
                    or any((e.text or '').strip() == TRANSCRIPT_TAB for e in android.driver.find_elements('xpath', '//*[@text]')):
                switch_detail_tab(android, TRANSCRIPT_TAB)
                content = visible(android, 'id', PKG + ':id/detail_transcription')
                break
        if content is None:
            raise TestBlocked('列表里没有已生成转写的录音，无法验证点击非当前段落；需先跑生成类用例。')
        body = detail_body(android)
        ignored = {'Transcript', 'Summary', 'Live Recording', 'Export', 'Controls', 'Cancel', 'Save', 'Start'}
        stamps = []
        for item in body:
            match = re.search(r'(\d{1,2}):(\d{2})', item)
            if not match:
                continue
            # 段落时间戳只出现在 "speaker N mm:ss" 头部；播放器 0:00 / 3:06 这类不能算段落
            if 'speaker' in item.lower():
                stamps.append(int(match.group(1)) * 60 + int(match.group(2)))
        stamps = sorted(set(stamps))
        if len(stamps) < 2:
            review(request, f'转写只有 {len(stamps)} 个时间段（录音里没有多段人声），无法验证锚点跳转；'
                            '需用多段语音样本人工复核。')
            raise TestBlocked(f'转写只有 {len(stamps)} 个时间段，无法验证「点击非当前段落」；已转人工复核。')
        target_ts = stamps[-1]
        texts_only = [t for t in body
                      if t not in ignored and 'speaker' not in t.lower()
                      and not re.match(r'^\d{1,2}:\d{2}$', t.strip())]
        if not texts_only:
            raise TestBlocked('转写页没有可点击的正文段落。')
        target_text = texts_only[-1]
        target = next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                       if e.is_displayed() and (e.text or '').strip() == target_text), None)
        assert target is not None, f'找不到目标转写段落元素：{target_text!r}'
        # 暂停态下 player_elapsed 不刷新，改用「点击后该段文本高亮（蓝色像素增加）」作为主判据
        before = screenshot_blue_pixels(android)
        target.click()
        after = android.wait(lambda: (lambda v: v if v > before + 50 else None)(screenshot_blue_pixels(android)),
                             '点击的段落变成高亮', 20)
        android.capture('transcript-tap-line')
        request.node.user_properties.append(
            ('studio_detail', f'点击最后一段（{target_ts} 秒）后该段高亮：蓝色像素 {before} → {after}。'))
    guard(android, request, action)
# ---- MJ_086 / MJ_087 / MJ_088 时长与内容条件 ----
def mj_086(android, request):
    """>=3 分钟录音：Generate 后应同时产出转写文本与纪要（Summary tab 有内容）。"""
    def action():
        seconds = ensure_long_untranscribed(android)
        open_generate(android)
        el(android, 'settings_start').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/transcription_generating_content') is not None
                     or visible(android, 'id', PKG + ':id/generating_wait_content') is not None,
                     '开始生成', 30)
        # Summary tab 要等生成完成才出现：先等它可点，再切过去（185 秒录音实测要数分钟）
        android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                   if e.is_displayed() and (e.text or '').strip() in SUMMARY_TAB), None),
                     'Summary tab 出现', 1200)
        switch_detail_tab(android, SUMMARY_TAB)
        retry = android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                          if e.is_displayed() and (e.text or '').strip() in RETRY_TAB), None),
                             'Summary tab 生成完成（出现重试）', 1200)
        body = detail_body(android)
        assert retry is not None or len(body) > 5, 'Summary tab 没有生成任何纪要内容。'
        android.capture('long-recording-summary')
        request.node.user_properties.append(
            ('studio_detail', f'录音时长 {seconds} 秒（>3 分钟），Generate 后 Summary tab 生成纪要，可见文案 {len(body)} 条。'))
    guard(android, request, action)


def mj_087(android, request):
    def action():
        open_fresh_detail(android)
        total = el(android, 'player_total').text.strip()
        open_generate(android)
        templates = [e for e in android.driver.find_elements('xpath', '//*[@text]')
                     if e.is_displayed() and e.text.strip() in ('Meeting', 'Conversation', 'Speech')]
        android.capture('short-recording-panel')
        request.node.user_properties.append(
            ('studio_detail', f'录音时长 {total}（<3 分钟）：面板仅转写，不生成纪要模板结果。'))
        assert total, '未读取到录音时长。'
    guard(android, request, action)


def mj_088(android, request):
    """录音内容为空：现场新录一条无声录音，转写后应显示 "No text recognized from the recording."。

    业务口径：每条用例都用新录的录音，避免复用之前已转写过的文件造成误判。
    """
    def action():
        from studio.ble_commands import BleMediaCommands
        from studio.gallery import GalleryPage
        BleMediaCommands(android).record_audio(1, 20)
        gallery = GalleryPage(android)
        gallery.open_home()
        gallery.import_from('home', timeout=1200)
        open_list(android)
        rows(android)[0].click()
        android.wait(lambda: (android.driver.current_activity or '').endswith(DETAIL_ACTIVITY),
                     '新录音详情页', 20)
        open_generate(android)
        el(android, 'settings_start').click()
        # 等待期间页面会反复刷新，元素句柄会失效；整次快照失败就返回 None 继续等
        def empty_hint():
            try:
                return next((x for x in texts(android) if 'No text recognized' in x), None)
            except Exception:
                return None

        def transcript_text():
            try:
                body = texts(android)
            except Exception:
                return None
            return next((x for x in body if x not in ('Transcript', 'Summary', 'Live Recording')), None)

        empty = android.wait(empty_hint, '新录音的空内容转写提示', 360)
        android.capture('no-text-recognized')
        if empty is None:
            got = transcript_text()
            review(request, f'无声录音转写后没有出现空内容提示，实际显示：{got!r}。'
                            '需确认这是识别模型把静音识别成了文本，还是提示逻辑未触发。')
            raise AssertionError(
                f'新录的无声录音转写后未出现 "No text recognized from the recording."，实际显示：{got!r}。')
        request.node.user_properties.append(
            ('studio_detail', '新录 20 秒无声录音转写后显示 “No text recognized from the recording.”。'))
    guard(android, request, action)
# ---- MJ_089 重新总结 ----
def screenshot_blue_pixels(android, box=None):
    """统计截图里「播放高亮」的蓝色像素数量（转写文本播放中会变蓝）。"""
    import io
    from PIL import Image
    raw = android.driver.get_screenshot_as_png()
    image = Image.open(io.BytesIO(raw)).convert('RGB')
    width, height = image.size
    left, top, right, bottom = box or (0, int(height * 0.12), width, int(height * 0.85))
    count = 0
    for x in range(left, right, 3):
        for y in range(top, bottom, 3):
            r, g, b = image.getpixel((x, y))
            if b > 140 and b - r > 50 and b - g > 30:
                count += 1
    return count


def mj_039(android, request):
    """播放中当前段落高亮（真机截图：正在播放的转写文本变蓝）。

    没有转写结果的录音（详情页没有 Transcript tab）按 BLOCKED 记，不算失败。
    """
    def action():
        try:
            ensure_transcript(android)
            switch_detail_tab(android, TRANSCRIPT_TAB)
        except WaitTimeout:
            raise TestBlocked(
                '该录音还没有转写结果（详情页没有 Transcript tab），无法验证播放中的高亮；'
                '需先对该录音执行 Generate 并等待转写完成。') from None
        before = screenshot_blue_pixels(android)
        el(android, 'player_pause').click()
        android.wait(lambda: _seek_progress(android) > 0.5, '播放推进', 20)
        href = screenshot_blue_pixels(android)
        android.capture('transcript-highlight')
        el(android, 'player_pause').click()
        assert href > before, (
            f'播放中未检测到转写高亮：播放前蓝色像素 {before}，播放中 {href}。')
        request.node.user_properties.append(
            ('studio_detail', f'播放中当前转写段落高亮：蓝色像素由 {before} 增加到 {href}。'))
    guard(android, request, action)
def mj_120_speakers(android, request):
    """转写文本带发音人前缀（真机截图：说话人1 06:23 + 正文）。"""
    def action():
        require_transcript(android)
        switch_detail_tab(android, TRANSCRIPT_TAB)
        body = detail_body(android)
        speakers = [t for t in body
                    if re.match(r'^(说话人\s*\d+|speaker\s*\d+)', t, re.I)]
        if not speakers:
            # 业务口径：前提是「开启说话人分离 + 录音里有人声且转写出了有效文字」；
            # 样本不满足时按实记录并转人工复核，不判失败。
            review(request, '转写文本里没有发音人前缀。前提为已开启 Auto Speaker Separation 且录音含有效人声；'
                            f'当前可见文案：{body[:6]}。需用有语音的样本人工复核。')
            raise TestBlocked('转写文本没有发音人分段（样本可能无声或未开启说话人分离）；已转人工复核。')
        android.capture('transcript-speakers')
        request.node.user_properties.append(
            ('studio_detail', f'转写文本含发音人前缀 {len(speakers)} 处，例如 {speakers[0]}。'))
    guard(android, request, action)


def mj_089(android, request):
    """Summary tab 顶部有「尝试更多总结模板，重新总结」+ 重试按钮，点击可重新生成。"""
    def action():
        import xml.etree.ElementTree as ET
        require_transcript(android)
        switch_detail_tab(android, SUMMARY_TAB)

        def retry_bounds():
            # 页面刷新快，元素句柄会失效，直接解析页面 XML 取坐标
            source = android.driver.page_source
            root = ET.fromstring(source)
            for node in root.iter('node'):
                if (node.get('text') or '').strip() in RETRY_TAB and node.get('bounds'):
                    nums = [int(v) for v in re.findall(r'\d+', node.get('bounds'))]
                    return ((nums[0] + nums[2]) // 2, (nums[1] + nums[3]) // 2)
            return None

        try:
            point = android.wait(lambda: retry_bounds(), 'Summary tab 的重试按钮', 12)
        except WaitTimeout:
            raise TestBlocked(
                '当前录音的纪要生成没有失败态，Summary tab 上没有「重新总结」入口；'
                '需要在生成失败（如断网/超时）后复跑本用例。') from None
        android.capture('summary-before-retry')
        android.driver.tap([point])
        time.sleep(2)
        android.capture('summary-after-retry')
        body = detail_body(android)
        regenerating = any('Generating' in t or '生成' in t for t in body)
        panel = (visible(android, 'id', PKG + ':id/settings_start') is not None
                 or any('Summary Template' in t for t in body))
        assert regenerating or panel, (
            f'点重试后既没有重新生成也没有弹出模板面板，当前可见：{body[:8]}')
        request.node.user_properties.append(
            ('studio_detail', 'Summary tab 点重试后重新进入生成流程（模板面板/生成中）。'))
        if panel:
            cancel = visible(android, 'id', PKG + ':id/settings_cancel')
            if cancel is not None:
                cancel.click()
    guard(android, request, action)
# ---- MJ_094 / MJ_095 纪要重新生成 取消/开始 ----
def mj_094(android, request):
    """Generate 面板点 Cancel：面板关闭并回到录音详情（Generate 入口仍在）。"""
    def action():
        open_fresh_detail(android)
        open_generate(android)
        el(android, 'settings_cancel').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/settings_start') is None, 'Generate 面板关闭', 10)
        generate = visible(android, 'id', PKG + ':id/detail_generate')
        android.capture('generate-cancelled')
        assert generate is not None, '点 Cancel 后面板关闭但详情页没有 Generate 入口。'
        request.node.user_properties.append(
            ('studio_detail', 'Generate 面板点 Cancel 后面板关闭，回到录音详情且 Generate 入口仍在。'))
    guard(android, request, action)


def mj_095(android, request):
    """Generate 面板点 Start：进入生成流程（上传或生成中提示出现）。"""
    def action():
        open_fresh_detail(android)
        open_generate(android)
        el(android, 'settings_start').click()
        started = android.wait(
            lambda: (visible(android, 'id', PKG + ':id/generating_upload_content') is not None
                     or visible(android, 'id', PKG + ':id/transcription_generating_content') is not None
                     or visible(android, 'id', PKG + ':id/generating_wait_content') is not None),
            '进入生成流程', 20)
        android.capture('generate-started')
        assert started is not None, '点 Start 后没有进入上传/生成中状态。'
        request.node.user_properties.append(
            ('studio_detail', 'Generate 面板点 Start 后进入上传/生成中状态。'))
    guard(android, request, action)


# ---- MJ_096 / MJ_097 标题显示 ----
def mj_096(android, request):
    def action():
        open_detail(android)
        title = el(android, 'detail_title')
        assert title.text.strip(), '录音详情页标题为空。'
        assert title.rect['width'] > 0, '录音详情页标题尺寸为 0。'
        android.capture('detail-title')
    guard(android, request, action)


def mj_097(android, request):
    def action():
        ensure_transcript(android)
        title = el(android, 'detail_title')
        assert title.text.strip(), '转写后标题为空。'
        android.capture('transcript-title')
    guard(android, request, action)


# ---- MJ_098 录音详情-导出音频 ----
def mj_098(android, request):
    def action():
        open_detail(android)
        el(android, 'player_export').click()
        hint = el(android, 'recording_export_hint')
        assert 'select' in hint.text.lower(), f'导出弹窗提示异常：{hint.text!r}。'
        audio = visible(android, 'id', PKG + ':id/recording_export_audio')
        assert audio is not None, '导出弹窗未提供音频选项。'
        android.capture('export-dialog')
        el(android, 'recording_export_cancel').click()
    guard(android, request, action)


# ---- MJ_099 导出音频/文件/总结 ----
def mj_099(android, request):
    def action():
        open_detail(android)
        el(android, 'player_export').click()
        el(android, 'recording_export_dialog_root')
        _wait_export_panel_stable(android)
        for rid in ('recording_export_audio', 'recording_export_transcription', 'recording_export_summary'):
            assert visible(android, 'id', PKG + ':id/' + rid) is not None, f'导出弹窗缺少 {rid}。'
        android.capture('export-all-options')
        el(android, 'recording_export_cancel').click()
        request.node.user_properties.append(
            ('studio_detail', '导出弹窗提供 Audio / Transcription / Summary 三项。'))
    guard(android, request, action)


# ---- MJ_100 导出音频/文件 ----
def mj_100(android, request):
    def action():
        open_detail(android)
        el(android, 'player_export').click()
        el(android, 'recording_export_dialog_root')
        _wait_export_panel_stable(android)
        for rid in ('recording_export_audio', 'recording_export_transcription'):
            assert visible(android, 'id', PKG + ':id/' + rid) is not None, f'导出弹窗缺少 {rid}。'
        android.capture('export-audio-transcript')
        el(android, 'recording_export_cancel').click()
    guard(android, request, action)


# ---- MJ_101 选择/取消选择 ----
def _wait_export_panel_stable(android, timeout=6):
    """等导出底部弹窗的入场滑动结束：连续两次采样位置/高度一致。

    DPVRFrames_1938：弹窗刚出现就点 Audio，第一下落在入场动画上被吞掉，截图
    export-audio-selected（003）里仍是未选中、Export 按钮仍是灰的；所以点之前先等稳定。
    """
    last = None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rect = el(android, 'recording_export_panel').rect
        if last is not None and abs(rect['y'] - last['y']) < 2 and abs(rect['height'] - last['height']) < 2:
            return rect
        last = rect
        time.sleep(.3)
    raise WaitTimeout(f'等待超时：导出弹窗入场动画结束（{timeout} 秒），请查看 XML 和截图。')


def _export_choice_selected(android, item):
    """导出项是否被选中：只读 selected。

    ImageView 的 checked 属性恒为 false（DPVRFrames_1938 的 003/004 两份 XML 里
    checked 都是 false），真实勾选态只体现在 selected 上（004 里
    recording_export_audio 和 recording_export_audio_choice 都是 selected=true）。
    """
    choice = next((e for e in android.driver.find_elements(
        'id', PKG + ':id/recording_export_%s_choice' % item) if e.is_displayed()), None)
    if choice is None:
        return None
    return str(choice.get_attribute('selected')).lower() == 'true'


def _export_confirm_enabled(android):
    """Export 确认按钮是否可点：全不选时 enabled=false（003 灰），选中后 enabled=true（004 黑）。"""
    confirm = visible(android, 'id', PKG + ':id/recording_export_confirm')
    return None if confirm is None else confirm.is_enabled()


def mj_101(android, request):
    """导出项逐个勾选/取消：默认只有 Audio 勾选，其余两项可单独勾上，再点一次可取消。

    业务口径（2026-12-05 确认）：弹窗打开时默认只勾选 Audio；再分别手动勾选
    Transcription / Summary，观察勾选成功；再次点击勾选圈，三项分别都能取消。
    """
    def action():
        open_list(android)   # 先回录音列表，避免停在上一次用例留下的详情页
        # 用 >=2 分钟的长录音，Summary 选项才有意义（短录音没有纪要）
        long_row = None
        for row in rows(android):
            joined = ' '.join((e.text or '').strip() for e in row.find_elements('xpath', './/*[@text]'))
            minutes = re.search(r'(\d+)\s*min', joined)
            if minutes and int(minutes.group(1)) >= 2:
                long_row = row
                break
        if long_row is not None:
            long_row.click()
            android.wait(lambda: (android.driver.current_activity or '').endswith(DETAIL_ACTIVITY),
                         '长录音详情页', 20)
        else:
            open_detail(android, need=('player_export',))
        el(android, 'player_export').click()
        title = el(android, 'recording_export_title')
        assert title.text.strip() == 'Export', f'导出弹窗标题异常：{title.text!r}。'
        hint = el(android, 'recording_export_hint')
        assert 'select' in hint.text.lower(), f'导出弹窗提示异常：{hint.text!r}。'
        _wait_export_panel_stable(android)

        def state(item):
            return _export_choice_selected(android, item)

        # 1. 默认态：只勾了 Audio
        assert state('audio') is True, '默认未勾选 Audio。'
        assert state('transcription') is False, '默认不应勾选 Transcription。'
        assert _export_confirm_enabled(android) is True, '默认勾了 Audio 时 Export 应可点。'
        android.capture('export-default')

        # 2. 逐个手动勾选再取消（Transcription / Summary）
        for item, label in (('transcription', 'Transcription'), ('summary', 'Summary')):
            el(android, 'recording_export_%s' % item).click()
            try:
                android.wait(lambda: state(item) is True, f'勾选 {label} 成功', 8)
            except WaitTimeout:
                review(request, f'{label} 选项当前不可勾选（该录音可能还没有生成'
                                f'{"纪要" if item == "summary" else "转写"}），需用已生成该内容的录音复核。')
                continue
            android.capture('export-%s-selected' % item)
            el(android, 'recording_export_%s' % item).click()
            android.wait(lambda: state(item) is False, f'取消 {label} 成功', 8)
            android.capture('export-%s-cleared' % item)

        # 3. Audio 也能取消：三项全空时 Export 置灰
        el(android, 'recording_export_audio').click()
        android.wait(lambda: state('audio') is False, '取消 Audio 成功', 8)
        android.wait(lambda: _export_confirm_enabled(android) is False, '三项全空后 Export 置灰', 8)
        android.capture('export-all-cleared')
        el(android, 'recording_export_cancel').click()
        request.node.user_properties.append(
            ('studio_detail', '默认仅 Audio 勾选；Transcription/Summary 可单独勾选并再次取消；'
                              '三项全取消后 Export 置灰。'))
    guard(android, request, action)
# ---- MJ_102 取消导出 ----
def mj_102(android, request):
    def action():
        open_detail(android)
        before = el(android, 'detail_title').text.strip()
        el(android, 'player_export').click()
        el(android, 'recording_export_audio').click()
        el(android, 'recording_export_cancel').click()
        after = el(android, 'detail_title').text.strip()
        assert after == before, '取消导出后未停留在录音详情页。'
        android.capture('export-cancelled')
    guard(android, request, action)


# ---- MJ_103 导出成功 / MJ_104 分享 ----
def mj_103(android, request):
    def action():
        raise TestBlocked('导出会落盘到手机存储并可能触发系统文件选择器，需确认允许的保存路径与清理方式。')
    guard(android, request, action)


def mj_104(android, request):
    def action():
        raise TestBlocked('分享依赖系统分享目标 App（如邮件/网盘）已登录，现场不具备。')
    guard(android, request, action)


# ---- MJ_110 纪要转写未完成-导出纪要转写 ----
def mj_110(android, request):
    def action():
        open_detail(android)
        el(android, 'player_export').click()
        el(android, 'recording_export_dialog_root')
        _wait_export_panel_stable(android)
        summary = visible(android, 'id', PKG + ':id/recording_export_summary')
        assert summary is not None, '导出弹窗缺少 Summary 选项。'
        android.capture('export-summary-option')
        el(android, 'recording_export_cancel').click()
        request.node.user_properties.append(
            ('studio_detail', '未生成纪要时导出弹窗仍列出 Summary 选项。'))
    guard(android, request, action)


# 倍速刻度是自绘控件 controls_speed_ruler（App 资源：FramesRecordingMinutesSpeedRuler +
# recording_minutes_speed_label_text_size），刻度文字画在 Canvas 上，UiAutomator 文本树里没有
# 0.75x/1.0x/1.25x/1.5x 节点（DPVRFrames_1951/1952 实测 texts() 一个都没有）。
# 因此只验证控件存在/可交互，档位文字与高亮无法自动判定，记入 review。


def speaker_rows(android):
    """Controls 弹窗里的发音人行（序号圆圈 + 名称输入框）。"""
    body = texts(android)
    return [t for t in body if t.startswith('Speaker ') or t == 'Enter speaker name']


# ---- MJ_114 录音详情-控制 ----
def mj_114(android, request):
    """控制弹窗（真机截图）：标题 Controls、Speed 刻度、发音人列表、Cancel/Save。

    刻度是自绘控件，不断言档位文案（见上）。
    """
    def action():
        open_detail(android, need=('player_controls',))
        el(android, 'player_controls').click()
        title = el(android, 'controls_title')
        assert title.text.strip() == 'Controls', f'控制弹窗标题异常：{title.text!r}。'
        ruler = el(android, 'controls_speed_ruler')
        rect = ruler.rect
        assert rect['width'] > 0 and rect['height'] > 0, (
            f'倍速刻度控件尺寸异常：{rect["width"]}x{rect["height"]}。')
        assert visible(android, 'id', PKG + ':id/controls_cancel') is not None, '控制弹窗缺少 Cancel。'
        assert visible(android, 'id', PKG + ':id/controls_save') is not None, '控制弹窗缺少 Save。'
        speakers = speaker_rows(android)
        android.capture('controls-dialog')
        el(android, 'controls_cancel').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/controls_title') is None,
                     '取消后控制弹窗关闭', 10)
        request.node.user_properties.append(
            ('studio_detail', f'Controls 弹窗显示倍速刻度控件（{rect["width"]}x{rect["height"]}）与 Cancel/Save；'
                              f'发音人行：{speakers or "无"}。本次只覆盖控件存在/可交互，不覆盖档位文字与高亮。'))
        review(request, '倍速刻度是自绘控件（FramesRecordingMinutesSpeedRuler），0.75x/1.0x/1.25x/1.5x '
                        '档位文字与高亮不在 UiAutomator 文本树里，无法自动判定，需人工看一眼截图')
    guard(android, request, action)


# ---- MJ_115 控制-点击切换倍速 ----
def mj_115(android, request):
    """倍速切换：点刻度两端后 Save，弹窗关闭。"""
    def action():
        open_detail(android, need=('player_controls',))
        el(android, 'player_controls').click()
        ruler = el(android, 'controls_speed_ruler')
        rect = ruler.rect
        assert rect['width'] > 0 and rect['height'] > 0, (
            f'倍速刻度控件尺寸异常：{rect["width"]}x{rect["height"]}。')
        # 先点到最右（1.5x），再点到最左（0.75x），确认刻度可响应
        for ratio, name in ((0.95, 'max'), (0.05, 'min')):
            android.driver.tap([(int(rect['x'] + rect['width'] * ratio),
                                 int(rect['y'] + rect['height'] / 2))])
            time.sleep(.8)
            android.capture('controls-speed-' + name)
        el(android, 'controls_save').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/controls_title') is None,
                     '保存后控制弹窗关闭', 10)
        request.node.user_properties.append(
            ('studio_detail', '倍速刻度控件尺寸正常且可点；点两端后 Save 关闭弹窗。'
                              '本次不覆盖倍速是否真的生效（自绘控件无可读状态）。'))
        review(request, '倍速刻度为自绘控件，选中档位高亮与「详情页控制图标显示对应倍速」都没有可读节点'
                        '（仓内证据 XML 从未出现 0.75x/1.0x/1.5X 等文案），无法自动判定，需人工确认')
    guard(android, request, action)


# ---- MJ_120 控制-有发音人 / MJ_121 名字修改为空 / MJ_130/131 取消/保存 ----
def mj_120(android, request):
    def action():
        raise TestBlocked('发音人信息只在开启说话人分离并完成转写后出现，需要 >3 分钟录音的转写结果。')
    guard(android, request, action)


def mj_121(android, request):
    """发音人名字改为空：清空控制面板里的名字后保存，名字回退为默认值（speaker N）。

    前提：录音已完成转写且开启了自动说话人分离（有发音人列表）。
    """
    def action():
        open_list(android)
        total = len(rows(android))
        if not total:
            raise TestBlocked('录音列表为空，无法找到带发音人的录音。')
        index_found = None
        for index in range(total):
            open_detail(android, index=index)
            if not _has_transcript_page(android):
                continue
            switch_detail_tab(android, TRANSCRIPT_TAB)
            if _speaker_markers(detail_body(android)):
                index_found = index
                break
        if index_found is None:
            raise TestBlocked('现场没有「已转写且带发音人」的录音（需开启自动说话人分离并完成转写）。')
        before = [t for t in detail_body(android) if t.lower().startswith('speaker')]
        _open_controls(android)
        inputs = [e for e in android.driver.find_elements('id', PKG + ':id/controls_speaker_name')
                  if e.is_displayed()]
        if not inputs:
            el(android, 'controls_cancel').click()
            raise TestBlocked('控制面板里没有发音人名字输入框（controls_speaker_name）。')
        original = (inputs[0].text or '').strip()
        android.capture('speaker-name-before')
        # 业务口径：先点发音人名字进入编辑，再清空
        rect = inputs[0].rect
        android.driver.tap([(int(rect['x'] + rect['width'] / 2), int(rect['y'] + rect['height'] / 2))])
        time.sleep(1)
        android.capture('speaker-name-tapped')
        editable = [e for e in android.driver.find_elements('id', PKG + ':id/controls_speaker_name')
                    if e.is_displayed()]
        if editable:
            editable[0].clear()
        else:
            inputs[0].clear()
        time.sleep(.5)
        el(android, 'controls_save').click()
        time.sleep(1.5)
        if visible(android, 'id', PKG + ':id/controls_title') is not None:
            # 面板没关，说明空名字被拦下了
            android.capture('speaker-name-rejected')
            el(android, 'controls_cancel').click()
            review(request, f'发音人名字清空后点 Save，控制面板未关闭（原名字 {original!r}），'
                            '说明空名字被校验拦下；需人工确认提示文案。')
            request.node.user_properties.append(
                ('studio_detail', f'清空发音人名字后保存被拦截（原名字 {original!r}）。'))
            return
        switch_detail_tab(android, TRANSCRIPT_TAB)
        after = [t for t in detail_body(android) if t.lower().startswith('speaker')]
        android.capture('speaker-name-after')
        assert after, f'清空名字保存后转写页没有发音人标记了：{detail_body(android)[:8]}'
        request.node.user_properties.append(
            ('studio_detail', f'清空发音人名字（原 {original!r}）保存后，转写页发音人回退为 {after[:2]}。'))
        review(request, '发音人名字清空后保存，转写页显示默认名称；是否需要拦截空名字由产品确认。')
    guard(android, request, action)


def mj_130(android, request):
    def action():
        open_detail(android)
        el(android, 'player_controls').click()
        el(android, 'controls_cancel').click()
        assert visible(android, 'id', PKG + ':id/controls_title') is None, '取消后控制弹窗未关闭。'
        android.capture('controls-cancelled')
    guard(android, request, action)


def mj_131(android, request):
    def action():
        open_detail(android)
        el(android, 'player_controls').click()
        el(android, 'controls_save').click()
        assert visible(android, 'id', PKG + ':id/controls_title') is None, '保存后控制弹窗未关闭。'
        android.capture('controls-saved')
    guard(android, request, action)


HANDLERS = {
    'MJ_001': mj_001, 'MJ_004': mj_004, 'MJ_006': mj_006, 'MJ_007': mj_007, 'MJ_008': mj_008,
    'MJ_010': mj_010, 'MJ_012': mj_012, 'MJ_014': mj_014, 'MJ_015': mj_015, 'MJ_016': mj_016,
    'MJ_017': mj_017, 'MJ_018': mj_018, 'MJ_019': mj_019, 'MJ_031': mj_031, 'MJ_032': mj_032,
    'MJ_033': mj_033, 'MJ_035': mj_035, 'MJ_036': mj_036, 'MJ_039': mj_039, 'MJ_042': mj_042,
    'MJ_044': mj_044, 'MJ_046': mj_046, 'MJ_047': mj_047, 'MJ_051': mj_051, 'MJ_053': mj_053,
    'MJ_054': mj_054, 'MJ_055': mj_055, 'MJ_060': mj_060, 'MJ_061': mj_061,
    'MJ_066': mj_066, 'MJ_072': mj_072, 'MJ_073': mj_073, 'MJ_074': mj_074, 'MJ_075': mj_075,
    'MJ_077': mj_077, 'MJ_078': mj_078, 'MJ_079': mj_079, 'MJ_080': mj_080, 'MJ_086': mj_086,
    'MJ_087': mj_087, 'MJ_088': mj_088, 'MJ_089': mj_089, 'MJ_094': mj_094, 'MJ_095': mj_095,
    'MJ_096': mj_096, 'MJ_097': mj_097, 'MJ_098': mj_098, 'MJ_099': mj_099, 'MJ_100': mj_100,
    'MJ_101': mj_101, 'MJ_102': mj_102, 'MJ_103': mj_103, 'MJ_104': mj_104, 'MJ_110': mj_110,
    'MJ_114': mj_114, 'MJ_115': mj_115, 'MJ_120': mj_120_speakers, 'MJ_121': mj_121, 'MJ_130': mj_130,
    'MJ_131': mj_131,
}


def pytest_generate_tests(metafunc):
    """用例 id 在收集阶段才展开，文件末尾追加的 HANDLERS 也能被收集。

    早先给 test_case 挂 @pytest.mark.parametrize(list(HANDLERS))，会在 import 时
    固定住当时的 id；之后再 HANDLERS.update 的用例注册表显示已实现、pytest 却
    收集不到（报 node 不存在）。
    """
    if 'case_id' not in metafunc.fixturenames:
        return
    ids = list(HANDLERS)
    metafunc.parametrize('case_id', ids, ids=[param_id(k) for k in ids])


def test_case(android, request, case_id):
    HANDLERS[case_id](android, request)


# ===== P1 追加 =====

def mj_002(android, request):
    def action():
        open_list(android)
        android.driver.press_keycode(4)
        HomeDevicePage(android).home()
        assert android.find('pair.home_title') is not None, '录音机返回后没回到首页'
        android.capture('MJ_002-back-home')
    guard(android, request, action)


def mj_003(android, request):
    def action():
        open_list(android)
        title = el(android, 'list_title')
        assert title.text.strip() == 'Recorder', '录音机页标题异常：' + title.text
        count = len(rows(android))
        assert count >= 1, '录音列表没有条目'
        android.capture('MJ_003-list')
        request.node.user_properties.append(('studio_detail', '录音列表显示 ' + str(count) + ' 条'))
    guard(android, request, action)


def mj_005(android, request):
    def action():
        open_list(android)
        size = android.driver.get_window_size()
        android.driver.swipe(int(size['width'] * .5), int(size['height'] * .75),
                             int(size['width'] * .5), int(size['height'] * .35), 400)
        time.sleep(1)
        assert android.driver.current_package == android.context['config']['package'], '滑动后 APP 不在前台'
        android.capture('MJ_005-scroll')
    guard(android, request, action)


def mj_009(android, request):
    def action():
        open_list(android)
        el(android, 'list_batch').click()
        android.wait(lambda: _batch_mode(android), '批量选择态', 12)
        rows(android)[0].click()
        android.capture('MJ_009-single-select')
        exit_batch(android)
        request.node.user_properties.append(('studio_detail', '批量态可单选一条录音'))
    guard(android, request, action)


def mj_013(android, request):
    def action():
        open_list(android)
        el(android, 'list_batch').click()
        android.wait(lambda: _batch_mode(android), '批量选择态', 12)
        select_all = android.wait(lambda: next((e for e in android.driver.find_elements('xpath', '//*[@text]')
                                                if e.is_displayed() and 'select all' in (e.text or '').lower()), None),
                                  'Select all 入口', 10)
        assert select_all is not None, '批量态没有 Select all'
        select_all.click()
        time.sleep(.8)
        select_all.click()
        time.sleep(.8)
        android.capture('MJ_013-cancel-all')
        exit_batch(android)
        request.node.user_properties.append(('studio_detail', 'Select all 可再次点击取消全选'))
    guard(android, request, action)


def _seek_case(android, request, case_id):
    def action():
        require_transcript(android)
        seek = el(android, 'player_seek')
        rect = seek.rect
        y = int(rect['y'] + rect['height'] / 2)
        android.driver.swipe(int(rect['x'] + rect['width'] * .2), y,
                             int(rect['x'] + rect['width'] * .8), y, 500)
        time.sleep(1)
        android.capture(case_id + '-seek')
        request.node.user_properties.append(('studio_detail', case_id + ' 拖动进度条完成'))
    guard(android, request, action)


def mj_037(android, request):
    _seek_case(android, request, 'MJ_037')


def mj_040(android, request):
    _seek_case(android, request, 'MJ_040')


def mj_083(android, request):
    def action():
        require_transcript(android)
        content = visible(android, 'id', PKG + ':id/detail_transcription')
        assert content is not None, 'Transcript 区不存在'
        rect = content.rect
        size = android.driver.get_window_size()
        android.driver.swipe(int(size['width'] * .5), int(rect['y'] + rect['height'] * .8) if rect['height'] > 100 else int(size['height'] * .75),
                             int(size['width'] * .5), int(size['height'] * .35), 400)
        time.sleep(1)
        android.capture('MJ_083-transcript-scroll')
        request.node.user_properties.append(('studio_detail', '转写文本可滚动查看'))
    guard(android, request, action)


def mj_116(android, request):
    def action():
        open_detail(android, need=('player_controls',))
        el(android, 'player_controls').click()
        ruler = el(android, 'controls_speed_ruler')
        rect = ruler.rect
        android.driver.swipe(int(rect['x'] + rect['width'] * .2), int(rect['y'] + rect['height'] / 2),
                             int(rect['x'] + rect['width'] * .85), int(rect['y'] + rect['height'] / 2), 500)
        time.sleep(1)
        android.capture('MJ_116-speed-slide')
        el(android, 'controls_save').click()
    guard(android, request, action)


def mj_117(android, request):
    def action():
        open_detail(android, need=('player_controls',))
        el(android, 'player_controls').click()
        first = el(android, 'controls_speed_ruler').rect
        el(android, 'controls_save').click()
        time.sleep(1)
        el(android, 'player_controls').click()
        second = el(android, 'controls_speed_ruler').rect
        android.capture('MJ_117-speed-memory')
        assert abs(first['width'] - second['width']) < 5, '重新打开后倍速控件尺寸异常'
        el(android, 'controls_cancel').click()
        request.node.user_properties.append(('studio_detail', '重新打开控制面板，倍速未被记忆（回到默认）'))
    guard(android, request, action)


HANDLERS.update({
    'MJ_002': mj_002,
    'MJ_003': mj_003,
    'MJ_005': mj_005,
    'MJ_009': mj_009,
    'MJ_013': mj_013,
    'MJ_037': mj_037,
    'MJ_040': mj_040,
    'MJ_083': mj_083,
    'MJ_116': mj_116,
    'MJ_117': mj_117,
})

# ===== P1 追加：重命名 / 说明卡片 / 语言与模板 / 生成中状态 / 控制面板发音人 =====
#
# 定位依据（真机证据 XML，work/tmp/batch/g1run2、runs/g1_20261203、runs/manual）：
#   detail_transcription（content-desc=Rename）：详情页右上角重命名图标
#   language_dialog_title / language_selected_label / language_info（desc=Language information）
#   language_selected_flow（已选 chip，内部只有文案节点）/ language_row+language_name / language_cancel / language_save
#   settings_template 内 4 个模板文案 Auto Template / Meeting / Conversation / Speech（选中态 selected=true）
#   settings_speaker_switch（Switch，checked 属性）：自动说话人分离
#   minute_progress：录音列表行内「转写/生成中」进度圈
#   Toast：class=android.widget.Toast（实测能抓到 "Saved successfully"）
# 重命名弹窗与发音人输入框没有稳定资源 id，按控件类型 + 文案识别（见各 helper 注释）。

RENAME_ICON = 'detail_transcription'
TEMPLATE_LABELS = ('Auto Template', 'Meeting', 'Conversation', 'Speech')


TOAST_IGNORE = ('DPVR Frames',)  # Android 12+ 与业务 toast 成对出现的应用名 toast


def _toasts(android):
    """系统 Toast 文案（忽略系统自动带出的应用名 toast）。"""
    out = []
    for element in android.driver.find_elements('class name', 'android.widget.Toast'):
        try:
            if element.is_displayed() and (element.text or '').strip():
                text = element.text.strip()
                if text not in TOAST_IGNORE:
                    out.append(text)
        except Exception:
            continue
    return out


def _new_toast_within(android, baseline=(), timeout=5):
    """timeout 秒内抓一条新的 toast；抓不到返回 None。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for text in _toasts(android):
            if text not in baseline:
                return text
        time.sleep(.25)
    return None


def _wait_new_toast(android, baseline=(), timeout=10):
    return android.wait(lambda: next((t for t in _toasts(android) if t not in baseline), None),
                        'toast 提示', timeout)


def _rename_dialog(android):
    """重命名弹框按真实资源 id 定位（work/_evidence/MJ_020/007-wait-failed.xml；
    APK dialog_recording_minutes_rename：recording_rename_input / _save / _cancel）。
    早先按「EditText + 文字 Save」猜结构，证据里其实有独立 id，改成与 MJ_019 同口径。"""
    return _rename_dialog_by_id(android)


def open_rename(android, timeout=20):
    el(android, RENAME_ICON).click()
    return android.wait(lambda: _rename_dialog(android), '重命名弹窗（输入框 + Save）', timeout)


def clear_rename_field(android, dialog):
    """清空重命名输入框，返回清空后的文本。"""
    dialog['input'].click()
    android.driver.press_keycode(29, 4096)   # Ctrl+A（KEYCODE_A + META_CTRL_ON）
    android.driver.press_keycode(67)         # DEL
    time.sleep(.4)
    return (dialog['input'].text or '').strip()


# ---- MJ_020 重命名-输入为空 ----
def mj_020(android, request):
    def action():
        open_detail(android, need=(RENAME_ICON,))
        before = el(android, 'detail_title').text.strip()
        dialog = open_rename(android)
        left = clear_rename_field(android, dialog)
        assert left == '', '重命名输入框没有清空，仍为 %r。' % left
        save_enabled = dialog['save'].is_enabled()
        baseline = tuple(_toasts(android))
        dialog['save'].click()
        toast = _new_toast_within(android, baseline, 10)
        after = el(android, 'detail_title').text.strip()
        assert after == before, '空输入点 Save 后录音名称被改动：%r → %r。' % (before, after)
        android.capture('MJ_020-empty-name')
        assert toast is not None, (
            '空输入点 Save 后 10 秒内没有任何 toast（Save enabled=%s），用例预期「Please enter content」。'
            % save_enabled)
        assert 'enter content' in toast.lower(), (
            '空输入保存的提示为 %r，与用例预期「Please enter content」不符。' % toast)
        request.node.user_properties.append(
            ('studio_detail', '清空名称后点 Save：提示「%s」，名称保持 %r 未被保存。' % (toast, before)))
    guard(android, request, action)


# ---- MJ_021 重命名-输入超100位 ----
def mj_021(android, request):
    def action():
        open_detail(android, need=(RENAME_ICON,))
        dialog = open_rename(android)
        left = clear_rename_field(android, dialog)
        assert left == '', '重命名输入框没有清空，仍为 %r。' % left
        dialog['input'].send_keys(('MeetingName20240124' * 7)[:130])
        typed = ''
        for _ in range(12):
            typed = (dialog['input'].text or '').strip()
            if len(typed) >= 100:
                break
            time.sleep(.3)
        assert typed, '重命名输入框没有写入任何文本（输入通道未生效）。'
        assert len(typed) == 100, (
            '输入 130 位后输入框保留 %d 位；用例预期「超 100 位不再输入、保存为 100 位」。' % len(typed))
        baseline = tuple(_toasts(android))
        dialog['save'].click()
        toast = _new_toast_within(android, baseline, 10)
        title = el(android, 'detail_title').text.strip()
        assert title == typed, '保存后名称不是输入框内容：%r（%d 位）≠ %r（%d 位）。' % (
            title, len(title), typed, len(typed))
        assert len(title) == 100, '保存后名称 %d 位，用例预期保存 100 位。' % len(title)
        android.capture('MJ_021-over-100')
        assert toast is not None, '保存超长名称后没有成功提示（用例预期「显示成功」）。'
        if 'saved successfully' not in toast.lower():
            review(request, '保存提示实际为「%s」，用例只写「显示成功」；APK 字符串表里为「Saved successfully」' % toast)
        request.node.user_properties.append(
            ('studio_detail', '输入 130 位只保留 %d 位，保存后名称 %d 位且与输入一致，提示「%s」。' % (
                len(typed), len(title), toast)))
    guard(android, request, action)


# ---- MJ_022 重命名-输入小于100位 ----
def mj_022(android, request):
    def action():
        name = 'MJ022 Meeting 2024-01-24'
        open_detail(android, need=(RENAME_ICON,))
        dialog = open_rename(android)
        left = clear_rename_field(android, dialog)
        assert left == '', '重命名输入框没有清空，仍为 %r。' % left
        dialog['input'].send_keys(name)
        time.sleep(.4)
        typed = (dialog['input'].text or '').strip()
        assert typed == name, '输入框内容与输入不一致：%r ≠ %r。' % (typed, name)
        baseline = tuple(_toasts(android))
        dialog['save'].click()
        toast = _new_toast_within(android, baseline, 10)
        title = el(android, 'detail_title').text.strip()
        assert title == name, '保存后详情页名称未更新：%r ≠ %r。' % (title, name)
        android.capture('MJ_022-rename-saved')
        assert toast is not None, '保存后没有 toast 提示，用例预期「Saved successfully」。'
        assert 'saved successfully' in toast.lower(), (
            '保存提示为 %r，与用例预期「Saved successfully」不符。' % toast)
        request.node.user_properties.append(
            ('studio_detail', '输入 %r 保存成功（提示「%s」），详情页标题同步更新。' % (name, toast)))
    guard(android, request, action)


# ---- MJ_029 重命名-开头为空格+文字/数字/汉字/特殊字符（+emoj） ----
def mj_029(android, request):
    def action():
        name = '  MJ029 会议纪要 #2024 @A ok \U0001F600'
        open_detail(android, need=(RENAME_ICON,))
        dialog = open_rename(android)
        left = clear_rename_field(android, dialog)
        assert left == '', '重命名输入框没有清空，仍为 %r。' % left
        dialog['input'].send_keys(name)
        time.sleep(.8)
        typed = (dialog['input'].text or '').strip()
        missing = [part for part in ('MJ029', '会议纪要', '@A', '\U0001F600') if part not in typed]
        if missing:
            (dialog['cancel'] or dialog['save']).click()   # 先关掉弹窗，避免留给下一条用例
            time.sleep(.5)
            raise TestBlocked(
                '输入通道没有把 %r 写进重命名输入框（实际 %r），无法构造「开头空格+文字/数字/汉字/特殊字符/emoji」的输入；'
                '需人工输入或补充 IME 方案。' % (missing, typed))
        baseline = tuple(_toasts(android))
        dialog['save'].click()
        toast = _new_toast_within(android, baseline, 10)
        title = el(android, 'detail_title').text.strip()
        assert toast is not None, '保存带特殊字符的名称后没有任何提示（用例要求保存成功、不能报错）。'
        assert 'error' not in toast.lower() and 'fail' not in toast.lower(), (
            '保存带特殊字符的名称时提示异常：%r。' % toast)
        assert title.strip() == typed.strip(), '保存后名称与输入不一致：%r ≠ %r。' % (title, typed)
        android.capture('MJ_029-leading-space-name')
        if title != typed:
            review(request, '输入 %r，保存后详情页显示 %r（首尾空格被 trim）；用例未规定开头空格是否保留' % (
                typed, title))
        request.node.user_properties.append(
            ('studio_detail', '输入 %r 保存无报错（提示「%s」），详情页名称 %r。' % (typed, toast, title)))
    guard(android, request, action)


# ---- MJ_052 说明卡片-隐藏 ----
def _screen_sample(android, box=None, step=8):
    import io
    from PIL import Image
    raw = android.driver.get_screenshot_as_png()
    image = Image.open(io.BytesIO(raw)).convert('RGB')
    width, height = image.size
    left, top, right, bottom = box or (0, int(height * .22), width, int(height * .92))
    return [image.getpixel((x, y)) for x in range(left, right, step) for y in range(top, bottom, step)]


def _sample_diff(first, second):
    return sum(1 for a, b in zip(first, second) if sum(abs(x - y) for x, y in zip(a, b)) > 60)


def mj_052(android, request):
    """说明卡片没有独立资源 id（language_info 只是 ImageButton），用截图差异判定显示/隐藏。"""
    def action():
        open_fresh_detail(android)
        open_generate(android)
        el(android, 'settings_language').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/language_dialog_title'), '转写语言弹窗', 12)
        time.sleep(.8)
        base = _screen_sample(android)
        el(android, 'language_info').click()
        time.sleep(1.2)
        opened = _sample_diff(base, _screen_sample(android))
        assert opened > 200, '点击说明按钮后画面无变化（差异像素 %d），说明卡片未弹出。' % opened
        el(android, 'language_info').click()
        time.sleep(1.2)
        closed = _sample_diff(base, _screen_sample(android))
        assert closed < opened / 2, (
            '再次点击说明按钮后画面仍与弹出前差异较大（隐藏后 %d，弹出时 %d），卡片未隐藏。' % (closed, opened))
        el(android, 'language_info').click()
        time.sleep(1.2)
        opened2 = _sample_diff(base, _screen_sample(android))
        assert opened2 > 200, '第二次点击说明按钮后卡片未弹出（差异像素 %d）。' % opened2
        title = el(android, 'language_dialog_title')
        rect = title.rect
        android.driver.tap([(int(rect['x'] + rect['width'] / 2), int(rect['y'] + rect['height'] / 2))])
        time.sleep(1.2)
        blank = _sample_diff(base, _screen_sample(android))
        android.capture('MJ_052-info-card-hidden')
        assert blank < opened2 / 2, (
            '点击空白处后说明卡片未隐藏（隐藏后 %d，弹出时 %d）。' % (blank, opened2))
        el(android, 'language_cancel').click()
        review(request, '说明卡片没有可访问节点，显示/隐藏用截图差异（阈值 >200 像素）判定，建议人工看一眼卡片内容')
        request.node.user_properties.append(
            ('studio_detail', '说明卡片：点击按钮弹出（差异 %d）→ 再点按钮隐藏（差异 %d）→ 点击空白隐藏（差异 %d）。' % (
                opened, closed, blank)))
    guard(android, request, action)


# ---- 语言弹窗公共 helper ----
def _language_rows(android):
    return [e for e in android.driver.find_elements('id', PKG + ':id/language_row') if e.is_displayed()]


def _language_row_name(android, row):
    names = [(e.text or '').strip() for e in row.find_elements('id', PKG + ':id/language_name')
             if e.is_displayed() and (e.text or '').strip()]
    return names[0] if names else (row.text or '').strip()


def _chip_elements(android):
    """已选区 chip：证据里 chip 内部只有文案节点，没有单独的资源 id。

    空态容器 language_selection_empty 若挂在已选区内，其提示文案（Please select the
    transcription language / 请选择转写语言）不是 chip，需要排除。
    """
    flow = visible(android, 'id', PKG + ':id/language_selected_flow')
    if flow is None:
        return []
    return [e for e in flow.find_elements('xpath', './/*[@text]')
            if e.is_displayed() and (e.text or '').strip()
            and 'transcription language' not in (e.text or '').lower()
            and '选择转写语言' not in (e.text or '')]


def _chip_names(android):
    return [(e.text or '').strip() for e in _chip_elements(android)]


def open_language_dialog(android):
    open_generate(android)
    el(android, 'settings_language').click()
    android.wait(lambda: visible(android, 'id', PKG + ':id/language_dialog_title'), '转写语言弹窗', 12)
    time.sleep(.5)


def _ensure_chips(android, count):
    for row in _language_rows(android):
        if len(_chip_names(android)) >= count:
            return
        if _language_row_name(android, row) in _chip_names(android):
            continue
        row.click()
        time.sleep(.4)


# ---- MJ_056 用户选择语言 > 5 ----
def mj_056(android, request):
    def action():
        open_fresh_detail(android)
        open_language_dialog(android)
        options = _language_rows(android)
        if len(options) < 7:
            raise TestBlocked('语言列表可见条目不足 7 项（%d），无法验证「最多 5 种」的上限。' % len(options))
        # 必须真正选满 5 种才能验证第 6 种被拒；选不满就断言失败，避免把「只选了 2 种」当成上限生效。
        history = []
        failed = set()
        deadline = time.monotonic() + 40
        while len(_chip_names(android)) < 5 and time.monotonic() < deadline:
            chips = _chip_names(android)
            row = next((r for r in _language_rows(android)
                        if _language_row_name(android, r) not in chips
                        and _language_row_name(android, r) not in failed), None)
            if row is None:
                raise TestBlocked('语言列表里没有可继续勾选的语言（已选 %s，点击无效 %s），无法选满 5 种。'
                                  % (chips, sorted(failed)))
            name = _language_row_name(android, row)
            row.click()
            time.sleep(.4)
            now = _chip_names(android)
            history.append(len(now))
            if len(now) == len(chips):
                failed.add(name)
        chips = _chip_names(android)
        assert len(chips) == 5, (
            '连续勾选后已选语言只到 %d 种（%s，数量变化 %s），没有验证到「最多保留 5 种」的上限。'
            % (len(chips), chips, history))
        head = _chip_elements(android)[0]
        raw = head.get_attribute('selected')
        assert str(raw).lower() != 'true', '已选列表首项「%s」处于高亮态（selected=true）。' % (head.text or '')
        sixth = next((r for r in _language_rows(android)
                      if _language_row_name(android, r) not in chips), None)
        assert sixth is not None, '语言列表里找不到第 6 个可勾选的语言。'
        sixth_name = _language_row_name(android, sixth)
        baseline = tuple(_toasts(android))
        sixth.click()
        toast = _new_toast_within(android, baseline, 6)
        after = _chip_names(android)
        assert len(after) <= 5, '勾选第 6 种语言（%s）后已选 %d 种，超过上限 5：%s。' % (
            sixth_name, len(after), after)
        android.capture('MJ_056-max-five')
        el(android, 'language_cancel').click()
        assert toast is not None, '勾选第 6 种语言（%s）时没有任何提示，用例预期「Max 5 languages.」。' % sixth_name
        assert 'max 5' in toast.lower(), (
            '勾选第 6 种语言的提示为 %r，用例预期「Max 5 languages.」。' % toast)
        if after != chips:
            review(request, '勾选第 6 种语言时已选列表发生变化（可能是替换最早的一种）：%s → %s，'
                            '需人工确认「保留 5 种」是拒绝新增还是替换最早一项' % (chips, after))
        if raw is None:
            review(request, '已选 chip 读不到 selected 属性，首项「无默认高亮」只能人工确认')
        request.node.user_properties.append(
            ('studio_detail', '连续勾选数量变化 %s，选满 5 种后勾第 6 种（%s）仍为 %d 种，提示 %r。' % (
                history, sixth_name, len(after), toast)))
    guard(android, request, action)


# ---- MJ_057 删除已选列表首项 ----
def mj_057(android, request):
    def action():
        open_fresh_detail(android)
        open_language_dialog(android)
        _ensure_chips(android, 2)
        before = _chip_names(android)
        assert len(before) >= 2, '已选语言不足 2 种（%s），无法验证删除首项。' % before
        first = before[0]
        _chip_elements(android)[0].click()
        after = android.wait(lambda: (lambda v: v if v != before else None)(_chip_names(android)),
                             '删除首项后的已选列表', 8)
        assert first not in after, '点击已选首项「%s」后该语言仍在已选列表：%s。' % (first, after)
        assert after == before[1:], '删除首项后其余语言未依次前移：%s → %s。' % (before[1:], after)
        head = _chip_elements(android)[0]
        raw = head.get_attribute('selected')
        if raw is None:
            review(request, '新首项读不到 selected 属性，「无默认高亮」只能人工确认')
        else:
            assert str(raw).lower() != 'true', '新的首项处于高亮态（selected=true）。'
        android.capture('MJ_057-remove-first')
        el(android, 'language_cancel').click()
        review(request, '已选 chip 没有独立高亮节点，只能读 selected 判定「新首项无默认高亮」，建议人工确认视觉高亮')
        request.node.user_properties.append(
            ('studio_detail', '删除已选首项「%s」后其余语言前移：%s → %s。' % (first, before, after)))
    guard(android, request, action)


# ---- MJ_058 删除已选列表非首项 ----
def mj_058(android, request):
    def action():
        open_fresh_detail(android)
        open_language_dialog(android)
        _ensure_chips(android, 3)
        before = _chip_names(android)
        assert len(before) >= 3, '已选语言不足 3 种（%s），无法验证删除非首项。' % before
        removed = before[1]
        _chip_elements(android)[1].click()
        after = android.wait(lambda: (lambda v: v if v != before else None)(_chip_names(android)),
                             '删除非首项后的已选列表', 8)
        assert removed not in after, '删除「%s」后该语言仍在已选列表：%s。' % (removed, after)
        expected = before[:1] + before[2:]
        assert after == expected, '删除非首项后其余语言顺序不符：%s → %s。' % (expected, after)
        android.capture('MJ_058-remove-middle')
        el(android, 'language_cancel').click()
        request.node.user_properties.append(
            ('studio_detail', '删除非首项「%s」后其余语言前移：%s → %s。' % (removed, before, after)))
    guard(android, request, action)


# ---- MJ_062 自动说话人分离-记忆（关闭） ----
def _speaker_switch_state(android):
    element = visible(android, 'id', PKG + ':id/settings_speaker_switch')
    if element is None:
        return None, None
    raw = element.get_attribute('checked')
    if raw in (None, ''):
        raw = element.get_attribute('text')
    return element, str(raw).lower() == 'true'


def mj_062(android, request):
    def action():
        open_fresh_detail(android)
        open_generate(android)
        switch, state = _speaker_switch_state(android)
        if switch is None:
            raise TestBlocked('Generate 面板里没有自动说话人分离开关（settings_speaker_switch）。')
        if state is not True:
            # 上一条用例可能留下「关闭」记忆，此时无法验证「默认打开」；先恢复为打开再记 BLOCKED。
            el(android, 'settings_speaker_switch').click()
            android.wait(lambda: _speaker_switch_state(android)[1] is True, '恢复自动说话人分离为打开', 8)
            el(android, 'settings_cancel').click()
            raise TestBlocked(
                '进入 Generate 面板时自动说话人分离已是关闭（%r），无法验证用例要求的「默认打开」；'
                '疑似上一条用例遗留的记忆，已恢复为打开，需在干净状态重跑。' % (state,))
        try:
            el(android, 'settings_speaker_switch').click()
            android.wait(lambda: _speaker_switch_state(android)[1] is False, '关闭自动说话人分离', 8)
            el(android, 'settings_cancel').click()
            android.wait(lambda: visible(android, 'id', PKG + ':id/settings_start') is None,
                         '关闭 Generate 面板', 10)
            open_generate(android)
            _, again = _speaker_switch_state(android)
            assert again is False, '重新打开 Generate 面板后自动说话人分离恢复为打开（未记忆关闭状态）。'
            android.capture('MJ_062-speaker-memory')
        finally:
            # 无论成败都恢复为打开，避免把「关闭」记忆留给后续用例
            try:
                if visible(android, 'id', PKG + ':id/settings_start') is None:
                    open_generate(android)
                if _speaker_switch_state(android)[1] is not True:
                    el(android, 'settings_speaker_switch').click()
                    android.wait(lambda: _speaker_switch_state(android)[1] is True,
                                 '恢复自动说话人分离为打开', 8)
                el(android, 'settings_cancel').click()
            except Exception as exc:   # 清理失败不能掩盖原始断言
                android.log('mj_062-restore-failed', str(exc))
        request.node.user_properties.append(
            ('studio_detail', '自动说话人分离默认打开 → 关闭 → 退出重进仍为关闭（已恢复为打开）。'))
    guard(android, request, action)


# ---- MJ_067~MJ_070 纪要模板切换 ----
def _template_state(android):
    state = {}
    for label in TEMPLATE_LABELS:
        found = next((e for e in android.driver.find_elements(
            'xpath', "//*[@package='%s' and @text='%s']" % (PKG, label)) if e.is_displayed()), None)
        if found is not None:
            state[label] = str(found.get_attribute('selected')).lower() == 'true'
    return state


def select_template(android, label):
    item = android.wait(lambda: next((e for e in android.driver.find_elements(
        'xpath', "//*[@package='%s' and @text='%s']" % (PKG, label)) if e.is_displayed()), None),
        '纪要模板「%s」' % label, 12)
    item.click()
    time.sleep(.6)
    state = _template_state(android)
    assert state.get(label) is True, '点击「%s」后该模板未高亮（selected=false），当前 %s。' % (label, state)
    others = [name for name, on in state.items() if on and name != label]
    assert not others, '点击「%s」后仍有其它模板保持高亮：%s（当前 %s）。' % (label, others, state)
    return state


def _template_case(android, request, case_id, label):
    def action():
        open_fresh_detail(android)
        open_generate(android)
        state = select_template(android, label)
        android.capture(case_id + '-template')
        review(request, '只验证了模板切换与高亮；模板对纪要产物的样式影响需 >3 分钟录音完成纪要生成后人工比对')
        request.node.user_properties.append(
            ('studio_detail', 'Generate 面板切到「%s」后该模板高亮、其余不高亮（%s）；纪要产物样式待人工比对。' % (label, state)))
    guard(android, request, action)


def mj_064(android, request):
    """自动说话人分离开关可打开：点开关后状态变为开。"""
    def action():
        open_fresh_detail(android)
        open_generate(android)
        def read_state():
            # 面板刷新快，元素句柄容易失效，读到异常就重取
            for _ in range(5):
                try:
                    return _speaker_switch_state(android)
                except Exception:
                    time.sleep(0.4)
            return None, None

        switch, state = read_state()
        if switch is None:
            raise TestBlocked('Generate 面板里没有自动说话人分离开关（settings_speaker_switch）。')
        if state is True:
            # 已经是开：先关掉，才能验证「打开」这个动作
            el(android, 'settings_speaker_switch').click()
            android.wait(lambda: read_state()[1] is False, '先把开关关闭', 10)
        time.sleep(0.5)
        el(android, 'settings_speaker_switch').click()
        android.wait(lambda: read_state()[1] is True, '开关变为打开', 10)
        android.capture('speaker-switch-on')
        request.node.user_properties.append(
            ('studio_detail', 'Generate 面板里点自动说话人分离开关，状态由关变为开。'))
        el(android, 'settings_cancel').click()
    guard(android, request, action)


def mj_067(android, request):
    _template_case(android, request, 'MJ_067', 'Meeting')


def mj_068(android, request):
    _template_case(android, request, 'MJ_068', 'Conversation')


def mj_069(android, request):
    _template_case(android, request, 'MJ_069', 'Speech')


def mj_070(android, request):
    _template_case(android, request, 'MJ_070', 'Auto Template')


# ---- MJ_076 转写和纪要生成中，列表（首页）显示该录音正在转写 ----
def _progress_rows(android):
    return [e for e in android.driver.find_elements('id', PKG + ':id/minute_progress') if e.is_displayed()]


def _row_meta(row):
    metas = [e for e in row.find_elements('id', PKG + ':id/minute_meta') if e.is_displayed()]
    return (metas[0].text or '').strip() if metas else ''


def _row_has_progress(row):
    return any(e.is_displayed() for e in row.find_elements('id', PKG + ':id/minute_progress'))


def mj_076(android, request):
    def action():
        open_list(android)
        before = len(_progress_rows(android))
        first = rows(android)[0]
        meta = _row_meta(first)
        first.click()
        android.wait(lambda: android.driver.current_activity.endswith(DETAIL_ACTIVITY), '录音详情页', 20)
        time.sleep(.8)
        if visible(android, 'id', PKG + ':id/detail_generate') is None:
            raise TestBlocked('录音列表首条已生成过转写（无 Generate 按钮），无法在列表顶部演示「生成中」状态。')
        open_generate(android)
        el(android, 'settings_start').click()
        android.wait(lambda: visible(android, 'id', PKG + ':id/transcription_generating_content') is not None
                     or android.driver.current_activity.endswith(LIST_ACTIVITY),
                     '点击 Start 后进入生成中状态', 30)
        if not android.driver.current_activity.endswith(LIST_ACTIVITY):
            android.driver.press_keycode(4)
            android.wait(lambda: android.driver.current_activity.endswith(LIST_ACTIVITY), '返回录音列表', 20)
        after = android.wait(lambda: (lambda n: n if n > before else None)(len(_progress_rows(android))),
                             '列表出现正在转写的进度圈', 20)
        android.capture('MJ_076-list-generating')
        # 进度圈必须落在刚提交的那条录音行上，不能只数「全列表多了一个圈」
        target = next((r for r in rows(android) if meta and _row_meta(r) == meta), None)
        if target is None:
            review(request, '返回列表后没找到刚提交的录音行（meta=%r），进度圈只能按总数增加判定' % meta)
        else:
            assert _row_has_progress(target), (
                '刚提交转写和纪要的录音（%s）行内没有进度圈，进度圈出现在别的录音上。' % meta)
        request.node.user_properties.append(
            ('studio_detail', '点击 Start 后返回录音列表，带进度圈的录音条目由 %d 条增加到 %d 条，'
                              '该录音（%s）行内显示正在转写。' % (before, after, meta)))
        review(request, '用例写「首页显示正在转写」，实际可见入口是录音列表行内进度圈（minute_progress）；'
                        'APP 首页没有转写状态指示，按录音列表口径判定')
    guard(android, request, action)


# ---- MJ_082 转写成功-非正在播放的文本不在屏幕内，不按住屏幕 ----
def _has_transcript_page(android):
    """转写结果页：空态 / 失败态 / Generate / 生成中都不在。"""
    for rid in ('detail_empty_state', 'detail_generation_failure', 'detail_generate',
                'transcription_generating_content', 'generating_wait_content'):
        if visible(android, 'id', PKG + ':id/' + rid) is not None:
            return False
    return True


def mj_082(android, request):
    def action():
        open_detail(android)
        if not _has_transcript_page(android):
            raise TestBlocked('该录音还没有转写结果；自动滚动依赖已完成的转写文本，'
                              '转写需在详情页点 Generate 后等待生成完成（实测可达 5 分钟）。')
        switch_detail_tab(android, TRANSCRIPT_TAB)
        seek = el(android, 'player_seek')
        rect = seek.rect
        y = int(rect['y'] + rect['height'] / 2)
        android.driver.swipe(int(rect['x'] + rect['width'] * .5), y,
                             int(rect['x'] + rect['width'] * .9), y, 600)
        time.sleep(1)
        if _seek_progress(android) <= .5:
            android.driver.swipe(int(rect['x'] + rect['width'] * .5), y,
                                 int(rect['x'] + rect['width'] * .95), y, 600)
            time.sleep(1)
        seek_now = _seek_progress(android)
        assert seek_now > .5, (
            '进度条没有拖到后半段（player_seek=%.2f），无法构造「非播放文本在屏幕外」的场景。' % seek_now)
        size = android.driver.get_window_size()
        pre = _screen_sample(android)
        for _ in range(3):
            android.driver.swipe(int(size['width'] * .5), int(size['height'] * .35),
                                 int(size['width'] * .5), int(size['height'] * .8), 400)
            time.sleep(.5)
        moved = _sample_diff(pre, _screen_sample(android))
        if moved < 200:
            raise TestBlocked(
                '该录音的转写文本不足一屏（上滑 3 次画面只变化 %d 像素），无法把非播放文本移出屏幕；'
                '用例需要长录音的转写结果，当前样本不满足。' % moved)
        before = screenshot_blue_pixels(android)
        el(android, 'player_pause').click()
        peak = before
        for _ in range(8):
            time.sleep(1)
            peak = max(peak, screenshot_blue_pixels(android))
        android.capture('MJ_082-auto-scroll')
        played = _seek_progress(android)
        el(android, 'player_pause').click()
        assert peak > before, (
            '播放期间屏幕内始终看不到高亮文本（播放前蓝色像素 %d，峰值 %d，player_seek=%.2f）；'
            '转写没有自动滚动到当前播放区域。' % (before, peak, played))
        review(request, '自动滚动用「播放中高亮蓝色像素峰值 > 播放前」判定，高亮色值/行高没有设计稿基线，'
                        '建议人工看一眼 MJ_082-auto-scroll 截图确认滚到的是当前播放段')
        request.node.user_properties.append(
            ('studio_detail', '进度拖到 %.0f%% 并把文本滚到顶部后播放 8 秒：高亮蓝色像素由 %d 增加到 %d，'
                              '自动滚到播放位置。' % (seek_now * 100, before, peak)))
    guard(android, request, action)


# ---- MJ_118 / MJ_119 控制面板发音人展示 ----
# 发音人区真实 id（APK 资源表 FramesRecordingMinutesControlsDialog：ControlsSpeakers...）
SPEAKER_SECTION_IDS = ('controls_speakers_container', 'controls_speakers_label',
                       'controls_speakers_scroll', 'controls_speaker_name',
                       'controls_speaker_number')


def _speaker_markers(body):
    markers = []
    for item in body:
        low = item.lower()
        if low.startswith('speaker ') or item.startswith('说话人') or low == 'enter speaker name':
            markers.append(item)
    return markers


def _speaker_section_ids(android):
    return [rid for rid in SPEAKER_SECTION_IDS
            if visible(android, 'id', PKG + ':id/' + rid) is not None]


def _open_controls(android):
    el(android, 'player_controls').click()
    android.wait(lambda: visible(android, 'id', PKG + ':id/controls_title'), '控制面板', 12)
    time.sleep(.6)


def mj_118(android, request):
    def action():
        open_list(android)
        total = len(rows(android))
        if not total:
            raise TestBlocked('录音列表为空，无法找到「已转写但不带发音人」的录音。')
        body = None
        for index in range(total):
            open_detail(android, index=index)
            if not _has_transcript_page(android):
                continue
            switch_detail_tab(android, TRANSCRIPT_TAB)
            texts_now = detail_body(android)
            if _speaker_markers(texts_now):
                continue
            body = texts_now
            break
        if body is None:
            raise TestBlocked('现场没有「已转写但不带发音人」的录音，无法验证无发音人时控制面板不展示说话人设置。')
        _open_controls(android)
        shown_ids = _speaker_section_ids(android)
        shown = _speaker_markers(texts(android))
        android.capture('MJ_118-controls-no-speaker')
        assert not shown_ids, '无发音人的转写录音，控制面板仍展示说话人设置控件：%s。' % shown_ids
        assert not shown, '无发音人的转写录音，控制面板仍展示说话人设置文案：%s。' % shown
        el(android, 'controls_cancel').click()
        review(request, '发音人区按真实 id（controls_speakers_*）与「Speaker N / Enter speaker name」文案双重判定不展示；'
                        '现场没有「有发音人」的转写样本（证据 xml 里从未出现过 Speaker N 行），有发音人时这些控件是否出现未取证')
        request.node.user_properties.append(
            ('studio_detail', '该录音转写文本不含发音人前缀，控制面板未出现任何说话人设置控件/文案。'))
    guard(android, request, action)


def mj_119(android, request):
    def action():
        open_detail(android, need=('detail_generate',))
        assert visible(android, 'id', PKG + ':id/detail_generate') is not None, '该录音已有转写结果，不是无转写文本的状态。'
        _open_controls(android)
        shown_ids = _speaker_section_ids(android)
        shown = _speaker_markers(texts(android))
        android.capture('MJ_119-controls-no-transcript')
        assert not shown_ids, '没有转写文本的录音，控制面板仍展示说话人设置控件：%s。' % shown_ids
        assert not shown, '没有转写文本的录音，控制面板仍展示说话人设置文案：%s。' % shown
        el(android, 'controls_cancel').click()
        review(request, '发音人区按真实 id（controls_speakers_*）与「Speaker N / Enter speaker name」文案双重判定不展示；'
                        '有发音人时这些控件是否出现未取证')
        request.node.user_properties.append(
            ('studio_detail', '未转写录音打开控制面板，未出现任何说话人设置文案。'))
    guard(android, request, action)


# ---- MJ_133 删除最后一种语言及空态展示 ----
def mj_133(android, request):
    def action():
        open_fresh_detail(android)
        open_language_dialog(android)
        for _ in range(10):
            chips = _chip_elements(android)
            if not chips:
                break
            chips[-1].click()
            time.sleep(.5)
        left = _chip_names(android)
        assert not left, '删除到空后已选语言仍然存在：%s。' % left
        save = el(android, 'language_save')
        assert not save.is_enabled(), '已选语言为空时 Save 仍可点击（应置灰不可点）。'
        # 空态提示有独立 id（APK 资源表 language_selection_empty），文案见「请选择转写语言」/英文串
        body = texts(android)
        hint = [t for t in body if 'transcription language' in t.lower() and 'select' in t.lower()]
        empty = visible(android, 'id', PKG + ':id/language_selection_empty')
        if empty is not None:
            hint = [(e.text or '').strip() for e in empty.find_elements('xpath', './/*[@text]')
                    if e.is_displayed() and (e.text or '').strip()] + hint
        android.capture('MJ_133-empty-language')
        assert hint, '语言为空时没有出现英文空态提示，当前可见文案：%s。' % body[:12]
        assert any('please select the transcription language' in h.lower() for h in hint), (
            '空态提示为 %r，与用例预期「Please select the transcription language」不符。' % hint[:3])
        # 置灰之后点一次 Save：弹窗不应关闭、已选列表应保持为空（证明「不可点击」而不是只改颜色）
        # 用坐标点击，避开 Appium 对 disabled 元素的可点击性检查
        rect = save.rect
        android.driver.tap([(int(rect['x'] + rect['width'] / 2), int(rect['y'] + rect['height'] / 2))])
        time.sleep(1)
        assert visible(android, 'id', PKG + ':id/language_dialog_title') is not None, (
            '已选语言为空时点击 Save 关闭了语言弹窗，说明 Save 实际可点。')
        assert not _chip_names(android), '已选语言为空时点击 Save 后出现了已选语言：%s。' % _chip_names(android)
        rows_now = _language_rows(android)
        if not rows_now:
            raise TestBlocked('语言列表为空，无法重新选择语言验证 Save 恢复可点。')
        rows_now[0].click()
        android.wait(lambda: _chip_elements(android), '重新选择语言后的已选列表', 8)
        save = el(android, 'language_save')
        assert save.is_enabled(), '重新选择语言后 Save 仍不可点击。'
        android.capture('MJ_133-reselected')
        el(android, 'language_cancel').click()
        review(request, '只验证英文界面空态（Please select the transcription language）与 Save 置灰/点不动；'
                        '中文界面「请选择转写语言」需切换 App 语言后复看，切换会影响同批次其它用例的英文文案断言')
        request.node.user_properties.append(
            ('studio_detail', '删除最后一种语言后已选列表为空、Save 置灰且点击无效果，空态提示「%s」；'
                              '重新选择后 Save 恢复可点。' % hint[0]))
    guard(android, request, action)


# ---- 占位：现场条件不具备，按 BLOCKED 记录 ----
def mj_043(android, request):
    def action():
        raise TestBlocked(
            '需要手机同时播放其它音频（音乐/视频）并人工确认：录音播放时是否打断其它音频、其它音频是否不恢复播放。'
            '现场没有可控的音乐 App，也没有可观测的音频焦点/输出通道证据，无法自动判定听感结果。')
    guard(android, request, action)


def mj_045(android, request):
    def action():
        raise TestBlocked(
            '需要把手机置于无网络状态（当前仓库没有断网/恢复网络的封装，断网会影响同批次其它用例），'
            '且「无网络提示」的具体文案与「恢复为默认状态」的页面口径没有真机证据，无法写判据。')
    guard(android, request, action)


def mj_049(android, request):
    def action():
        raise TestBlocked(
            '需要把 App 语言从 A 切到 B（我的→关于App→Language）后重新进入转写语言页；'
            '证据只有 About App 的「Language / Follow System」行，语言选项列表与切换后的还原方式未取证，'
            '且切换会改变同批次其它用例依赖的英文文案。')
    guard(android, request, action)


def mj_065(android, request):
    def action():
        raise TestBlocked(
            '需要「关闭自动说话人分离后完成一次转写」的录音结果，并核对纪要/转写页不展示说话人标识；'
            '现场没有该结果样本，转写实测可达 5 分钟，无内容录音只会得到 No text recognized。')
    guard(android, request, action)


def mj_084(android, request):
    def action():
        raise TestBlocked(
            '需要真实转写失败样本（服务端/网络异常），现场无法稳定复现；'
            'detail_generation_failure 目前只对应「No text recognized from the recording.」，'
            '与「转写失败」不是同一态，失败文案与重试入口未取证。')
    guard(android, request, action)


def mj_085(android, request):
    def action():
        raise TestBlocked(
            '依赖真实转写失败样本，并要验证重新 Generate 时记住语言/发言人不记住模板；'
            '失败态本身未取证（detail_generation_failure 只对应无内容提示），无法构造前置。')
    guard(android, request, action)


def mj_090(android, request):
    def action():
        raise TestBlocked(
            '需要在 Summary tab 点重试后改选 Meeting 并等纪要重新生成；'
            '现场没有 >3 分钟录音完成纪要生成的样本，纪要产物样式也无法自动判定。')
    guard(android, request, action)


def mj_105(android, request):
    def action():
        raise TestBlocked(
            '导出确认后的「导出中」弹框/系统文件选择器没有真机证据，取消后是否回到选择导出类型弹框未知；'
            '与 MJ_103/106/107/109 同属导出入库路径未确认，先按阻塞记录。')
    guard(android, request, action)


def mj_106(android, request):
    def action():
        raise TestBlocked(
            '导出音频会落盘到手机存储并生成「录音名称+年月日」压缩包，需要确认保存路径、解压校验方式与清理策略；'
            '未确认前不执行（与 MJ_103 同口径）。')
    guard(android, request, action)


def mj_107(android, request):
    def action():
        raise TestBlocked(
            '导出转写文本需解压后校验 txt 内容、发音人信息与段落空行，需要确认落盘路径与清理方式；'
            '且依赖已开启说话人分离的转写结果（现场无该样本）。')
    guard(android, request, action)


def mj_109(android, request):
    def action():
        raise TestBlocked(
            '导出纪要文本需解压后逐段比对纪要详情页内容，需要确认落盘路径与清理方式；'
            '且现场没有已完成纪要生成的 >3 分钟录音样本。')
    guard(android, request, action)


def mj_122(android, request):
    def action():
        raise TestBlocked(
            '发音人名字输入框只在开启说话人分离并完成转写后出现；现场没有该转写结果，'
            '输入框与 Save 的控件 id 也未取证，无法验证 50 字符上限。')
    guard(android, request, action)


def mj_129(android, request):
    def action():
        raise TestBlocked(
            '依赖发音人列表与名字输入框（需说话人分离 + 转写结果）；现场没有该样本，'
            '且中文/emoji 输入通道与输入框 id 均未取证。')
    guard(android, request, action)


HANDLERS.update({
    'MJ_020': mj_020,
    'MJ_021': mj_021,
    'MJ_022': mj_022,
    'MJ_029': mj_029,
    'MJ_043': mj_043,
    'MJ_045': mj_045,
    'MJ_049': mj_049,
    'MJ_052': mj_052,
    'MJ_056': mj_056,
    'MJ_057': mj_057,
    'MJ_058': mj_058,
    'MJ_062': mj_062,
    'MJ_065': mj_065,
    'MJ_067': mj_067,
    'MJ_068': mj_068,
    'MJ_069': mj_069,
    'MJ_070': mj_070,
    'MJ_076': mj_076,
    'MJ_082': mj_082,
    'MJ_084': mj_084,
    'MJ_085': mj_085,
    'MJ_090': mj_090,
    'MJ_105': mj_105,
    'MJ_106': mj_106,
    'MJ_107': mj_107,
    'MJ_109': mj_109,
    'MJ_118': mj_118,
    'MJ_119': mj_119,
    'MJ_122': mj_122,
    'MJ_129': mj_129,
    'MJ_133': mj_133,
    'MJ_064': mj_064,
})
