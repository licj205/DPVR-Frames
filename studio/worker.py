"""每条用例在独立进程执行，隔离 pytest 导入缓存并支持超时停止。"""
import json
import re
import sys
from pathlib import Path
import pytest


class Recorder:
    def __init__(self):
        self.reports = []

    def pytest_runtest_logreport(self, report):
        self.reports.append({'when': report.when, 'outcome': report.outcome,
                             'properties': dict(report.user_properties),
                             'detail': str(report.longrepr) if report.longrepr else '',
                             'reason': skip_reason(report)})


def skip_reason(report):
    """skipped 的 longrepr 是 (路径, 行号, 'Skipped: 原因')，取出可读原因写进结果。"""
    value = getattr(report, 'longrepr', None)
    if isinstance(value, tuple) and len(value) >= 3:
        return str(value[2]).removeprefix('Skipped: ').strip()
    return ''


def error_summary(detail, limit=160):
    """取一行能看懂的错误摘要：优先 pytest 的 E 行，否则第一行。"""
    lines = [line.strip() for line in str(detail).splitlines() if line.strip()]
    for line in reversed(lines):
        if line.startswith('E '):
            return line[2:].strip()[:limit]
    return (lines[0] if lines else '')[:limit]


def failure_detail(report):
    """有明确断言消息时直接给工作台展示；完整 pytest 堆栈仍在 pytest.log。"""
    detail = report['detail']
    if report['when'] == 'call':
        match = re.search(r'^E\s+AssertionError:\s*(.+)$', detail, re.MULTILINE)
        if match:
            detail = match.group(1).strip()
        case_detail = report.get('properties', {}).get('studio_detail')
        if case_detail:
            detail = f'{detail} {case_detail}' if detail else case_detail
    return detail


def decide(reports, code):
    """判定用例状态：call 阶段的失败优先于清理阶段异常。

    teardown 失败不能把已通过的 call 改判 ERROR：清理问题会抹掉真实结论。
    """
    call_failed = [r for r in reports if r['when'] == 'call' and r['outcome'] == 'failed']
    stage_failed = [r for r in reports if r['when'] != 'call' and r['outcome'] == 'failed']
    call_passed = next((r for r in reports if r['when'] == 'call' and r['outcome'] == 'passed'), None)
    # 结论存疑标记：用例体内调用 review() 写入，回填时进「备注」列供人工复核。
    review = next((str(r['properties'].get('studio_review') or '') for r in reports
                   if r['properties'].get('studio_review')), '')
    if call_failed:
        return 'FAIL', '\n'.join(failure_detail(r) for r in call_failed), review
    if stage_failed:
        detail = '\n'.join(failure_detail(r) for r in stage_failed)
        if call_passed is not None:
            note = '清理阶段异常：' + error_summary(detail)
            review = f'{review}；{note}' if review else note
            return 'PASS', call_passed['properties'].get('studio_detail', ''), review
        return 'ERROR', detail, review
    skipped = [r for r in reports if r['outcome'] == 'skipped']
    if skipped:
        blocked = any(r['properties'].get('studio_status') == 'BLOCKED' for r in reports)
        return ('BLOCKED' if blocked else 'SKIPPED'), '\n'.join(r.get('reason') or r['detail'] for r in skipped), review
    if code == 0 and call_passed is not None:
        return 'PASS', call_passed['properties'].get('studio_detail', ''), review
    return 'ERROR', f'pytest 未正常完成，用例收集或执行错误：{code}', review


def setup_failed(reports, status):
    """setup（fixture 前置）阶段失败：现场问题，不是用例断言问题。

    runner 用它做熔断：连续多条在 setup 失败说明现场已经不可用，继续派发只会
    一条条烧时间（12-07 一轮里 SS_051 收尾失败后，71 条用例全部 setup 超时）。

    前置不满足时 prepare_business 抛 TestBlocked，被 guard 转成 skip + studio_status=BLOCKED，
    状态是 BLOCKED 而不是 ERROR。这种阻塞同样来自 setup：若不触发现场恢复，
    上一条失败留下的系统设置页会把后面每条都卡成「无法返回 My」（12-09 连挂 33 条）。
    用例体内 guard 产生的 BLOCKED（when=call）不算，它不脏现场。
    """
    if any(r['when'] == 'call' for r in reports):
        return False
    if status == 'ERROR':
        return any(r['when'] == 'setup' and r['outcome'] == 'failed' for r in reports)
    if status == 'BLOCKED':
        return any(r['when'] == 'setup' and r['outcome'] == 'skipped'
                   and r['properties'].get('studio_status') == 'BLOCKED' for r in reports)
    return False


def main():
    plugin = Recorder()
    code = pytest.main([sys.argv[1], '-q', '--tb=short', '-p', 'no:cacheprovider'], plugins=[plugin])
    status, detail, review = decide(plugin.reports, code)
    Path(sys.argv[2]).write_text(json.dumps(
        {'status': status, 'detail': detail, 'review': review,
         'setup_failed': setup_failed(plugin.reports, status)}, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
