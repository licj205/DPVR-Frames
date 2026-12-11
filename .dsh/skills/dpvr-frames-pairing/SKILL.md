---
name: dpvr-frames-pairing
description: 修改或排查 G01 配对、G02 使用引导、G03 首页与多设备管理时使用。覆盖两条配对入口、隐藏型号开关、绑定/解绑、60 秒冷却、引导翻页、设备管理与已知阻塞。
---

# 配对、引导与首页设备管理

这三个模块共享同一组页面对象，改动很容易互相影响：配对结束页是引导入口，引导结束页是首页，首页又负责解绑和重绑。

## 范围与入口

| 模块 | 用例文件 | 页面对象 |
|---|---|---|
| G01 配对 | `G1G3G6全量/cases/test_full_g01_pair.py` | `studio/pairing.py` |
| G02 使用引导 | `G1G3G6全量/cases/test_full_g02_guide.py` | `studio/guide.py` + `studio/pairing.py` |
| G03 首页/多设备 | `G1G3G6全量/cases/test_full_g03_home.py` | `studio/home_device.py` + `studio/settings.py` |

真机确认的两条配对入口：

1. 未绑定首页 `+ Add Device` → 权限/开关检测 → `Select Your Glasses` 型号列表 → 选型号 → `Pairing Ready` → `Next` → 扫描 → 点设备卡片 → 使用引导。
2. 未绑定首页冷启动 → 自动弹出附近设备轮播（`discovery_panel`）；卡片上直接 Pair。

`discovery_panel` 只在 `product=Frame` 或型号 G5/G7 时识别。不要把附近设备卡片当成普通首页。

## 配对配置（`configs/catalog.json`）

| 键 | 当前值 | 说明 |
|---|---|---|
| `model_label_id` | `tvDeviceName` | 型号列表行标题 |
| `device_name_id` | `tv_device_name` | 搜索结果设备名 |
| `max_scrolls` | 12 | 型号列表/结果列表滚动上限 |
| `search_timeout` | 45 | 单次搜索等待 |
| `bind_timeout` | 65 | 点卡片后到引导/首页 |
| `tutorial_activity` | `TutorialActivity` | 引导页 |
| `home_activity` | `HomeActivity` | 首页 |
| `require_pairing_prompt` | true | 是否要求看到系统蓝牙确认 |
| `late_popup_timeout` | 60 | 延迟配对弹窗观察上限 |
| `optional_observation_seconds` | 30 | 已配对设备的稳定观察时间 |
| `skip_tutorial` | false | 默认不跳过引导 |

G1/G3/G6 的 `model_label` 分别是 `DPVR G1/G3/G6`。型号列表里看不到 G 系列时，可能是隐藏型号开关被关了。

## 隐藏型号开关（重要）

**My → About App → 连续点版本入口 11 次**（首次点击只初始化计时器，后续 10 次且相邻 <1 秒）才会切换 G1/G3/G6 是否显示。

- `PairingPage.enable_g_series_models()` / `disable_g_series_models()` 已封装，成功判据是型号列表同时出现三款。
- 开关是切换语义；先检查当前列表，避免“再点一次反而隐藏”。
- 这是有副作用的全局状态。用例结束应恢复原状；不要在每个用例里无脑调用。
- 型号列表为空时先关闭空列表回 Add Device，不要停在空页面等待。

## PairingPage 流程

```python
page = PairingPage(android)
page.run()   # prepare_search → bind → finish_binding → 延迟弹窗观察
```

阶段：

