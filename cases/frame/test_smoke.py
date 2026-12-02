"""Frame 冒烟用例骨架。

85 条用例按 G1_G3_G6 Sheet 行序分配 DPVRFrames_0001~0085。
当前均为占位实现（SKIPPED），逐条实现时把对应 pytest 函数替换成真实断言即可。
"""
import json
from pathlib import Path

import pytest

CASES = json.loads((Path(__file__).parent / 'cases.json').read_text(encoding='utf-8'))['cases']


@pytest.mark.parametrize('case', CASES, ids=[case['automation_id'] for case in CASES])
def test_case(case):
    pytest.skip(f"{case['automation_id']} {case['id']} 尚未实现：{case['title']}")
