# DPVR Frames 自动化测试

DPVR Frame（G1 / G3 / G6）手机 App 的自动化测试仓：**pytest + Appium（UiAutomator2）**，真机驱动。

仓里同时维护两套用例，**目录、注册表、编号段都分开**，互不干扰。

## 两套套件

| | 冒烟套件 | 全量套件 |
|---|---|---|
| 用例目录 | `cases/frame/` | `cases/frame_full/` |
| 注册表 | `cases/registry.json` | `cases/frame_full/registry.json` |
| 工作簿编号段 | `DPVRFrames_0001` ~ `0099` | `DPVRFrames_1001` 起 |
| 覆盖范围 | 首页 / 配对 / 引导 / 导入 / 相册 等主流程 | G00 ~ G14 全模块的 P0 用例 |
| 注册表来源 | 手工维护 | `tools/build_full_registry.py` 由工作簿生成（不要手改） |

全量套件按模块拆文件，一一对应工作簿的 sheet：

```
cases/frame_full/
  test_full_g00_basic.py      G00 基础
  test_full_g01_pair.py       G01 配对
  test_full_g02_guide.py      G02 使用引导
  test_full_g03_home.py       G03 首页 / 多设备管理
  test_full_g04_import.py     G04 媒资导入
  test_full_g05_space.py      G05 空间 / 相册
  test_full_g06_ai.py         G06 AI 对话与设置
  test_full_g07_capture.py    G07 拍摄设置
  test_full_g08_system.py     G08 系统设置
  test_full_g09_firmware.py   G09 固件 OTA
  test_full_g10_my.py         G10 我的 / 权限 / 反馈
  test_full_g14_meeting.py    G14 会议纪要（录音机）
  _common.py                  guard / review / texts 等公共断言
```

## 目录说明

```
studio/    页面对象与基础设施（android 会话、蓝牙指令、相册、工作簿、runner …）
manager/   工作台
configs/   运行配置（私有账号配置 *_private.json 不入库）
tools/     工具脚本（全量注册表生成等）
work/      本地运行产物（证据、队列、日志，不入库）
```

## 环境准备

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt

# Appium 3.x + UiAutomator2
cmd /c "%APPDATA%\npm\appium.cmd" --address 127.0.0.1 --port 4723
adb devices            # 确认真机在线
```

> Windows 上直接跑 `appium` 可能被执行策略拦截，用 `appium.cmd` 或 `cmd /c` 调起。

运行时需要的环境变量（各人本地不同，仓库里不写死）：

```
PYTHONPATH=<repo>;<repo>\vendor
GLASSES_RUN_CONTEXT=<repo>\work\tmp\ctx.json
GLASSES_EVIDENCE_DIR=<repo>\work\_evidence\<batch>\<case>
GLASSES_CASE_TIMEOUT=300
```

私有配置（不提交）：`configs/auth_private.json`、`configs/ota_private.json`、`configs/mail_private.json`。

## 运行

```powershell
# 冒烟套件
.venv\Scripts\python.exe -m pytest cases/frame -q

# 全量套件（整个）
.venv\Scripts\python.exe -m pytest cases/frame_full -q

# 全量套件：只跑某个模块
.venv\Scripts\python.exe -m pytest cases/frame_full/test_full_g14_meeting.py -q

# 单条用例（按工作簿编号）
.venv\Scripts\python.exe -m pytest "cases/frame_full/test_full_g14_meeting.py::test_case[MJ_101]" -q -rs
```

## 结果语义

| 结果 | 含义 | 工作簿 |
|---|---|---|
| PASS | 断言通过 | Passed |
| FAIL | `AssertionError`，功能不符 | Failed |
| ERROR | 会话崩溃 / 超时 / 用例未收集 | Block |
| BLOCKED | `TestBlocked` → `pytest.skip`，缺样本或环境不满足 | Block + 备注 |

需要人工复核的用例走 `review(request, "...")`，原因会写进工作簿的备注列（`待人工复核：…`）。

## 证据与编号回填

- 每条用例的证据（截图 + XML + steps.jsonl）落在 `work/_evidence/<batch>/<case>/`；
- 批量执行结果写在 `work/<batch>/status.json`；
- 工作簿「自动化编号」列只对**已执行过**的用例回填（PASS / FAIL / BLOCKED 都填），未执行保持空白。

## 已知边界

- 固件 OTA（G09）依赖后台任务与真机刷机，脚本会真刷固件；
- 会议纪要里依赖转写的用例需要现场新录样本，缺样本记 BLOCKED 并转人工复核；
- 权限类用例（G10）需要能撤销系统权限并允许系统弹窗；
- 反馈页、分享、导出等依赖第三方 App 或系统选择器的用例，按不可控处理。