1. **prepare_add_device**：确保在未绑定首页。已绑定会走 `HomeDevicePage.unbind()`，然后 **强制等待 60 秒**（APP 解绑后立即重绑会提示 “Please wait a minute and retry”）。这是配对用例动辄 90~150 秒的主因。
2. **prepare_model_search**：需要型号列表时设置 `require_model_list=True`，取消附近设备卡片，选型号，等 `Pairing Ready`。
3. **prepare_search**：点 Next，等搜索弹窗；附近卡片路径直接返回。
4. **bind**：按完整蓝牙名精确找设备；最多滚动 6 次；搜索超时且页面有唯一 Retry 时重搜一次；仍失败 `TestBlocked`。
5. **finish_binding**：点卡片后等引导页或（`skip_tutorial` 时）首页；出现 `Binding Failed` 直接断言失败。蓝牙配对确认框可能延迟出现，必要时先处理再 Skip。
6. **observe_late_pairing**：等系统蓝牙确认或稳定观察 30 秒；超时 `TestBlocked`。

### 绑定失败恢复

只有 APP 明确显示 `Binding Failed` 时才进入恢复：关闭/开启手机蓝牙 → 重启 APP → 重新搜索。不要把它当作普通超时无限重试；BLE 残留会话需要重置。

### 型号校验

绑定结果必须与目标型号一致：

- 如果现场只有 G1，却跑 G3/G6 用例，选型号后实际绑到 G1；旧实现会误判通过。
- PAIR_063/064 的型号一致性由**开搜前**的预检保证（登记眼镜必须以「DPVR G1/G3/G6」开头）；`bind()` 只点 text 完全等于 `glasses_name` 的卡片，绑定结果即登记眼镜。不要为了“让用例通过”去绑现场搜到的同型号陌生眼镜。

## 解绑

`HomeDevicePage.unbind(require_empty=True, allow_discovery=False)`：

- 从 System Settings 滑到底部找 Unbind/Unpair Glasses；
- 有待导入媒资时，第一次确认后还会出现 `Import / Unpair` 二层提醒；本动作已明确要解绑，继续点 Unpair；
- Frame 解绑后可能弹附近设备卡片，卡片是合法终点；
- `require_empty=False` 时用于多设备：返回是否还有其他设备；
- 上一条用例停在确认框时，先完成已打开的解绑动作，避免模态框拦截首页导航。

解绑会真的移除绑定，并触发 60 秒冷却。不要在只读排查中随手解绑。

## 使用引导

`GuidePage`：

- `begin()`：确保在引导入口（带 Begin），点 Begin 进入第一页；如果当前不在引导，会重新配对（`skip_tutorial=False`、`require_model_list=True`）。
- `done_to_home()`：循环左滑到最后一页点 Done；当前版本 Done 可能回到设备选择页而非首页，随后用 `HomeDevicePage.home()` 收尾。
- 页码来自 `tvPageCount` 的 `N / M`；读不到时按“滑动后 Done 出现”判断。
- 翻页是水平滑动，y 取屏幕 62%，左滑到下一页，右滑到上一页；每页滑 3 次不动直接失败并截图。
- Skip 需要二次确认（`pair.skip_title` → `pair.skip_confirm`）；引导页刚渲染时点击可能丢事件，允许重试。

G02 当前覆盖入口自动跳转、Begin、左右滑、Skip 取消/确认、Done。页数和具体文案不作为断言，以页码控件和实际页面为准，除非用例明确要求。

## 首页与设备管理

首页结构（真机确认）：

- 标题 `devices_title` 显示当前眼镜名；
- 电量 `tv_battery_percent`；
- 4 个功能卡片：Visual Search / Recorder / Voice Assistant / Translation；
- 右上角 `devices_menu` 进设备管理，`frames_settings` 进设置；
- 底部 4 个 tab，`content-desc` 依次是 `Home` / `Voice Assistant` / `Gallery` / `Settings`（左→右，2026-12-09 真机实测）；`PAIR_001` 已按这 4 个断言，用例表 1.3 同步改成「首页/语音助手/图片/设置四个图标」。

`HomeDevicePage` 关键行为：

| 方法 | 说明 |
|---|---|
| `home(require_target=True)` | 恢复已绑定首页：跳过引导、必要时重绑、离开 OTA 页面、处理连接失败 Retry、校验目标眼镜名 |
| `connected()` | 等电量出现，确认真正回连 |
| `card(label)` | 按业务中文名点首页卡片，映射在 `HOME_CARD_LABELS` |
| `setting(label)` | Frame 点右上角齿轮；其他产品走列表项 |
| `device_settings()` | 设备管理 → 目标设备设置 → 校验 Model/Firmware/Bluetooth MAC |
| `unbind()` | 见上 |
| `restart_and_reconnect()` | 重启 APP 并等回连 |

