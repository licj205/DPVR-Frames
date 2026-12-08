---
name: dpvr-frames-meeting
description: 修改或排查 G14 会议纪要/录音机用例时使用。覆盖录音列表/详情、Generate 转写与纪要、语言/模板/说话人、播放/导出/删除、批量选择和长时转写等待。
---

# 会议纪要（录音机）

G14 是当前用例量最大的模块（133 行，61 条 P0 有脚本），也是等待时间最长、最容易把“还没转写完”误判成“功能失败”的模块。

## 入口与页面

真机确认的路径：

```
首页 Recorder 卡片 → RecordingMinutesListActivity（录音列表）
  → 点任意录音 → RecordingMinutesDetailActivity（详情）
```

**点 Recorder 必须进入列表页**。如果恢复到了上次的详情页，属于 APP 缺陷，直接判失败；不要返回重试来掩盖。`open_list()` 已按这个口径实现。

详情页关键 id：

| 区域 | id |
|---|---|
| 标题/返回/删除 | `detail_title` / `back_iv` / `detail_delete` |
| Generate | `detail_generate` |
| 空态/转写文本 | `detail_empty_state` / `detail_transcription` |
| 播放器 | `player_elapsed` / `player_seek` / `player_total` / `player_pause` / `player_export` / `player_controls` |

录音列表：

- 行：`minute_row`
- 批量入口：右上角 `list_batch`
- 批量态：顶部“已选择 N 项”、左上 X（`iv_count_close` 类）、底部全选/删除

## 业务规则（业务方确认，已写入用例）

- 录音时长 **> 3 分钟**才生成纪要（Summary）；**≤ 3 分钟**只生成转写文本。
- 纪要语言跟随 **App 语言**；转写文本语言跟随 **转写时选择的语言**。
- 模板：Auto Template / Meeting / Conversation / Speech。
- 自动说话人分离是独立开关；发音人信息只在开启并完成转写后出现。

这些是产品口径，不要为了通过用例改成“看起来合理”的另一种规则。

## Generate 面板

`open_generate()` 点 `detail_generate`，等 `settings_start` 出现。面板控件：

| 控件 | id |
|---|---|
| 转写语言当前值 | `settings_language_value` |
| 自动说话人分离 | `settings_speaker_switch` |
| 模板 | `settings_template` |
| 取消/开始 | `settings_cancel` / `settings_start` |

语言弹窗：`language_dialog_title`、`language_selected_flow`、`language_row` + `language_name`、`language_info`、`language_cancel` / `language_save`。

详情页顶部 tab：Transcript / Summary（选中态带下划线）；生成失败可能出现 Retry。

## 时间与等待

- 15 秒无人声录音转写约 **5 分钟**；MJ_088 明确等 300 秒，不要缩短。
- >3 分钟录音的纪要生成通常 6~10 分钟，注册表超时 900 秒，接近上限；如果真机更慢，先看证据再决定是否调 timeout，不要用短等待判失败。
- 列表第一条可能正在生成转写，没有 Generate 按钮。`open_detail(need=('detail_generate',))` 会换下一条；生成类用例必须用 `need`，否则会把“按钮不存在”误判成功能异常。
- 没有未转写录音时，`open_fresh_detail()` 会现场录 20 秒并导入（导入超时 1200 秒），再找带 Generate 的录音。
- 需要 >3 分钟样本时用：

```powershell
.venv\Scripts\python.exe work\tmp\make_summary_fixture.py 185
```

脚本会录音 → 导入 → Generate → 等转写/纪要（最多约 20 分钟）。样本没有生成完成时，相关用例按 BLOCKED，不要用旧录音冒充。

## 批量选择

真机确认的语义：

- 进入批量：列表右上角 `list_batch`（方框带勾）。
- **取消单个**：再点该行左侧勾选圆圈，顶部“已选择 N 项”计数回退。
- **退出批量**：点左上角 X，回到普通列表。
- “取消选择”在界面上不是一个文字按钮；MJ_012 已按上面两步拆开断言。

不要用返回键当“取消选择”；退出批量用 X，坐标兜底在标题栏 9%/7%。

## 已知修复与坑

| 用例 | 曾经的错法 | 现在的判据 |
|---|---|---|
| MJ_012 | 找文字“取消选择”/只退出批量 | 点行内勾选取消单个 + 点 X 退出批量，两步都断言计数变化 |
| MJ_036 | 读 `player_elapsed` 判断播放前进（播放中该文案不刷新；16 秒录音播完仍 0:00） | 读 `player_seek` 数值前进（MJ_042 已用 seek>0.5 验证 seek 随播放变化），并保留控件尺寸断言 |
| MJ_088 | 等一会儿就判无内容 | 等 `No text recognized from the recording.`，最长 300 秒 |
| MJ_042 | 用 `player_elapsed` 判断播放前进 | 播放后退出再进，`player_seek` 应归零 |

其他坑：

- 删除会销毁现场录音，且后续用例依赖这些录音。MJ_004 只验证删除确认弹窗后点 Cancel；需要真正删除的用例按 BLOCKED，除非明确提供可销毁样本。
- 导出会落盘到手机存储并可能触发系统文件选择器；没有确认保存路径/清理方式前按 BLOCKED。
- 分享依赖系统分享目标 App 已登录；现场不具备时 BLOCKED。
- `open_detail` 第一条不满足 `need` 时会返回列表换下一条，最多遍历所有录音；全都不可用时 BLOCKED，不是 FAIL。
- 批量态或预览页会残留给下一条用例；`open_list` 会先按返回退出批量态。

## 覆盖范围

以 registry 为准，当前覆盖：

- 列表：进入、标题、空/非空、批量入口、全选、多选、取消选择、退出批量；
- 详情：打开、删除确认、播放/暂停、进度、不记忆播放、切 tab、返回；
- Generate：面板、语言选择/上限、模板、说话人分离、开始生成、重新生成、结果为空；
- 纪要：>3 分钟才生成、语言跟随、模板结果、发音人；
- 播放器：倍速/控制弹窗、导出入口、分享入口（后两者多按 BLOCKED）。

未实现或依赖长录音的用例，先看注册表 `node` 是否还是 `test_pending`，不要凭进度文档的旧数字判断。

## 排查顺序

1. 是否在列表页？点 Recorder 进详情就是产品缺陷，不要绕过。
2. 列表里是否有未转写录音？Generate 按钮是否存在？
3. 是否在等转写（可能 5 分钟）？看截图/日志，不要 30 秒就判失败。
4. 录音时长是否 >3 分钟？≤3 分钟本来就没有 Summary。
5. 删除/导出/分享类失败先确认是否属于数据安全阻塞，而不是功能失败。

## 维护

- 改 G14 的页面 id、生成流程、等待时间或数据安全规则时更新本页。
- 新增依赖长录音的用例时，先确认现场有可销毁/可生成的样本。
- 最后核对：2026-12-03（133 行，61 条实现）。
