---
name: dpvr-frames-excel-cases
description: 在 DPVR Frames 仓新增或修改全量/冒烟 Excel 用例时使用：确认目标表与编号、按需求原文写、冒烟按测试点逐条判重并覆盖新模块主链、用 Excel 原生写入后备份校验并标色合入。
---

# 全量与冒烟 Excel 用例维护

写 pytest 用例和注册表看 dpvr-frames-cases；通用 Excel 规则看 test-case-maintenance。本页只写本仓这两份表怎么改、怎么判重、怎么合。

## 目标文件

| 套件 | 文件 | Sheet | 列 |
|---|---|---|---|
| 全量 | G1G3G6全量/Android_DPVR Frame-G系列集成_基本功能-202601123.xlsx | G00～G14 | A 编号、B 优先级、C/D/E 模块、F 标题、G 前提、H 步骤、I 预期、P 自动化编号 |
| 冒烟 | G1G3G6冒烟/DPVRFrame_冒烟测试用例.xlsx | G1_G3_G6 | A 编号、B 自动化编号、C 优先级、D/E/F 模块、G 标题、H 前提、I 步骤、J 预期 |

动手前先回读表头和目标 sheet，不要按“全量/冒烟”猜文件；冒烟还有 G7/G5/Nova，只改用户指的那一个 sheet。

## 流程

1. 定目标：文件、sheet、编号规则。新编号取该 sheet 同前缀最大号顺延，先查重；两份文档编号不通用，不要按编号同步内容。
2. 判重：冒烟先建覆盖图，把已有用例的入口和检查点列出来，再决定补什么。判重结果写进对照文档，交付时一起给。
3. 选主链：新模块不要只挑一两条，按用户能走通的主链选 P0。会议纪要的主链是 播放 → Generate → 转写语言 → 说话人分离 → 模板 → Transcript → Summary → 导出。
4. 写用例：文案照需求原文；步骤用 1.，预期用 1./1.1；一条用例一个检查点；前提写可判断的状态。
5. 草稿评审：先给未标色副本，附“新增/判重/没放”清单。
6. 合入：备份原表，用 Excel 原生写入，整行天蓝底 FF87CEEB；确认后再回写原文件。
7. 校验与归档：逐格 diff、行数、编号唯一、换行/行高、包结构；把新踩的坑写回本页。

## 判重规则（冒烟）

- 同入口同断言 = 重复，不放。
- 同一流程的细节分支（Cancel、返回、去导入、删除确认）= 不放。
- 同一弹窗的语言分支、机型差异、多设备组合、边界状态 = 不放。
- 新入口/新触发点，且冒烟完全没覆盖 = 可放一条，但只断言新检查点，不重复已有断言。
- 性能耗时、纯视觉尺寸 = 不放。
- 判定按“检查点”而不是标题相似度；标题不同也可能重复。

本轮例子：

- PAIR_099 只保留“不点 Add Device、首页自动扫描并出现卡片”，卡片细节归 PAIR_005、绑定归 PAIR_004。
- H-DM_125 是眼镜 ID 图新入口，与 H-DM_023 齿轮入口目的地相同，只留新入口。
- SS_073 与 SS_001 同模块但检查点不同（文案 vs 切换），保留。
- MJ_035 与 H-DM_017 都涉及播放，但一个验按钮状态、一个验能出声，保留。

## Excel 写入

不要用 openpyxl 直接覆盖原表：它会把单元格写成 inlineStr + 裸换行，Excel 打开时换行被吞成连排，还会重编码图片。用 Excel COM：

    $excel = New-Object -ComObject Excel.Application
    $excel.Visible = $false; $excel.DisplayAlerts = $false
    $wb = $excel.Workbooks.Open($path)
    $ws = $wb.Worksheets.Item($sheet)
    $last = $ws.Cells($ws.Rows.Count, 1).End(-4162).Row
    $ws.Rows($last).Copy(); $ws.Rows($last+1).PasteSpecial(-4122)  # 只贴格式
    $ws.Cells($r,1).Value2 = '编号'
    $range.Interior.Color = 15453831   # 87CEEB 的 BGR
    $range.WrapText = $true
    $ws.Rows($r).EntireRow.AutoFit()
    $wb.Save()

要点：

- 追加在表尾，避免 insert_rows 不动合并单元格/图片。
- 换行用 PowerShell 字符串里的 LF，Excel 会存成 sharedStrings 的 &#10;。
- 写入前查 WPS 单元格图片（cellimages.xml / DISPIMG）；Excel 2007 打开保存可能丢，需要回补。
- 覆盖前必须备份；文件被占用或权限拒绝时先确认锁文件，必要时用完全权限重跑一次。
- 参考脚本：references/append_rows_com.ps1（UTF-8 带 BOM，用 powershell -NoProfile -ExecutionPolicy Bypass -File 调用）。

## 校验

- 原表数据逐格 diff 为 0，只有新增行。
- 编号唯一；模块字段落在目标表已有分类上。
- 新增行有换行、行高不被截断、底色正确。
- 包结构/图片数量与合入前一致（zip 对比）。
- 全量改完跑 build_full_registry.py + --check；冒烟 registry 没有生成器，等脚本实现后再补。

## 本轮案例（2026-12-10）

- 冒烟 G1_G3_G6 表尾新增 13 条：5 条需求（PAIR_110、PAIR_099、H-DM_125、SS_073、SS_064）+ 8 条会议纪要主链（MJ_035/044/046/061/066/077/086/098）。
- 判重对照：G1G3G6冒烟/冒烟补充_判重对照_20261210.md。
- 备份：G1G3G6冒烟/backup/DPVRFrame_冒烟测试用例_合入前_20261210.xlsx。
