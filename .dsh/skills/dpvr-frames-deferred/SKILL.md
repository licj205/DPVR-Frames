---
name: dpvr-frames-deferred
description: 查看或恢复 G11 应用授权、G12 APP 保活、G13 AI 模型这三个已跳过模块时使用。记录跳过原因、现有代码状态、恢复步骤和必须重新确认的范围。
---

# 已跳过的模块（G11/G12/G13）

这三个模块当前**不在执行范围内**。它们不是“没写”，而是业务方明确暂不做/本版不做；恢复前必须先确认范围，不要把旧注册表里的行当成待办清单。

## 当前状态

| 模块 | 工作表 | 行数 | 代码 | 注册表 |
|---|---|---:|---|---|
| G11 应用授权 | `G11_应用授权` | 39 | 无 `test_full_g11_*.py` | 全部 `unimplemented` + `skip_reason` |
| G12 APP 保活 | `G12_APP保活(仅Android)` | 49 | 有 `G1G3G6全量/cases/test_full_g12_keepalive.py`，但整块被 `EXCLUDED_SHEETS` 排除 | 全部 `unimplemented` + `skip_reason` |
| G13 AI 模型 | `G13_AI模型（基础流程冒烟）` | 26 | 无 `test_full_g13_*.py` | 全部 `unimplemented` + `skip_reason` |

跳过原因写在 `tools/build_full_registry.py`：

- `G11_应用授权`：`按业务方要求暂不做（后续再排）`
- `G12_APP保活(仅Android)`：`按业务方要求跳过：本版不做`
- `G13_AI模型（基础流程冒烟）`：`按业务方要求跳过：本版不做`

runner 看到 `unimplemented: true` 会直接记 NOT_IMPLEMENTED，不会执行；即使模块被勾选，也不会真的跑。

## G12 的现状

`G1G3G6全量/cases/test_full_g12_keepalive.py` 已有 16 个测试函数，覆盖：

- APP 切后台/锁屏后进程存活；
- BLE 连接保持（`dumpsys bluetooth_manager` 的 Connected + AudioSink/Handsfree 标记）；
- 语音唤醒类（需要眼镜侧发声，按 BLOCKED）。

它用：

- `G12_WAIT_MINUTES` 环境变量控制等待，默认 30 分钟；冒烟自检可临时缩短，正式跑必须 30。
- `go_background` 按 HOME，`lock_screen` 按电源键，`unlock_screen` 解锁。

但生成器的 `EXCLUDED_SHEETS` 把整个 Sheet 设为未实现，所以**这些函数目前不会被注册或执行**。不要因为文件存在就以为 G12 已经覆盖。

## 恢复一个模块的步骤

1. **确认范围**：业务方是否真的要做；做哪些行、什么优先级、是否需要独立设备/夜间窗口。G12 每条 30 分钟，不能和普通用例抢同一台手机。
2. **确认前置**：G11 需要权限撤销/系统弹窗能力（可复用 G10 的 `pm revoke/grant`）；G12 需要独立设备和 30 分钟窗口；G13 需要唤醒词/语音注入通道，脚本目前无法让眼镜发声。
3. **补代码**：按 `dpvr-frames-cases` 的模块结构建 `test_full_g<NN>_*.py`，实现 `HANDLERS`，用 `guard` 包住可恢复阻塞。
4. **改生成器**：从 `EXCLUDED_SHEETS` 移除该 Sheet（以及对应的逐条 `EXCLUDED` 项），必要时补 `TIMEOUT_BY_SHEET`、`GLASSES_ADB_BY_SHEET`、`requires` 能力。
5. **重建注册表**：跑 `tools/build_full_registry.py` 和 `--check`，确认这些行从 unimplemented 变为 implemented，且 node 指向真实文件。
6. **先跑一条**：用工作台或批次器跑最小用例，确认真机前置和证据；不要直接整批 30 分钟。
7. **更新本 skill 和总览**：把状态从“已跳过”改为“已恢复”，写清当前覆盖和限制。

## 不要做的事

- 不要只删掉 `skip_reason` 或手改 registry 来“恢复”模块；必须同时有实现文件和生成器改动。
- 不要把 G11/G12/G13 的行直接指向别的模块用例来凑数；编号、Sheet、证据必须对得上。
- 不要用缩短 `G12_WAIT_MINUTES` 的结果当正式保活结论；缩短只用于自检。
- 不要把 G13 的“语音唤醒/语音指令”写成 PASS；没有注入通道就是 BLOCKED。
- 不要在未确认范围前恢复整块模块，尤其是 G11 会改系统权限、G12 会占用设备 30 分钟。

## 维护

- 业务方恢复或再次调整范围时更新本页和 `dpvr-frames` 的模块导航。
- 最后核对：2026-12-03。
