# -*- coding: utf-8 -*-
r"""生成全量套件注册表 G1G3G6全量/cases/registry.json。

数据来源：
  - 用例来源：G1G3G6全量/Android_DPVR Frame-G系列集成_基本功能-202601123.xlsx
  - 实现来源：G1G3G6全量/cases/test_full_g*.py 里的 HANDLERS 字典

注册表与冒烟套件 G1G3G6冒烟/cases/registry.json 完全独立：自动化编号从
DPVRFrames_1001 起分配，不会与冒烟的 DPVRFrames_0001~0099 重叠。

用法：
    .venv\Scripts\python.exe tools/build_full_registry.py            # 生成
    .venv\Scripts\python.exe tools/build_full_registry.py --check    # 只校验
"""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'vendor'))

from studio.layout import FULL_WORKBOOK  # noqa: E402
from studio.workbook import Mapping, inspect  # noqa: E402
from zipfile import ZipFile  # noqa: E402
from studio.workbook import parts, strings, ROW, CELL, value  # noqa: E402
import re  # noqa: E402

SOURCE = FULL_WORKBOOK
REGISTRY = ROOT / 'G1G3G6全量' / 'cases' / 'registry.json'

# Sheet → 实现模块（全量套件模块统一 test_full_g<NN>_<name>.py 前缀，
# 避免与冒烟套件同名模块在同一个 pytest 进程里冲突）。
SHEETS = {
    'G00_基础项': 'test_full_g00_basic.py',
    'G01_配对': 'test_full_g01_pair.py',
    'G02_使用引导': 'test_full_g02_guide.py',
    'G03_首页+多设备管理': 'test_full_g03_home.py',
    'G04_媒资导入': 'test_full_g04_import.py',
    'G05_空间': 'test_full_g05_space.py',
    'G06_AI对话记录&设置': 'test_full_g06_ai.py',
    'G07_拍摄设置': 'test_full_g07_capture.py',
    'G08_系统设置': 'test_full_g08_system.py',
    'G09_固件更新': 'test_full_g09_firmware.py',
    'G10_我的': 'test_full_g10_my.py',
    'G11_应用授权': 'test_full_g11_permission.py',
    'G12_APP保活(仅Android)': 'test_full_g12_keepalive.py',
    'G13_AI模型（基础流程冒烟）': 'test_full_g13_llm.py',
    'G14_会议纪要': 'test_full_g14_meeting.py',
}

# 单条用例默认超时（秒）；按模块特征覆盖。
DEFAULT_TIMEOUT = 300
TIMEOUT_BY_SHEET = {
    'G04_媒资导入': 900,
    'G07_拍摄设置': 1200,
    'G08_系统设置': 900,
    'G09_固件更新': 2400,
    'G12_APP保活(仅Android)': 2400,
    'G14_会议纪要': 900,
}
# 个别用例的现场时长远超模块默认值：Cam_043 要真的录 12 分钟（720 秒），
# 加上同步等待与导入，G07 的 1200 秒只够把它 SIGKILL 掉。
TIMEOUT_BY_CASE = {
    # 导入不再按秒数设上限（见 GalleryPage.wait_import_finished）：3 分钟视频实测要
    # 10 分钟量级，9/12 分钟视频更慢，原来的 1200/2700 秒会把正常导入 SIGKILL 掉。
    ('G07_拍摄设置', 'Cam_041'): 3600,
    ('G07_拍摄设置', 'Cam_042'): 5400,
    ('G07_拍摄设置', 'Cam_043'): 7200,
    # SPACE_006 要现场拍两张照片并各导入一次（每次导入约 70~160 秒），
    # G05 默认 300 秒不够走完「造样本 + 两次详情页往返」。
    ('G05_空间', 'SPACE_006'): 900,
}
# 需要眼镜 USB/ADB 的用例：全量套件默认不要求。
# 眼镜 ADB 是 Nova 产品线的需求（studio/nova_ota.py、nova_wifi.py 用它控热点/WiFi）；
# Frame 的 G09 全程是「OTA 后台上下线版本 + 手机 App 驱动眼镜升级」，studio/firmware_ota.py
# 不读 context['glasses']，整表标成需要眼镜 ADB 会让 G09 在开跑前被统一判阻塞。
GLASSES_ADB_BY_SHEET = set()

