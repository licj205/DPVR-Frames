---
name: dpvr-frames-runner
description: 启动工作台、批量执行、查看证据与报告、回填 Excel 或排查执行失败时使用。覆盖 runner 流水线、run 目录产物、批次脚本、日志规范和常见启动错误。
---

# 执行、证据与报告

执行入口有两类：工作台（正常交付）和本机批次脚本（夜间/大批量/复跑）。两者共用 `studio/runner.py` 的用例计划、前置、状态与回填逻辑；区别在调度和证据目录。

## 工作台

```powershell
.\run_workbench.cmd
```

启动 `launch.py` → `studio/ui.py` 的 Tk 窗口。典型流程：

1. 选 Excel 用例表，读取 Sheet 与用例。
2. 选产品/型号、手机、眼镜（仅蓝牙时眼镜可留空，但 G09 等需要眼镜 ADB 的用例会 BLOCKED）。
3. 填眼镜蓝牙完整名称（如 `DPVR G1_7BAF`）和 debug 版本号。
4. 勾选 Sheet、优先级，必要时给每个 Sheet 指定不同设备。
5. 开始执行；结果写入 `runs/<run_id>/`，结束后可打开报告或另存结果表。

工作台状态保存在 `configs/workbench_state.json`（已忽略，不提交）。

## 执行流水线（`runner._execute`）

1. 重新解析产品/型号配置，校验 Excel 哈希；执行期间 Excel 变化会拒绝本轮。
2. 按 Sheet 原始顺序展开用例计划，按注册表 `execution_order` 排序。
3. 校验必须提供 `-debug` 版本号；从蒲公英定位并下载 APK。
4. 卸载旧包前，尽量逐台解绑已绑定眼镜（`unbind_before_reinstall`）。
5. 安装并核对手机实际 `versionName`；不一致直接报错。
6. 预检手机/眼镜在线、包已安装；创建 `runs/<run_id>/`，复制 `input.xlsx` 快照。
7. 逐条：判断别名/未实现/设备/能力/型号/实体动作 → 必要时切换 debug/release 包 → 启动 Appium → 每条用例独立子进程执行 → 写 result.json → FAIL/ERROR 追加手机截图和 logcat。
8. 汇总 `results.sqlite` → `results.json`/`summary.json` → `report.html` → `results.xlsx` → `manifest.json`。

每次执行都会强制重装 APP，这是为了隔离版本和账号状态；不要为了省时间跳过。只有注册表 `app_variant=release` 的用例会临时装 release 包，跑完后续 case 会切回 debug。

`run` 目录互斥：`runs/.execution.lock` 被占用时，第二个工作台/媒资批次会提示“已有测试正在执行”。

## 长跑与现场恢复（2026-12-09 调整）

一条用例留下的脏现场不该让整轮后面的用例都跑不了。runner 现在这样处理：

- 子进程在 setup（fixture 前置）阶段失败时，result.json 带 `setup_failed: true`；
- 每条用例开始前先等上一条彻底收尾：`wait_device_settled` 会亮屏并等前台窗口连续两次采样不变（最多 20 秒），等待时间不计入本条用例时长；不稳定只记日志，不阻塞用例。
- **任何一条 setup 失败都不停轮**：先确认 Appium 还在，再恢复现场（回桌面 → 唤醒 → force-stop → 用 `am start -n <launcher 组件>` 显式拉起，见 `studio/runner.recover_scene`），然后继续跑下一条；连续失败按 5s×N（最多 30s）拉长等待，避免在坏现场上打转。
- 每轮开始会对本轮选中的手机自动设置**屏幕常亮**（`settings put system screen_off_timeout 2147483647`）、**插电不休眠**（`stay_on_while_plugged_in=7`）、把 APP 加入 **Doze 白名单**（`cmd deviceidle whitelist +包名`），并唤醒/解锁一次；跑完在 `finally` 里还原原值。换同事的手机也不用手动设。
- 只有两种情况会停：使用者主动停止，或手机/眼镜从 ADB 上消失（`所选设备断开`）；停轮时把本轮“计划内但没跑到”的行标成 `BLOCKED` 并写明原因。

关于 `ensure_foreground` 超时（12-08 一轮 G10 连挂 3 条）：

