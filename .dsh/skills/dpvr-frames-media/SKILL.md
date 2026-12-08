---
name: dpvr-frames-media
description: 修改或排查 G04 媒资导入、G05 空间/相册、G07 拍摄设置，或使用录制批次/媒资校验工具时使用。覆盖计数基线、导入流程、删除/下载/分享、水印、视频时长与证据。
---

# 媒资：导入、空间与拍摄

媒资链路跨三层：眼镜产生文件 → 手机 App 同步到待导入卡片 → 导入后写入 App 数据库。判断“有没有”“导没导”“文件对不对”必须分别取证，不能只看一个 UI 数字。

## 组件

| 文件 | 职责 |
|---|---|
| `studio/ble_commands.py` | 眼镜调试页 BLE_COMMAND_TEST：拍照、录像、录音、设置时长 |
| `studio/gallery.py` | 首页待导入卡片、空间相册、导入、预览、删除、下载、分享、水印 |
| `studio/media_probe.py` | 用 `run-as` + ffprobe/Pillow 校验真实文件大小、分辨率、视频时长 |
| `studio/media_batch.py` | 录制批次后台逻辑：计划、拍摄、导入、校验、报告 |
| `media_batch_gui.py` / `run_media_batch.cmd` | 独立录制窗口 |
| `G1G3G6全量/cases/test_full_g04_import.py` | G04 媒资导入 |
| `G1G3G6全量/cases/test_full_g05_space.py` | G05 空间（相册） |
| `G1G3G6全量/cases/test_full_g07_capture.py` | G07 拍摄时长 |

## 媒资链路

1. `BleMediaCommands` 打开 我的 → `BLE_COMMAND_TEST`（Activity `BleKTClientActivity`）。首次会要求 Photos/Microphone 权限，代码会自动开启。
2. 点拍照/开始录像/开始录音；每次调用只点一次，不自动重发。按钮间隔至少 3 秒。
3. 文件先落在眼镜侧。切到首页或空间页触发同步，首页出现 `Found N Items`（`status_title_tv`）或空间页出现导入卡片。
4. 点 Import；成功后卡片消失，文件进入 App 的 `file_metadata` 数据库。
5. `MediaInspector` 用 `adb run-as com.dpvr.frames.android` 读取私有目录真实文件，拉回临时目录后用 ffprobe/Pillow 解析。

## 三种“数量”，不要混用

| 来源 | 读法 | 用途 |
|---|---|---|
| 眼镜 BLE 上报 | logcat 中 `imageCount/videoCount/recordCount` 三种格式 | 拍摄前基线，避免 UI 滞后 |
| 首页/空间页卡片 | `status_title_tv`、`import_count` | 用户看到的待导入数量 |
| App 数据库 | `file_metadata` 的 rowid/type/path | 已导入总数、删除/下载的最终判据 |

`stable_media_baseline()` 先读眼镜上报，要求连续两次一致；读不到才回退 UI。不要直接写 `baseline = pending_count`，历史遗留媒资会让基线偏 0，后续 `baseline+1` 全部超时。

`media_records()` / `imported_files(kind)` 通过 `run-as` 复制数据库（含 -wal/-shm）后查询；数据库读不到是 BLOCKED，不是产品失败。

## 导入

```python
gallery = GalleryPage(android)
gallery.open_home()
before = gallery.pending_count_or_zero('home')
gallery.import_from('home', timeout=900)
```

`import_from(surface)` 的行为：

- 已在导入中（标题含 Importing）时只等待，不再点按钮；
- 点 Import 后如果卡片仍停在可点的 Import，会重试一次；导入中绝不重复点；
- 出现 `Connection failed` 只允许点一次 Retry，25 秒仍失败则断言失败；
- 完成后要确认首页和空间页都不再显示同一批待导入卡片；
- 返回导入前的数量。

