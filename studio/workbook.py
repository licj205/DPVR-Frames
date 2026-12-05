"""OOXML 定点回填：保留图片、样式和未修改的工作簿组件。"""
from dataclasses import dataclass
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
import posixpath
import re
import os

NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
ROW = re.compile(r'<row\b[^>]*\br="(\d+)"[^>]*>.*?</row>', re.S)
CELL = re.compile(r'<c\b[^>]*?(?:/>|>.*?</c>)', re.S)
LABELS = {'PASS': '通过', 'FAIL': '失败', 'ERROR': '执行异常', 'BLOCKED': '阻塞',
          'NOT_IMPLEMENTED': '未实现', 'NOT_APPLICABLE': '不适用', 'SKIPPED': '跳过',
          'NOT_RUN': '未执行', 'INTERRUPTED': '中断', 'RUNNING': '执行中'}
EXCEL_LABELS = {'PASS': 'Passed', 'FAIL': 'Failed', 'ERROR': 'Error', 'BLOCKED': 'Block',
                'NOT_APPLICABLE': 'N/A', 'NOT_IMPLEMENTED': '', 'SKIPPED': 'Skipped',
                'NOT_RUN': '', 'INTERRUPTED': 'Interrupted', 'RUNNING': ''}
# detail 里出现这些字样，说明用例结论需要人工再看一眼。
REVIEW_HINTS = ('待人工复核', '待人工核对')


REASON_PREFIX = {'FAIL': 'Failed', 'ERROR': '执行异常', 'BLOCKED': '阻塞'}


def review_lines(status, detail, review):
    """「备注」列要追加的行：结论原因 + 待人工复核说明。"""
    lines = []
    prefix = REASON_PREFIX.get(status)
    if prefix and detail:
        lines.append(f'{prefix}：{detail}')
    if review:
        lines.append(f'待人工复核：{review}')
    return lines


def colnum(value):
    if not re.fullmatch('[A-Za-z]{1,3}', value):
        raise ValueError('列名请填写 A、L 等 Excel 列字母。')
    number = 0
    for ch in value.upper():
        number = number * 26 + ord(ch) - 64
    if number > 16384:
        raise ValueError('列名超出 Excel 范围。')
    return number


@dataclass(frozen=True)
class Mapping:
    header_row: int = 0  # 0 自动识别每个 Sheet 的表头
    id_col: str = 'A'
    result_col: str = 'M'

    def validate(self):
        if self.header_row < 0:
            raise ValueError('表头行不能为负数；0 表示自动识别。')
        cols = [colnum(self.id_col), colnum(self.result_col)]
        if cols[0] == cols[1]:
            raise ValueError('编号列与结果列不能相同。')
        return cols