“已回连”不是只看标题：G03 的 `reconnect_state` 要求目标名 + 唯一电量 + 至少 3 张功能卡片。不要放宽这个判据来消除失败。

首页 Settings 页在 Frame 上是 **Capture/General 平铺一页**，标题是 `Setting`，不是 `System Settings`；`SettingsPage.system()` 已按产品分支。

## 当前实现与已知阻塞（2026-12-03）

- G01 注册表 104 行，32 行有实现；G02 26 行、21 行实现；G03 122 行、18 行实现。
- 现场通常只有一台 G1：
  - PAIR_063/064 现在**开搜前**就按登记眼镜型号判定：`_first_bind` 校验 `glasses_name` 是否以「DPVR G1/G3/G6」对应型号开头，不一致直接 BLOCKED「缺少 G3/G6 真机」，不再空跑 45×2 秒搜索（2026-12-03 修正：原先用 G3 型号去搜却等 G1 名字，必然超时并报出误导性的「搜不到 DPVR G1_7BAF」）；
  - 现场搜到的同型号陌生眼镜（如 G3_0603）不要绑，归属不明且影响后续用例；
  - 多设备用例（H-DM_061/062/063/082/088/089/098/099/106/109 等）已在 `tools/build_full_registry.py` 标记跳过。
- PAIR_002 只实现了“蓝牙开关”场景；位置服务、蓝牙权限、位置权限三项还需要各自弹窗截图和扩展。
- 检测弹窗按钮控件 id **两个版本不同**：1.0.4-debug 是 `btn_cancel`/`btn_confirm`，1.0.3-debug 是 `btn_secondary`/`btn_primary`（文案都是 Cancel / Turn on）。`_dialog_button()` 已用 `DIALOG_BUTTON_IDS` 双版本兼容，新写弹窗断言时走它，别再直接按某个 id 取。
- 配对前检测弹窗实测文案（2026-12-09，1.0.4-debug）：蓝牙关闭 → 标题 `Bluetooth is off`，正文 `Please turn on Bluetooth to find and connect to nearby glasses.`；位置关闭 → 标题 `Location Service Off`，正文 `Please enable location services to find and connect to nearby glasses`。两个弹窗按钮都是 `Cancel` / `Turn on`，控件 id 是 `btn_cancel` / `btn_confirm`（**不是** `tv_cancel` / `tv_confirm`）；`_dialog_case` 仍按 `tv_*` 取按钮，PAIR_010/011/013/015/016 跑到时会取不到，改之前先确认每类弹窗真实 id。
- 点检测弹窗的 `Turn on` 会把“开蓝牙”交给系统：先关掉 APP 弹窗，再弹系统框 `DPVR Frames is asking to turn on Bluetooth.` / `Deny` / `Allow`，点 Allow 后回到未绑定首页。用例只写了“点 OK 关弹窗、返回来源页面”，没写这个系统确认；`_allow_bluetooth_prompt()` 已专门处理并截图（PAIR_013）。
- PAIR_003 已按用例步骤 2 跑完整链路（2026-12-09 真机通过）：关蓝牙+关位置 → 点 Add Device 弹蓝牙提示 → 点 `Turn on` 开蓝牙（系统若弹“允许开启蓝牙”会被点掉）→ 再点 Add Device 弹位置提示 → 打开位置 → 进入 `Select Your Glasses` 型号页；`finally` 恢复蓝牙与位置。
- PAIR_065/094（2026-12-03 定位）：失败现场实际停在**使用引导欢迎页**（`Explore Glasses` + Begin + Skip），不是没回到未绑定首页。`unbound_home()` 已补引导页分支（走既有 Skip 二次确认），再由下一轮按已绑定首页解绑；PAIR_053 的旧描述不再准确，不要按“解绑后 30~45 秒”去放宽等待。
- UG_007 右滑上一页：解绑 60 秒冷却期内 UiAutomator2 instrumentation 偶发崩溃（`instrumentation process is not running`），重跑可过；属于设备侧偶发，不是用例逻辑。
- UG_018（2026-12-07 20:25 定位，run `20261207_200354_5dec74f9`）：报「重新绑定后未进入使用引导入口页」，但 018/019 截图和 XML 都在入口页（Explore Glasses + Begin）。真实原因是**绑定后系统蓝牙确认框迟到**：`observe_late_pairing` 的 30 秒观察窗口内没弹框（`bluetooth-prompt-count` 记为 0）就先返回，约 1.4 秒后 `com.android.settings/.bluetooth.BluetoothPairingDialog` 才盖上来，`on_tutorial()` 用当前 Activity 判页面，于是把“引导页被系统框遮住”误判成“没进入引导”。已把三处“绑定后单次快照判引导页”改成 `android.wait(...)` 等待（等待期间由 `Popups.handle()` 确认配对框，实测 UG_017 里的同款系统框就是被它点掉的）：`G1G3G6全量/cases/test_full_g02_guide.py` 的 `_enter_tutorial()`、UG_001，以及共享的 `studio/guide.py` `GuidePage.begin()`（UG_024 走这条）。超时才报原来的断言，真失败仍是 FAIL；另加了 `android.settle()`，在 `_enter_tutorial()`、`enter_guide()`、`GuidePage.begin()/done_to_home()` 做页面判断前先让公共弹窗处理器关掉 APP 更新/固件更新/系统蓝牙确认等非测试弹窗（2026-12-08 真机复跑 UG_018 通过）。
  仍未收口的两点：① `observe_late_pairing` 里 `require_pairing_prompt` 只写日志、没真正强制等系统确认，G01/G03 在 `pairing.run()` 之后立即判页面的写法仍可能复现同一秒级误判（要改需先评估 `home_device.py` 依赖 `require_pairing_prompt=False` 的路径）；② `enter_guide()` 里 `pair.tutorial_begin` 取不到时的 `_in_guide()` 兜底仍是一次性判断，窗口很窄。另外 `studio/guide.py:17` 决定“要不要解绑重绑”的首次 `on_tutorial()`（以及 `done_to_home()` 的 `in_guide`）仍是一次性判断：弹框恰好遮挡时不会误判结果，但会白走一次解绑+60 秒冷却+重绑（约 2 分钟）。看到这类失败先查失败瞬间的 logcat 有没有 `PAIRING_REQUEST` START，不要当成产品缺陷，也不要靠放大 `optional_observation_seconds` 掩盖。
- PAIR_083/094 首页自动发现、H-DM_116/120 Connect Help、SS_065/066 待导入媒资提醒，都需要业务方补充截图/触发条件。
- 首页连接失败 `Connection failed. Try again later.` 只允许点一次 Retry；仍失败按 BLOCKED，不要空等导入。

## 排查顺序

1. 确认当前是未绑定首页、型号列表、Pairing Ready、搜索页、引导页还是首页。
2. 看 `steps.jsonl` 最后几个事件：`pair-cooldown`、`target-found`、`bind`、`binding-failed`、`observe-late-pairing`。
3. 看系统蓝牙 `dumpsys bluetooth_manager` 的 Bonded devices；APP 内绑定丢失往往先是系统配对丢失。
4. 看截图/XML 确认是附近设备卡片还是型号列表，两者的操作路径不同。
5. 解绑/重绑类问题先确认 60 秒冷却是否走完，不要用缩短等待掩盖。

## 维护

- 改 `studio/pairing.py` 的流程、等待、恢复逻辑时，同步更新本页。
- 新增型号或多设备能力时，先补配置和型号校验，再加用例。
- 最后核对：2026-12-09（PAIR_001 底部 4 tab 断言）。