统一前置 `ensure_import_idle` 会在每条业务用例前等待遗留导入并清空待导入媒资。如果现场有无法导入的历史媒资，会反复超时；只对明确不需要该前置的模块用 `GLASSES_SKIP_IMPORT_IDLE=1` 临时跳过。

## G04 媒资导入

当前覆盖（以 registry 为准）：

- 启动发现新媒资、已启动新增媒资、首页导入、空间页导入；
- 仅图片/仅视频/仅录音/混合导入；
- 无待导入时不显示入口、导入成功卡片消失时长；
- 导入进度准确性、导入中滑动列表、导入中切前后台、相册滑动后导入；
- Wi-Fi 开始传输 Toast；
- 低电量导入、导入中切页等需要特殊现场的用例。

关键约束：

- IMP_012/013（导入中/成功后 3 秒内切页）是秒级窗口，现场很难稳定构造，按 BLOCKED 处理，不要用 sleep 假造。
- IMP_041 需要眼镜电量 <15%，现场不满足时 BLOCKED。
- 导入数量断言要同时看首页和空间页；两个入口不一致是真实缺陷，不要选一个“看起来对”的。

## G05 空间（相册）

真机页面结构：

- 顶部 3 个 tab：All / Videos / Photos，选中态带下划线；
- 按日期分组（Today / Yesterday / 月日），4 列网格；
- 图片是缩略图，视频封面左上显示时长；
- 空态是插画 + “暂无拍摄内容”；
- 长按进入批量态：左上 X、右上“已选 N 项”、底部 分享/下载/删除；
- 图片预览：顶部返回 + 日期时间，底部 分享/下载/删除；点空白切演示模式；
- 视频预览：居中播放、进度条、播放/暂停。

关键实现：

- `GalleryPage.open()` 逐个点底部 tab 并按 `gallery_title` 确认，不硬编码索引（Frame 是 tab[2]，不是 tab[1]）。
- 缩略图 id 兼容 `iv_photo`（新）和 `iv_media`（旧）。
- 批量态判定要求 `tv_count` 含 “select” 且 `iv_count_close` 可见；退出批量点左上 X，不是点行内勾选。
- 长按优先 `mobile: longClickGesture`，失败回退 `adb input swipe x y x y 900`；Frame 不支持 `clickGesture`。
- 删除：`delete_current_and_assert_absent` 以数据库 rowid 恰好少一条为准；可选同时删手机相册。
- 下载：`download_and_assert_phone_added` 以手机 MediaStore 新增唯一文件为准，不只看 Toast。
- 下载前置：必须是「从未保存到手机相册」的媒资。已保存的文件再点 Download，APP 仍弹 `Saved to gallery`，但只命中已有 MediaStore 行（logcat `MediaUtil ... matched=true` / `already in gallery, no need to save again`），不会新增，`+1` 断言必然读到 0。`download_and_assert_phone_added()` 会按预览页 `date_tv/time_tv` 定位当前媒资；唯一命中且 `file_metadata.uri` 为 `content://media/` 时直接 `TestBlocked`。同分钟多条、无时间戳或不在预览页时无法唯一定位，回退到 MediaStore `+1` 断言；列表页/批量下载没有预览时间戳，需先把目标文件设到 `download_source`，否则已保存媒资仍会误报。
- 下载取证：Toast（`Save to Gallery` / `Saved to gallery`）只作辅助，不能单独证明新增；判定只看手机本地相册 MediaStore `_id` 集合是否新增。
- 分享：系统分享面板预览图直接做水印校验；需要目标 App 已登录的分享用例按 BLOCKED。
- 水印：图片读下载后的手机相册文件；视频 OCR 校验详情页左下角，需要 `pytesseract` + `tesseract.exe` 的 `eng` 数据。

覆盖范围（以 registry 为准）：空/非空列表、三 tab、日期分组、同日排序、滑动、批量态、图片/视频预览、缩放（默认/演示）、播放/暂停/切歌、删除（APP/手机/混合）、下载（首次权限/非首次/重复）、分享、水印、自动保存。