def parts(z):
    rels = {r.attrib['Id']: posixpath.normpath(posixpath.join('xl', r.attrib['Target']))
            if not r.attrib['Target'].startswith('/') else r.attrib['Target'].lstrip('/')
            for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
    w = ET.fromstring(z.read('xl/workbook.xml'))
    return [(s.attrib['name'], rels[s.attrib[REL]], s.attrib.get('state', 'visible'))
            for s in w.find('m:sheets', NS)]


def strings(z):
    if 'xl/sharedStrings.xml' not in z.namelist():
        return []
    root = ET.fromstring(z.read('xl/sharedStrings.xml'))
    return [''.join(n.text or '' for n in item.iter() if n.tag.endswith('}t')) for item in root]


def value(raw, shared):
    cell = ET.fromstring(raw)
    if cell.find('f') is not None:
        return None, True
    v = cell.find('v')
    if cell.attrib.get('t') == 's':
        return shared[int(v.text)] if v is not None else None, False
    if cell.attrib.get('t') == 'inlineStr':
        return ''.join(n.text or '' for n in cell.iter('t')), False
    return v.text if v is not None else None, False


def read_sheet(xml, shared, mapping):
    rows, warnings, duplicates, unnumbered, seen = [], [], [], [], set()
    ignored = 0
    header = mapping.header_row or None
    automation_col = None
    priority_col = None
    idcol = mapping.id_col.upper()
    header_aliases = {'用例编号', '用例ID', '用例 ID', 'Case ID', 'case_id', '测试编号'}
    for match in ROW.finditer(xml):
        body = match.group()
        if '<v' not in body and '<is' not in body:
            continue
        number = int(match[1])
        cells = {}
        for c in CELL.finditer(body):
            address = re.search(r'\br="([A-Z]+)\d+"', c.group())
            if address:
                cells[address[1]] = c.group()
        if not header:
            if number <= 20 and idcol in cells:
                candidate, _ = value(cells[idcol], shared)
                if candidate in header_aliases:
                    header = number
        if number == header:
            automation_col = next((col for col, raw in cells.items()
                                   if value(raw, shared)[0] in ('自动化编号', '自动化 ID', '自动化ID')), None)
            priority_col = next((col for col, raw in cells.items()
                                 if str(value(raw, shared)[0] or '').strip() in ('优先级', 'Priority')), None)
            continue
        if not header or number < header:
            continue
        if set(cells) <= {idcol}:
            ignored += 1
            continue
        cid, formula = value(cells[idcol], shared) if idcol in cells else (None, False)
        if formula:
            raise ValueError(f'第 {number} 行编号是公式，无法作为稳定编号。')
        if cid is None or not cid.strip():
            # 有业务标题或步骤却缺编号才是真实用例行；图片和空白格式行忽略。
            # 漏填编号的行用行号生成临时编号，使其仍能进入注册表并回填结果，
            # 同时单独记录，便于回填表格时补齐正式编号。
            if any(value(cells[c], shared)[0] for c in ('F', 'H') if c in cells):
                cid = f'ROW_{number}'
                unnumbered.append(f'第 {number} 行未填用例编号')
            else:
                continue
        base_id = cid
        if base_id in seen:
            # 用例表里存在复用同一编号但内容不同的行（不同用例或不同测试轮次）。
            # 以行号为后缀区分，保证 (sheet, id) 仍能唯一定位到一行；Excel 回填按
            # 行号定位，因此两条行号的结果依然分别写回各自的行。
            cid = f'{base_id}@{number}'
            duplicates.append(f'重复编号：{base_id}（第 {number} 行，按行号区分）')
        seen.add(base_id)
        title = value(cells.get('F', '<c/>'), shared)[0] or ''
        automation_id = value(cells[automation_col], shared)[0] if automation_col in cells else None
        priority = value(cells[priority_col], shared)[0] if priority_col in cells else None
        rows.append({'id': cid, 'base_id': base_id, 'row': number, 'title': title,
                     'automation_id': str(automation_id or '').strip(),
                     'priority': str(priority or '').strip().upper()})
    return {'cases': rows, 'warnings': warnings, 'duplicates': duplicates,
            'unnumbered': unnumbered, 'header': header, 'ignored_id_only': ignored,
            'reason': '' if header else '未识别到用例表头（汇总页或空表）'}


def automation_count(module):
    """工作台自动化数量只统计 Excel 自动化编号列中的有效编号。"""
    return sum(bool(re.fullmatch(r'DPVRFrames_\d{4}', case.get('automation_id', '')))
               for case in module['cases'])


def inspect(path, mapping):
    mapping.validate()
    if Path(path).suffix.lower() != '.xlsx':
        raise ValueError('第一版支持 .xlsx 文件。')
    result = {}
    with ZipFile(path) as z:
        shared = strings(z)
        for name, part, state in parts(z):
            try:
                xml = z.read(part).decode('utf-8')
                module = read_sheet(xml, shared, mapping)
                # 工作表可能各自使用不同的结果列（如 G14 把 UI 图插在 J 列，
                # 实际结果顺延到 M 列）。按表头自动识别，避免覆写其他字段。
                module['result_col'] = mapping.result_col.upper()
                if module['cases'] and module['header']:
                    header = next((row.group() for row in ROW.finditer(xml)
                                   if int(row[1]) == module['header']), '')
                    labels = {}
                    for cell in CELL.finditer(header):
                        address = re.search(r'\br="([A-Z]+)\d+"', cell.group())
                        if address:
                            labels[address[1]] = value(cell.group(), shared)[0]
                    actual = next((col for col, label in labels.items()
                                   if label in ('实际结果', '测试结果', '执行结果')), None)
                    if actual:
                        module['result_col'] = actual.upper()
                    notes = [col for col, label in labels.items()
                             if str(label or '').strip() == '备注']
                    if notes:
                        # 有的表有多个「备注」列（如 G03 的 7/30备注 + 备注），取最右一列
                        module['note_col'] = max(notes, key=colnum).upper()
            except ValueError as exc:
                raise ValueError(f'Sheet「{name}」：{exc}') from exc
            for case in module['cases']:
                case['sheet'] = name
            module.update(hidden=state != 'visible', part=part)
            result[name] = module
    return result


def put_cell(body, address, text, *, sheet='', reject_formula=True):
    """按地址写入单元格：已存在则原位替换（保留样式），否则按列序插入。"""
    old = next((m for m in CELL.finditer(body)
                if re.search(r'\br="' + address + r'"', m.group())), None)
    style = ''
    if old is not None:
        if reject_formula and '<f' in old.group():
            raise ValueError(f'{sheet}!{address} 为公式，不能回填。')
        sm = re.search(r'\bs="\d+"', old.group())
        style = ' ' + sm.group() if sm else ''
    cell = (f'<c r="{address}"{style} t="inlineStr"><is><t>{escape(text)}</t></is></c>'
            if text else f'<c r="{address}"{style}/>')
    if old is not None:
        return body[:old.start()] + cell + body[old.end():]
    target = colnum(re.match(r'([A-Z]+)', address)[1])
    following = next((m for m in CELL.finditer(body)
                      if colnum(re.search(r'\br="([A-Z]+)', m.group())[1]) > target), None)
    at = following.start() if following else body.rfind('</row>')
    return body[:at] + cell + body[at:]


def export(source, destination, mapping, records):
    modules = inspect(source, mapping)
    destination = Path(destination)
    if destination.resolve() == Path(source).resolve() or destination.exists():
        raise ValueError('必须生成新结果文件，不能覆盖模板或已有轮次。')
    lookup = {(r['sheet'], r['id']): r for r in records}
    known = {(s, c['id']) for s, m in modules.items() for c in m['cases']}
    if set(lookup) - known:
        raise ValueError('结果与模板编号不匹配。')
    temporary = destination.with_suffix('.tmp.xlsx')
    try:
        with ZipFile(source) as src, ZipFile(temporary, 'w') as out:
            shared = strings(src)
            by_part = {m['part']: (name, m) for name, m in modules.items() if m['cases']}
            for info in src.infolist():
                data = src.read(info.filename)
                if info.filename in by_part:
                    name, module = by_part[info.filename]
                    target = {c['row']: c for c in module['cases']}
                    result_col = module.get('result_col') or mapping.result_col.upper()
                    xml = data.decode('utf-8')
                    def replace_row(match):
                        number = int(match[1])
                        if number not in target:
                            return match.group()
                        address = f'{result_col}{number}'
                        case = target[number]
                        if name == 'G5_全量' and (name, case['id']) not in lookup:
                            return match.group()
                        record = lookup.get((name, case['id']), {})
                        status = record.get('status', 'NOT_RUN')
                        if status == 'NOT_RUN':
                            # 未执行的行保留模板/上一轮原值，不能清成空单元格。
                            return match.group()
                        text = EXCEL_LABELS[status]
                        detail = str(record.get('detail') or '')
                        review = str(record.get('review') or '')
                        if not review:
                            # 旧用例把存疑写在 detail 里，同样收进「备注」列。
                            review = detail if any(hint in detail for hint in REVIEW_HINTS) else ''
                        if '录制 10 秒视频；' in detail:
                            text += '\n' + detail
                        body = match.group()
                        body = put_cell(body, address, text, sheet=name)
                        # 失败原因和「待人工复核」说明都追加到「备注」列
                        note_col = module.get('note_col')
                        lines = review_lines(status, detail if review != detail else '', review)
                        if note_col and lines:
                            note_address = f'{note_col}{number}'
                            if note_address == address:
                                return body
                            old_note = next((m for m in CELL.finditer(body)
                                             if re.search(r'\br="' + note_address + r'"', m.group())), None)
                            existing = value(old_note.group(), shared)[0] if old_note else ''
                            merged = existing or ''
                            for reason in lines:
                                if reason in merged:
                                    continue
                                merged = f'{merged}\n{reason}' if merged else reason
                            body = put_cell(body, note_address, merged, sheet=name,
                                            reject_formula=False)
                        return body
                    data = ROW.sub(replace_row, xml).encode('utf-8')
                elif info.filename == 'xl/workbook.xml':
                    xml = data.decode('utf-8')
                    calc = '<calcPr calcId="0" fullCalcOnLoad="1" forceFullCalc="1"/>'
                    xml = re.sub(r'<calcPr\b[^>]*/>', calc, xml) if '<calcPr' in xml else xml.replace('</workbook>', calc + '</workbook>')
                    data = xml.encode('utf-8')
                elif info.filename.startswith('xl/worksheets/') and info.filename.endswith('.xml'):
                    # 清理未修改汇总页中的公式缓存，保留公式，交给 Excel 打开时重算。
                    xml = data.decode('utf-8')
                    data = CELL.sub(lambda m: re.sub(r'<v(?:\s[^>]*)?>.*?</v>', '', m.group(), flags=re.S) if '<f' in m.group() else m.group(), xml).encode('utf-8')
                out.writestr(info, data)
        with ZipFile(temporary) as verify:
            if verify.testzip():
                raise RuntimeError('输出文件完整性校验失败。')
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()