- 现场常见是上一条用例停在**系统设置页**（电池优化、蓝牙设置等），APP 任务已被清空；
- 这种状态（stopped）下 `monkey -p ... LAUNCHER` **拉不起 APP**，真机确认只有 `am start -n <包/Activity>` 有效；`ensure_foreground` 已内置这条兜底，排查时不要再反复 monkey；
- **G09 固件用例刷完不要立刻接其他模块**：用例判 PASS 只代表版本校验通过，后台 nor 区可能还在写，眼镜重启会把 APP 界面清掉（详见 `dpvr-frames-firmware` 的“刷写收尾”）。

## run 目录产物

| 文件/目录 | 内容 |
|---|---|
| `input.xlsx` | 本轮输入快照，回填依据 |
| `manifest.json` | 状态、设备、选中模块、导出结果、错误 |
| `context.json` | 本轮完整上下文（设备、型号、配置、版本） |
| `results.sqlite` | 执行中的实时结果表 |
| `results.json` | 逐条结果（sheet/id/status/detail/duration） |
| `summary.json` | 按 Sheet 的状态计数 |
| `report.html` | 自包含 HTML 报告 |
| `results.xlsx` | 回填“实际结果/备注”的结果表 |
| `evidence/<自动化编号>/` | 每条用例的证据 |

证据目录常见内容：

| 文件 | 说明 |
|---|---|
| `001-<label>.png` / `.xml` | 每个 `android.log` 步骤的截图与页面树 |
| `steps.jsonl` | 步骤事件、时间、证据文件名 |
| `pytest.log` | 该用例子进程完整输出 |
| `result.json` | 子进程返回的 `{status, detail}` |
| `session.json` | Appium 会话地址与 id，超时可清理 |
| `case-logcat.txt` | 该用例结束时的整段 logcat（保留上下文） |
| `phone.png` / `phone-logcat.txt` | FAIL/ERROR 时额外由 ADB 抓取 |

批量脚本 `work/tmp/batch.py` 的证据在 `work/tmp/batch/<批次>/evidence/NNN-<node>/`，同时有 `NNN.log`、`case-result.json`、`case-logcat.txt` 和批次 `status.json`。合并后才会复制到 `runs/<run_id>/evidence/`。

## 单条交互式执行（P1 逐条过用例）

逐条跑、逐条看结果的场景用 `work/tmp/run_one.py <用例编号>`：只跑一条，日志和截图落在 `work/tmp/p1run/<编号>/`（`pytest.log` + `evidence/NNN-*.png|.xml`），结果写 `result.json`。

**每条 PASS 之后必须回填「自动化编号」**（业务方要求，不用等提醒）：

```powershell
.venv\Scripts\python.exe work\tmp\fill_auto_id.py <用例编号>
```

不带参数时扫 `work/tmp/p1run/*/result.json` 里所有 PASS 的用例。只写「自动化编号」列，值取注册表 `automation_id`，已同值就跳过；不动实际结果/备注/正文。

## 结果与报告

- `PASS/FAIL/ERROR/BLOCKED/SKIPPED/NOT_IMPLEMENTED/NOT_APPLICABLE/NOT_RUN/INTERRUPTED` 的含义见 `dpvr-frames-cases`。
- `report.html` 的“待处理”包含 BLOCKED/SKIPPED/INTERRUPTED/NOT_RUN/RUNNING，不要把这些算成失败，也不要算成通过。
- Excel 回填：PASS→Passed，FAIL→Failed，ERROR→Error，BLOCKED→Block；FAIL/ERROR 的 detail 以 `Failed：`/`执行异常：` 追加到该 Sheet 最右“备注”列，BLOCKED 以 `阻塞：` 追加，未执行（NOT_RUN）的行不改动原值。
- “仅 P0/P1”按注册表的 `effective_priority`（模块内重排后的值）过滤，不按表格原始优先级；G05 这类没有原始 P0 的模块正是靠它被选中。
- `results.xlsx` 是**新文件**，不会覆盖模板或旧轮次；目标已存在会报错。要保留每轮结果，用新的 run_id。
- `manifest.json` 的 `export` 为 `SUCCESS/ERROR/SKIPPED`，导错不影响已产生的 results，但交付前必须核对。
- 要把 FAIL 提成禅道 Bug 单时，用 `dpvr-frames-bug-report`：先按 `evidence/<自动化编号>/` 的截图、`steps.jsonl`、`case-logcat.txt` 分诊（ERROR/BLOCKED 不等于产品 Bug），再按单子格式取证写单。

