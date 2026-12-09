---
name: dpvr-frames-firmware
description: 修改或排查 G09 固件 OTA、升级/降级目标、OTA 后台任务、完成判定或 App 蒲公英构建时使用。包含两套版本号、任务激活、别名复用、超时与失败语义。
---

# 固件 OTA

固件更新是唯一默认要求眼镜 USB/ADB 的模块，也是现场成本最高、最容易“看起来在升级”却无法证明结果的模块。结论只认系统设置里的实际版本。

## 范围与文件

| 文件 | 职责 |
|---|---|
| `studio/firmware_ota.py` | **权威实现**：选目标、激活后台任务、手动/启动升级、完成判定、版本校验 |
| `G1G3G6全量/cases/test_full_g09_firmware.py` | G09 用例；导入的是 `studio.firmware_ota` |
| `studio/ota.py` | OTA 管理后台客户端（登录、只激活一个任务、设置强制） |
| `studio/ota_targets.py` | 从 `configs/ota_versions.ini` 解析 task_id / version |
| `configs/ota_versions.ini` | 型号 × 固件类型 × 方向 → task_id + 目标版本 |
| `studio/pgyer.py` | App（不是眼镜固件）的蒲公英下载与安装 |
| `studio/app_ota.py` | 管理后台 Apps 页的 App OTA 状态 |

**注意**：`G1G3G6全量/cases/_firmware_ota.py` 是一份历史复制件，当前没有被任何用例导入，且已与 `studio/firmware_ota.py` 漂移（缺少 `acknowledge` 和 `ota_stages` 记录）。改 G09 只改 `studio/firmware_ota.py`；不要改复制件，也不要误以为它影响全量。

## 两套固件版本号

Frame 的 G1/G3/G6 有两颗芯片，版本链完全不通用：

| 固件 | 配置键 | G1 当前目标（示例） |
|---|---|---|
| 蓝牙 | `bluetooth` | upgrade 2.00.05 / downgrade 2.00.04 |
| Wi-Fi | `wifi` | upgrade 1.00.29 / downgrade 1.00.28 |

G1 的 WiFi 目标 1.00.29 低于蓝牙 2.00.05，这是正常的两套体系，不是“版本降级”。不要把两个数字放一起比较，也不要跨固件类型读版本。

G5 / Flow Echo 使用 `bluetooth` + `isp`，G7/Flow Pro 使用另一套型号名；`_ota_task_ids` 会按型号选择固件类型。

## 目标配置

`configs/ota_versions.ini` 每个区段：

```ini
[glasses.DPVR G1.bluetooth.upgrade]
task_id=188
version=2.00.05
```

规则：

- `task_id` 必须是管理后台真实任务；`version` 是升级完成后系统设置里读到的实际版本，不是后台配置版本。
- `_ota_task_ids(model)` 要求该型号的四个方向任务都存在、唯一且 >0；缺一个直接 `TestBlocked`。
- 降级任务不能填后台任务的“配置版本”，要填实际目标版本。
- 换型号或换固件包时先更新 ini，再跑 `choose_target` 验证。

## 选目标

`choose_target(android, firmware)`：

1. 从系统设置读当前实际版本（Frame 走 Device Info 页的 Firmware Version / WiFi Software Version）。
2. 读该型号/固件类型的 upgrade 和 downgrade 目标。
3. 当前版本低于 upgrade → 升级；否则 → 降级。这样每次都会真的换一个版本，不会重复推同一版。
4. 版本无法解析或不在两个目标之间 → `TestBlocked`。

步骤 1 读不到版本时不要猜；先确认系统设置页、固件类型和型号。

## 升级流程

`manual_update(android, firmware, acknowledge=True)`：

1. 清理遗留的启动升级弹窗；
2. 选目标；
3. `ensure_system_bluetooth_pairing`：在手机系统蓝牙里精确配对该眼镜（OTA 前置）；
4. `prepare_target`：后台只激活本轮任务，并设置是否强制；
5. 打开 System Settings → Firmware Update → Update Now；
6. `wait_for_completion`：观察 download → transfer → update → 成功/失败；
7. 读升级后的实际版本，与目标比较；
8. `finally` 调 `clear_target`，撤下测试推送。

`startup_update` 用于启动弹窗场景（强制/可选）：先准备目标，非强制时还可能重置本地 `device_id` 或重装 App 来重新触发提示；结束后同样清理任务并重启 App。

强制/可选的区别只在前置和弹窗出现方式；最终结论仍然是实际版本。

## 完成判定

`FirmwareUpdatePage.wait_for_completion`：

- 阶段关键字：download / transfer / updating|installing；
- 成功弹窗：`tv_message` 文案 `Updated Complete` + 唯一 OK；
- `acknowledge=True` 会自动点 OK；
- 最终必须重新读实际版本，和 `expected` 比较；不相等即失败；
- 超时会截图 `firmware-update-timeout`，并尽量读当前版本后报错；
- 过程记录写到 `android.context['ota_stages']` / `ota_outcome`，供阶段级用例断言。

**不要只用进度条或“下载完成”判通过。** 升级失败后版本可能不变，也可能回滚，只有实际版本能证明结果。

## G09 用例与别名

- 注册表 85 行：71 行有实现（28 条真正执行、43 条结果别名），其余未实现或按业务跳过。
- 方案 A：每组只真刷一次，共两次。分组以用例表 C 列（蓝牙固件OTA / WIFI固件OTA）为准，不能跨组复用。