# 结果别名：这些 Sheet 里「标题重复」的行（同一用例的第二轮）不真跑，
# 直接复用首次出现那条的结果。固件 OTA 每条都要刷一次机，代价太高。
ALIAS_SHEETS = {'G09_固件更新'}

# 显式别名：固件 OTA 每条都要刷机，按业务方确认的方案 A，
# 只真刷两次——蓝牙组 F-OTA_002 一次、WIFI 组 F-OTA_088 一次，其余同组用例复用结果。
# 分组以用例表 C 列（蓝牙固件OTA / WIFI固件OTA）为准，不能跨组复用。
ALIAS_OVERRIDES = {
    # 蓝牙组
    ('G09_固件更新', 'F-OTA_011'): 'F-OTA_002',  # 下载完成自动进入传输
    ('G09_固件更新', 'F-OTA_026'): 'F-OTA_002',  # 传输完成自动进入更新
    ('G09_固件更新', 'F-OTA_037'): 'F-OTA_002',  # 更新成功弹出完成提示
    ('G09_固件更新', 'F-OTA_040'): 'F-OTA_002',  # 更新成功弹窗 UI
    ('G09_固件更新', 'F-OTA_041'): 'F-OTA_002',  # 点 OK 回来源页
    ('G09_固件更新', 'F-OTA_052'): 'F-OTA_002',  # 固件更新成功
    # WIFI 组
    ('G09_固件更新', 'F-OTA_096'): 'F-OTA_088',  # 下载完成进入传输
    ('G09_固件更新', 'F-OTA_110'): 'F-OTA_088',
    ('G09_固件更新', 'F-OTA_118'): 'F-OTA_088',
    ('G09_固件更新', 'F-OTA_119'): 'F-OTA_088',
    ('G09_固件更新', 'F-OTA_123'): 'F-OTA_088',
}

# 组内主用例：不参与「同标题自动别名」。088 与 002 标题相同（四项条件满足进入下载），
# 不排除的话会被 002 吞掉，WiFi 一次都不会真刷。
NO_ALIAS = {('G09_固件更新', 'F-OTA_088')}

# 业务方明确不做/跳过的用例：(sheet, 用例编号) → 原因
SKIP_NOT_DOING = '按业务方要求跳过：本版不做'
SKIP_DEFERRED = '按业务方要求暂不做（后续再排）'
SKIP_MULTI_DEVICE = '按业务方要求暂不执行：需要多台真机'

SKIP_MODEL_G3G6 = '按业务方要求跳过：现场没有 G3/G6 设备'
EXCLUDED = {
    ('G00_基础项', 'N_F_009'): '按业务方要求跳过：国内强制登录本版不做',
}
# 2026-12-05 业务方确认：现场只有 G1，G3/G6 的绑定类用例不执行
for _cid in ('PAIR_063', 'PAIR_064'):
    EXCLUDED[('G01_配对', _cid)] = SKIP_MODEL_G3G6

# 2026-12-04 业务方确认：配对前的权限/开关检测流程改人工执行（需要撤销系统权限、改位置服务）
for _cid in ('PAIR_002', 'PAIR_006', 'PAIR_007', 'PAIR_008', 'PAIR_009', 'PAIR_101'):
    EXCLUDED[('G01_配对', _cid)] = '按业务方要求改为人工执行：权限/开关检测流程需人工配合'


