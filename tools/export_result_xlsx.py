# -*- coding: utf-8 -*-
"""把一轮执行结果写回表格，产物固定为 <run>/result.xlsx。

用法：
    python tools/export_result_xlsx.py runs/20261205_180025_7a606ca3
    python tools/export_result_xlsx.py runs/xxx --clear-results
规则：
    - 复制 input.xlsx（没有就用仓库原表）为 result.xlsx；
    - 默认先清空 实际结果 / 备注，再逐条写入本轮结果，避免带出旧值；
    - 实际结果：PASS→Passed、FAIL→Failed、ERROR/BLOCKED→Block；
    - 备注写失败/阻塞原因、待人工复核内容；
    - 自动化编号一并补上；
    - 原表与 input.xlsx 都不修改。
"""
import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from studio.workbook import CELL, ROW, Mapping, colnum, inspect

STATUS_TO_SHEET = {'PASS': 'Passed', 'FAIL': 'Failed', 'ERROR': 'Block', 'BLOCKED': 'Block'}


def cell_xml(address, text, style=''):
    if not text:
        return f'<c r="{address}"{style}/>'
    return f'<c r="{address}"{style} t="inlineStr"><is><t>{escape(text)}</t></is></c>'


def style_of(fragment):
    found = re.search(r'\bs="\d+"', fragment or '')
    return ' ' + found.group() if found else ''


def upsert_cell(body, address, xml):
    target = colnum(re.match(r'([A-Z]+)', address)[1])
    existing = next((c for c in CELL.finditer(body)
                     if re.search(r'\br="' + re.escape(address) + r'"', c.group())), None)
    if existing is not None:
        style = style_of(existing.group())
        replacement = xml
        if style and ' s=' not in replacement:
            replacement = replacement.replace(f'<c r="{address}"', f'<c r="{address}"{style}', 1)
        return body[:existing.start()] + replacement + body[existing.end():]
    following = None
    for cell in CELL.finditer(body):
        match = re.search(r'\br="([A-Z]+)\d+"', cell.group())
        if match and colnum(match[1]) > target:
            following = cell
            break
    if following is not None:
        return body[:following.start()] + xml + body[following.start():]
    return body[:body.rfind('</row>')] + xml + body[body.rfind('</row>'):]


def col_by_header(xml, header_row, label, fallback=None):
    match = re.search(r'<row r="%d"[^>]*>(.*?)</row>' % header_row, xml, re.S)
    if match:
        for cell in CELL.finditer(match.group(1)):
            address = re.search(r'\br="([A-Z]+)\d+"', cell.group())
            text = re.search(r'<t[^>]*>(.*?)</t>', cell.group(), re.S)
            if address and text and text.group(1).strip() == label:
                return address.group(1)
    return fallback


def load_results(run_dir):
    data_path = run_dir / 'results.json'
    if not data_path.is_file():
        raise SystemExit(f'缺少 results.json：{data_path}')
    data = json.loads(data_path.read_text(encoding='utf-8'))
    entries = list(data.values()) if isinstance(data, dict) else data
    return {e['id']: e for e in entries if e.get('id')}


def export(run_dir, clear=True):
    run_dir = Path(run_dir)
    source = run_dir / 'input.xlsx'
    if not source.is_file():
        candidates = [p for p in sorted(ROOT.glob('Android_DPVR*.xlsx'))
                      if '_回填前' not in p.name and '_编号修复前' not in p.name]
        source = candidates[0]
    target = run_dir / 'result.xlsx'
    shutil.copy2(source, target)

    entries = load_results(run_dir)
    registry = {e['id']: e for e in json.loads(
        (ROOT / 'cases/frame_full/registry.json').read_text(encoding='utf-8'))}
    mods = inspect(str(target), Mapping())

    written = 0
    for sheet, module in mods.items():
        cases = module.get('cases') or []
        if not cases:
            continue
        part = module['part']
        with ZipFile(target) as src:
            xml = src.read(part).decode('utf-8')
        header_row = module['header']
        result_col = module['result_col']
        note_col = col_by_header(xml, header_row, '备注', 'M')
        id_col = col_by_header(xml, header_row, '自动化编号',
                               'O' if sheet == 'G14_会议纪要' else 'P')
        changed = False
        for case in cases:
            cid = case['id']
            row = case['row']
            entry = entries.get(cid) or {}
            status = entry.get('status', '')
            rows = {int(m[1]): m for m in ROW.finditer(xml)}
            if row not in rows:
                continue
            body = rows[row].group()
            updates = []
            if clear:
                updates.append((f'{result_col}{row}', ''))
                if note_col:
                    updates.append((f'{note_col}{row}', ''))
            if status in STATUS_TO_SHEET:
                note = (entry.get('detail') or '').strip().replace('\n', ' ')[:180]
                if entry.get('review'):
                    note = (note + ' | 待人工复核：' + str(entry['review'])[:120]).strip(' |')
                updates.append((f'{result_col}{row}', STATUS_TO_SHEET[status]))
                if note_col and note:
                    updates.append((f'{note_col}{row}', note))
                auto = (registry.get(cid) or {}).get('automation_id') or ''
                if id_col and auto:
                    updates.append((f'{id_col}{row}', auto))
                written += 1
            elif status in ('NOT_RUN', 'NOT_IMPLEMENTED', 'NOT_APPLICABLE') and not clear:
                pass
            for address, text in updates:
                body = upsert_cell(body, address, cell_xml(address, text, ''))
            if updates:
                xml = xml[:rows[row].start()] + body + xml[rows[row].end():]
                changed = True
        if changed:
            tmp = target.with_suffix('.tmp.xlsx')
            with ZipFile(target) as src, ZipFile(tmp, 'w') as out:
                for info in src.infolist():
                    data = src.read(info.filename)
                    if info.filename == part:
                        data = xml.encode('utf-8')
                    out.writestr(info, data)
            with ZipFile(tmp) as check:
                assert check.testzip() is None
            os.replace(tmp, target)
    print(f'写入 {written} 条结果 -> {target}')
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('run_dir')
    parser.add_argument('--keep-old', action='store_true', help='不清空原有结果，只覆盖本轮执行到的行')
    args = parser.parse_args()
    export(Path(args.run_dir), clear=not args.keep_old)
