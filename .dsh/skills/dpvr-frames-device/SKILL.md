---
name: dpvr-frames-device
description: 处理设备、ADB、Appium 会话、前台恢复、系统弹窗、权限、语言或 App 安装升级等基础设施问题时使用。也用于换手机/换眼镜后的首次接入与排查。
---

# 设备与 Appium 基础设施

这一层只解决“能不能稳定看到并操作真实页面”。业务判断不写在这里；页面对象（`studio/*.py`）也不应该各自复制兼容代码。

## 换手机后（2026-12-10 换到 Pixel 6a）

- 手机 serial 变了：`work/tmp/run_one.py` 已改成自动识别唯一在线设备，多台时用环境变量 `GLASSES_PHONE` 指定。
- **Appium 必须在完全权限下启动**：沙箱内 Appium 调 adb 会 `spawn EPERM`，会话报 "Could not find a connected Android device in 20000ms"。日志里能看到 `Error while getting connected devices. Original error: spawn EPERM`。
- Pixel 6a 实测：Android 16、`persist.sys.locale=en-US`，adb 直接可用，不需要额外装驱动。
- 截屏别用 `adb exec-out screencap -p > file`（PowerShell 会破坏二进制），改成设备内截图再 `adb pull`。

## 设备角色

| 角色 | 作用 | 典型值 |
|---|---|---|
| 手机 | 跑 App、Appium 会话、ADB 证据 | `RFCX916QS9M`（SM_S921U） |
| 眼镜 | OTA 等需要 USB/ADB 的用例；其余场景只走蓝牙 | `DPVR G1_7BAF` |

- 手机和眼镜不能是同一 serial。
- 眼镜不是每条用例都需要；注册表 `glasses_adb_required` 为 true 且工作台没选眼镜时，runner 直接 BLOCKED。
- 眼镜蓝牙名称必须与 App/系统里显示的一致；配对和 OTA 都用它做精确匹配。

## ADB

`studio/devices.py`：

```python
Adb().devices()                 # [Device(serial, state, model)]
Adb().online(serial)            # state == device
Adb().shell(serial, 'getprop', 'ro.product.model')
Adb().preflight(phone, glasses, package)   # 校验在线、包已安装、角色不重复
Adb().evidence(serial, folder)  # 抓 phone.png + phone-logcat.txt
```

- `Adb.__init__` 依赖 `adb` 在 PATH；失败会明确报错。工作台的 SDK 查找顺序见 `service.android_sdk`。
- Windows 下所有子进程带 `CREATE_NO_WINDOW`，避免黑框。
- 需要长期保留的 ADB 输出写进证据目录，不要只打印到控制台。

## Appium 会话

`Android.connect()` 的 capabilities：

- `platformName=Android`、`automationName=UiAutomator2`
- `appium:udid=<phone>`、`appium:appPackage=com.dpvr.frames.android`
- `noReset=True`、`autoLaunch=False`、`newCommandTimeout>=900`
- **不传 appActivity**：SplashActivity 会自行结束，带上它可能在会话恢复时把 App 带回桌面。

前台恢复统一走 `ensure_foreground()`，不要用 `activate_app`，也不要直接启动 SplashActivity。

### Appium 3.x 兼容层

`_ensure_focus_properties()` 会探测当前 driver 是否还提供 `current_package/current_activity`、`findElements` 的 `{using,value}` 格式、`WebElement.text/is_displayed`、子元素查找和 `get_window_size`。失效时：

- 用 `adb shell dumpsys window` 的 `mCurrentFocus` 解析前台包名/Activity；
- 把 `findElements` 改成 `{strategy, selector}`；
- 用 `get_attribute` 兜底 `text/displayed/enabled`；
- 用 `wm size` 兜底窗口尺寸。

这段是“全局兼容补丁”。新增定位方式时先确认它在当前 Appium 版本可用；不要在单条用例里复制一套 driver 兼容代码。

### 前台判定

`ensure_foreground()` 只相信 ADB 看到的实际焦点：

- 前台是权限控制器（`permissioncontroller`/`com.lbe.security.miui`）时先处理弹窗；
- 通知栏/锁屏（`NotificationShade`）会唤醒、收通知栏、dismiss keyguard；
- 正常前台必须是目标包且不是 SplashActivity；
- SplashActivity 仅在真实显示首次隐私协议（`ll_user_privacy/tvPolicyTitle/tv_agree`）时算合法；
- 不在前台时用 Launcher Intent：`monkey -p <package> -c android.intent.category.LAUNCHER 1`；
- 分享面板残留（`com.android.intentresolver`）先按返回退出。

如果页面明显在前台但 `current_package` 滞后，以 ADB 焦点为准。Samsung Android 14 必须用完整 `dumpsys window`，`dumpsys window windows` 可能没有 `mCurrentFocus`。

## 弹窗与权限

`studio/popups.py` 的 `PopupGuard` 在每次 `Android.wait` 时自动尝试处理：

| 类型 | 识别 | 动作 |
|---|---|---|
| 首次隐私协议 | 目标包 + `ll_user_privacy/tvPolicyTitle` + `tv_agree` | 点 Agree；可用 `preserve.add('first_launch')` 保留给用例断言 |
| 系统权限 | 文案 “Allow X to …”，包为 android/权限控制器/小米安全 | 选 Precise（定位）、Allow all（照片）、允许 |
| 蓝牙配对 | 标题 “Pair with …?” + 设备名精确匹配 | 点 Pair；设备名不符直接 BLOCKED |
| App 更新 | `New Update` | 点 Cancel |
| 固件更新 | `Firmware Update` | 点 Cancel；但如果当前是固件详情整页（有 `top_bar_back`）则不处理 |
| 遗留 Binding Failed | 非配对进行中 | 点 OK 清理上一条的弹窗 |