已知约束：

- SPACE_010（>100 条媒资压测）和 SPACE_016（多设备）已跳过。
- 空相册用例会清空相册，因此同批后面的用例必须自己造前置（2026-12-08 已改，连跑 001→002→004→006→014 全过）：
  - `ensure_items(android, minimum)` 会循环拍照+导入直到够数（按数据库计数判断）；
  - `ensure_samples(images=, videos=, total=)` 按类型补：SPACE_004 要 1 图 + 1 视频，SPACE_014 要 1 图 + 1 视频且总数 ≥3（视频必须早于 `before` 计数，否则 `preview('video')` 会现建一条，破坏「删两条后 before-2」）；
  - SPACE_006 需要「同一日期、拍摄分钟不同的两条」：没有就 `build_order_samples()` 现造——拍一张 → 等 65 秒 → 再拍一张 → 导入（用户口径：先输一条，等 1min 再输一条）；
  - SPACE_014 用 `ensure_items(minimum=3)` + `ensure_video`，否则 `preview('video')` 会现建视频，破坏「删除前后差 2 条」的断言。
- 空相册用例（APP_Gallery_001）不再要求现场预先清空：`GalleryPage.clear_media()` 执行时会把 APP 相册里的图片/视频逐条删掉（真机确认：预览页删除后直接停在下一条，一次进入预览即可连续删），再验证空态。三个坑记一下：
  - 只删 image/video；`file_metadata` 里的 audio（录音）不计入相册，也不在这里删；
  - 取缩略图不能用 `media()`/`preview_first()`：相册刚删空时它们会为补足数量再拍一张并导入，空相册又被填上；
  - 删除确认框的「Also delete from phone gallery」**默认勾选**，`confirm_delete(also_phone=…)` 现在按参数显式勾/取消，否则「只在 APP 内删除」的用例会顺带删手机相册。
- 自动保存与相册权限交叉用例会改系统权限，执行后要恢复。
- SPACE_048（同时删除手机相册-视频，DPVRFrames_1358）以「视频已下载到手机相册」为前置。2026-12-05/12-07 两批都因复用前一条 SPACE_044 刚保存过的同一条视频、MediaStore 无新增而被判 FAIL；已改为用 `record_and_import_video()` 现录 5 秒新视频并导入，导入前临时关闭「自动保存到相册」，不再复用相册现成视频。2026-12-08 真机单跑 PASS（132.9 秒）：相册 261→262，新增 MediaStore id 1000012666，删除后 APP 与手机相册各 -1。
- 视频下载/删除类用例不要复用相册第一条现成视频：同批次前序用例下载过后，后续用例再下载同一条必然 0 新增。

## 导入耗时与慢传输（2026-12-08 定位）

12-07 批次 Cam_041（3Min 视频）判 FAIL：「首页导入后待导入通知仍存在（等待 308 秒）」，随后 Cam_042/043 被遗留导入拖成 BLOCKED。查 logcat 发现**导入没有卡死**：`MediaTransferProgress.singleFileProgress` 从 0 稳定涨到 61%，只是整条视频要 10 分钟量级，超过了 `import_from(timeout=seconds + 180)` 的固定上限。

现在的口径（2026-12-08 业务方确认）：