# 整块不做的模块（业务方确认）：模块内全部用例标记跳过，不再进入任何批次
EXCLUDED_SHEETS = {
    'G11_应用授权': SKIP_DEFERRED,
    'G12_APP保活(仅Android)': SKIP_NOT_DOING,
    'G13_AI模型（基础流程冒烟）': SKIP_NOT_DOING,
}
# 应用授权：先不做
for _cid in ('APP_RP_001', 'APP_RP_042', 'APP_RP_043', 'APP_RP_044',
             'APP_RP_007', 'APP_RP_008', 'APP_RP_011', 'APP_RP_012', 'APP_RP_015',
             'APP_RP_016', 'APP_RP_019', 'APP_RP_023', 'APP_RP_027', 'APP_RP_031'):
    EXCLUDED[('G11_应用授权', _cid)] = SKIP_DEFERRED
# APP 保活：不做
for _cid in ('BG-001', 'BG-002', 'BG-003', 'BG-004', 'BG-005', 'BG-006', 'BG-023', 'BG-027'):
    EXCLUDED[('G12_APP保活(仅Android)', _cid)] = SKIP_NOT_DOING
# AI 模型：不做
for _cid in ('G13_LLM-001', 'G13_LLM-002', 'G13_LLM-007', 'G13_LLM-008', 'G13_LLM-010',
             'G13_LLM-011', 'G13_LLM-013', 'G13_LLM-018', 'G13_LLM-021', 'G13_LLM-023'):
    EXCLUDED[('G13_AI模型（基础流程冒烟）', _cid)] = SKIP_NOT_DOING
# 需要多台真机的用例：暂不执行
for _cid in ('H-DM_061', 'H-DM_062', 'H-DM_063', 'H-DM_082', 'H-DM_088',
             'H-DM_089', 'H-DM_098', 'H-DM_099', 'H-DM_106', 'H-DM_109'):
    EXCLUDED[('G03_首页+多设备管理', _cid)] = SKIP_MULTI_DEVICE
EXCLUDED[('G08_系统设置', 'SS_052')] = SKIP_MULTI_DEVICE
# 2026-12-04 业务方确认：AI 语音类改人工复核
for _cid in ('AI_021', 'AI_085'):
    EXCLUDED[('G06_AI对话记录&设置', _cid)] = '按业务方要求改为人工复核：需要眼镜侧发声/发音人样本'
# 2026-12-04 业务方确认：AI 助手默认状态需眼镜端两种初始状态，改人工复核
for _cid in ('AI_065', 'AI_066'):
    EXCLUDED[('G06_AI对话记录&设置', _cid)] = '按业务方要求改为人工复核：需眼镜端 AI 助手开启/关闭两种初始状态'
# 2026-12-04 业务方确认：批量态下载触发不稳定，改人工复核
EXCLUDED[('G05_空间', 'SPACE_022')] = '按业务方要求改为人工复核：批量态 Download 点击后不产生下载，需人工确认交互'
# 2026-12-04 业务方确认：首次下载权限类用例改人工复核
for _cid in ('SPACE_018', 'SPACE_033', 'SPACE_043'):
    EXCLUDED[('G05_空间', _cid)] = '按业务方要求改为人工复核：首次下载需要系统相册权限弹窗配合'
# 2026-12-04 业务方确认：低电量导入需要眼镜电量 <15%，改人工复核
EXCLUDED[('G04_媒资导入', 'IMP_041')] = '按业务方要求改为人工复核：需要眼镜电量低于 15% 的物理条件'
# 2026-12-04 业务方确认：Connect Help 需要眼镜端断电触发回连超时，改人工复测
for _cid in ('H-DM_116', 'H-DM_120'):
    EXCLUDED[('G03_首页+多设备管理', _cid)] = '按业务方要求改为人工复测：需眼镜端断电/拉距触发 30 秒回连超时'
