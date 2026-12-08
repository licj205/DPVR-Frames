---
name: dpvr-frames-cases
description: 在本仓新增、修改或排查 pytest 用例时使用：HANDLERS 注册、registry 生成、工作簿编号与结果列、两套件隔离、BLOCKED 语义，以及提交前的最小校验。
---

# 用例与注册表

全量用例不是“写个 test 函数就完事”，而是 **Excel 行 → registry 条目 → HANDLERS → pytest 参数节点** 四者对同一编号的绑定。任何一环对不上，执行时就会变成 NOT_IMPLEMENTED 或收集错误。

## 两套用例

| 套件 | 目录 | 命名 | 注册表 | 编号 |
|---|---|---|---|---|
| 冒烟 | `G1G3G6冒烟/cases/` | `test_*.py` | `G1G3G6冒烟/cases/registry.json` | `DPVRFrames_0001~0099` |
| 全量 | `G1G3G6全量/cases/` | `test_full_g<NN>_<name>.py` | `G1G3G6全量/cases/registry.json` | `DPVRFrames_1001+` |

全量模块必须带前缀，否则和冒烟同名模块在同一 pytest 进程里会 import mismatch。两个注册表的 Sheet 名不重叠，正常不会串用例。

## 全量用例的最小结构

以 `G1G3G6全量/cases/test_full_g07_capture.py` 为模板：

```python
def cam_038(android, request):
    def action():
        ...
        request.node.user_properties.append(('studio_detail', '一句话成功说明'))
    guard(android, request, action)

HANDLERS = {'Cam_038': cam_038, ...}

@pytest.mark.parametrize('case_id', list(HANDLERS), ids=[param_id(k) for k in HANDLERS])
def test_case(android, request, case_id):
    HANDLERS[case_id](android, request)
```

关键点：

- handler 的 key 必须与工作表“用例编号”完全一致。当前数据已把历史重号改成独立编号，registry 里没有带 `@` 的 id；新增重号时优先补正式编号，不要依赖 `ID@行号` 兜底。
- `guard(android, request, action)` 把 `TestBlocked` 转成 pytest.skip + `studio_status=BLOCKED`。业务断言失败不要包 `guard`，让它保持 FAIL。
- `studio_detail` 会进入结果详情和测试报告，写“验证了什么”，不要写空话。
- 参数 id 必须用 `G1G3G6全量/cases/_common.param_id`，它把 `@` 换成 `-r`，否则 node id 会转义。
- 模块里的 `HANDLERS` 是注册表生成的唯一实现来源；不要在别处再维护一份映射。

## 注册表条目

```json
{
  "sheet": "G07_拍摄设置",
  "id": "Cam_038",
  "priority": "P0",
  "effective_priority": "P0",
  "node": "G1G3G6全量/cases/test_full_g07_capture.py::test_case[Cam_038]",
  "requires": [],
  "glasses_adb_required": false,
  "timeout_seconds": 1200,
  "automation_id": "DPVRFrames_1xxx",
  "execution_order": 3,
  "unimplemented": false
}
```

常用可选字段：

| 字段 | 作用 |
|---|---|
| `skip_reason` | 标记业务方跳过原因；生成器同时把用例设为未实现 |
| `alias_of` | 不真跑，直接复用主用例结果（G09 OTA 用） |
| `requires` | 能力名；型号 `capabilities` 为 false → NOT_APPLICABLE，为 null → BLOCKED |
| `models` / `products` | 限定适用型号/产品 |
| `app_variant` | `debug` 或 `release`，默认 debug |
| `manual` | 需要实体动作，执行时直接 BLOCKED |
| `auth_account` | 该用例使用的测试账号，注入 `VISIONRAY_TEST_ACCOUNT` |
| `diagnostic` | 诊断用例，不要求产品能力已配置 |

不要手写 `G1G3G6全量/cases/registry.json`。它由 `tools/build_full_registry.py` 从 Excel + 各模块 `HANDLERS` 生成：

```powershell
.venv\Scripts\python.exe tools\build_full_registry.py          # 生成
.venv\Scripts\python.exe tools\build_full_registry.py --check  # 只校验，改完必跑
```

生成器还会：

- 按模块重排有效优先级：该模块实际最高优先级记为 P0，往下顺延；
- 为每个 Sheet 设默认超时（G04 900、G07 1200、G09 2400、G14 900 等）；
- 只给 G09 打开 `glasses_adb_required`；
- 为 G09 生成 `alias_of`，避免同一固件重复刷机；
- 把 `EXCLUDED` / `EXCLUDED_SHEETS` 里的用例设成未实现并写 `skip_reason`。

跳过的判定写死在生成器顶部（`EXCLUDED`、`EXCLUDED_SHEETS`、`ALIAS_OVERRIDES`）。要恢复某个跳过模块，改生成器再重建，不要手改 registry。

## 工作簿解析规则

`studio/workbook.py` 直接读 OOXML，保图片、样式和未修改的组件。

| 规则 | 行为 |
|---|---|
| 表头 | 前 20 行内，A 列为 `用例编号/用例ID/Case ID/测试编号` 等时识别 |
| 编号列 | 默认 A |
| 结果列 | 按表头 `实际结果/测试结果/执行结果` 自动识别；识别不到用映射默认 M |
| 备注列 | 表头为 `备注` 的最右一列；失败/异常原因与「待人工复核」说明追加到此处 |
| 重复编号 | 第二次出现改为 `ID@行号`，仍按行号回填 |
| 漏填编号 | F 或 H 有内容时生成 `ROW_<行号>`，并单独记录 |
| 公式编号 | 直接报错，不能作为稳定编号 |
| 空行/图片行 | 只有 A 列或全空时忽略 |

