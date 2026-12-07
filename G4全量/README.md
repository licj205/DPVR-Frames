# G4 全量用例材料

G4 的自动化还没开始，这里先占位。补内容时按 `G1G3G6全量/` 的结构放：

- 用例源表（xlsx，结果回填目标）
- 历史备份、编号修复前的版本
- P0/P1 问题清单、进度文档

配套代码沿用 `G1G3G6全量/cases/`：新模块按 `test_full_g<NN>_*.py` 命名，
注册表仍由 `tools/build_full_registry.py` 生成；用例表路径加到 `studio/layout.py`。
