"""全量套件（frame_full）公共辅助。

与 `G1G3G6冒烟/cases/` 的冒烟用例完全隔离：这里只服务全量套件，
用例编号、注册表、产物目录都不与冒烟共享。
"""
import re

import pytest

from studio.errors import TestBlocked
from studio.gallery import ImportStalled


def param_id(case_id):
    """pytest 参数 id 净化：重复编号带 `@行号` 后缀，避免 node id 转义问题。"""
    return case_id.replace('@', '-r')


def guard(android, request, action):
    """把可恢复的环境/前提阻塞转成 BLOCKED，而不是 FAIL。"""
    try:
        return action()
    except TestBlocked as exc:
        android.capture('blocked')
        request.node.user_properties.append(('studio_status', 'BLOCKED'))
        pytest.skip(str(exc))
    except ImportStalled as exc:
        # 导入进度停住是产品侧缺陷（现场实测过慢会拖垮后续用例），落进 bug 清单。
        case_id = getattr(getattr(request.node, 'callspec', None), 'id', None) or request.node.name
        bug(android, case_id, '导入在进度持续前进时完成',
            str(exc), '导入进度停止 180 秒仍未恢复；疑似导入卡死，需产品侧排查')


def review(request, reason):
    """结论存疑时调用：结果照常判定，但「备注」列写「待人工复核：原因」留给人工复核。

    适用于“断言成立、但证据或口径不足以直接定论”的情况，例如：
    页面状态依赖瞬时窗口、弹窗文案与用例描述不一致、功能表现符合预期但数值来源不明。
    不要用它代替 BLOCKED（前提不满足）或掩盖真实失败。
    """
    node = request.node
    existing = next((str(v) for k, v in node.user_properties if k == 'studio_review' and v), '')
    reason = str(reason).strip()
    merged = f'{existing}；{reason}' if existing and reason not in existing else (existing or reason)
    if existing:
        node.user_properties[:] = [(k, v) for k, v in node.user_properties if k != 'studio_review']
    node.user_properties.append(('studio_review', merged))


def visible(android, by, value):
    """当前页面可见元素列表中取第一个。"""
    return next((e for e in android.driver.find_elements(by, value) if e.is_displayed()), None)


def visible_all(android, by, value):
    return [e for e in android.driver.find_elements(by, value) if e.is_displayed()]


def texts(android):
    """可见文案列表；页面刷新时元素会失效，逐项容错，避免整条用例被拖死。"""
    result = []
    for element in android.driver.find_elements('xpath', '//*[@text]'):
        try:
            if element.is_displayed() and (element.text or '').strip():
                result.append(element.text.strip())
        except Exception:
            continue
    return result


def tap_text(android, text, timeout=12):
    """按可见文案点击（Frame 的 uiautomator2 不支持 clickGesture）。"""
    return android.wait(lambda: visible(android, 'xpath',
                                        "//*[@package='%s' and @text='%s']"
                                        % (android.context['config']['package'], text)),
                        f'页面出现「{text}」', timeout)

BUG_LOG = 'runs/bugs.jsonl'


def bug(android, case_id, expected, actual, note=''):
    """实测与用例预期不一致时调用：留证据、落 bug 清单、按失败退出。

    规则（业务方）：结果与用例不一致一律记为 BUG，不做变通让用例通过；
    记录后由调用方的 finally 恢复现场，再执行下一条。
    """
    import json
    import time
    from pathlib import Path

    android.capture('bug-' + str(case_id))
    entry = {
        'time': time.strftime('%Y-%m-%d %H:%M:%S'),
        'case': case_id,
        'expected': expected,
        'actual': actual,
        'note': note,
    }
    path = Path(BUG_LOG)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + '\n')
    android.log('bug', entry)
    raise AssertionError('BUG[' + str(case_id) + '] 预期：' + str(expected) + '；实际：' + str(actual))
