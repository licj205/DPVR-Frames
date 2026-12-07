"""Standalone HTML report for a completed test run."""

from collections import Counter, defaultdict
from html import escape
from pathlib import Path
from urllib.parse import quote
import json
import os
import re
import sys

from .layout import SMOKE_WORKBOOK
from .workbook import LABELS, Mapping, export as export_workbook


STATUSES = ('PASS', 'FAIL', 'ERROR', 'BLOCKED', 'SKIPPED', 'INTERRUPTED',
            'NOT_IMPLEMENTED', 'NOT_APPLICABLE', 'NOT_RUN', 'RUNNING')
ACTIVE = ('PASS', 'FAIL', 'ERROR')
GROUPS = (
    ('通过', ('PASS',), 'PASS'),
    ('失败', ('FAIL', 'ERROR'), 'FAIL'),
    ('待处理', ('BLOCKED', 'SKIPPED', 'INTERRUPTED', 'NOT_RUN', 'RUNNING'), 'PENDING'),
    ('未覆盖', ('NOT_IMPLEMENTED', 'NOT_APPLICABLE'), 'UNCOVERED'),
)
STATUS_GROUP = {status: name for _, statuses, name in GROUPS for status in statuses}


def _brief(detail):
    lines = [line.strip() for line in str(detail or '').splitlines() if line.strip()]
    assertion = next((line[2:].split('AssertionError:', 1)[1].strip()
                      for line in lines if line.startswith('E ') and 'AssertionError:' in line), None)
    if assertion:
        return assertion[:220]
    error = next((line[2:].strip() for line in reversed(lines) if line.startswith('E ')), None)
    if error:
        return error[:220]
    skipped = re.search(r'(?:Skipped|Blocked):\s*([^\n\r]+)', str(detail))
    if skipped:
        return skipped.group(1).rstrip("')")[:220]
    return (lines[0] if lines else '')[:220]


def write_report(folder, run_id, context, records, entries):
    folder = Path(folder)
    manifest = folder / 'manifest.json'
    if manifest.is_file():
        selected = set(json.loads(manifest.read_text(encoding='utf-8'))['selected'])
        records = [record for record in records if record['sheet'] in selected]
    totals = Counter(record['status'] for record in records)
    modules = defaultdict(Counter)
    for record in records:
        modules[record['sheet']][record['status']] += 1

    total = len(records)
    executed = sum(totals[status] for status in ACTIVE)
    cards = [('用例总数', total, 'all'), ('实际执行', executed, 'all')]
    cards += [(label, sum(totals[status] for status in statuses), name)
              for label, statuses, name in GROUPS]
    card_html = ''.join(f'<div class="card {name}"><span>{escape(label)}</span><strong>{count}</strong></div>'
                        for label, count, name in cards)

    status_columns = ''.join(f'<th>{label}</th>' for label, _, _ in GROUPS)
    module_rows = []
    for module, counts in modules.items():
        count = sum(counts.values())
        cells = ''.join(f'<td class="num {name}">{sum(counts[s] for s in statuses) or "—"}</td>'
                        for _, statuses, name in GROUPS)
        module_rows.append(f'<tr><th scope="row">{escape(module)}</th><td class="num">{count}</td>'
                           f'<td class="num">{sum(counts[s] for s in ACTIVE)}</td>{cells}</tr>')

    detail_rows = []
    for record in records:
        module, case_id, status = record['sheet'], record['id'], record['status']
        automation_id = entries.get((module, case_id), {}).get('automation_id', '')
        if record.get('evidence_dir'):
            base = Path(record['evidence_dir']).as_posix().rstrip('/') + '/'
            evidence = folder / record['evidence_dir']
        elif automation_id:
            base = 'evidence/' + quote(automation_id) + '/'
            evidence = folder / 'evidence' / automation_id
        else:
            base, evidence = '', None
        evidence_text = escape(automation_id) if automation_id else escape(case_id)
        if evidence and evidence.is_dir():
            evidence_text = (f'<a href="{escape(base, quote=True)}" target="_blank" '
                             f'onclick="return !window.open(this.href, \'_blank\', \'popup=yes,width=1200,height=800\')">'
                             f'{evidence_text}</a>')
            for video in sorted(evidence.glob('*.mp4')):
                href = base + quote(video.name)
                evidence_text += f'<br><a href="{escape(href, quote=True)}" target="_blank">{escape(video.name)}</a>'
            steps = sorted(evidence.glob('*.png'))
            logs = sorted(evidence.glob('*logcat*.txt'),
                          key=lambda p: (p.name != 'case-logcat.txt', p.name))
            if steps or logs:
                items = ''.join(
                    f'<li><a href="{escape(base + quote(item.name), quote=True)}" target="_blank">{escape(item.name)}</a></li>'
                    for item in logs + steps)
                evidence_text += (f'<details><summary>执行证据（{len(steps)} 步骤截图 / '
                                  f'{len(logs)} 完整日志）</summary><ul>{items}</ul></details>')
        detail = str(record.get('detail') or '')
        if detail:
            brief = escape(_brief(detail))
            explanation = (f'<details><summary>{brief}</summary><pre>{escape(detail)}</pre></details>'
                           if '\n' in detail or len(detail) > 220 else escape(detail))
        else:
            explanation = '—'
        detail_rows.append(f'<tr data-module="{escape(module, quote=True)}" data-group="{STATUS_GROUP[status]}">'
                           f'<td>{escape(module)}</td><td>{escape(case_id)}</td><td>{evidence_text}</td>'
                           f'<td><span class="badge {escape(status)}">{escape(LABELS[status])}</span></td>'
                           f'<td>{explanation}</td></tr>')

    options = ''.join(f'<option value="{escape(module, quote=True)}">{escape(module)}</option>' for module in modules)
    status_options = ''.join(f'<option value="{name}">{label}（{sum(totals[s] for s in statuses)}）</option>'
                             for label, statuses, name in GROUPS)
    model = escape(str(context.get('config', {}).get('model', '')))
    glasses = escape(str(context.get('glasses_name', '')))
    version = escape(str(context.get('app_version', '')))
    page = f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>测试执行报告 · {escape(run_id)}</title>
