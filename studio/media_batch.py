"""录制批次与媒资导入：独立工具的后台执行逻辑。

不改动用例框架；只组合已有的 BleMediaCommands / GalleryPage / Android。
调用方通过 emit(kind, value) 接收进度事件。
"""
import json
import os
import time
import uuid
from datetime import datetime
from pathlib import Path

from .android import Android
from .ble_commands import BleMediaCommands
from .devices import Adb
from .errors import TestBlocked
from .gallery import GalleryPage
from .media_probe import MediaInspector, TOLERANCE_SECONDS

# (界面标签, 秒数, APP 弹窗选项文案)
DURATIONS = (
    ('15s', 15, '15S'),
    ('30s', 30, '30S'),
    ('1min', 60, '1Min'),
    ('3min', 180, '3Min'),
    ('9min', 540, '9Min'),
    ('12min', 720, '12Min'),
)
DURATION_SECONDS = {label: seconds for label, seconds, _ in DURATIONS}
VIDEO_OPTION_BY_SECONDS = {seconds: option for _, seconds, option in DURATIONS}


def _count(value, label):
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 99:
        raise ValueError(f'{label}必须是 1 到 99 的整数。')
    return value


def normalize(raw):
    """校验并规范化用户选择的录制计划。录像与拍照可同时选择，录像先执行。"""
    if 'video' in raw or 'photo' in raw:
        video, photo = bool(raw.get('video')), bool(raw.get('photo'))
    else:
        # 兼容旧界面保存的 mode 字段。
        video, photo = raw.get('mode') == 'video', raw.get('mode') == 'photo'
    if not video and not photo:
        raise ValueError('请至少选择录像或拍照。')

    video_count = _count(raw.get('video_count', raw.get('count', 1)), '录像遍数')
    photo_count = _count(raw.get('photo_count', raw.get('count', 1)), '拍照张数')

    durations = list(raw.get('durations') or [])
    if video:
        if not durations:
            raise ValueError('已选择录像，请至少勾选一个视频时长。')
        unknown = [value for value in durations if value not in DURATION_SECONDS]
        if unknown:
            raise ValueError('未知的视频时长：' + '、'.join(map(str, unknown)))
        # 按 short -> long 执行，保证界面顺序与执行顺序一致。
        durations = [label for label, _, _ in DURATIONS if label in durations]
    else:
        durations = []

    import_media = bool(raw.get('import_media', True))
    surface = raw.get('surface', 'home')
    if surface not in ('home', 'gallery'):
        raise ValueError('媒资导入入口仅支持 home 或 gallery。')
    plan = {'mode': 'mixed' if video and photo else ('video' if video else 'photo'),
            'video': video, 'photo': photo, 'video_count': video_count,
            'photo_count': photo_count, 'durations': durations,
            'import_media': import_media, 'surface': surface}
    plan['items'] = build_items(plan)
    return plan


def build_items(plan):
    """展开为逐条执行清单：先全部录像，再全部拍照。"""
    video_count = plan['video_count']
    total = (len(plan['durations']) * video_count if plan['video'] else 0)
    total += plan['photo_count'] if plan['photo'] else 0
    index = 0
    items = []
    if plan['video']:
        for label in plan['durations']:
            seconds = DURATION_SECONDS[label]
            for repeat in range(1, video_count + 1):
                index += 1
                items.append({'kind': 'video', 'seconds': seconds, 'label':
                              f'{label} 第 {repeat}/{video_count} 遍  ({index}/{total})'})
    if plan['photo']:
        for repeat in range(1, plan['photo_count'] + 1):
            index += 1
            items.append({'kind': 'photo', 'seconds': 0, 'label':
                          f'拍照 第 {repeat}/{plan["photo_count"]} 张  ({index}/{total})'})
    return items


def estimate_seconds(plan):
    """粗估总耗时，仅供界面提示；同步与导入另计。"""
    return sum(item['seconds'] for item in plan['items']) + len(plan['items']) * 4