规则来自 `configs/catalog.json` 的 `popup_rules`。安全约束：

- 蓝牙配对必须校验目标眼镜名（`contains_device`），不允许盲点。
- 已识别但按钮不唯一/缺失时抛 `TestBlocked`，保留现场，不要猜。
- 同一轮连续处理超过 6 次弹窗会停止当前用例，防止死循环。
- 配对用例进行中要设置 `android.popups.pairing_active=True`，否则 Binding Failed 可能被提前清掉。
- 一次性页面判断（Activity、元素快照）前先调 `android.settle()`：它只跑弹窗处理、不轮询页面状态，用于 `on_tutorial()`、`GuidePage.begin()/done_to_home()`、`enter_guide()` 这类地方。弹窗盖住页面时（典型：绑定后才弹的系统蓝牙确认框），裸快照会把「被遮挡」判成「页面不对」。`wait()` 内部已逐轮处理，不用再套 `settle()`。

## 语言

`studio/locale.py:ensure_system_english` 在每轮执行前把手机系统语言切到英文。App 文案和用例断言默认按英文写；中文只作为兼容候选（`text_any('Setting','设置')`）。

换手机后先确认系统语言和 App 语言；不要假设配置里的 `locale=en` 已经生效。

## Appium 服务

`studio/service.py`：

- `status()` 检查 `http://127.0.0.1:4723/status`。
- `start(root)` 找 SDK（环境变量、`configs/environment.json`、`.tools/android-sdk`、`%LOCALAPPDATA%\Android\Sdk`、adb 同级的 platform-tools 父目录），启动 `appium --address 127.0.0.1 --port 4723`，最长等 90 秒，日志写 `runs/appium-service.log`。
- `restart_stale_sdk(root)` 只在 4723 监听进程命令行确实含 appium 时重启，避免误杀其他服务。

常见错误：

- “The Android SDK root folder … does not exist”：旧 Appium 进程继承了已删除的 SDK 路径。重跑环境脚本或重启 Appium；会话层会自动尝试一次。
- “Appium Settings app is not running”：自动授权 `io.appium.settings` 粗略位置并重启该应用；仍失败查小米后台自启动/权限。
- 端口被非 Appium 占用：不要自动杀，先人工确认。

## 安装与升级

`studio/pgyer.py`：

- `resolve_build(page, version, build, variant)` 从蒲公英历史构建解析 build key；
- `download` 支持 Range 续传、每次重取临时安装 URL、校验 zip/APK 完整；
- `install(serial, apk, package)` 传入 package 时先卸载再全新安装，并核对 `Success`；
- 小米/HyperOS 会弹 10 秒 USB 安装确认，安装函数会轮询 `com.miui.permcenter.install.AdbInstallActivity` 并点安装；
- 安装失败信息带厂商、返回码、是否见到弹窗和点击次数。

执行层每次都会强制重装并核对 `versionName`；不要把“安装失败”继续归因到用例。

## 配置与型号

`studio/config.py`：

- `catalog(root)` 读 `configs/catalog.json`；
- `resolve(root, product, model)` 合并 common + 产品 + 型号；
- `model_from_name(root, name)` 用产品 `name_pattern` 从蓝牙名识别型号；
- `resolve_device(root, product, model, name)` 再按实际名称纠正型号。

Frame 的 `name_pattern` 是 `DPVR\s+(G1|G3|G6)_[^\s]+`。名称不匹配会直接报错；不要绕过型号校验，否则会出现“用 G1 跑 G3 用例却判通过”的假结果。

能力值只允许 `true/false/null`：false → NOT_APPLICABLE，null → BLOCKED。

## 证据与日志

- 每个 `android.log(event, detail)` 会写 `steps.jsonl`，并默认抓当前截图 + XML。
- `capture(label)` 生成递增编号文件；失败等待会自动抓 `wait-failed`。
- 每条用例结束由 `Android.close()` 导出 `case-logcat.txt`；整批只在第一条用例前清一次 logcat。
- 失败时 runner 额外调用 `Adb.evidence` 抓 `phone.png` 和最近 1.2 万行 logcat。

排障顺序：先看 `pytest.log` 的最后断言 → 看失败步骤的 png/xml → 看 `steps.jsonl` 时间线 → 再看 logcat。不要只看最终状态。

## 换机/换眼镜接入检查

1. `adb devices -l` 确认手机和眼镜 serial、状态。
2. 记录手机厂商、型号、Android 版本、系统语言；眼镜完整蓝牙名。
3. 确认 App 包名/版本，跑一次安装并核对 `versionName`。
4. 起 Appium，读一次真实 UI 树，确认首页/配对页元素与 `configs/catalog.json` 一致。
5. 跑一条最小用例（如 ENV 诊断或 `Cam_038` 之外的短用例），看证据目录。
6. 只对已观察到的厂商差异加分支，并保留原有三星/小米路径。

## 维护

- 改 Appium 兼容、前台规则、弹窗规则或安装流程时更新本页。
- 最后核对：2026-12-03（Samsung SM-S921U + G1，Appium 3.3.0）。