- `import_from` **不按秒数设导入上限**：只要 APP 日志里的导入进度还在涨就一直等。唯一会收尾的情况是**连续 180 秒完全没有新进度**（用来区分传输卡死，不是按时长判超时）；读不到进度日志的产品退回原固定上限。
- 因此三条长视频用例的超时同步放宽（`tools/build_full_registry.py` 的 `TIMEOUT_BY_CASE`）：Cam_041 3600s、Cam_042 5400s、Cam_043 7200s。只记录有没有导入成功和导入时长，不因为慢判失败。
- 进度停住则按**产品缺陷**收尾：`GalleryPage` 抛 `ImportStalled`（截图 `import-stalled`、步骤 `import-stalled` 带耗时与最后进度），`_common.guard` 捕获后写进 `runs/bugs.jsonl` 并把结果标成 `BUG[case]…`。这样卡住的导入不会一直挂着拖累后面的用例，`ensure_import_idle` 仍会把再后面的用例按 BLOCKED 记录。
- 慢传输不判失败，用例照常 PASS，但会把耗时写进 `import-duration` / `video-import-duration` 步骤，并在超过「视频时长 + 120 秒」时用 `review()` 写「待人工核对导入速度」的备注。
- 判定导入是否卡死看日志，不要看首页卡片文案：卡片只显示 `Importing terms…` 和 `1/1`，没有百分比。

## G07 拍摄时长

Cam_038~043 分别验证 15S/30S/1Min/3Min/9Min/12Min：

1. 设置页把 `video_duration` 切到目标档位；
2. 眼镜录像，等待自动停止；
3. 首页出现新增待导入，导入；
4. 读视频卡片 mm:ss，与目标秒数比较，容差 5 秒。

关键细节：

- 设置成功有两种真机行为：弹窗仍开着且 selected 正确，或弹窗立即关闭、行内 `tv_hint` 已刷新。`SettingsPage.set_duration` 两者都接受。**不要再把“弹窗内 selected”写死**，否则会误判 Cam_038/039。
- 设置前如果已经是目标值，先切到别的档位再切回，确保真的触发变更。
- 录制后同步可能慢：每 5 分钟复查一次，最多 4 次；仍无新增媒资则失败。
- 9Min/12Min 单条很慢（registry 超时 1200 秒），不要并发跑；Cam_040 曾因单次执行窗口到点未跑完，不是脚本失败。

## 录制批次工具

```powershell
.\run_media_batch.cmd
```

计划字段（`normalize` 校验）：

| 字段 | 规则 |
|---|---|
| `video` / `photo` | 至少选一个 |
| `video_count` / `photo_count` | 1~99 |
| `durations` | 从 `15s/30s/1min/3min/9min/12min` 选，按短到长执行 |
| `import_media` | 是否导入并校验 |
| `surface` | `home` 或 `gallery` |

执行物在 `runs/media/<run_id>/`：

- `plan.json`、`report.json`、`report.html`、`steps.jsonl`；
- 截图/XML（因为设置了 `GLASSES_EVIDENCE_DIR`）；
- `report.json` 的 `verification`：`PASS/FAIL/PARTIAL/SKIPPED`，含视频时长、分辨率、文件大小、未读到数量。

批次开始前要求 App 已完成登录/配对/引导；停在未绑定或引导页会直接 `TestBlocked`，不会替你修复。

`MediaInspector` 只认原始拍摄文件名（15~20 位时间戳 + 媒体后缀），排除 `*_cover.jpg` 和 `first_frame_*.png`。不要把这些派生文件算成媒资。

## 排查顺序

1. 先确认眼镜上报计数和首页卡片是否一致；不一致先查同步/连接。
2. 导入失败看卡片标题、进度、`connection failed`，以及 `import-not-completed` 截图。
3. 数量对不上时读数据库 `file_metadata`，不要反复点击导入。
4. 文件时长/分辨率不对时看 `runs/media/.../report.json` 的 verification，确认是拍摄、同步还是导入环节。
5. 删除/下载/分享必须用数据库或 MediaStore 的新增/减少做判据，Toast 只能作辅助；下载 0 新增先查 logcat `already in gallery, no need to save again`，确认是不是前置媒资已保存过。

## 维护

- 改 GalleryPage 的计数、导入、批量态、下载/分享判据时更新本页。
- 新增媒资类型或时长档位时，同时改 `studio/ble_commands.py`、`studio/media_batch.py`、用例和配置。
- 最后核对：2026-12-08（补充下载前置与 SPACE_048 复盘；SPACE_048 真机单跑 PASS）。