def _fmt(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f'{seconds} 秒'
    return f'{seconds // 60} 分 {seconds % 60} 秒' if seconds % 60 else f'{seconds // 60} 分钟'


def run(root, context, plan, stop, emit):
    """执行一个批次；返回 report dict。异常不抛出，写入 report 的 error 字段。"""
    root = Path(root).resolve()
    run_id = datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex[:8]
    folder = root / 'runs' / 'media' / run_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'plan.json').write_text(
        json.dumps({'run_id': run_id, 'started': datetime.now().isoformat(),
                    'phone': context['phone'], 'glasses_name': context['glasses_name'],
                    'model': context['config'].get('model'), 'plan': plan},
                   ensure_ascii=False, indent=2), encoding='utf-8')

    report = {'run_id': run_id, 'folder': str(folder), 'plan': plan, 'steps': [],
              'state': 'RUNNING', 'error': '', 'imported_count': None,
              'verification': {'state': 'SKIPPED', 'tolerance_seconds': TOLERANCE_SECONDS,
                               'reason': '尚未执行媒资导入'},
              'started': datetime.now().isoformat()}

    def save_report():
        (folder / 'report.json').write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

    save_report()
    android = None
    previous_evidence = os.environ.get('GLASSES_EVIDENCE_DIR')
    os.environ['GLASSES_EVIDENCE_DIR'] = str(folder)
    try:
        adb = Adb()
        emit('status', '正在检查手机与眼镜连接状态…')
        report['devices'] = adb.preflight(context['phone'], None, context['config']['package'])
        save_report()
        if not adb.online(context['phone']):
            raise RuntimeError('手机已断开，请检查 USB 连接与授权。')

        emit('status', '正在检查 Appium 服务…')
        from .service import start as start_appium
        emit('service', start_appium(root))

        emit('status', '正在建立 Appium 会话…')
        android = Android(context).connect()
        android.ensure_foreground()
        # 使用者选择了不做自动前置：只做只读检查，明确提示当前页面是否具备录制条件。
        if android.find('pair.add') or android.find('pair.models_title'):
            raise TestBlocked('APP 仍停在未绑定眼镜页面；请先手动完成登录与配对后重试。')
        if android.find('pair.tutorial_begin') or android.find('pair.skip_title'):
            raise TestBlocked('APP 仍停在新手引导页；请先手动完成或跳过引导后重试。')

        commands = BleMediaCommands(android)
        gallery = GalleryPage(android)
        inspector = MediaInspector(gallery, context['phone'], folder)
        raw_before = {Path(path).name for path in inspector.raw_media_files()}
        surface = plan['surface']
        surface_name = '首页' if surface == 'home' else '空间页'
        # 批次开始时可能没有任何待导入媒资，此时基线应为 0，不能当失败。
        # 基线取眼镜上报的真实计数：UI 通知滞后会让历史遗留媒资被读成 0，
        # 进而使 baseline+total 的同步等待永远无法达成。
        baseline = gallery.stable_media_baseline()
        report['baseline_pending'] = baseline
        emit('status', f'当前{surface_name}待导入媒资 {baseline} 条；开始执行 {len(plan["items"])} 项拍摄。')
        emit('run', {'folder': str(folder), 'total': len(plan['items'])})

        total = len(plan['items'])
        selected_duration = None
        for index, item in enumerate(plan['items'], 1):
            if stop.is_set():
                report['state'] = 'INTERRUPTED'
                break
            started = time.monotonic()
            emit('step', {'index': index, 'total': total, 'label': item['label']})
            emit('status', f'正在执行 {index}/{total}：{item["label"]}')
            if item['kind'] == 'photo':
                commands.take_photo(1)
            else:
                option = VIDEO_OPTION_BY_SECONDS[item['seconds']]
                if option != selected_duration:
                    emit('status', f'正在把 Video Duration 显式选为 {option}…')
                    commands.select_video_duration(option)
                    selected_duration = option
                emit('status', f'已点开始录像，等待 {item["seconds"]} 秒后由眼镜自动停止…')
                commands.record_video_auto(item['seconds'])
            record = {'index': index, 'total': total, 'label': item['label'],
                      'kind': item['kind'], 'seconds': item['seconds'],
                      'duration_option': VIDEO_OPTION_BY_SECONDS.get(item['seconds'])
                      if item['kind'] == 'video' else None,
                      'elapsed': round(time.monotonic() - started, 2),
                      'status': 'DONE'}
            report['steps'].append(record)
            save_report()
            emit('item', record)

        if stop.is_set():
            report['state'] = 'INTERRUPTED'
        elif plan['import_media']:
            expected = baseline + total
            surface_name = '首页' if plan['surface'] == 'home' else '空间页'
            emit('status', f'全部拍摄完成；切到{surface_name}触发同步并等待待导入卡片出现。')
            before_files = inspector.snapshot()
            if plan['surface'] == 'home':
                gallery.open_home()
            else:
                gallery.open()
            # 只在这里等一次同步卡片，不再逐条等待文件落盘。
            deadline = time.monotonic() + 180
            while gallery.pending_count_here(plan['surface']) < expected:
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        f'切到{surface_name}后 180 秒内未出现 {expected} 条待导入媒资；'
                        '请确认眼镜已把录制文件同步到手机。')
                time.sleep(2)
            emit('status', f'待导入卡片已出现；开始从{surface_name}导入。')
            timeout = max(900, sum(item['seconds'] for item in plan['items']) + 600)
            imported = gallery.import_from(plan['surface'], timeout=timeout)
            report['imported_count'] = imported
            if imported < expected:
                raise RuntimeError(f'媒资导入数量少于本次拍摄数量：导入 {imported} 条，期望至少 {expected} 条。')
            emit('status', f'媒资导入完成，共导入 {imported} 条；开始读取实际文件大小、分辨率与视频时长。')
            recorded_names = {Path(path).name for path in inspector.raw_media_files()} - raw_before
            report['verification'] = inspector.verify(before_files, report['steps'], emit=emit,
                                                      recorded_names=recorded_names)
            save_report()
            emit('verification', report['verification'])
            verification = report['verification']
            emit('status', (f'媒资校验{verification["state"]}：视频 {verification["checked_videos"]} 条，'
                            f'照片 {verification["checked_photos"]} 张，时长不符 '
                            f'{verification["mismatch_count"]} 条，未读到 {verification["unverified_count"]} 条。'))
            report['state'] = 'INTERRUPTED' if stop.is_set() else 'COMPLETED'
        else:
            emit('status', '全部拍摄完成；按选择未执行媒资导入，无法校验导入文件。')
            report['verification'] = {'state': 'SKIPPED', 'tolerance_seconds': TOLERANCE_SECONDS,
                                      'reason': '按选择未执行媒资导入'}
            report['state'] = 'INTERRUPTED' if stop.is_set() else 'COMPLETED'
    except Exception as exc:
        report['state'] = 'ERROR'
        report['error'] = f'{type(exc).__name__}: {exc}'
        emit('status', '执行失败：' + report['error'])
        try:
            if android is not None and android.driver:
                Adb().evidence(context['phone'], folder)
        except Exception:
            pass
    finally:
        if android is not None:
            try:
                android.close()
            except Exception as exc:
                report.setdefault('close_error', str(exc))
        if previous_evidence is None:
            os.environ.pop('GLASSES_EVIDENCE_DIR', None)
        else:
            os.environ['GLASSES_EVIDENCE_DIR'] = previous_evidence
        report['finished'] = datetime.now().isoformat()
        (folder / 'report.json').write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        (folder / 'report.html').write_text(render_html(report), encoding='utf-8')
        emit('done', report)
    return report


