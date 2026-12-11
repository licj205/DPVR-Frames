---
name: dpvr-frames-bug-report
description: 执行完工作台/批次后，把真机失败整理成禅道 Bug 单（重现步骤、版本信息、实际结果、期望结果、发生概率、恢复方法、证据）。适用于用户说提 Bug、生成 Bug 单、按这个格式写、逐条分析失败用例，或要把 runs/<run_id> 里的 FAIL/BLOCKED 转成可粘贴的提 Bug 内容。
---

# 从执行证据到 Bug 单

Bug 单只写证据能证明的东西：截图看到什么、logcat 说了什么、步骤怎么走。`results.json` 的状态只是线索，不能直接当结论。写单的目标是让研发不看录屏也能照着复现。

## 什么时候用

- 一轮跑完，用户要“把失败的提成 Bug”。
- 用户贴了一张现成 Bug 单，说“照这个格式”。
- 复跑后要更新发生概率、恢复方法或证据。
- 用户说“一个一个分析”，即先看一条用例，再决定提不提、怎么提。

不适用：

| 情况 | 去处 |
|---|---|
| 环境/前置不满足（BLOCKED） | 记阻塞原因，找现场，不提产品 Bug |
| 用例脚本自己定位错、等待太短 | 先修用例，见 `dpvr-frames-cases` |
| 需求口径没定、文案对不上 | 找业务方确认，确认前不写单 |
| 只是想看这轮结果 | 用 `dpvr-frames-runner` 的报告/回填 |

## 取数

先跑事实汇总，不要凭记忆写单：

```powershell
# 整轮：列出需要分诊的 FAIL/ERROR/BLOCKED
.venv\Scripts\python.exe .dsh\skills\dpvr-frames-bug-report\scripts\collect.py runs\<run_id> --fail

# 单条：自动化编号或用例编号都行
.venv\Scripts\python.exe .dsh\skills\dpvr-frames-bug-report\scripts\collect.py runs\<run_id> DPVRFrames_1308
.venv\Scripts\python.exe .dsh\skills\dpvr-frames-bug-report\scripts\collect.py runs\<run_id> Cam_038

# 单条交互式执行目录（work/tmp/p1run/<用例编号>/）直接传目录
.venv\Scripts\python.exe .dsh\skills\dpvr-frames-bug-report\scripts\collect.py work\tmp\p1run\My_012
```

脚本只读，输出 run 元信息、用例状态/耗时/[detail]、证据文件、`steps.jsonl` 时间线、`pytest.log` 尾部、logcat 高频错误行。拿到后再自己看失败截图确认，别只信脚本摘要。

编号映射优先取该轮 `report.html`（记录的是运行当时的“用例编号 → 自动化编号”）；注册表后来重排过时，别用当前 registry 反查历史证据目录。映射不到再用 `--evidence runs\<run_id>\evidence\<编号>` 直接指定。

取证顺序：

1. `manifest.json`：`state`、`started/finished`、`app_version`、`phone`、`glasses_name`、`export`。`state` 不是 COMPLETED 时，结果可能不完整。
2. `results.json`（或未收尾轮次的 `results.sqlite`）：状态、detail、duration。
3. `evidence/<自动化编号>/`：`result.json`、`steps.jsonl`、`case-logcat.txt`、`pytest.log`、截图 + XML。
4. 失败现场截图：优先看最后一张和 detail 对应的一两张，确认不是弹窗、语言、加载态造成的假失败。
5. `case-logcat.txt`：找 App 自己的异常（包名 `com.dpvr.frames.android`）、ANR、协议收发帧、错误码；系统蓝牙/电池的噪声不算。
6. 用例原文：`input.xlsx` 或源表里该行的测试步骤/预期结果，用来填【前提条件】【期望结果】，不要自己写验收标准。

结果表与证据对不上时（会话崩溃重试、中断收尾、注册表在该轮后改过编号），先确认以哪个为准，再把结论写进单里，不要直接抄 DB 的 detail。

## 先分诊，再动笔

| 证据长这样 | 结论 | 动作 |
|---|---|---|
| call 阶段断言失败，截图/XML 与需求不符 | 产品 Bug | 写单 |
| App 崩溃、ANR、黑屏、无响应，logcat 有 FATAL/ANR 且属于本 App | 产品 Bug | 写单，附 trace |
| ERROR：setup 失败、Appium 会话崩溃、找不到元素、超时 | 多为测试/环境问题 | 先复跑；logcat 证明是 App 导致才写单 |
| BLOCKED：未登录、未绑定、能力未配置、设备离线 | 环境/前置 | 不提产品 Bug |
| 同一现象只有一次、复跑通过 | 待复现 | 不写“必现”，先记备注 |
| 现象对得上，但排除不了环境/时序因素 | 存疑 | 先 `review()` 记待复核，别硬提 |

