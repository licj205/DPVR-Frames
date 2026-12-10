#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DPVR Frame App 重启（强杀进程）—— BLE 回连、回连时长、异常崩溃检测

前提（由使用者保证）：
- DPVR Frame App 已安装（release/debug 均可），眼镜（G1/G3/G6）已在 APP 内绑定成功。
- 本脚本只做检测，不安装/卸载 APP、不修改绑定、不清理数据。

重启方式（每轮都真正杀掉进程再启动）：
- am force-stop -> 若进程仍在则 kill -9 -> 轮询 pidof 确认进程消失 -> 重新启动。
- 每轮把实际使用的杀进程方式（force-stop / kill-9）记入报告 kill_mode 字段。

检测方式（不依赖系统 Bonded 列表，因为 APP 绑定与系统 bond 可能不同步）：
- 目标眼镜：按名称/MAC 尾号（如 G1 或 7BAF）从 dumpsys 全部设备段识别。
- 回连成功判据：APP 界面进入「已连接」状态（uiautomator dump 同时出现
  devices_title 眼镜名 + tv_battery_percent 电量 + 功能卡片如 Visual Search），
  而不是蓝牙 ACL 层的 connected —— ACL 连上时 APP 可能仍在 Connecting。
- ACL 事件（aclStateChangeCallback）只作为链路层参考事件记录，不作为成功判据。
- 回连时长：从发出启动 APP 命令到 APP 界面首次显示「已连接」的耗时。
- 崩溃/ANR：按轮读取 Android 崩溃记录，核对目标进程名，并检查进程存活。
- HCI log（两种）：
  1) 每轮从主 logcat 过滤蓝牙协议栈 tag，存 evidence/round_XX/hci_logcat.txt（即时）。
  2) 标准 btsnoop（Wireshark 可打开）：生产版无 root 无法直接 pull /data/misc/bluetooth/logs，
     只能通过 adb bugreport 提取 FS/data/misc/bluetooth/logs/btsnoop_hci.log，
     在整轮测试结束后抓一次（--hci-bugreport），存到输出根目录 hci/。

用法：
    python frames_ble_reconnect.py scan --device <序列号>
    python frames_ble_reconnect.py run --package com.dpvr.frames.android \
        --device <序列号> --glasses 7BAF --rounds 3 --out runs
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

STATUS_PASS, STATUS_FAIL = "PASS", "FAIL"
STATUS_BLOCKED, STATUS_ERROR, STATUS_INTERRUPTED = "BLOCKED", "ERROR", "INTERRUPTED"

MAC_RE = re.compile(r"(?:[0-9A-Fa-fXx]{2}:){5}[0-9A-Fa-fXx]{2}")

# logcat 中蓝牙协议栈/HCI 层 tag（用于每轮 HCI 层日志过滤）
HCI_TAGS = ("bt_btm", "bt_btm_ble", "bthal", "bt_hci", "btif", "bt_gd_shim",
            "bt_shim", "bluetooth", "BluetoothLeScanner", "BluetoothActiveDeviceManager",
            "droid.bluetooth", "GRIL-BluetoothSar")


class TestError(Exception):
    pass