## 本机批次脚本

这些脚本在 `work/tmp/`，已被 git 忽略，属于现场工具而非产品代码：

```powershell
# 顺序跑一组 pytest node；每条独立进程、独立证据、按 registry 超时
.venv\Scripts\python.exe work\tmp\batch.py <批次名> work\tmp\nodes_xxx.json 600

# 合并 work/tmp/batch/*/status.json；任一次 PASS 即 PASS，否则取最近一次结论
.venv\Scripts\python.exe work\tmp\merge_all.py <run_id>

# 给用例表补“自动化编号”列，只回填真机 passed 的条目
.venv\Scripts\python.exe work\tmp\fill_auto_id.py
```

`batch.py` 的行为：

- 批次开始前跑一次 `reset_device.py`，整批只清一次 logcat；
- 每条用例写 `DPVR_AUTOTEST` 起止标记，用例间不切断日志；
- 每条结束后导出最近 3 万行 logcat，超时被杀也会兜底导出；
- 读取 `G1G3G6全量/cases/registry.json` 的 `timeout_seconds`，未登记的用命令行默认值。

`merge_all.py` 依赖 `work/tmp/ctx.json`，并会把证据复制到新 run 目录、生成报告和结果表。它按日志文本分类：`rc=-9`→ERROR，出现 `TestBlocked`→BLOCKED，尾部 `skipped`→BLOCKED，尾部 `passed`→PASS。分类是文本近似，交付前要抽查证据。

## 常见执行问题

| 现象 | 先查 | 处理 |
|---|---|---|
| 未找到 adb | `configs/environment.json`、`ANDROID_HOME`、`.tools/android-sdk` | 跑 `setup_environment.cmd`，或填 SDK 根目录 |
| Appium 缺少 Android SDK | `runs/appium-service.log` | `service.restart_stale_sdk` 或重跑环境脚本 |
| Appium Settings 未运行 | 手机权限、小米自启动 | 代码会自动授权重启一次；仍失败查权限 |
| 设备 offline/未授权 | `adb devices -l` | 重新插线/授权，确认 serial 与工作台一致 |
| 搜索不到眼镜 | 系统蓝牙 Bonded devices、眼镜电量/配对态 | 重新配对（`PAIR_062`），再复跑阻塞用例 |
| 所有用例 NOT_IMPLEMENTED | registry 的 node 与 HANDLERS | 跑 `tools/build_full_registry.py --check` |
| 大量“需要眼镜 USB/ADB” | 工作台眼镜设备是否为空 | 选择眼镜 ADB，或接受 G09 阻塞 |
| Excel 已发生变化 | 执行中是否另存/编辑了表 | 重新读取并选择模块 |
| 已有测试正在执行 | `runs/.execution.lock` | 结束另一个工作台/批次，勿强删锁文件 |
| 本轮结束但“Excel 导出失败：第一版支持 .xlsx 文件” | `manifest.json` 的 `export_error` | 2026-12-08 之前的老 bug：G09 别名分支把 `source`（工作簿路径）覆盖成用例编号；已改名 `alias_id` 修复。历史轮次可用 `export(input.xlsx, results.xlsx, mapping, results.json)` 补生成 |
| 安装后版本不符 | 蒲公英构建、版本号是否带 `-debug` | 核对构建与手机 `versionName` |

## 交付前检查

1. `manifest.json` 的 `state` 是 COMPLETED，`export` 是 SUCCESS。
2. `results.json` 的条数与本轮目标一致；BLOCKED 都有具体原因，不是空字符串。
3. 抽查 PASS 的证据目录有截图/XML；FAIL/ERROR 有 `pytest.log` 和失败现场。
4. 报告中的“待处理”没有被口头算成通过。
5. 回填表只改了“实际结果/备注/自动化编号”，没有动用例正文。

## 维护

- 改 runner 的安装、锁、目录、状态或回填逻辑时更新本页。
- 最后核对：2026-12-03。
