---
name: dpvr-frames-settings
description: 修改或排查 G06 AI 对话与设置、G08 系统设置（含恢复出厂/重启/解绑提醒）、G10 我的/权限/反馈时使用。覆盖设置页导航、Compose 开关读取、权限撤销恢复与破坏性用例收尾。
---

# 设置、AI 与我的

这三个模块共用 `SettingsPage` / `MyPage`，但页面并不完全独立：G08 的恢复出厂/解绑会改写绑定状态，G10 的权限用例会改系统授权，G06 的开关会改眼镜侧状态。所有有副作用的用例都要在结束时恢复。

## 共享页面动作

`studio/settings.py` 的 `SettingsPage`：

| 方法 | 用途 |
|---|---|
| `system()` | 首页齿轮 → Setting；Frame 的 Capture/General 平铺同页 |
| `capture()` | 进拍摄设置区域，校验 Capture Settings / Photo Watermark |
| `ai()` | 从首页 DP AI 卡片进 DP AI Settings |
| `ai_from_history()` | 必须从 AI 对话记录页右上角齿轮进入 |
| `set_duration(resource, expected)` | 设置录音/录像时长，兼容弹窗关闭与行内 hint 刷新 |
| `confirm(resource, success)` | 点设置项 → 确认 → 等成功 Toast（Toast 不带 App 包名） |
| `factory_reset()` | `confirm('factory_reset', 'Factory reset successful')` |
| `is_on/on/off/toggle_round_trip` | 读取/切换开关，优先 checked/selected，失效时读像素 |

`studio/my_page.py` 的 `MyPage`：

- `open()`：确保已登录，点底部最后一个 tab（我的）。
- `row(label)`：按 `title` 文案找列表项；找不到是 BLOCKED（当前版本没有该入口），不唯一是断言失败。
- `open_item(label, arrow=False)`：Frame 不接受 `mobile: clickGesture`，统一用 `adb input tap`；`arrow=True` 点行右侧箭头。
- `back_button()` / `side_back()`：返回键与侧滑返回两条路径。

### 开关状态的坑

新版 Compose Switch 的 `checkable/checked` 可能恒为 false，真实状态看 `selected`；拍摄页部分开关两者都不暴露，只能截屏读白色滑块在左/右半边。`SettingsPage.is_on` 已按这个顺序降级。

不要用“点一下后页面元素列表变了”来判断开关成功；用 `switch_state` 前后对比。读不到状态时是 BLOCKED，不要猜。

## G06 AI 对话与设置

当前 9 条实现（其余仍是占位）。入口：

- AI 对话记录：底部第 2 个 tab，标题 `Voice Assistant`；
- AI 设置：对话页右上角齿轮 → `DP AI Settings`；
- 也可从首页 `Voice Assistant` 卡片进入设置，但 `AI_060` 类用例要求走对话页入口，不能绕过。

覆盖：进入显示最新内容、进退设置页、语音唤醒开关开/关、切换音色、角色与音色。

已知阻塞：

- `AI_021` 正常提问流式显示：需要眼镜侧发声，脚本无法注入语音/文本，按 BLOCKED。
- `AI_065/066` 默认状态与眼镜端一致：需要在“眼镜端 AI 开关开/关 + 首次绑定”两种初始状态，脚本无法控制眼镜端，按 BLOCKED。
- `AI_085` 切换角色后音色一致：听感验收，脚本无法判定，按 BLOCKED。

这些不是脚本缺陷；要恢复必须提供语音注入通道或人工验收方案。

关键细节：

- 语音唤醒开关的 resource id 是 `voice_wakeup_switch`，旧版没有时按文案定位行右侧坐标。
- 音色选择是独立确认弹窗：选完必须点 `tv_confirm`，再校验 `tv_speaker` 文案。
- 切音色用例会切回初始值，避免影响后续。
- 对话页“最新内容”判据是最后一条可见文案落在屏幕下半部分；内容不足一屏时整页可见也算，不要机械要求贴底。

## G08 系统设置

入口：首页右上角齿轮 → `Setting`（Frame 把 Capture/General 平铺一页）。注意标题是 `Setting`，不是 `System Settings`。

当前覆盖：录音时长默认/弹窗/切换、重启眼镜、恢复出厂、单台解绑、未导入媒资提醒（Import/Unpair）、基础信息项、佩戴检测开关、重启/恢复出厂弹窗 UI。

破坏性用例的收尾：

| 用例 | 副作用 | 收尾 |
|---|---|---|
| SS_036 重启眼镜 | 眼镜重启，APP 断连 | `HomeDevicePage.connected()` 等回连 |
| SS_043 恢复出厂 | 眼镜数据清空、绑定丢失 | `restore_binding()` 重新登录/绑定/回首页 |
| SS_051 单台解绑 | 解除绑定 | 主动 `restore_binding()` |
| SS_066 提醒里 Unpair | 解除绑定，未导入文件留在眼镜 | 重新配对后再校验待导入数量 |

注意：runner 的下一条业务用例也会跑统一前置恢复绑定，但**同一条用例内**的后续断言不能依赖下一条用例来收尾。

解绑类收尾的两个坑（2026-12-08 定位并修好，SS_051 真机 144 秒通过）：