class Adb:
    def __init__(self, serial: Optional[str] = None):
        self.bin = shutil.which("adb")
        if not self.bin:
            raise TestError("PATH 中找不到 adb。")
        self.serial = serial

    def base(self) -> List[str]:
        return [self.bin] + (["-s", self.serial] if self.serial else [])

    def run(self, args: List[str], timeout: int = 30, retries: int = 2,
            check: bool = True) -> str:
        last = ""
        for attempt in range(retries + 1):
            try:
                p = subprocess.run(self.base() + args, capture_output=True, text=True,
                                   encoding="utf-8", errors="replace", timeout=timeout)
            except subprocess.TimeoutExpired:
                last = "adb 命令超时：%s" % " ".join(args)
                continue
            if p.returncode == 0:
                return p.stdout
            if not check:
                return p.stdout
            last = "adb 失败(%d)：%s | %s" % (
                p.returncode, " ".join(args), (p.stderr or p.stdout).strip())
            if "not found" in last or "offline" in last:
                time.sleep(2)
                continue
            break
        raise TestError(last)

    def shell(self, cmd: str, timeout: int = 30) -> str:
        return self.run(["shell", cmd], timeout=timeout)

    def devices(self) -> List[str]:
        out = self.run(["devices"])
        return [l.split()[0] for l in out.splitlines()[1:]
                if len(l.split()) >= 2 and l.split()[1] == "device"]

    def resolve(self) -> str:
        ds = self.devices()
        if not ds:
            raise TestError("没有在线的 ADB 设备。")
        if self.serial:
            if self.serial not in ds:
                raise TestError("指定设备 %s 不在线。" % self.serial)
            return self.serial
        if len(ds) > 1:
            raise TestError("多台设备在线，请用 --device 指定：%s" % ", ".join(ds))
        self.serial = ds[0]
        return self.serial

    def installed(self, pkg: str) -> bool:
        return ("package:" + pkg) in self.shell("pm list packages %s" % pkg)

    def pids(self, pkg: str) -> List[str]:
        # pidof 在进程不存在时返回退出码 1，这是正常情况，不当作命令失败
        out = self.run(["shell", "pidof %s" % pkg], check=False).strip()
        return out.split()

    def pid(self, pkg: str) -> Optional[str]:
        ps = self.pids(pkg)
        return ps[0] if ps else None

    def kill_app(self, pkg: str, wait: float = 5) -> str:
        """强杀 App 进程：force-stop -> kill -9 兜底 -> 确认进程消失。

        返回实际使用的杀进程方式（force-stop / kill-9），供报告记录。
        """
        mode = "force-stop"
        self.shell("am force-stop %s" % pkg)
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if not self.pid(pkg):
                return mode
            time.sleep(0.2)

        # force-stop 后进程仍在：用 kill -9 强杀兜底
        pids = self.pids(pkg)
        if pids:
            self.shell("kill -9 %s" % " ".join(pids[:10]))
            mode = "kill-9"
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if not self.pid(pkg):
                return mode
            time.sleep(0.2)
        raise TestError("无法杀掉 App 进程 %s（kill -9 后 pidof 仍有进程）" % pkg)

    def dumpsys_bt(self) -> str:
        return self.shell("dumpsys bluetooth_manager", timeout=45)


class LogcatStream:
    def __init__(self, adb: Adb):
        self.adb, self.lines = adb, deque(maxlen=30000)
        self._p: Optional[subprocess.Popen] = None
        self._t: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def start(self) -> None:
        self._p = subprocess.Popen(self.adb.base() + ["logcat", "-v", "threadtime",
                                                       "-b", "main,crash"],
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   text=True, encoding="utf-8", errors="replace", bufsize=1)
        self._t = threading.Thread(target=self._read, daemon=True)
        self._t.start()

    def _read(self) -> None:
        assert self._p and self._p.stdout
        for line in self._p.stdout:
            if self._stop.is_set():
                break
            self.lines.append(line.rstrip("\n"))

    def snapshot(self) -> List[str]:
        return list(self.lines)

    def stop(self) -> None:
        self._stop.set()
        if self._p:
            try:
                self._p.terminate()
                self._p.wait(timeout=5)
            except Exception:
                self._p.kill()
        if self._t:
            self._t.join(timeout=3)


def mkey(mac: str) -> str:
    return "-".join(mac.upper().split(":")[3:]) if ":" in mac else mac.upper()


