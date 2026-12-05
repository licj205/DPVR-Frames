"""Manage DPVR OTA task state through the test management portal's Livewire UI."""

from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
from http.cookiejar import CookieJar
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

from .ota_targets import TARGET_CONFIG, target_info, task_from_target


DEFAULT_BASE_URL = "https://test.dpvr.com"
PRIVATE_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "ota_private.json"


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.snapshots = []
        self.csrf = ""

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if values.get("wire:snapshot"):
            self.snapshots.append(values["wire:snapshot"])
        if values.get("data-csrf"):
            self.csrf = values["data-csrf"]
        if tag == "meta" and values.get("name") == "csrf-token":
            self.csrf = values.get("content", "")
        if tag == "input" and values.get("name") == "_token":
            self.csrf = values.get("value", "")


class OtaClient:
    """A session-scoped client backed by local configuration or environment variables."""

    def __init__(self, email=None, password=None, config_path=PRIVATE_CONFIG):
        config = json.loads(Path(config_path).read_text(encoding="utf-8")) if Path(config_path).is_file() else {}
        self.base_url = config.get("base_url", DEFAULT_BASE_URL).rstrip("/")
        self.ota_path = config.get("ota_path", "/otas")
        self.list_component = config.get("list_component", "versions.ota-version-list")
        self.email = email or os.environ.get("VISIONRAY_OTA_EMAIL") or config.get("email", "")
        self.password = password or os.environ.get("VISIONRAY_OTA_PASSWORD") or config.get("password", "")
        self.opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        self.csrf = ""
        self.authenticated = False

    def _get(self, path):
        request = Request(self.base_url + path, headers={"Accept": "text/html", "User-Agent": "DPVRFrames-OtaAutomation/1.0"})
        with self.opener.open(request, timeout=30) as response:
            return response.read().decode("utf-8", errors="replace")

    def _component(self, html, name):
        page = _Page()
        page.feed(html)
        token = page.csrf
        if not token:
            for pattern in (r'csrfToken\s*[:=]\s*["\']([^"\']+)',
                            r'csrf-token["\']?\s+content=["\']([^"\']+)',
                            r'content=["\']([^"\']+)["\']\s+name=["\']csrf-token'):
                match = re.search(pattern, html, re.I)
                if match:
                    token = match.group(1)
                    break
        self.csrf = token or self.csrf
        for snapshot in page.snapshots:
            try:
                if json.loads(snapshot).get("memo", {}).get("name") == name:
                    return snapshot
            except json.JSONDecodeError:
                continue
        raise RuntimeError(f"页面未找到 Livewire 组件：{name}")

    def _post(self, snapshot, calls, referer, updates=None):
        if not self.csrf:
            raise RuntimeError("未取得 CSRF 令牌。")
        payload = {"_token": self.csrf, "components": [{"snapshot": snapshot, "updates": updates or {}, "calls": calls}]}
        request = Request(
            self.base_url + "/livewire/update",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "Accept": "application/json", "Origin": self.base_url,
                     "Referer": self.base_url + referer, "X-Livewire": "true", "User-Agent": "DPVRFrames-OtaAutomation/1.0"},
            method="POST",
        )
        with self.opener.open(request, timeout=30) as response:
            answer = json.loads(response.read().decode("utf-8", errors="replace"))
        if answer.get("components") and any(item.get("effects", {}).get("errors") for item in answer["components"]):
            raise RuntimeError("管理台拒绝了操作：" + json.dumps(answer, ensure_ascii=False))
        return answer

    @staticmethod
    def _response_snapshot(answer, component_name):
        for item in answer.get("components", []):
            snapshot = item.get("snapshot", "")
            try:
                if json.loads(snapshot).get("memo", {}).get("name") == component_name:
                    return snapshot
            except json.JSONDecodeError:
                pass
        raise RuntimeError(f"管理台响应未返回组件：{component_name}")

    def login(self):
        if self.authenticated:
            return
        if not self.email or not self.password:
            raise RuntimeError("请设置 VISIONRAY_OTA_EMAIL 和 VISIONRAY_OTA_PASSWORD。")
        snapshot = self._component(self._get("/login"), "auth.login")
        self._post(snapshot, [{"path": "", "method": "login", "params": []}], "/login",
                   {"email": self.email, "password": self.password, "remember": True})
        # 登录成功通常是 redirect effect；用受限页面确认会话。
        self._component(self._get(self.ota_path), self.list_component)
        self.authenticated = True

    def set_state(self, task_id: int, action: str, apply=False):
        """Preview or perform an OTA task online/offline transition by task ID."""
        if action not in ("online", "offline"):
            raise ValueError("action 必须是 online 或 offline。")
        if not isinstance(task_id, int) or task_id <= 0:
            raise ValueError("task_id 必须是正整数。")
        if not apply:
            return {"task_id": task_id, "action": action, "status": "DRY_RUN"}
        self.login()
        page = self._get(self.ota_path)
        modal = self._component(page, "common.confirm-modal")
        ota_list = self._component(page, self.list_component)
        target = 1 if action == "online" else 0
        verb = "上线" if action == "online" else "下线"
        answer = self._post(modal, [{"path": "", "method": "__dispatch", "params": ["showConfirm", {
            "title": f"确定{verb}?", "subtitle": f"您即将{verb}当前数据。", "action": action,
            "primaryKey": str(task_id)}]}], self.ota_path)
        confirmation = self._response_snapshot(answer, "common.confirm-modal")
        self._post(confirmation, [{"path": "", "method": "confirmSubmit", "params": []}], self.ota_path)
        # Livewire 的确认框只派发 stateChange；浏览器随后会把事件交给 OTA 列表组件。
        # HTTP 自动化需要显式完成这一步，才会真正更新任务状态。
        self._post(ota_list, [{"path": "", "method": "__dispatch", "params": ["stateChange", {
            "id": str(task_id), "target": target}]}], self.ota_path)
        # 管理台新版不再渲染旧版 operation-{id}-state-* 标志；_post 已验证 Livewire 未返回 errors。
        return {"task_id": task_id, "action": action, "status": "APPLIED"}

    def set_force(self, task_id: int, enabled: bool, apply=False):
        """Set whether a glasses firmware OTA task is mandatory."""
        if not isinstance(task_id, int) or task_id <= 0:
            raise ValueError("task_id 必须是正整数。")
        if not apply:
            return {"task_id": task_id, "force": enabled, "status": "DRY_RUN"}
        self.login()
        edit = self._component(self._get(self.ota_path), "versions.edit-ota")
        loaded = self._post(edit, [{"path": "", "method": "__dispatch", "params": ["edit", {"id": str(task_id)}]}], self.ota_path)
        snapshot = self._response_snapshot(loaded, "versions.edit-ota")
        answer = self._post(snapshot, [{"path": "", "method": "save", "params": []}], self.ota_path,
                            {"force": "1" if enabled else "0"})
        saved = self._response_snapshot(answer, "versions.edit-ota")
        actual = json.loads(saved)["data"].get("force")
        if str(actual) != ("1" if enabled else "0"):
            raise RuntimeError(f"任务 {task_id} 强制升级设置未生效：{actual}")
        return {"task_id": task_id, "force": enabled, "status": "APPLIED"}

    def activate_only(self, task_id: int, candidates: tuple[int, ...], apply=False):
        """Keep exactly one test firmware task online before an OTA test."""
        if task_id not in candidates:
            raise ValueError("目标任务不在测试固件列表中。")
        if not apply:
            return {"task_id": task_id, "online": [task_id], "offline": [i for i in candidates if i != task_id], "status": "DRY_RUN"}
        for candidate in candidates:
            self.set_state(candidate, "online" if candidate == task_id else "offline", apply=True)
        return {"task_id": task_id, "online": [task_id], "offline": [i for i in candidates if i != task_id], "status": "APPLIED"}


