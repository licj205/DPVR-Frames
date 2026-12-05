"""已迁移：本文件重命名为 test_full_g02_guide.py。

冒烟套件里已有 cases/frame/test_guide.py，两个同名模块在同一 pytest 进程里
收集会触发 import file mismatch，因此全量套件的模块统一使用
`test_full_g<sheet>_<name>.py` 前缀。此文件不再包含任何用例。
"""