def render_html(report):
    import html
    plan = report['plan']
    parts = []
    if plan.get('video'):
        parts.append('录像：' + '、'.join(plan['durations']) + f' 各 {plan["video_count"]} 遍')
    if plan.get('photo'):
        parts.append(f'拍照 {plan["photo_count"]} 张')
    mode = ' + '.join(parts) or '—'
    state = {'COMPLETED': '完成', 'INTERRUPTED': '已停止', 'ERROR': '失败'}.get(report['state'], report['state'])

    def cell(value, suffix=''):
        return '—' if value in (None, '') else html.escape(f'{value}{suffix}')

    rows = ''.join(
        '<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td>'
        '<td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>'.format(
            html.escape(str(step['index'])), html.escape(step['label']),
            cell(step.get('duration_option') or (_fmt(step['seconds']) if step['seconds'] else None)),
            cell(step.get('media', {}).get('duration_seconds'), ' s'),
            cell(step.get('media', {}).get('size_mb'), ' MB'),
            cell(step.get('media', {}).get('resolution')),
            cell(step.get('media', {}).get('status')),
            cell(step.get('media', {}).get('name')), html.escape(str(step['elapsed']) + ' s'),
            html.escape(step['status']))
        for step in report['steps'])
    verification = report.get('verification') or {}
    verification_state = {'PASS': '通过', 'FAIL': '时长不符', 'PARTIAL': '部分未读到',
                          'SKIPPED': '未校验'}.get(verification.get('state'), verification.get('state', '—'))
    verification_html = (
        f'<h2>导入文件校验</h2>'
        f'<p>结果：<b>{html.escape(verification_state)}</b>　'
        f'允许偏差：±{verification.get("tolerance_seconds", "—")} 秒　'
        f'视频：{verification.get("checked_videos", "—")} 条　'
        f'照片：{verification.get("checked_photos", "—")} 张　'
        f'时长不符：{verification.get("mismatch_count", "—")} 条　'
        f'未读到：{verification.get("unverified_count", "—")} 条</p>')
    problems = [item for item in verification.get('items', [])
                if item.get('status') in ('MISMATCH', 'UNVERIFIED')]
    if problems:
        verification_html += '<ul>' + ''.join(
            f'<li>#{item["index"]} {html.escape(item["label"])}：'
            f'{html.escape(str(item.get("status")))}'
            + (f'，实际 {item["duration_seconds"]} s / 期望 {item.get("expected_seconds") or "—"} s'
               if item.get('status') == 'MISMATCH' else '')
            + (f'，{html.escape(str(item.get("error", "")))}' if item.get('error') else '')
            + '</li>' for item in problems) + '</ul>'
    if verification.get('reason'):
        verification_html += f'<p>{html.escape(str(verification["reason"]))}</p>'
    steps_file = Path(report['folder']) / 'steps.jsonl'
    steps = []
    if steps_file.is_file():
        for line in steps_file.read_text(encoding='utf-8').splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            steps.append(f'{datetime.fromtimestamp(item["time"]).strftime("%H:%M:%S")} '
                         f'{html.escape(str(item["event"]))} {html.escape(str(item["detail"]))}')
    return (
        '<!doctype html><meta charset="utf-8"><title>录制批次报告</title>'
        '<style>body{font-family:"Microsoft YaHei UI",sans-serif;margin:28px;color:#162b49;background:#fff}'
        'table{border-collapse:collapse;width:100%;font-size:13px}'
        'th,td{border:1px solid #d6deea;padding:7px 9px;text-align:left}'
        'th{background:#eef3fa}h1{font-size:22px}h2{font-size:16px;margin-top:28px}'
        '.err{color:#b42318}.ok{color:#187747}pre{background:#f8fafc;padding:12px;'
        'font-size:12px;white-space:pre-wrap}</style>'
        f'<h1>录制批次报告 · {report["run_id"]}</h1>'
        f'<p>结果：<b class="{"err" if report["state"] == "ERROR" else "ok"}">{html.escape(state)}</b>'
        f'　开始：{html.escape(report.get("started", ""))}　结束：{html.escape(report.get("finished", ""))}</p>'
        f'<p>拍摄计划：{html.escape(mode)}　执行顺序：录像 → 拍照　'
        f'拍摄条目：{len(plan["items"])}　录制耗时估计：{_fmt(estimate_seconds(plan))}</p>'
        f'<p>媒资导入：{"执行（" + ("首页" if plan["surface"] == "home" else "空间页") + "）" if plan["import_media"] else "未执行"}'
        f'　导入数量：{report["imported_count"] if report["imported_count"] is not None else "—"}'
        f'　录制前待导入：{report.get("baseline_pending", "—")}</p>'
        + (f'<p class="err">失败原因：{html.escape(report["error"])}</p>' if report['error'] else '')
        + verification_html
        + '<h2>逐条执行</h2><table><tr><th>#</th><th>项目</th><th>设定档位</th><th>实际时长</th>'
          '<th>文件大小</th><th>分辨率</th><th>时长校验</th>'
          '<th>对应文件</th><th>耗时</th><th>状态</th></tr>' + rows + '</table>'
        + '<h2>关键步骤</h2><pre>' + '\n'.join(steps[-120:]) + '</pre>')
