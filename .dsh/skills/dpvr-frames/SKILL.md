---
name: dpvr-frames
description: DPVR Frame（G1/G3/G6）App 自动化测试仓的总览与导航。开始本仓任何任务前先读，确认目录职责、两套用例、执行入口、现状边界和权威信息源，再按模块加载对应 skill。
---

# DPVR Frame 自动化总览

本仓是 DPVR Frame 眼镜配套 Android App（包名 `com.dpvr.frames.android`）的真机 UI 自动化工程：pytest 组织用例，Appium UiAutomator2 驱动手机，眼镜通过蓝牙（部分场景加 USB/ADB）参与，结果回填 Excel 用例表。所有结论必须来自真机执行；环境或前提不满足时记 BLOCKED，不得写成 PASS。

## 开始任务前先确认

1. 读 `cases/registry.json` 和对应产品注册表，确认用例属于冒烟还是全量、是否已实现、是否被跳过。
2. 读 `G1G3G6全量/全量用例_P0_进度与问题.md` 的最后几节，确认业务方最新的范围调整、已知阻塞和页面口径。
3. 按下方“模块导航”加载对应 skill；不要只凭本页摘要改代码。
4. 改文件前先看 `git status`，区分已提交基线、未提交改动、本机私有配置（`configs/*_private.json` 等，已被 git 忽略）。

## 当前基线（2026-12-03，变更后请更新）

| 项 | 值 |
|---|---|
| 手机 | SM_S921U / RFCX916QS9M（Samsung，Android 14） |
| 眼镜 | DPVR G1_7BAF，现场通常只有一台 G1 |
| App | 1.0.3-debug，蒲公英构建 |
| Appium | 3.3.0，UiAutomator2 |
| Python | 仓内 `.venv`，依赖见 `requirements.txt`（pytest 9.1.1、Appium-Python-Client 5.3.1、Pillow、pytesseract） |

这些是上一轮实测环境，不是永久配置。换机、换包、换眼镜后先重新采集型号、系统版本、Appium 版本和真实 UI 树，再改用例。

## 目录职责

| 路径 | 职责 | 备注 |
|---|---|---|
| `launch.py` | 工作台入口（Tk GUI） | `--case-worker` 是用例子进程入口 |
| `G1G3G6全量/` | G1/G3/G6 全量产品线 | 用例表、历史备份、P0/P1 清单、进度文档；`cases/` 是全量用例代码与注册表 |
| `G1G3G6冒烟/` | G1/G3/G6 冒烟产品线 | 冒烟用例表；`cases/` 是冒烟用例代码与注册表 |
| `压测/` | 压测脚本 | Reboot App 回连 |
| `G4全量/`、`G4冒烟/` | G4 材料 | 占位，尚未开展 |
| `_归档/` | 历史调试残留 | UI 转储、临时脚本，不再使用 |
| `studio/` | 框架与页面对象 | 设备、Appium、runner、workbook、report、各业务 Page |
| `G1G3G6冒烟/cases/` | 冒烟套件 | 自动化编号 `DPVRFrames_0001~0099` |
| `G1G3G6全量/cases/` | 全量套件 | 自动化编号从 `DPVRFrames_1001` 起 |
| `cases/registry.json` | 产品 → 注册表清单 | Frame 挂 `G1G3G6冒烟/cases` 与 `G1G3G6全量/cases` |
| `conftest.py`、`pytest.ini` | 共用 fixture、固定 rootdir | 两套用例都从根目录加载 |
| `configs/catalog.json` | 产品/型号/元素/配对参数/弹窗规则 | 元素定位的单一来源 |
| `configs/environment.json` | Android SDK、Java、蒲公英页面 | 本机可改，已跟踪 |
| `configs/*_private.json` | 账号、邮箱、OTA 后台凭据 | 已忽略，禁止提交 |
| `tools/build_full_registry.py` | 由用例表和 HANDLERS 生成全量注册表 | 不要手写 registry |
| `runs/` | 每轮执行产物 | 已忽略；`runs/appium-service.log` 是服务日志 |
| `work/tmp/` | 本机批次脚本、节点清单、批次证据 | 已忽略，不是产品代码 |
| `vendor/` | 离线 pytest 依赖 | 已忽略，由 requirements 安装 |
| `G1G3G6全量/Android_DPVR Frame-G系列集成_基本功能-202601123.xlsx` | 全量用例源表 | 结果回填目标 |
| `G1G3G6冒烟/DPVRFrame_冒烟测试用例.xlsx` | 冒烟用例表 | 报告模板 |
| `studio/layout.py` | 用例表路径常量 | 换表/挪目录只改这里 |

## 两套用例必须隔离

| 维度 | 冒烟 `G1G3G6冒烟/cases/` | 全量 `G1G3G6全量/cases/` |
|---|---|---|
| 模块命名 | `test_*.py` | `test_full_g<NN>_*.py` |
| 注册表 | `G1G3G6冒烟/cases/registry.json` | `G1G3G6全量/cases/registry.json` |
| 工作表 | `G1_G3_G6` | `G00_基础项` … `G14_会议纪要` |
| 编号 | `DPVRFrames_0001~0099` | `DPVRFrames_1001` 起 |