结果回填的中文/英文映射：

| 内部状态 | Excel 文案 |
|---|---|
| PASS | Passed |
| FAIL | Failed |
| ERROR | Error |
| BLOCKED | Block |
| NOT_APPLICABLE | N/A |
| SKIPPED | Skipped |
| INTERRUPTED | Interrupted |
| NOT_IMPLEMENTED / NOT_RUN | 空 |

ERROR 显示 Error、BLOCKED 显示 Block，两者不再混在一起；原因同时写进「备注」列（`执行异常：…` / `阻塞：…`）。`NOT_RUN` 的行保留上一轮原值，不会被清空。判断真实原因仍以 `results.json` 和证据为准。

## 状态语义

| 状态 | 触发点 |
|---|---|
| PASS | call 阶段 passed |
| FAIL | call 阶段断言失败 |
| ERROR | setup 失败、收集错误、会话失效、超时、子进程无 result.json（teardown 失败不改判已通过的 call） |
| BLOCKED | `guard` 或 conftest 前置捕获 `TestBlocked` 后 pytest.skip，并写入 `studio_status=BLOCKED` |
| SKIPPED | 普通 pytest.skip，没有 BLOCKED 标记 |
| NOT_IMPLEMENTED | registry `unimplemented: true`，runner 不会送进 pytest |
| NOT_APPLICABLE | 型号/能力不适用 |

### 结论存疑：写备注而不是硬判

断言成立、但证据链不够直接下结论时（瞬时状态、弹窗文案与用例描述不一致、数值口径不明、功能表现对得上但排除不了环境因素），照常判 PASS/BLOCKED，同时调 `G1G3G6全量/cases/_common.py` 的 `review(request, '存疑点')`：

```python
review(request, '设置页 10 秒内读回旧档位，功能表现正常但刷新时机不明')
```

链路：`review()` 写 `studio_review` 用户属性 → `studio/worker.py` 写入 `result.json` → `studio/runner.py` 存 `results.review` → `studio/workbook.py` 的 `review_lines()` 落到「备注」列，格式 `待人工复核：<存疑点>`。detail 里自带 `待人工核对/待人工复核` 字样的旧用例也会被识别。

`review()` 不能代替 BLOCKED（那是前提不满足），也不能掩盖真实失败；没调用就不许在备注里手写这类说明。

前置失败的口径：`cases/conftest.py` 会捕获 `prepare_business`/`ensure_import_idle`/`prepare_login` 抛出的 `TestBlocked`，写 `studio_status=BLOCKED` 后 skip，所以前置不满足记 **BLOCKED**。其它 fixture 异常（连不上 Appium、会话失效）仍是 setup 失败，记 **ERROR**。teardown 失败不会把已通过的 call 改判 ERROR，只在「备注」列留 `清理阶段异常：…`。

## 统一前置

`cases/conftest.py` 的 `android` fixture 会连接 Appium，并按文件名/节点名决定是否恢复状态：

| 用例类型 | 行为 |
|---|---|
| 普通业务用例 | `prepare_business`：恢复登录、目标绑定、跳过引导；再 `ensure_import_idle` |
| 配对/引导（`test_full_g01_pair.py`、`test_full_g02_guide.py`、名字含 pair/bind/unpair/unbind） | `prepare_login`：只恢复登录，绑定与引导由用例自管 |
| 账号用例（`test_full_g00_basic.py`） | 不恢复登录，用例自己控制账号状态 |

因此：

- 把用例移到新文件可能改变前置行为；改文件名后要检查 `studio/preconditions.py` 的名单。
- 业务用例开始前默认会把首页遗留导入清空；导入类用例要自己控制节奏时，用 `GLASSES_SKIP_IMPORT_IDLE=1` 临时跳过（只用于明确不需要该前置的模块）。
- 前置等待按 `GLASSES_CASE_TIMEOUT` 缩放，最多占用例预算的 40%；短用例不要设置过小的超时。

## 新增一条全量用例

1. 在工作簿确认行：Sheet、用例编号、优先级、实际结果列。重复编号记下带 `@行号` 的注册表 id。
2. 在对应 `test_full_g<NN>_*.py` 写 handler，key 用注册表 id，body 用 `guard` 包住。
3. 把 handler 加进该模块的 `HANDLERS`。
4. 跑 `tools/build_full_registry.py`（生成）和 `--check`（校验）。检查输出的 total/implemented 是否符合预期。
5. 单条执行：优先用工作台或批次器；直接 pytest 需要先设置 `GLASSES_RUN_CONTEXT`（可用 `work/tmp/run.cmd`）和 `GLASSES_EVIDENCE_DIR`。
6. 看 `evidence/<自动化编号>/` 的截图、XML、`steps.jsonl`、`pytest.log`，再判断 PASS/FAIL/BLOCKED。
7. 真机通过后才允许回填 Excel 的“自动化编号”列；回填用 `work/tmp/fill_auto_id.py`，不要手改列。

## 提交前校验

```powershell
.venv\Scripts\python.exe tools\build_full_registry.py --check
.venv\Scripts\python.exe -m pytest "G1G3G6全量/cases/<file>::test_case[<ID>]" -q   # 需上下文
```

`--check` 只证明注册表与代码一致，不证明用例逻辑或真机结果。真机证据仍是唯一结论来源。

## 维护

- 改注册表生成规则、跳过范围、超时、别名时，同步更新本 skill。
- 新增状态或结果映射时，同时改 `studio/worker.py`、`studio/workbook.py`、`studio/report.py`，并在本页记录。
- 最后核对：2026-12-03（970 条全量注册表，`--check` 通过）。