- **必须等满 60 秒冷却再重绑**：解绑发生在 `PairingPage` 之外，`prepare_add_device` 不会再等；APP 会提示 “Please wait a minute and retry”。按 SS_066 口径 `time.sleep(60)` 后再 `restore_binding()`。
- **附近设备卡片是独立窗口**：解绑后 APP 自动弹的那张“DPVR G1_7BAF / Cancel / Pair”读不到元素（`page_source` 只剩一个 `android:id/content`），`auth.home()` 等 `tabIcon/tv_login_by_email` 会 25 秒超时。判据是「`pair.add` / `pair.home_title` / `tabIcon` 都读不到」时按一次返回键把卡片关掉（真机确认有效），再恢复绑定。
- 收尾失败用 `review()` 写进备注：“取消配对已成功，恢复绑定失败（收尾问题）”，不要让它看起来像产品缺陷。

未导入媒资提醒：

- 用 `ensure_pending_media` 造一条待导入（没有就拍照并等卡片）；
- 设置页 Unpair Glasses → 确认 → 出现 Reminder，正文含 “files not yet imported”，按钮 Import/Unpair；
- 点 Import：关闭弹窗、回首页、绑定保留、待导入仍在；
- 点 Unpair：解绑成功，重新绑定后文件仍在眼镜。

SS_052（多设备解绑）和多设备相关条目按 BLOCKED；SS_068/069/070 是 iOS 专有流程，已跳过。

## G10 我的

> 12-08 一轮的教训：G10 第一批（My_013/030/031）连续 3 条卡在 `ensure_foreground`，根因是上一条用例停在系统「电池优化」页、APP 任务被清空，而 G09 固件刷写收尾刚把 APP 界面清掉；旧代码只会 monkey，拉不起 stopped 状态的 APP。现已支持 `am start -n` 显式拉起，且 G09 不要与其他模块拼同一轮连着跑（见 `dpvr-frames-firmware` 的“刷写收尾”）。

当前覆盖：My 页 UI、各入口跳转/返回、Personal Info & Privacy / Help & Support、权限列表与 6 个权限开关、后台活动权限（电池优化）、教程页、反馈页设备选择/提交。

权限用例的机制：

```python
adb shell pm revoke <pkg> <permission>
android.restart()
# 我的 → Permission → 点该行 switch_compat
# 断言当前前台包不是 App（系统授权弹窗接管）
# 能点 Allow 就点，否则返回
finally: adb shell pm grant <pkg> <permission>
```

权限映射（用例名 → Permission 行 → Android 权限）：

| 用例 | 行标题 | 权限 |
|---|---|---|
| Bluetooth | Bluetooth Access | BLUETOOTH_CONNECT |
| Location | Location | ACCESS_FINE_LOCATION |
| Photos | Photos Access | READ_MEDIA_IMAGES |
| Notification | Notifications Access | POST_NOTIFICATIONS |
| Microphone | Microphone Access | RECORD_AUDIO |
| Contacts | Contacts Access | READ_CONTACTS |

注意：

- 授权弹窗可能没有 Allow（已授权/系统策略），此时返回也算触发成功，但 detail 要写清是否点了允许。
- `finally` 里的 `pm grant` 会直接改系统权限，是有意的状态恢复；不要删。
- 电池优化 `My_013` 需要脚本改系统电池优化白名单，当前 BLOCKED，需业务方确认是否允许。
- `My_047/049` 反馈选择设备需要 Nova/G1/G3/G6 各一台，当前只有 G1，BLOCKED。
- 反馈提交会真的产生后台记录；不要为了“看流程”重复提交。
- 教程品牌页用例（My_019~024）按“进入 → 返回 → 再进入 → 侧滑返回”验证，不要只点一次就判过。

## 已知 UI 口径

- 底部只有 4 个 tab：首页 / AI 对话记录 / 空间 / 我的；设置是首页右上角齿轮，不在底部。H-DM_006 的原始步骤写成“点设置图标”属于用例描述不准。
- Frame 的 Setting 页没有独立 Capture 子页；`SettingsPage.capture()` 只是滚动到拍摄设置区域。
- 时长设置有两个真机行为：弹窗保持并 selected 高亮，或点击后立即关闭且行内 hint 刷新；两者都接受。
- 恢复出厂/重启的确认弹窗底部按钮可能贴近导航区，`SettingsPage.confirm` 会滚到可点位置，避免点到系统导航。

## 排查顺序

1. 先确认当前在哪个页面/哪个 tab，再找控件；Frame 的 tab 索引和标题在不同版本会变。
2. 开关类问题看 `selected`/像素读取日志，不要只看点击是否抛异常。
3. 破坏性用例失败后先恢复绑定/权限，再复跑；否则后续会连锁 BLOCKED。
4. 权限用例失败先看 `permission-dialog-*` 截图和当前前台包，确认是系统弹窗没出现还是 Allow 文案不匹配。
5. AI 语音相关 BLOCKED 不要用文本输入硬凑；没有注入通道就保留阻塞。

## 维护

- 改 SettingsPage/MyPage 的定位、开关读取、确认弹窗逻辑时更新本页。
- 新增权限或设置项时，同时更新映射、用例和恢复逻辑。
- 最后核对：2026-12-03（G06 100 行/9 实现，G08 66 行/15 实现，G10 54 行/36 实现）。