两套用例目录不同，`pytest.ini` 固定 rootdir 后由根 `conftest.py` 统一提供 fixture。全量模块仍保持 `test_full_g<NN>_` 前缀，避免同一进程里收集两套时同名模块冲突。注册表以 `(sheet, id)` 为键，两个套件的 Sheet 名不重叠，正常不会串用例。

## 常用入口

```powershell
# 首次或换机：检查/安装环境（-CheckOnly 只检查）
.\setup_environment.cmd -CheckOnly

# 工作台（选表、选模块、选设备、执行、回填）
.\run_workbench.cmd

# 录制与媒资导入工具（独立窗口）
.\run_media_batch.cmd

# 单条用例（先确认 node 与上下文；工作台执行会自动准备 context）
.venv\Scripts\python.exe -m pytest "G1G3G6全量/cases/test_full_g07_capture.py::test_case[Cam_038]" -q

# 全量注册表与代码一致性校验（改 HANDLERS 后必做）
.venv\Scripts\python.exe tools\build_full_registry.py --check
```

直接 pytest 前必须设置 `GLASSES_RUN_CONTEXT`（指向 `context.json`）和 `GLASSES_EVIDENCE_DIR`，否则 `context` fixture 取不到运行上下文。日常优先用工作台，或用 `work/tmp/run.cmd`（本机脚本，已忽略）。

## 权威信息源与冲突处理

1. **真机与执行产物**：`runs/<run_id>/results.json`、`evidence/`、截图、XML、logcat 是“实际发生了什么”的唯一证据。
2. **用例范围与期望**：全量以 Excel 工作表和 `G1G3G6全量/cases/registry.json` 为准；冒烟以 `G1G3G6冒烟/cases/registry.json` 为准。
3. **业务口径**：`G1G3G6全量/全量用例_P0_进度与问题.md` 中“业务方确认”的条目（G14 规则、跳过范围、页面真实结构）。
4. **实现行为**：`studio/` 代码与最近一次真机验证。
5. **推测、旧报告、口头描述**：只能作为线索，不能作为结论。

代码行为与业务口径冲突时，不要静默改口径或改用例迁就实现；记录冲突、保留证据，交回确认。

## 模块导航

| 任务范围 | 加载 skill |
|---|---|
| G00 登录/注册/找回/注销、邮箱验证码、首次安装 | `dpvr-frames-account` |
| G01 配对、G02 使用引导、G03 首页/多设备管理 | `dpvr-frames-pairing` |
| G04 媒资导入、G05 空间/相册、G07 拍摄设置、录制批次工具 | `dpvr-frames-media` |
| G06 AI 对话与设置、G08 系统设置、G10 我的/权限/反馈 | `dpvr-frames-settings` |
| G09 固件 OTA、App 升级/蒲公英、OTA 后台任务 | `dpvr-frames-firmware` |
| G14 会议纪要/录音机 | `dpvr-frames-meeting` |
| G11 应用授权、G12 APP 保活、G13 AI 模型（已跳过） | `dpvr-frames-deferred` |
| 新增/修改用例、注册表、工作簿编号与结果列 | `dpvr-frames-cases` |
| 全量/冒烟 Excel 用例的编写、判重与标色合入 | `dpvr-frames-excel-cases` |
| 跑工作台、批量执行、证据、报告、回填 | `dpvr-frames-runner` |
| 把失败证据写成禅道 Bug 单（提 Bug、逐条分析） | `dpvr-frames-bug-report` |
| ADB、Appium 会话、弹窗、权限、语言、服务启动 | `dpvr-frames-device` |

G11 应用授权、G12 APP 保活、G13 AI 模型已按业务方要求整块跳过（原因写在各用例的 `skip_reason`）。要查看现状或恢复这些模块，读 `dpvr-frames-deferred`；恢复前先确认范围和设备/语音前置。

## 结果语义（简版）

| 状态 | 含义 |
|---|---|
| PASS | 真机执行且断言通过 |
| FAIL | 用例断言失败（call 阶段） |
| ERROR | setup/收集/会话/超时等执行异常，不等于产品失败 |
| BLOCKED | 环境或前提不满足（`TestBlocked` + `guard`），不得当 PASS |
| SKIPPED | pytest 主动跳过，非阻塞 |
| NOT_IMPLEMENTED | 注册表占位，未实现 |
| NOT_APPLICABLE | 型号或能力不适用 |

详细判定、回填映射和证据要求见 `dpvr-frames-cases` 与 `dpvr-frames-runner`。

## 工作规则

- 不伪造、不改写执行结果；没有真机证据就不写“通过”。
- 不回填未真机跑通的自动化编号；不覆盖已有轮次的结果文件。
- 私有凭据只留在 `configs/*_private.json` 或环境变量，不写进 skill、日志、提交。
- 生成物（registry、results.xlsx、report）用脚本生成；不手改 `G1G3G6全量/cases/registry.json`。
- 现场只有一台 G1 时，G3/G6 和多设备用例按 BLOCKED 记录；不要用 G1 冒充其他型号。
- 每条新发现先写进对应模块 skill 的“已知问题/口径”，再改代码；不要让知识只留在会话里。

## 维护

- 每轮真机批次后更新本页“当前基线”和模块 skill 的“最后核对”。
- 新增 G 模块或新的跨模块能力时，同时更新本页导航。
- 本页只放跨模块事实；模块细节放各自 skill，避免两处漂移。
