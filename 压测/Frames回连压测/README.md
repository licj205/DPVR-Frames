# DPVR Frame 回连压测（重启 App）

每轮强杀 App 进程再重新启动，测 **App 界面多久回到「已连接」**，并记录崩溃、ANR 和蓝牙 HCI 日志。

包里已自带 Python 和 adb，**同事不需要装任何东西**，解压即用。

---

## 一、开始用

1. 把压缩包**解压到本地磁盘**再运行（不要在压缩包里直接双击）。
2. 手机开 USB 调试并用数据线连电脑；打开 App，首页显示眼镜「已连接」（眼镜名 + 电量）。
3. 双击 **`运行Frames回连测试.cmd`**。

第一次拿到包，建议先双击 **`环境检查.cmd`**，它会显示 Python、adb、手机是否就绪。

> 测试期间不要碰手机。脚本每轮会强杀 App，中途操作会干扰回连时长。

---

## 二、包里有什么

| 文件 | 作用 |
| --- | --- |
| `运行Frames回连测试.cmd` | 双击运行压测 |
| `config.txt` | **改轮次/指定手机就在这里**，不用动 .cmd |
| `scan设备.cmd` | 看手机和眼镜当前状态，排查用 |
| `环境检查.cmd` | 检查 Python / adb / 手机是否就绪 |
| `frames_ble_reconnect.py` | 底层脚本 |
| `runs\\` | 报告目录，每次运行生成一个时间戳子目录 |
| `.tools\\` | 自带的 Python 和 adb，不要删 |

---

## 三、怎么改（都在 config.txt 里改）

打开 **`config.txt`**（记事本即可），只改等号右边的值：

    rounds=3          改轮次，只写数字
    device=           多台手机同时插着时填序列号，只插一台就留空
    glasses=          一般留空；界面读不到眼镜名时才填，例如 glasses=7BAF

> **不要编辑 .cmd**。用记事本改 .cmd 时它可能被存成 Unix 换行，
> cmd 就会把半行当命令执行，窗口里出现「'xxx' 不是内部或外部命令」这类报错。
> 所有可调项都已经挪到 config.txt，改那里就行。

---

## 四、结果怎么看

命令行每轮打印一行：

    第 1 轮：PASS | 杀进程 force-stop | APP回连 10895 ms | ACL 8420 ms | UI connected | 崩溃 0 | 进程 存活

- **PASS** = 该轮成功；**FAIL** = 超时没回到已连接、或有崩溃；**ERROR** = adb 等异常；**INTERRUPTED** = 被人为中断
- 成功判据是 **App 界面出现「眼镜名 + 电量」**（电量是 App 通过蓝牙从眼镜读到的实时值），
  不是蓝牙 ACL 连上（ACL 连上时 App 可能还在 Connecting）。功能卡片只作附加证据记录，
  不参与判定 —— 卡片文案会随 App 语言变化，不能当判据

每轮明细在 `runs\<时间戳>\evidence\round_XX\round.json`，汇总在 `runs\<时间戳>\report.json`：

- `reconnect_ms`：本轮 App 回连耗时（判据同上）
- `acl_connected_ms`：蓝牙链路层连上的耗时，**仅作参考**。Android 14 起多数机型不再输出
  `aclStateChangeCallback`，这一栏可能一直是 `-`，属正常现象，不影响 PASS 判定
- `crashes`：该轮的崩溃/ANR 记录（按进程名核对过）
- `kill_mode`：实际用的杀进程方式（force-stop / kill-9）
- 汇总里的 `pass/fail/error`、`reconnect_min/max/avg_ms`

全部轮次都 PASS 时脚本退出码为 0；否则为 1。

---

## 五、HCI 日志

每次运行会自动存两样：

1. **每轮蓝牙协议栈日志**：`runs\<时间戳>\evidence\round_XX\hci_logcat.txt`
2. **标准 btsnoop 抓包**（Wireshark 可直接打开）：`runs\<时间戳>\hci\btsnoop_hci.log`

第 2 项要跑一次 `adb bugreport`，约 20~30 秒，抓取期间 ADB 可能掉线，脚本会自动重启 adb 恢复。
若报告里 `hci_bugreport.status` 是 `ERROR`，多为 USB 不稳，重跑即可；若是 `BLOCKED`，说明手机没开蓝牙 HCI snoop log（开发者选项里打开）。

---

## 六、常见问题

| 现象 | 原因 / 处理 |
| --- | --- |
| 提示「没找到目标眼镜」 | App 首页没显示已连接的眼镜：可能没登录、没绑定、眼镜没电、或停在引导页。先在 App 里恢复成已连接再跑 |
| 提示「多台设备在线」 | 加 `--device 序列号` 指定手机 |
| 提示「无法杀掉 App 进程」 | 手机厂商的后台限制，去系统设置里允许 App 后台运行/自启后重试 |
| 提示「找不到 adb」 | 压缩包没解压完整，重新解压 |
| 命令窗口中文乱码 | 换一个窗口重开；脚本已设置 UTF-8 |
| 每轮都是 FAIL，但手动看是连上的 | 把该轮 `evidence\round_XX\round.json` 里的 `ui_final.reason` 发出来，是界面判据没命中 |
| **同时开着 Appium（B 包的窗口）时跑 A** | 两者抢手机上的 UiAutomator，界面读取会被打断。跑 A 前先关掉 B 的窗口/Appium 服务 |
| 窗口报「'xxx' 不是内部或外部命令」 | `.cmd` 被记事本改存坏了。重新解压本包，改轮次请改 `config.txt` |

---

## 七、边界

- 只做检测：**不安装/卸载 App、不修改绑定、不清理数据**
- 眼镜必须已经在 App 里绑定成功，脚本不负责配对
- Android 13 以上 `dumpsys` 会把 MAC 掩码成 `XX:XX:XX:XX:7B:AF`，所以脚本不依赖 MAC，以 App 界面为准
