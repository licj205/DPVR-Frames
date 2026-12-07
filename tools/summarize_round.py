# -*- coding: utf-8 -*-
"""把周六（2026-12-05）的执行结果重新汇总成一张新表（不跑自动化）。

数据来源：work/p0_rest/progress.json、progress_left10.json、manual_runs.jsonl(2026-12-05)
产物：runs/sat_summary_<时间戳>/ 下的工作簿副本 + result.json
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'work'))

from run_round import Round

sources = []
progress = ROOT / 'work/p0_rest/progress.json'
left10 = ROOT / 'work/p0_rest/progress_left10.json'
for path in (progress, left10):
    if path.is_file():
        sources.append(json.loads(path.read_text(encoding='utf-8')))

merged = {}
for data in sources:                     # 后面的覆盖前面的
    for cid, info in data.items():
        merged[cid] = {'status': info.get('status', ''), 'seconds': info.get('seconds'),
                       'note': info.get('note', '')}
for line in (ROOT / 'work/manual_runs.jsonl').read_text(encoding='utf-8').splitlines():
    try:
        item = json.loads(line)
    except Exception:
        continue
    # manual_runs 是追加写入，后出现的即最新结果，全部覆盖
    merged[item['id']] = {'status': item['status'], 'seconds': None, 'note': ''}

# 已转人工/跳过的用例不写自动化结果，保持空白
registry = {e['id']: e for e in json.loads((ROOT / 'cases/frame_full/registry.json').read_text(encoding='utf-8'))}
SKIP = {cid for cid, e in registry.items() if e.get('skip_reason')}
# 已知最终结果（手动补跑过但当时没落盘）
OVERRIDE = {'MJ_060': ('PASS', '')}
for cid, (status, note) in OVERRIDE.items():
    merged[cid] = {'status': status, 'seconds': None, 'note': note}
for cid in list(merged):
    if cid in SKIP:
        merged.pop(cid)
order = sorted(merged)
rnd = Round('sat_summary_20261205', 'full', clear_results=True)
for cid in order:
    info = merged[cid]
    rnd.write_case(cid, info['status'], info['note'] or '', info['seconds'])
    print(cid, info['status'], flush=True)
print('DONE', rnd.dir)
