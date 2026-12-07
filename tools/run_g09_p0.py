# -*- coding: utf-8 -*-
"""G09 固件 P0 一轮：自动跑两遍，覆盖升级和降级。

每遍跑注册表里 G09 的两条主用例（蓝牙 F-OTA_002、WiFi F-OTA_088），其余 P0 行是 alias，
不重复刷机。第一遍按当前版本自动选方向，第二遍自然换到另一个方向。

一轮是否成立不看“跑完了”，而看四条硬条件：
- 主用例集合必须正好是 002/088；
- 每条主用例实际刷的固件类型必须与预期一致（蓝牙 / WiFi）；
- 两遍都必须 PASS；
- 每条主用例两遍的方向必须一升一降。
任一不满足就写 INCOMPLETE 并以非 0 退出；第一遍已经失败时不再烧第二遍。

输出：<out>/pass1/<用例>/、pass2/<用例>/（截图、XML、steps.jsonl、pytest.log）与 summary.json/md。
前置：手机与眼镜已连接、Appium 已启动、OTA 后台可访问、work/tmp/ctx.json 是当前现场上下文。
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

REGISTRY = ROOT / 'G1G3G6全量/cases/registry.json'
CONTEXT = ROOT / 'work/tmp/ctx.json'
SHEET = 'G09_固件更新'

# P0 真刷的两条主用例，以及它们各自必须刷的固件类型。
EXPECTED = {'F-OTA_002': 'bluetooth', 'F-OTA_088': 'wifi'}


def rel(path):
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def load_mains():
    """P0 里没有 alias、且已实现的行才是真刷用例。"""
    rows = json.loads(REGISTRY.read_text(encoding='utf-8'))
    return [row for row in rows
            if row['sheet'] == SHEET and row['priority'] == 'P0'
            and not row.get('alias_of') and not row.get('unimplemented')]


def read_steps(folder):
    path = folder / 'steps.jsonl'
    events = {}
    if not path.is_file():
        return events
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if item.get('event') in ('ota-target', 'firmware-target', 'firmware-result', 'firmware-dialog'):
            events[item['event']] = item.get('detail')
    return events


def reset_target(folder):
    """pytest 被硬超时杀掉时 finally 不会执行，这里把已激活的 OTA 任务撤下来。"""
    try:
        task = (read_steps(folder).get('firmware-target') or {}).get('task_id')
        if not task:
            return '未找到已激活的 OTA 任务'
        from studio.firmware_ota import clear_target
        clear_target(task)
        print(f'  超时后已下线 OTA 任务 {task}', flush=True)
        return f'已下线 OTA 任务 {task}'
    except Exception as exc:
        print(f'  超时后下线 OTA 任务失败：{exc}；请人工确认后台任务状态', flush=True)
        return f'下线 OTA 任务失败：{exc}'


def classify(rc, text):
    if rc == 0 and ' passed' in text:
        return 'PASS'
    if rc != 0 and 'failed' in text:
        return 'FAIL'
    if rc == 0 and 'skipped' in text:
        return 'BLOCKED'
    return 'ERROR'


def run_case(case, folder, timeout):
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / 'pytest.log'
    env = dict(os.environ)
    env.update({
        'PYTHONPATH': f'{ROOT};{ROOT / "vendor"}',
        'PYTHONIOENCODING': 'utf-8',
        'GLASSES_RUN_CONTEXT': str(CONTEXT),
        'GLASSES_EVIDENCE_DIR': str(folder),
        'GLASSES_CASE_TIMEOUT': str(timeout),
    })
    started = time.time()
    rc = None
    note = ''
    try:
        with log.open('w', encoding='utf-8') as handle:
            proc = subprocess.run(
                [sys.executable, '-m', 'pytest', case['node'],
                 '-q', '-rs', '--tb=short', '-p', 'no:cacheprovider'],
                cwd=str(ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT,
                timeout=timeout)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        note = 'pytest 子进程超时被终止；' + reset_target(folder)
    steps = read_steps(folder)
    target = steps.get('ota-target') or {}
    result = steps.get('firmware-result') or {}
    return {
        'id': case['id'],
        'status': classify(rc, log.read_text(encoding='utf-8', errors='replace')),
        'rc': rc,
        'seconds': round(time.time() - started, 1),
        'firmware': target.get('firmware'),
        'direction': target.get('direction'),
        'before': target.get('before') or result.get('before'),
        'expected': result.get('expected') or target.get('target'),
        'actual': result.get('actual'),
        'outcome': result.get('outcome'),
        'dialog': steps.get('firmware-dialog') or {},
        'note': note,
        'evidence': rel(folder),
    }


def verdict_of(cases, passes):
    problems = []
    missing = {}
    for case in cases:
        cid = case['id']
        directions = []
        for number, current in enumerate(passes, 1):
            item = current.get(cid) or {}
            if item.get('status') != 'PASS':
                problems.append(f'{cid} 第 {number} 遍未通过（{item.get("status")}）')
            if item.get('status') == 'PASS' and item.get('firmware') != EXPECTED[cid]:
                problems.append(f'{cid} 第 {number} 遍固件类型是 {item.get("firmware")!r}，预期 {EXPECTED[cid]}')
            if item.get('direction'):
                directions.append(item['direction'])
        absent = {'upgrade', 'downgrade'} - set(directions)
        if absent:
            missing[cid] = sorted(absent)
    return {'ok': not problems and not missing, 'problems': problems, 'missing': missing}


def write_summary(out, cases, passes, verdict):
    lines = ['# G09 P0 一轮（升级 + 降级）', '',
             f'- 输出目录：`{rel(out)}`',
             f'- 主用例：{"、".join(c["id"] for c in cases)}', '',
             '| 用例 | 预期固件 | ' + ' | '.join(f'第 {n} 遍' for n in range(1, len(passes) + 1)) + ' |',
             '|---|---' + '|---' * len(passes) + '|']
    for case in cases:
        cells = []
        for item in (p.get(case['id']) for p in passes):
            if not item:
                cells.append('未执行')
                continue
            direction = {'upgrade': '升级', 'downgrade': '降级'}.get(item['direction'], item['direction'] or '')
            version = f'{item["before"]} → {item["actual"]}' if item['before'] else ''
            outcome = item.get('outcome')
            suffix = f'（APP {outcome}）' if outcome and outcome != 'success' else ''
            cells.append(f'{item["status"]} {direction} {version}{suffix}'.strip())
        lines.append(f'| {case["id"]} | {EXPECTED[case["id"]]} | ' + ' | '.join(cells) + ' |')
    lines += ['', f'判定：{"DONE" if verdict["ok"] else "INCOMPLETE"}']
    for problem in verdict['problems']:
        lines.append(f'- {problem}')
    for cid, absent in verdict['missing'].items():
        lines.append(f'- {cid} 缺少方向：{"、".join(absent)}')
    (out / 'summary.md').write_text('\n'.join(lines), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', help='输出目录，默认 work/_evidence/g09_round_<时间>')
    parser.add_argument('--timeout', type=int, default=2400, help='单条用例的 pytest 超时秒数')
    parser.add_argument('--list', action='store_true', help='只打印本轮要跑的主用例')
    args = parser.parse_args()

    cases = load_mains()
    actual = {case['id'] for case in cases}
    if actual != set(EXPECTED) or len(cases) != len(EXPECTED):
        print(f'主用例集合不符：实际 {[case["id"] for case in cases]}，'
              f'预期 {sorted(EXPECTED)}；先修注册表/HANDLERS。')
        return 1
    if args.list:
        for case in cases:
            print(case['id'], EXPECTED[case['id']], case['automation_id'], case['node'])
        return 0

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    out = Path(args.out) if args.out else ROOT / 'work' / '_evidence' / f'g09_round_{stamp}'
    out = out if out.is_absolute() else ROOT / out
    if out.is_dir() and any(out.iterdir()):
        print(f'输出目录非空：{out}；换一个目录，不要和旧证据混在一起。')
        return 1
    if out.exists() and not out.is_dir():
        print(f'输出路径不是目录：{out}')
        return 1
    out.mkdir(parents=True, exist_ok=True)
    print('输出目录:', rel(out), flush=True)

    passes = []
    for number in (1, 2):
        current = {}
        for case in cases:
            print(f'第 {number} 遍 {case["id"]} 开始', flush=True)
            current[case['id']] = run_case(case, out / f'pass{number}' / case['id'], args.timeout)
            item = current[case['id']]
            print(f'第 {number} 遍 {case["id"]}: {item["status"]} {item["firmware"]} '
                  f'{item["direction"]} {item["before"]}->{item["actual"]} {item["seconds"]}s', flush=True)
            (out / 'summary.json').write_text(json.dumps(
                {'out': rel(out), 'expected': EXPECTED, 'passes': passes + [current]},
                ensure_ascii=False, indent=1), encoding='utf-8')
        passes.append(current)
        if number == 1:
            first_bad = []
            for case in cases:
                item = current[case['id']]
                if item['status'] != 'PASS':
                    first_bad.append(f'{case["id"]} 未通过')
                elif item.get('firmware') != EXPECTED[case['id']]:
                    first_bad.append(f'{case["id"]} 固件类型 {item.get("firmware")!r}')
                elif not item.get('direction'):
                    first_bad.append(f'{case["id"]} 未记录方向')
            if first_bad:
                print(f'第一遍不成立（{"；".join(first_bad)}），不再烧第二遍。', flush=True)
                break

    verdict = verdict_of(cases, passes)
    write_summary(out, cases, passes, verdict)
    (out / 'summary.json').write_text(json.dumps(
        {'out': rel(out), 'expected': EXPECTED, 'passes': passes, 'verdict': verdict},
        ensure_ascii=False, indent=1), encoding='utf-8')
    for problem in verdict['problems']:
        print(problem, flush=True)
    for cid, absent in verdict['missing'].items():
        print(f'{cid} 缺少方向：{"、".join(absent)}', flush=True)
    print('DONE' if verdict['ok'] else 'INCOMPLETE', rel(out), flush=True)
    return 0 if verdict['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
