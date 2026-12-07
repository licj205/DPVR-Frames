# -*- coding: utf-8 -*-
"""产品线目录与用例表的固定位置。

一个产品线一个文件夹（G1G3G6全量 / G1G3G6冒烟 / G4全量 / G4冒烟），里面放
用例表、用例代码、注册表；共享引擎仍在 studio/、tools/、configs/，只有一份。
路径只在这里定义一次，挪目录时改这里即可。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FULL_DIR = ROOT / 'G1G3G6全量'
SMOKE_DIR = ROOT / 'G1G3G6冒烟'

FULL_SUITE = FULL_DIR / 'cases'
SMOKE_SUITE = SMOKE_DIR / 'cases'


def _workbook(folder, name):
    """优先用产品线目录下的用例表。

    老仓库的用例表放在仓库根目录，拉取新结构但还没搬表的机器仍能跑；
    把表移进产品线目录后自动改用新位置。
    """
    current = folder / name
    legacy = ROOT / name
    return current if current.is_file() or not legacy.is_file() else legacy


FULL_WORKBOOK = _workbook(FULL_DIR, 'Android_DPVR Frame-G系列集成_基本功能-202601123.xlsx')
SMOKE_WORKBOOK = _workbook(SMOKE_DIR, 'DPVRFrame_冒烟测试用例.xlsx')