# 2026-12-09 业务方确认：需要让眼镜真实断连/断电，脚本控制不了，改人工执行
for _cid in ('H-DM_011', 'H-DM_046'):
    EXCLUDED[('G03_首页+多设备管理', _cid)] = '按业务方要求改为人工执行：需眼镜端断连/断电，脚本无法控制'
# 相册内容 >100 条的压测类用例：现场媒资量不足，按业务方要求跳过
EXCLUDED[('G05_空间', 'SPACE_010')] = '按业务方要求跳过：媒资过多，需要压测'
EXCLUDED[('G05_空间', 'SPACE_016')] = SKIP_MULTI_DEVICE
# 「经典蓝牙解绑引导」是 iOS 专有流程，Android 版本没有，按业务方要求跳过
for _cid in ('SS_068', 'SS_069', 'SS_070'):
    EXCLUDED[('G08_系统设置', _cid)] = '按业务方要求跳过：iOS 专有流程，Android 不需要'
for _cid in ('My_040', 'My_043', 'My_045', 'My_049', 'My_052'):
    EXCLUDED[('G10_我的', _cid)] = SKIP_MULTI_DEVICE
# 2026-12-05 业务方确认：导出成功 / 分享 改人工执行
for _cid in ('MJ_103', 'MJ_104'):
    EXCLUDED[('G14_会议纪要', _cid)] = '按业务方要求改为人工执行：导出落盘/系统分享需人工确认'
# 2026-12-05 业务方确认：My_047 不再要求多台设备，只验 G1 提交链路（后台核对交人工）


PRIORITY_RANK = {'P0': 0, 'P1': 1, 'P2': 2, 'P3': 3}


def read_priorities(source):
    """从工作簿 B 列读取每个 Sheet 的用例优先级：{sheet: {case_id: 'P0'}}。

    仅用于登记「原始优先级」和推导「有效优先级」，不参与用例内容解析。
    """
    result = {}
    with ZipFile(source) as z:
        shared = strings(z)
        for name, part, _ in parts(z):
            xml = z.read(part).decode('utf-8')
            rows = {}
            for match in ROW.finditer(xml):
                cells = {}
                for cell in CELL.finditer(match.group()):
                    address = re.search(r'\br="([A-Z]+)\d+"', cell.group())
                    if address:
                        cells[address[1]] = value(cell.group(), shared)[0]
                rows[int(match[1])] = cells
            result[name] = rows
    return result