<style>
:root{{--ink:#19304d;--muted:#66788f;--line:#dce5f0;--bg:#f5f8fc;--blue:#1557b0}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 "Microsoft YaHei UI",system-ui,sans-serif}}
main{{max-width:1500px;margin:auto;padding:28px}}h1{{margin:0 0 6px;font-size:27px}}h2{{font-size:19px;margin:0 0 16px}}
.meta{{color:var(--muted);margin:0 0 24px}}section{{background:white;border:1px solid var(--line);border-radius:12px;padding:20px;margin:18px 0;box-shadow:0 2px 9px #17345d0a}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px}}.card{{border:1px solid var(--line);border-radius:9px;padding:11px 14px;display:flex;flex-direction:column;min-height:74px}}
.card span{{color:var(--muted);font-size:12px}}.card strong{{font-size:25px;line-height:1.4}}.card.PASS strong,.num.PASS{{color:#12805c}}.card.FAIL strong,.num.FAIL{{color:#c13c3c}}
.card.PENDING strong,.num.PENDING{{color:#ad6a06}}.note{{color:var(--muted);font-size:12px;margin:12px 0 0}}
.scroll{{overflow-x:auto}}table{{width:100%;border-collapse:collapse}}th,td{{border-bottom:1px solid var(--line);padding:10px 9px;text-align:left;vertical-align:top}}thead th{{position:sticky;top:0;background:#eaf1fa;white-space:nowrap;z-index:1}}tbody tr:hover{{background:#f8fbff}}
.num{{text-align:center;min-width:57px}}.badge.PASS{{background:#d8f4e8;color:#08734f}}
.badge{{display:inline-block;border-radius:5px;padding:2px 7px;white-space:nowrap;background:#e9edf3;color:#42556c}}.badge.FAIL,.badge.ERROR{{background:#fde7e7;color:#a92929}}.badge.BLOCKED{{background:#fff0d4;color:#915900}}
.filters{{display:flex;flex-wrap:wrap;gap:9px;margin-bottom:12px}}input,select{{border:1px solid #bfccdd;border-radius:6px;padding:9px 11px;background:white;color:var(--ink);font:inherit}}input{{flex:1;min-width:240px}}.shown{{color:var(--muted);font-size:12px;margin:0 0 8px}}
a{{color:var(--blue)}}details summary{{cursor:pointer;max-width:850px;overflow-wrap:anywhere}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#f2f5f9;border-radius:6px;padding:12px;max-height:420px;overflow:auto;font:12px/1.5 Consolas,monospace}}
@media(max-width:700px){{main{{padding:12px}}section{{padding:14px}}h1{{font-size:23px}}}}
</style></head><body><main>
<h1>测试执行报告</h1><p class="meta">轮次 {escape(run_id)} · {model} · {glasses} · APP {version}</p>
<section><h2>本轮结果概要</h2><div class="cards">{card_html}</div>
<p class="note">实际执行＝通过＋失败（含执行异常）；待处理＝阻塞、跳过、未执行、中断；未覆盖＝未实现、不适用。明细仍保留原始状态。</p></section>
<section><h2>模块汇总</h2><div class="scroll"><table><thead><tr><th>模块</th><th>总数</th><th>实际执行</th>{status_columns}</tr></thead>
<tbody>{''.join(module_rows)}</tbody></table></div></section>
<section><h2>用例明细</h2><div class="filters"><input id="search" placeholder="搜索模块、用例编号、自动化编号或原因">
<select id="module"><option value="">全部模块</option>{options}</select><select id="status"><option value="">全部状态</option>{status_options}</select></div>
<p class="shown" id="shown"></p><div class="scroll"><table><thead><tr><th>模块</th><th>用例编号</th><th>自动化编号 / 证据</th><th>状态</th><th>说明</th></tr></thead>
<tbody id="cases">{''.join(detail_rows)}</tbody></table></div>
<p class="note">点击自动化编号将在当前浏览器的新窗口打开同名证据目录；点击说明可展开完整异常。未实现、未执行等状态在 Excel 中保留为空。</p></section>
</main><script>
const search=document.getElementById('search'),module=document.getElementById('module'),status=document.getElementById('status');
const rows=[...document.querySelectorAll('#cases tr')];
function filter(){{const q=search.value.trim().toLowerCase();let shown=0;for(const row of rows){{
const visible=(!module.value||row.dataset.module===module.value)&&(!status.value||row.dataset.group===status.value)&&(!q||row.textContent.toLowerCase().includes(q));
row.hidden=!visible;if(visible)shown++;}}document.getElementById('shown').textContent=`显示 ${{shown}} / ${{rows.length}} 条用例`;}}
for(const control of [search,module,status])control.addEventListener('input',filter);filter();
</script></body></html>'''
    (folder / 'report.html').write_text(page, encoding='utf-8')
    return folder / 'report.html'


def write_manual_report(folder):
    """把逐条手工执行的证据目录聚合成 VisionRay 风格的报告。"""
    folder = Path(folder).resolve()
    root = Path(__file__).resolve().parents[1]
    context_path = folder / 'context.json'
    if not context_path.is_file():
        context_path = root / 'runs' / 'manual_context.json'
    context = json.loads(context_path.read_text(encoding='utf-8')) if context_path.is_file() else {}

    entries = {}
    registry_path = root / 'G1G3G6冒烟' / 'cases' / 'registry.json'
    if registry_path.is_file():
        for item in json.loads(registry_path.read_text(encoding='utf-8')):
            entries[('G1_G3_G6', item['id'])] = item

    # 汇总 runs/manual 下所有轮次，同一用例取最新一次执行结果。
    manual_root = root / 'runs' / 'manual'
    scan_root = manual_root if folder.is_relative_to(manual_root) else folder
    latest = {}
    for result in sorted(scan_root.rglob('result.json'), key=lambda p: p.stat().st_mtime):
        case_dir = result.parent
        match = re.match(r'([A-Za-z]+(?:-[A-Za-z]+)?_\d+)', case_dir.name)
        case_id = match.group(1) if match else case_dir.name
        try:
            answer = json.loads(result.read_text(encoding='utf-8'))
        except ValueError:
            continue
        latest[case_id] = (case_dir, answer)

    def order(case_id):
        return entries.get(('G1_G3_G6', case_id), {}).get('execution_order', 9999)

    # 全量用例：注册表里的每条都出现在报告里；执行到的填入本轮结果，其余留空。
    records = []
    for (sheet, case_id), item in sorted(entries.items(), key=lambda pair: order(pair[0])):
        case_dir, answer = latest.get(case_id, (None, None))
        record = {
            'sheet': sheet,
            'id': case_id,
            'status': answer.get('status', 'ERROR') if answer else 'NOT_RUN',
            'detail': answer.get('detail', '') if answer else '',
        }
        if case_dir:
            record['evidence_dir'] = Path(os.path.relpath(case_dir, folder)).as_posix()
        records.append(record)

    report_path = write_report(folder, folder.name, context, records, entries)

    # results.xlsx 以原用例表为模板生成：所有用例和格式都在，只回填实际结果列。
    source = SMOKE_WORKBOOK
    destination = folder / 'results.xlsx'
    if source.is_file():
        if destination.exists():
            destination.unlink()
        try:
            export_workbook(source, destination, Mapping(), records)
        except Exception as exc:
            (folder / 'xlsx-error.txt').write_text(str(exc), encoding='utf-8')
    else:
        (folder / 'xlsx-error.txt').write_text(f'未找到用例模板：{source}\n', encoding='utf-8')

    print(f'报告：{report_path}')
    print(f'用例：{len(records)} 条')
    return report_path


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] in ('-h', '--help'):
        print('用法：python -m studio.report [证据根目录，默认 runs/manual]')
    else:
        target = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'runs' / 'manual'
        write_manual_report(target)