def main():
    parser = argparse.ArgumentParser(description="按 OTA 任务 ID 上线或下线固件")
    parser.add_argument("action", choices=("online", "offline", "force", "optional"))
    parser.add_argument("task_id", type=int, nargs="?", help="眼镜固件 OTA 任务 ID")
    parser.add_argument("--target", help="配置目标，如 flow_echo_pilot.bluetooth")
    parser.add_argument("--targets-config", type=Path, default=TARGET_CONFIG, help="OTA 版本目标配置路径")
    parser.add_argument("--apply", action="store_true", help="实际提交状态变更；省略时只预览")
    parser.add_argument("--config", type=Path, default=PRIVATE_CONFIG, help="私密 OTA 配置文件路径")
    args = parser.parse_args()
    if bool(args.task_id) == bool(args.target):
        parser.error("请且只能提供 task_id 或 --target。")
    info = target_info(args.target, "glasses", args.targets_config) if args.target else {}
    task_id = args.task_id or task_from_target(args.target, "glasses", args.targets_config)
    client = OtaClient(config_path=args.config)
    result = (client.set_force(task_id, args.action == "force", args.apply)
              if args.action in ("force", "optional") else client.set_state(task_id, args.action, args.apply))
    if args.target:
        result.update(target=args.target, expected_version=info.get("version", ""))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