def collect_devices(dumpsys: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for line in dumpsys.splitlines():
        m = MAC_RE.search(line)
        if not m:
            continue
        mac = m.group(0)
        after = line.split("=>", 1)[1] if "=>" in line else line[m.end():]
        if "=>" not in line and not re.match(r"^\s*\[\s*(?:DUAL|LE|BR/EDR)\s*\]", after):
            continue
        nm = re.search(r"\]\s+([^\[\]]+?)\s*$", after)
        name = nm.group(1).strip() if nm else ""
        acl = re.search(r"\[ACL BR/EDR:([YN])\s+LE:([YN])\]", line)
        out.append({
            "mac": mac, "key": mkey(mac), "name": name,
            "acl_le": acl.group(2) == "Y" if acl else False,
            "acl_br": acl.group(1) == "Y" if acl else False,
        })
    return out


def find_target(dumpsys: str, keywords: List[str], log_lines: List[str]) -> Optional[Dict[str, Any]]:
    devices = collect_devices(dumpsys)
    low = [k.lower() for k in keywords]
    matched = [d for d in devices
               if d["name"] and any(k in d["name"].lower() or k in d["mac"].lower() for k in low)]
    for k in low:
        for d in matched:
            if len(k) >= 4 and k in d["mac"].lower():
                return d
    for d in matched:
        if d["acl_le"]:
            return d
    if matched:
        return matched[0]
    for line in reversed(log_lines):
        if any(k in line.lower() for k in low) and MAC_RE.search(line):
            mac = MAC_RE.search(line).group(0)
            name = next((x for x in keywords if x.lower() in line.lower()), "")
            return {"mac": mac, "key": mkey(mac), "name": name,
                    "acl_le": False, "acl_br": False}
    return None


def acl_event(line: str, target: Optional[Dict[str, Any]]) -> Optional[str]:
    m = MAC_RE.search(line)
    if not m or "aclStateChangeCallback" not in line:
        return None
    if target and mkey(m.group(0)) != target["key"]:
        return None
    if not ("transport:LE" in line or "tranport:LE" in line):
        return None
    if "State:Connected" in line:
        return "connected"
    if "State:Disconnected" in line:
        return "disconnected"
    return None


# threadtime 格式中，进程归属取自 Android 诊断记录的结构化字段。
CRASH_RECORD = re.compile(
    r"^\d\d-\d\d\s+[\d:.]+\s+\d+\s+\d+\s+[VDIWEFA]\s+(\w+)\s*:\s*(.*)$")
PROCESS_FIELDS = {
    "AndroidRuntime": re.compile(r"Process:\s*([^,\s]+),\s*PID:\s*\d+\b"),
    "DEBUG": re.compile(r"(?:Cmdline:\s*|pid:\s*\d+,\s*tid:.*?>>>\s*)([^\s]+)"),
    "ActivityManager": re.compile(r"ANR in\s+([^\s(]+)"),
    "libc": re.compile(r"Fatal signal .*?\bpid \d+ \(([^)]+)\)"),
    "am_crash": re.compile(r"\[\s*\d+,\s*\d+,\s*([^,\s]+),"),
    "am_anr": re.compile(r"\[\s*\d+,\s*\d+,\s*([^,\s]+),"),
}


def find_crashes(lines: List[str], pkg: str) -> List[str]:
    hits: List[str] = []
    for line in lines:
        record = CRASH_RECORD.match(line)
        if not record:
            continue
        tag, message = record.groups()
        field = PROCESS_FIELDS.get(tag)
        process = field.match(message) if field else None
        if process and process.group(1).split(":", 1)[0] == pkg:
            hits.append(line.strip()[:400])
    return hits[:15]


def filter_hci_log(lines: List[str]) -> List[str]:
    """从 logcat 行里过滤蓝牙协议栈/HCI 层日志。"""
    out: List[str] = []
    for line in lines:
        # threadtime 格式："11-25 11:40:13.362  13126 13153 V bt_btm_ble: ..."
        if not any(tag in line for tag in HCI_TAGS):
            continue
        out.append(line.strip())
    return out


def _restart_adb(adb: Adb) -> None:
    """bugreport 执行后 adbd 常重启，重启本地 adb server 恢复连接。"""
    try:
        subprocess.run([adb.bin, "kill-server"], capture_output=True, timeout=10)
        time.sleep(1)
        subprocess.run([adb.bin, "start-server"], capture_output=True, timeout=15)
        time.sleep(1)
    except Exception:
        pass


def extract_btsnoop(adb: Adb, folder: Path, timeout: int = 180) -> Dict[str, Any]:
    """通过 adb bugreport 提取标准 btsnoop HCI log（Wireshark 可打开）。

    生产版无 root 无法直接 pull /data/misc/bluetooth/logs，
    但 bugreport 会以 shell 权限把日志打包进 zip 的 FS/data/misc/bluetooth/logs/。
    返回提取结果字典。
    """
    info: Dict[str, Any] = {"status": "SKIP", "files": [], "note": ""}
    hci_dir = folder / "hci"
    hci_dir.mkdir(exist_ok=True)
    # adb bugreport 对含空格的目标路径会失败，先落到临时无空格路径再取回
    import tempfile
    tmp_dir = Path(tempfile.gettempdir()) / ("vr_hci_%d" % int(time.time()))
    tmp_dir.mkdir(exist_ok=True)
    tmp_zip = tmp_dir / "bugreport.zip"

    try:
        print("  正在抓取 bugreport 提取 btsnoop（约 20-30 秒，请勿拔线）……")
        # bugreportz 在设备上生成 zip（stdout 可能静默），不经 ADB 传输大文件；
        # 之后从 bugreports 目录取最新 zip 单独 pull（短、可重试），稳定得多。
        adb.run(["shell", "bugreportz"], timeout=timeout, retries=1, check=False)
        br_dir = "/data/user_de/0/com.android.shell/files/bugreports"
        # bugreportz 执行后 adbd 常重启，导致后续命令掉线；等待并重启 adb server 恢复
        time.sleep(2)
        for attempt in range(3):
            try:
                listing = adb.run(["shell", "ls -t %s/*.zip" % br_dir],
                                  timeout=15, retries=1, check=False)
                if listing.strip():
                    break
            except TestError:
                pass
            _restart_adb(adb)
            time.sleep(2)
        zips = [l.strip() for l in listing.splitlines() if l.strip().endswith(".zip")]
        if not zips:
            info["status"] = "ERROR"
            info["note"] = "bugreportz 未在设备上生成 zip（ADB 掉线或未开启）"
            return info
        # ls -t 倒序：第一个可能正在生成（不完整），逐个 pull 并校验 zip 完整性
        valid_zip = False
        for zpath in zips[:5]:
            if tmp_zip.exists():
                tmp_zip.unlink()
            adb.run(["pull", zpath, str(tmp_zip)], timeout=90, retries=2, check=False)
            if tmp_zip.exists() and tmp_zip.stat().st_size > 100000 \
                    and zipfile.is_zipfile(tmp_zip):
                valid_zip = True
                break
        if not valid_zip:
            info["status"] = "ERROR"
            info["note"] = "bugreport zip pull 失败或文件不完整（ADB 掉线）"
            return info

        targets = ("FS/data/misc/bluetooth/logs/btsnoop_hci.log",
                   "FS/data/misc/bluetooth/logs/btsnoop_hci.log.last",
                   "FS/data/misc/bluetooth/logs/btsnoop_hci.pcap")
        with zipfile.ZipFile(tmp_zip) as zf:
            names = set(zf.namelist())
            for t in targets:
                if t not in names:
                    continue
                data = zf.read(t)
                if not data.startswith(b"btsnoop"):
                    continue
                out_name = t.split("/")[-1]
                dest = hci_dir / out_name
                dest.write_bytes(data)
                info["files"].append({"name": out_name, "bytes": len(data),
                                      "path": str(dest)})
        if info["files"]:
            info["status"] = "PASS"
            info["note"] = "标准 btsnoop 格式，可用 Wireshark 打开；如无数据请先在开发者选项开启蓝牙 HCI snoop log"
        else:
            info["status"] = "BLOCKED"
            info["note"] = "bugreport 中未找到 btsnoop 文件（请确认已开启开发者选项的蓝牙 HCI snoop log）"
    except TestError as e:
        info["status"], info["note"] = "ERROR", str(e)
    except (zipfile.BadZipFile, OSError) as e:
        info["status"], info["note"] = "ERROR", "bugreport 解压失败：%s" % e
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return info


# APP 业务层「已连接」判据：眼镜名 + 电量 + 至少一个功能卡片
UI_FEATURES = ("Visual Search", "Translation", "Recorder", "Voice Assistant",
               "Wake up Google Assistant", "Touchpad Gesture Guide",
               "Button Gesture Guide")


def app_ui_state(adb: Adb) -> Dict[str, Any]:
    """用 uiautomator dump 判定 Frame App 业务层连接状态。

    connected  : 眼镜名(devices_title) + 电量(tv_battery_percent) + 功能卡片同时出现
    connecting : 出现 Connecting/连接中，或有眼镜名但读不到电量
    unknown    : dump 失败 / 界面未就绪
    """
    out: Dict[str, Any] = {"state": "unknown", "title": None, "battery": None,
                           "features": [], "reason": ""}
    try:
        xml = adb.run(["exec-out", "uiautomator", "dump", "/dev/tty"],
                      timeout=20, check=False, retries=1)
    except TestError as e:
        out["reason"] = "UI dump 失败：%s" % e
        return out
    if "<hierarchy" not in xml:
        out["reason"] = "UI dump 无 hierarchy 内容（可能界面未就绪或 ADB 掉线）"
        return out

    title, battery, texts = None, None, []
    for node in re.findall(r"<node[^>]*>", xml):
        tm = re.search(r'text="([^"]*)"', node)
        rm = re.search(r'resource-id="([^"]*)"', node)
        t = tm.group(1) if tm else ""
        rid = rm.group(1) if rm else ""
        if t:
            texts.append(t)
        if "devices_title" in rid and t:
            title = t
        if "tv_battery_percent" in rid and re.match(r"^\d{1,3}%$", t):
            battery = t
    out["title"], out["battery"] = title, battery
    out["features"] = [t for t in texts if t in UI_FEATURES]

    if title and battery and out["features"]:
        out["state"] = "connected"
        return out
    if any("connecting" in t.lower() or "连接中" in t for t in texts):
        out["state"] = "connecting"
        out["reason"] = "APP 界面显示 Connecting / 连接中"
        return out
    if title and not battery:
        out["state"] = "connecting"
        out["reason"] = "APP 显示眼镜名但无电量（业务层未就绪）"
        return out
    out["reason"] = "APP 界面未显示已连接眼镜（title=%s battery=%s）" % (title, battery)
    return out


def out_dir(base: str) -> Path:
    root = Path(base).resolve()
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    p = root / stamp
    n = 1
    while p.exists():
        p = root / ("%s_%02d" % (stamp, n))
        n += 1
    p.mkdir()
    (p / "evidence").mkdir()
    return p


def cmd_scan(a: argparse.Namespace) -> int:
    adb = Adb(a.device)
    serial = adb.resolve()
    dump = adb.dumpsys_bt()
    devs = collect_devices(dump)
    con = re.search(r"Connected devices:\s*(\d+)", dump)
    state = re.search(r"^\s+State:\s+(\S+)", dump, re.M)
    print("手机：%s | 蓝牙：%s | Connected devices：%s"
          % (serial, state.group(1) if state else "?", con.group(1) if con else "?"))
    for d in devs:
        print("  - %-20s MAC尾=%-8s LE=%s BR=%s"
              % (d["name"] or "(无名称)", d["key"], d["acl_le"], d["acl_br"]))
    return 0


def cmd_run(a: argparse.Namespace) -> int:
    folder = out_dir(a.out)
    adb = Adb(a.device)
    serial = adb.resolve()

    if not adb.installed(a.package):
        raise TestError("APP 未安装：%s" % a.package)
    initial_dump = adb.dumpsys_bt()
    stream = LogcatStream(adb)
    stream.start()
    time.sleep(1)
    target = find_target(initial_dump, a.glasses, stream.snapshot())

    manifest = {
        "started": datetime.now().isoformat(timespec="seconds"),
        "phone": serial, "package": a.package, "glasses_keywords": a.glasses,
        "target": target, "rounds": a.rounds, "output": str(folder),
        "premise": "APP 已安装、眼镜已在 APP 内绑定成功（脚本不负责绑定）",
        "success_criteria": "APP 界面出现眼镜名(devices_title)+电量(tv_battery_percent)+功能卡片，"
                            "蓝牙 ACL connected 仅作参考",
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    if not target:
        stream.stop()
        raise TestError("未找到目标眼镜 %s，请用 --glasses 传名称/MAC 尾号（如 G1、7BAF）。"
                        % ", ".join(a.glasses))
    print("目标眼镜：%s（MAC 尾 %s）" % (target["name"], target["key"]))
    print("即将开始 %d 轮 App 重启（强杀进程 + 重新启动）测试，请勿操作手机……" % a.rounds)

    results: List[Dict[str, Any]] = []
    try:
        for i in range(1, a.rounds + 1):
            ev = folder / "evidence" / ("round_%02d" % i)
            ev.mkdir()
            rec: Dict[str, Any] = {"round": i, "status": STATUS_ERROR,
                                   "reconnect_ms": None, "acl_connected_ms": None,
                                   "crashes": [], "process_alive": None,
                                   "kill_mode": None, "events": [],
                                   "ui_states": [], "ui_final": None,
                                   "hci_log_lines": 0}
            try:
                round_start = adb.shell("date '+%m-%d %H:%M:%S.%3N'").strip()
                rec["kill_mode"] = adb.kill_app(a.package, a.kill_wait)
                time.sleep(a.cooldown)

                base = stream.snapshot()[-800:]
                last_state = ("disconnected"
                              if any(acl_event(x, target) == "disconnected" for x in base)
                              else "unknown")
                if last_state == "connected":
                    for _ in range(int(8 / 0.5)):
                        time.sleep(0.5)
                        if any(acl_event(x, target) == "disconnected"
                               for x in stream.snapshot()[-30:]):
                            last_state = "disconnected"
                            break
                rec["baseline_ble"] = last_state

                time.sleep(0.3)
                cursor = len(stream.snapshot())
                t0 = time.monotonic()
                adb.shell("monkey -p %s -c android.intent.category.LAUNCHER 1" % a.package)

                acl_connected_at = None   # 链路层事件，仅作参考
                ui_connected_at = None    # 业务层判据，真正的回连完成
                last_ui: Dict[str, Any] = {"state": "unknown", "reason": ""}
                ui_samples: List[str] = []
                next_ui_check = 0.0
                deadline = t0 + a.reconnect_timeout
                while time.monotonic() < deadline:
                    # 1) 记录蓝牙 ACL 事件（仅参考，不再作为成功判据）
                    lines = stream.snapshot()
                    for line in lines[cursor:]:
                        evv = acl_event(line, target)
                        if evv:
                            rec["events"].append({"t": line[:23], "state": evv})
                        if evv == "connected" and acl_connected_at is None:
                            acl_connected_at = time.monotonic()
                    cursor = len(lines)

                    # 2) 周期性检查 APP 界面是否真正进入「已连接」
                    now = time.monotonic()
                    if now >= next_ui_check:
                        last_ui = app_ui_state(adb)
                        ui_samples.append(last_ui["state"])
                        if last_ui["state"] == "connected" and ui_connected_at is None:
                            ui_connected_at = now
                        next_ui_check = now + a.ui_poll_interval
                    if ui_connected_at is not None:
                        break
                    time.sleep(a.poll_interval)

                rec["ui_states"] = ui_samples
                rec["ui_final"] = last_ui
                if acl_connected_at is not None:
                    rec["acl_connected_ms"] = int((acl_connected_at - t0) * 1000)

                (ev / "dumpsys_after.txt").write_text(adb.dumpsys_bt(), encoding="utf-8")
                # 使用设备端时钟限定本轮，避免时区差异及上一轮的崩溃重入报告。
                crash_lines = adb.run(["logcat", "-d", "-v", "threadtime", "-T", round_start,
                                       "-b", "main", "-b", "system", "-b", "crash", "-b", "events",
                                       "AndroidRuntime:E", "DEBUG:F", "ActivityManager:E",
                                       "libc:F", "am_crash:I", "am_anr:I", "*:S"]).splitlines()
                logs = stream.snapshot()
                (ev / "logcat.txt").write_text("\n".join(logs[-600:] + crash_lines), encoding="utf-8")
                hci_lines = filter_hci_log(logs)
                (ev / "hci_logcat.txt").write_text("\n".join(hci_lines), encoding="utf-8")
                rec["hci_log_lines"] = len(hci_lines)
                rec["crashes"] = find_crashes(crash_lines, a.package)
                rec["process_alive"] = adb.pid(a.package) is not None
                if ui_connected_at is not None:
                    rec["reconnect_ms"] = int((ui_connected_at - t0) * 1000)

                if rec["crashes"] or not rec["process_alive"]:
                    rec["status"], rec["reason"] = STATUS_FAIL, "崩溃/ANR 或进程未存活"
                elif ui_connected_at is None:
                    rec["status"] = STATUS_FAIL
                    acl_txt = "ACL 已连" if acl_connected_at else "ACL 未连"
                    if last_ui["state"] == "connecting":
                        rec["reason"] = ("APP 仍处于 Connecting 状态（%s），%.0f 秒内未进入已连接界面"
                                         % (acl_txt, a.reconnect_timeout))
                    else:
                        rec["reason"] = ("%.0f 秒内 APP 界面未显示眼镜已连接（%s；%s）"
                                         % (a.reconnect_timeout, acl_txt,
                                            last_ui.get("reason", "")))
                else:
                    rec["status"] = STATUS_PASS
            except TestError as e:
                rec["status"], rec["reason"] = STATUS_ERROR, str(e)
            except KeyboardInterrupt:
                rec["status"] = STATUS_INTERRUPTED
                raise

            results.append(rec)
            (ev / "round.json").write_text(
                json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
            ui_txt = (rec["ui_final"] or {}).get("state", "-")
            print("第 %d 轮：%s | 杀进程 %s | APP回连 %s ms | ACL %s ms | UI %s | 崩溃 %d | 进程 %s | %s"
                  % (i, rec["status"], rec["kill_mode"] or "-",
                     rec["reconnect_ms"] if rec["reconnect_ms"] is not None else "-",
                     rec["acl_connected_ms"] if rec["acl_connected_ms"] is not None else "-",
                     ui_txt, len(rec["crashes"]),
                     "存活" if rec["process_alive"] else "异常",
                     rec.get("reason", "")))
            if i < a.rounds:
                try:
                    adb.kill_app(a.package, a.kill_wait)
                except TestError as e:
                    print("  警告：轮间强杀进程失败：%s" % e)
                time.sleep(a.cooldown)
    except KeyboardInterrupt:
        print("已中断，保存已完成结果。")
    finally:
        stream.stop()
        try:
            adb.kill_app(a.package, a.kill_wait)
        except TestError:
            pass

    # 标准 btsnoop：整轮结束后抓一次 bugreport 提取（生产版无 root 的唯一途径）
    hci_info = {"status": "SKIP", "files": [], "note": "未启用 --hci-bugreport"}
    if a.hci_bugreport and results:
        # logcat 后台流会与 bugreport 争抢 ADB 连接导致掉线，提取前先停掉并等待稳定
        time.sleep(1)
        try:
            adb.run(["shell", "echo alive"], timeout=10, retries=3)
        except TestError:
            pass
        hci_info = extract_btsnoop(adb, folder)
        print("  btsnoop：%s | %s" % (hci_info["status"], hci_info["note"]))

    durations = [r["reconnect_ms"] for r in results if r["reconnect_ms"] is not None]
    summary = {
        "finished": datetime.now().isoformat(timespec="seconds"),
        "target": target, "total": len(results),
        "pass": sum(1 for r in results if r["status"] == STATUS_PASS),
        "fail": sum(1 for r in results if r["status"] == STATUS_FAIL),
        "error": sum(1 for r in results if r["status"] == STATUS_ERROR),
        "reconnect_min_ms": min(durations) if durations else None,
        "reconnect_max_ms": max(durations) if durations else None,
        "reconnect_avg_ms": int(sum(durations) / len(durations)) if durations else None,
        "hci_bugreport": hci_info,
        "rounds": results,
    }
    (folder / "report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n汇总：%d/%d 通过 | APP回连 min %s / max %s / avg %s ms"
          % (summary["pass"], summary["total"],
             summary["reconnect_min_ms"], summary["reconnect_max_ms"],
             summary["reconnect_avg_ms"]))
    print("报告：%s" % (folder / "report.json"))
    return 0 if summary["pass"] == a.rounds else 1


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="DPVR Frame 强杀进程重启与 BLE 回连检测")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="扫描设备与蓝牙状态")
    s.add_argument("--device")
    s.set_defaults(func=cmd_scan)

    r = sub.add_parser("run", help="强杀进程重启 App 并执行回连检测")
    r.add_argument("--package", default="com.dpvr.frames.android", help="Frame 包名")
    r.add_argument("--device", help="手机 ADB 序列号")
    r.add_argument("--glasses", nargs="+", default=["G1"],
                   help="目标眼镜名称/MAC 尾号，如 G1 或 7BAF（Frames 支持 G1/G3/G6）")
    r.add_argument("--rounds", type=int, default=3)
    r.add_argument("--out", default="runs")
    r.add_argument("--reconnect-timeout", type=float, default=60)
    r.add_argument("--poll-interval", type=float, default=0.5,
                   help="轮询 ACL 日志事件的间隔（秒），默认 0.5")
    r.add_argument("--ui-poll-interval", type=float, default=2.0,
                   help="检查 APP 界面是否已连接的间隔（秒），默认 2；判据是界面而非 ACL")
    r.add_argument("--cooldown", type=float, default=3,
                   help="杀进程后等待多久再启动（秒），默认 3")
    r.add_argument("--kill-wait", type=float, default=5,
                   help="等待进程被杀死的超时（秒），默认 5")
    r.add_argument("--hci-bugreport", action="store_true",
                   help="测试结束后抓 bugreport 提取标准 btsnoop HCI log（较慢，约 30 秒）")
    r.set_defaults(func=cmd_run)
    return p


def main() -> int:
    a = parser().parse_args()
    try:
        return a.func(a)
    except TestError as e:
        print("阻塞：%s" % e, file=sys.stderr)
        return 2
    except Exception:
        import traceback
        traceback.print_exc()
        return 3


if __name__ == "__main__":
    sys.exit(main())
