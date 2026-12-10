# DPVR Frame App 重启与 BLE 回连测试

## 运行

双击 `运行Frames回连测试.cmd`，自动跑 3 轮，结束后打开报告目录。
运行前：手机 USB 连好、App 已安装、眼镜已绑定并开机，测试中不要碰手机。

## 改次数

右键 `.cmd` → 编辑，改这一行的数字：

```
--rounds 3
```

## 换设备

右键 `.cmd` → 编辑，改这一行的尾号：

```
--glasses 7BAF
```

尾号怎么查：双击 `scan设备.cmd`，看输出里的 `MAC尾=` 一列。
比如显示 `DPVR G3_1234  MAC尾=XX-12-34`，就改成 `--glasses 1234`。

换手机（多台同时连着）：在 `.cmd` 命令末尾加 `--device 序列号`，序列号用 `scan设备.cmd` 查。

## 结果怎么看

命令行会直接打印每轮结果，`PASS` 就是成功：

```
第 1 轮：PASS | APP回连 10895 ms | UI connected | 崩溃 0 | 进程 存活
```

详细报告在 `runs\<时间戳>\report.json`。

## 成功判据

以 **App 界面显示眼镜已连接** 为准（眼镜名 + 电量 + 功能卡片同时出现），不看蓝牙 ACL 状态 —— ACL 连上时 App 可能还在 Connecting。

## HCI log

双击脚本已默认开启，每轮自动存两种日志：

1. **每轮 HCI 层日志**：`runs\<时间戳>\evidence\round_XX\hci_logcat.txt`（蓝牙协议栈 logcat，即时可用）
2. **标准 btsnoop 抓包**：`runs\<时间戳>\hci\btsnoop_hci.log`（Wireshark 可直接打开），整轮结束后抓一次 bugreport 提取，约 20-30 秒

注意：手机是生产版（不能 root），btsnoop 只能靠 bugreport 提取；抓取期间 ADB 可能掉线，脚本会自动重启 ADB 恢复。若报告里 `hci_bugreport.status` 为 `ERROR`，多为 USB 不稳，重跑即可。

## 文件

- `运行Frames回连测试.cmd` — 双击运行（改次数/改眼镜都在这里）
- `scan设备.cmd` — 双击查设备序列号和眼镜 MAC 尾号
- `frames_ble_reconnect.py` — 底层脚本（HCI log 参数：`--hci-bugreport`，默认双击已开启）
- `runs\` — 报告目录（含每轮 hci_logcat.txt 和 hci/btsnoop_hci.log）