判定要点：

- `ERROR` 不等于产品失败，`FAIL` 也不等于产品 Bug；都要回到截图和 logcat。
- Appium instrumentation 崩溃（`UiAutomator2 server ... crashed`）不是 App 崩溃，别写进 Bug 单。
- “元素找不到”先怀疑语言、分辨率、弹窗遮挡、页面还没加载完；XML 里看得见就不算界面缺失。
- 一次失败写“本轮 1/1”，复跑多次才写比例；不要用“必现”形容没复现过的现象。

## 版本信息从哪来

| 字段 | 来源 | 拿不到时 |
|---|---|---|
| 标题里的 App 版本 | `manifest.json` 的 `app_version`，去掉 `-debug` 后缀；或 `dumpsys package` 的 `versionName` | — |
| 固件版本（仅固件问题标题、或【相关版本信息】用） | App 设备信息页截图；logcat `glasses_firmware=`；或 `steps.jsonl` 的 `firmware-version` 事件 | 写“待补充（设备信息页）” |
| 眼镜设备标签 | 眼镜机身/包装标签，现场记录 | 写“待补充（机身标签）” |
| 眼镜 MAC | App 设备信息页；系统蓝牙已配对列表；logcat `glasses_sn=` / `QCSDKManager ... address=` | 写“待补充”，不要编地址 |
| 手机端 APP 版本 | `manifest.json` 的 `app_version`；versionCode 用 `adb shell dumpsys package com.dpvr.frames.android` | — |
| 软件版本 / wifi 软件版本 | App 设备信息页；logcat `OCUploadEvent ... glasses_firmware=` | 写“待补充” |
| 手机型号 / 系统版本 | logcat `OKHttp X-Phone-Model:`；或 `adb -s <serial> shell getprop ro.product.model` / `ro.build.version.release` | 用 `context.json` 的 phone serial 反查 |
| 发生时间 | `manifest.started` + `steps.jsonl` 时间戳（epoch 秒，转本地时间） | — |
| 发生概率 | `results.json`/`results.sqlite` 的同编号历史；本轮复跑次数 | 只写实际次数 |

采集命令（先看 App 埋点日志，比 UI 截图快；拿不到再走 adb）：

```powershell
Select-String -Path "runs\<run_id>\evidence\<编号>\case-logcat.txt" -Pattern "glasses_firmware=|glasses_sn=|X-Phone-Model"
adb -s <serial> shell getprop ro.product.model
adb -s <serial> shell getprop ro.build.version.release
adb -s <serial> shell dumpsys package com.dpvr.frames.android | Select-String "versionName|versionCode"
```

规则：任何拿不到的字段写“待补充（来源：…）”，不要拿样例里的值占位。

## 写单规则

- 一个 Bug 只写一个独立现象。同一现象的多个轮次/多条用例合并成一条，在步骤和证据里标轮次或用例编号。
- 标题：App 侧问题统一用 `【Android Frames-<App版本>】 现象 + 影响`，版本要去掉 `-debug` 后缀（实测安装 `1.0.4-debug`，标题写 `1.0.4`），例如 `【Android Frames-1.0.3】 录音时长选择120min,录完后导入分成了两段时长`。不要默认往标题里塞眼镜型号/固件版本；只有确认是眼镜固件/硬件侧问题、且研发要求带固件版本时，才在前面加 `【<型号>_<固件版本>】`。
- 正文用【】小节、纯文本；不要用 Markdown 表格、代码块、`**加粗**`，禅道会原样显示。
- 步骤写“做了什么 → 看到什么”，让没跑过的人能照着复现；不要把 pytest 堆栈、Appium 命令当步骤。
- 实际结果只写可核对的事实：数量、时间、错误码、协议帧、日志原文关键行。推断写在期望结果或备注里。
- 期望结果引用需求/用例原文，不自己发明验收标准。
- 恢复方法必填。只写实际做过的（重启 App、重连、重启眼镜、恢复出厂）；没验证就写“待验证”。
- 发生概率写清分母：本轮 N/N、累计 M 次中 K 次、什么条件下出现。
- 证据逐条写文件名 + 一句说明，文件名必须和附件目录里的实际文件一致。