def load_handlers(path):
    """直接按文件加载模块，避免依赖包结构。

    模块之间用同目录平级导入（from _common import …），所以先把用例目录
    放进 sys.path，效果与 pytest 的 prepend 导入一致。
    """
    if not path.is_file():
        return {}
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location('full_' + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return dict(getattr(module, 'HANDLERS', {}))


def build():
    modules = inspect(SOURCE, Mapping())
    raw_rows = read_priorities(SOURCE)
    entries, counter = [], 1001
    missing_files = []
    for sheet, filename in SHEETS.items():
        if sheet not in modules:
            missing_files.append(f'工作表不存在：{sheet}')
            continue
        module_path = ROOT / 'G1G3G6全量' / 'cases' / filename
        handlers = load_handlers(module_path)
        cases = modules[sheet]['cases']
        known = {c['id'] for c in cases}
        for stray in sorted(set(handlers) - known):
            missing_files.append(f'{filename}: HANDLERS 里的 {stray} 在工作表中不存在')
        # 模块内有效优先级：该模块实际执行的最高优先级记为 P0，往下顺延。
        # 例：G05 没有 P0，其 P1 在 P0 批次执行 → 该模块 P1→P0、P2→P1、P3→P2。
        sheet_rows = raw_rows.get(sheet, {})
        raw_priority = {}
        for case in cases:
            cells = sheet_rows.get(case['row'], {})
            raw_priority[case['id']] = (cells.get('B') or '').strip().upper() or None
        known = [PRIORITY_RANK[p] for p in raw_priority.values() if p in PRIORITY_RANK]
        base_rank = min(known) if known else 0
        first_by_title = {}
        for case in cases:
            excluded = EXCLUDED.get((sheet, case['id'])) or EXCLUDED_SHEETS.get(sheet)
            implemented = case['id'] in handlers and not excluded
            raw = raw_priority.get(case['id'])
            effective = None
            if raw in PRIORITY_RANK:
                effective = 'P%d' % max(0, PRIORITY_RANK[raw] - base_rank)
            entry = {
                'sheet': sheet,
                'id': case['id'],
                'priority': raw,
                'effective_priority': effective,
                'node': (f'G1G3G6全量/cases/{filename}::test_case[{case["id"].replace("@", "-r")}]'
                         if implemented
                         else 'G1G3G6全量/cases/test_pending.py::test_pending'),
                'requires': [],
                'glasses_adb_required': sheet in GLASSES_ADB_BY_SHEET,
                'timeout_seconds': TIMEOUT_BY_CASE.get(
                    (sheet, case['id']), TIMEOUT_BY_SHEET.get(sheet, DEFAULT_TIMEOUT)),
                'automation_id': f'DPVRFrames_{counter:04d}',
                'execution_order': case['row'],
                'unimplemented': not implemented,
            }
            override = ALIAS_OVERRIDES.get((sheet, case['id']))
            if override:
                entry['alias_of'] = override
                entry['unimplemented'] = False
            elif (sheet, case['id']) in NO_ALIAS:
                pass  # 组内主用例，保留自己的实现
            elif sheet in ALIAS_SHEETS and case['title'].strip():
                title = case['title'].strip()
                if title in first_by_title:
                    entry['alias_of'] = first_by_title[title]
                    entry['unimplemented'] = False
                else:
                    first_by_title[title] = case['id']
            if excluded:
                entry['skip_reason'] = excluded
            entries.append(entry)
            counter += 1
    return entries, missing_files, modules


def main():
    entries, problems, modules = build()
    if problems:
        print('发现问题：')
        for p in problems:
            print('  -', p)
        if '--check' in sys.argv:
            return 1
    if '--check' in sys.argv:
        # 只比对 HANDLERS 是否齐全不够：磁盘上的注册表可能过期（例如超时/别名改动
        # 没重新生成）。这里逐条比对磁盘内容，避免「--check 通过但文件不是最新」。
        if not REGISTRY.is_file():
            print('注册表不存在：%s' % REGISTRY)
            return 1
        if REGISTRY.is_file():
            try:
                current = json.loads(REGISTRY.read_text(encoding='utf-8'))
            except json.JSONDecodeError as exc:
                print('注册表不是合法 JSON：%s' % exc)
                return 1
            if current != entries:
                before = {(item['sheet'], item['id']): item for item in current}
                after = {(item['sheet'], item['id']): item for item in entries}
                changed = [key for key in after if before.get(key) != after[key]]
                print('注册表与实现不一致：磁盘 %d 条 / 生成 %d 条；差异 %d 条'
                      % (len(current), len(entries), len(changed)))
                for key in changed[:10]:
                    fields = sorted(field for field in set(before.get(key, {})) | set(after[key])
                                    if before.get(key, {}).get(field) != after[key].get(field))
                    print('  - %s/%s：%s' % (key[0], key[1], '、'.join(fields)))
                return 1
        print('注册表与实现一致：%d 条' % len(entries))
        return 0
    REGISTRY.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding='utf-8')
    done = sum(1 for e in entries if not e['unimplemented'])
    print('written %s' % REGISTRY)
    print('  total=%d implemented=%d pending=%d' % (len(entries), done, len(entries) - done))
    for sheet in SHEETS:
        rows = [e for e in entries if e['sheet'] == sheet]
        if rows:
            ok = sum(1 for e in rows if not e['unimplemented'])
            print('  %-26s %3d / %3d 已实现' % (sheet, ok, len(rows)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