- 真正刷机的只有两条主用例：
  - `F-OTA_002`：蓝牙组主用例（一次完整升级：阶段 + 完成弹窗 + 点 OK 后离开更新页）；
  - `F-OTA_088`：WIFI 组主用例（下载 → 连接眼镜热点 → 传输 → 更新 → 完成弹窗）。
- `ALIAS_OVERRIDES`：蓝牙组 011/026/037/040/041/052 指向 002；WIFI 组 096/110/118/119/123 指向 088。
- `NO_ALIAS` 把 088 排除在「同标题自动别名」之外，否则它会被同标题的 002 吞掉，WiFi 一次都不会真刷。
- 别名用例执行时复制主用例的结果；主用例本轮没跑时复制到的就是 NOT_RUN（查不到主用例行才记 BLOCKED）。
- 新增 G09 用例时先看生成器是否会自动 alias；如果希望它真跑，必须避开 `ALIAS_SHEETS`/标题重复规则，或显式加白名单（`NO_ALIAS`）。

每条真刷约 10~30 分钟；注册表超时 2400 秒。不要并发跑多条 OTA，也不要在一轮里排两次同固件升级。

## App 升级与蒲公英

这里的“App OTA”与固件 OTA 是两条线：

- `studio/pgyer.py` 从蒲公英公开页解析构建、下载 APK、ADB 安装；执行层每轮强制重装并核对 `versionName`。
- `studio/app_ota.py` / `studio/ota.py` 操作管理后台；`configs/ota_private.json` 提供 base_url、email、password、ota_path。
- App 版本号必须带 `-debug` 才能进入执行；release 只在注册表 `app_variant=release` 的用例临时切换。

不要把 App 版本当成固件版本，也不要用蒲公英的版本号去校验固件。

## 现场前置

| 条件 | 不满足时 |
|---|---|
| 眼镜 USB/ADB 已连接 | **Frame 不需要**：G09 走「OTA 后台上下线版本 + 手机 App 驱动升级」，`studio/firmware_ota.py` 不读 `context['glasses']`。眼镜 ADB 只有 Nova 线（`nova_ota.py`/`nova_wifi.py` 控热点）才要；2026-12-08 已从注册表生成规则里去掉整表标记 |
| 手机系统蓝牙已配对目标眼镜 | `ensure_system_bluetooth_pairing` 会尝试配对；失败 BLOCKED/异常 |
| OTA 后台可访问、凭据有效 | `OtaClient` 报错；按外部前置处理，不要判产品失败 |
| 该型号四向 task_id/version 有效 | `TestBlocked`，写明缺哪个方向 |
| 有可升级/降级空间 | `choose_target` 选另一方向；无法映射则 BLOCKED |

## 刷写收尾（2026-12-08 实测）

用例判 PASS 只代表「读完实际版本、与目标一致」，**固件写入可能还在后台继续**：

- 12-08 一轮里 `F-OTA_002` 20:33 就 PASS 了，但 20:36:40 logcat 仍有 `QC Wi-Fi OTA otaProgress` / `download=100, nor=55→56` / `UpdateGOTAFragment`——nor 部分还在写；
- 20:37:00 APP 的 ActivityRecord 被一次性全部销毁，前台只剩系统设置页；
- 紧接着 G10 的 My_013/030/031 三条都在 `ensure_foreground()` 等 50 秒起不来，连续 3 条 setup 失败触发了本轮熔断，G11~G14 全没跑。

结论与做法：

- **G09 不要和其他模块拼在同一轮连着跑**：单独跑，或放到批次最后；刷完后至少留几分钟让眼镜重启、APP 回连首页再跑别的模块。
- 刷完先确认：APP 首页显示目标眼镜 + 电量可读、系统蓝牙 Bonded devices 有该眼镜，再继续。
- 看到 `ensure_foreground` 超时、前台停在系统设置页时，先 `am start -n <包/launcher>` 显式拉起（stopped 状态下 monkey 无效），不要反复重试 monkey。

## 失败语义

- 没有可用固件包、任务配置缺失、后台不可达 → BLOCKED 或 ERROR，不是 FAIL。
- 升级过程失败但版本不变 → 产品/环境失败，保留 `firmware-update-timeout` 或失败页截图。
- 升级后版本低于目标 → FAIL，附 before/expected/actual。
- 清理任务失败不能掩盖升级结论；`clear_target` 会收集错误，但必须以实际版本为主。

## 排查顺序

1. 看 `steps.jsonl` 的 `ota-target` / `firmware-version` / `firmware-result`。
2. 看 `configs/ota_versions.ini` 对应区段和后台任务是否真实存在。
3. 看系统设置 Device Info 的实际版本，确认读的是蓝牙还是 WiFi 行。
4. 看手机系统蓝牙 Bonded devices 是否有目标眼镜。
5. 看完成弹窗与最终版本；不要停在“进度到 100%”。

## 维护

- 改 OTA 流程、完成判定、任务激活或配置格式时，同步更新本页。
- 改 `studio/firmware_ota.py` 后检查 `_firmware_ota.py` 是否仍无人引用；不要恢复成两份实现。
- 最后核对：2026-12-05（方案 A 改为 002/088 两条主用例）。