## 模板

```text
【Android Frames-{App版本}】 {现象，含影响}

重现步骤
【相关版本信息】
眼镜设备标签：{…}
眼镜 MAC：{…}
手机端APP版本：{版本号（versionCode N）}
软件版本：{…}
wifi软件版本：{…}
手机型号：{…}
手机系统版本：{…}

【前提条件】
{登录状态、绑定状态、开关、素材、脚本轮次；一行一条}

【步骤】
1.{操作 → 观察}
2.{…}

【实际结果】
1.{可核对事实：数量、时间、错误码、日志原文}
2.{…}

【发生时间】
{YYYY-MM-DD HH:MM:SS} 起持续出现，直到{测试结束/当前}（{当天 HH:MM 开始，N 轮}）

【期望结果】
1.{需求/用例原文}
2.{…}

【发生概率】
{本轮 N/N；累计 M 次中 K 次；复现条件}

【恢复方法】
{重启 App / 重连 / 重启眼镜 / 无法恢复}（已验证 / 待验证）

【证据】
logcat：{文件名}（{说明}）
截图：{文件名}（{说明}）
元数据：{文件名}（{说明}）
```

历史样例见 `references/example.md`。那是别人的真实现场，只学结构，不要照抄版本号和数字。

## 证据与附件

- 每条 Bug 至少 1 张失败现场截图 + 1 段能解释原因的 logcat。缺哪样就在【证据】里写缺什么。
- 附件命名：`<HHMMSS>_<轮次或用例编号>_<现象简称>_<类型>.<ext>`，类型只用 `logcat`、`截图`、`录屏`、`meta`。HHMMSS 取截图/日志的时间。
  例：`234649_DPVRFrames_1308_导入卡死_logcat.txt`。
- logcat 只截错误窗口前后各 100～200 行，别把 6 MB 全贴进单里；原文件放附件。
- 截图从 `evidence/` 复制出来，不改原图；要标注就另存副本。
- 元数据优先放 `result.json`、`steps.jsonl` 的关键行，或整理成 `..._meta.json`，写清“最后状态”和停留时长。

复制命令：

```powershell
$out = "work\bugs\<run_id>"; $dst = "$out\attachments"
New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item "runs\<run_id>\evidence\DPVRFrames_1308\case-logcat.txt" "$dst\145220_DPVRFrames_1308_导入卡死_logcat.txt"
Copy-Item "runs\<run_id>\evidence\DPVRFrames_1308\018-app-media-removed.png" "$dst\145230_DPVRFrames_1308_导入卡死_截图.png"
```

## 输出

```text
work/bugs/<run_id>/
  BUG-01-<现象简称>.txt
  BUG-02-<现象简称>.txt
  attachments/
```

- 不要写进 `runs/`：那是证据目录，本机实测对当前账号只读（新建目录/文件都被拒绝），本仓 `.gitignore` 也已忽略 `runs/`。产物统一放 `work/bugs/`，同样不入库。
- 单条交互式执行（`work/tmp/p1run/<用例编号>/`）放 `work/bugs/<用例编号>/`，不要为了放单子伪造一轮 `runs/`。
- 纯文本 `.txt`，可以整段粘进禅道；同名已存在就递增编号，不覆盖。
- 一轮有多条独立 Bug 时按 `BUG-01`、`BUG-02` 分开，不要合并成一张大单。
- 写完在对话里回报：单号、标题、依据（哪张截图/哪段日志）、还缺哪些字段、是否建议复跑。

## 交付前检查

1. 标题是 `【Android Frames-<App版本>】`，版本与 `manifest.json` 一致且不带 `-debug`（`1.0.4-debug` → `1.0.4`）；正文【相关版本信息】保留完整 `versionName`；除固件问题外没有塞眼镜型号。
2. 步骤能照着复现，里面没有 pytest 调用栈、Appium 命令、内部元素名。
3. 实际结果里的每个数字、错误码、日志原文都能在证据里找到。
4. 期望结果能指到需求/用例原文。
5. 发生概率是实际次数，不是“必现”。
6. 恢复方法写的是做过的动作，没做过标“待验证”。
7. 【证据】里的文件名在 `attachments/` 里都存在。
8. 没有把 BLOCKED/环境问题写成产品 Bug，也没有把 Appium 崩溃写成 App 崩溃。

## 维护

- 改模板小节、附件命名、输出目录或分诊口径时，同步改 `references/example.md` 和 `scripts/collect.py`。
- 最后核对：2026-12-10。
