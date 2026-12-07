# -*- coding: utf-8 -*-
"""每轮自动化单独一个目录：独立 result.json + 独立工作簿副本 + 独立证据。

不修改原表；副本用 XML 打补丁的方式写 实际结果 / 备注 / 自动化编号，
避免 openpyxl 重新保存破坏表格里的图片与样式。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from studio.layout import FULL_DIR
from studio.workbook import CELL, ROW, Mapping, colnum, inspect

STATUS_TO_SHEET = {'PASS': 'Passed', 'FAIL': 'Failed', 'ERROR': 'Block', 'BLOCKED': 'Block'}
MODULE_MAP = {
    'MJ': 'cases/frame_full/test_full_g14_meeting.py',
    'PAIR': 'cases/frame_full/test_full_g01_pair.py',
    'SPACE': 'cases/frame_full/test_full_g05_space.py',
    'Cam': 'cases/frame_full/test_full_g07_capture.py',
    'My': 'cases/frame_full/test_full_g10_my.py',
    'AI': 'cases/frame_full/test_full_g06_ai.py',
    'SS': 'cases/frame_full/test_full_g08_system.py',
    'F-OTA': 'cases/frame_full/test_full_g09_firmware.py',
    'H-DM': 'cases/frame_full/test_full_g03_home.py',
    'IMP': 'cases/frame_full/test_full_g04_import.py',
    'N_F': 'cases/frame_full/test_full_g00_basic.py',
}


def master_workbook():
    files = [p for p in sorted(FULL_DIR.glob('Android_DPVR*.xlsx'))
             if '_回填前' not in p.name and '_编号修复前' not in p.name and '.tmp' not in p.name]
    return files[0]


def cell_xml(address, text, style=''):
    if not text:
        return f'<c r="{address}"{style}/>'
    return (f'<c r="{address}"{style} t="inlineStr"><is><t>{escape(text)}</t></is></c>')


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


class Round:
    def __init__(self, label, suite, clear_results=False):
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        self.dir = ROOT / 'runs' / f'{label}_{stamp}'
        (self.dir / 'logs').mkdir(parents=True, exist_ok=True)
        (self.dir / 'evidence').mkdir(parents=True, exist_ok=True)
        self.master = master_workbook()
        self.workbook = self.dir / 'result.xlsx'
        shutil.copy2(self.master, self.workbook)
        self.mods = inspect(str(self.workbook), Mapping())
        self.registry = {e['id']: e for e in json.loads(
            (ROOT / 'cases/frame_full/registry.json').read_text(encoding='utf-8'))}
        self.result = {
            'label': label, 'suite': suite,
            'startedAt': datetime.now().isoformat(timespec='seconds'),
            'workbook': str(self.workbook.relative_to(ROOT)),
            'cases': [], 'summary': {},
        }
        if clear_results:
            self.clear_results()
        self._save()

    def clear_results(self):
        """把副本里的 实际结果 / 备注 清空，确保本轮表只体现本轮结果。"""
        cleared = 0
        for sheet, module in self.mods.items():
            cases = module.get('cases') or []
            if not cases:
                continue
            part = module['part']
            with ZipFile(self.workbook) as src:
                xml = src.read(part).decode('utf-8')
            header_row = module['header']
            result_col = module['result_col']
            note_col = col_by_header(xml, header_row, '备注', 'M')
            for case in cases:
                row = case['row']
                rows = {int(m[1]): m for m in ROW.finditer(xml)}
                if row not in rows:
                    continue
                body = rows[row].group()
                body = upsert_cell(body, f'{result_col}{row}', cell_xml(f'{result_col}{row}', ''))
                if note_col:
                    body = upsert_cell(body, f'{note_col}{row}', cell_xml(f'{note_col}{row}', ''))
                xml = xml[:rows[row].start()] + body + xml[rows[row].end():]
                cleared += 1
            tmp = self.workbook.with_suffix('.tmp.xlsx')
            with ZipFile(self.workbook) as src, ZipFile(tmp, 'w') as out:
                for info in src.infolist():
                    data = src.read(info.filename)
                    if info.filename == part:
                        data = xml.encode('utf-8')
                    out.writestr(info, data)
            with ZipFile(tmp) as check:
                assert check.testzip() is None
            os.replace(tmp, self.workbook)
        print(f'cleared results: {cleared} rows', flush=True)

    def _save(self):
        (self.dir / 'result.json').write_text(
            json.dumps(self.result, ensure_ascii=False, indent=1), encoding='utf-8')

    def _locate(self, case_id):
        for sheet, module in self.mods.items():
            for case in module.get('cases') or []:
                if case['id'] == case_id:
                    return sheet, module, case
        return None, None, None

    def _patch(self, case_id, sheet, module, case, status, note):
        part = module['part']
        header_row = module['header']
        row = case['row']
        with ZipFile(self.workbook) as src:
            xml = src.read(part).decode('utf-8')
        result_col = module['result_col']
        note_col = col_by_header(xml, header_row, '备注', 'M')
        id_col = col_by_header(xml, header_row, '自动化编号',
                               'O' if sheet == 'G14_会议纪要' else 'P')
        rows = {int(m[1]): m for m in ROW.finditer(xml)}
        body = rows[row].group()
        updates = [(f'{result_col}{row}', STATUS_TO_SHEET.get(status, status))]
        if note_col and note:
            updates.append((f'{note_col}{row}', note))
        auto = (self.registry.get(case_id) or {}).get('automation_id') or ''
        if id_col and auto:
            updates.append((f'{id_col}{row}', auto))
        for address, text in updates:
            body = upsert_cell(body, address, cell_xml(address, text, ''))
        xml = xml[:rows[row].start()] + body + xml[rows[row].end():]
        tmp = self.workbook.with_suffix('.tmp.xlsx')
        with ZipFile(self.workbook) as src, ZipFile(tmp, 'w') as out:
            for info in src.infolist():
                data = src.read(info.filename)
                if info.filename == part:
                    data = xml.encode('utf-8')
                out.writestr(info, data)
        with ZipFile(tmp) as check:
            assert check.testzip() is None
        os.replace(tmp, self.workbook)

    def write_case(self, case_id, status, note='', seconds=None, evidence=None, log=None):
        sheet, module, case = self._locate(case_id)
        if sheet is not None:
            self._patch(case_id, sheet, module, case, status, note)
        self.result['cases'] = [c for c in self.result['cases'] if c['id'] != case_id]
        self.result['cases'].append({
            'id': case_id, 'status': status, 'seconds': seconds, 'note': note,
            'evidence': evidence, 'log': log,
            'finishedAt': datetime.now().isoformat(timespec='seconds'),
            'sheetResult': STATUS_TO_SHEET.get(status, status),
        })
        counts = {}
        for item in self.result['cases']:
            counts[item['status']] = counts.get(item['status'], 0) + 1
        self.result['summary'] = counts
        self._save()

    def run_case(self, case_id, timeout=900, case_timeout=420):
        evidence = self.dir / 'evidence' / case_id
        evidence.mkdir(parents=True, exist_ok=True)
        log_path = self.dir / 'logs' / f'{case_id}.log'
        module = MODULE_MAP.get(case_id.split('_')[0], MODULE_MAP['MJ'])
        env = dict(os.environ)
        env.update({
            'PYTHONPATH': f'{ROOT};{ROOT / "vendor"}',
            'PYTHONIOENCODING': 'utf-8',
            'GLASSES_RUN_CONTEXT': str(ROOT / 'work/tmp/ctx.json'),
            'GLASSES_EVIDENCE_DIR': str(evidence),
            'GLASSES_CASE_TIMEOUT': str(case_timeout),
        })
        started = time.time()
        with log_path.open('w', encoding='utf-8') as handle:
            proc = subprocess.run(
                [sys.executable, '-m', 'pytest', f'{module}::test_case[{case_id}]',
                 '-q', '-rs', '--tb=short', '-p', 'no:cacheprovider'],
                cwd=str(ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT, timeout=timeout)
        text = log_path.read_text(encoding='utf-8', errors='replace')
        if ' passed' in text and proc.returncode == 0:
            status = 'PASS'
        elif 'skipped' in text:
            status = 'BLOCKED'
        elif 'failed' in text:
            status = 'FAIL'
        else:
            status = 'ERROR'
        note = next((l[4:].strip()[:200] for l in text.splitlines() if l.startswith('E   ')), '')
        seconds = round(time.time() - started, 1)
        self.write_case(case_id, status, note, seconds,
                        str(evidence.relative_to(ROOT)), str(log_path.relative_to(ROOT)))
        return status, seconds, note


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('queue')
    parser.add_argument('label')
    parser.add_argument('--clear-results', action='store_true')
    args = parser.parse_args()
    spec = json.loads(Path(args.queue).read_text(encoding='utf-8'))
    rnd = Round(args.label, spec.get('suite', 'full'), clear_results=args.clear_results)
    print('run dir:', rnd.dir, flush=True)
    for cid in spec['cases']:
        status, seconds, note = rnd.run_case(cid)
        print(cid, status, seconds, note[:60], flush=True)
    print('DONE', rnd.dir)


if __name__ == '__main__':
    main()
