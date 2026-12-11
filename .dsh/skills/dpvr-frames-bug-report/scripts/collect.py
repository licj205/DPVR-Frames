#!/usr/bin/env python
"""把一轮执行的事实汇总成写 Bug 单用的材料。

用法（在仓根执行）：
  .venv\\Scripts\\python.exe .dsh\\skills\\dpvr-frames-bug-report\\scripts\\collect.py runs\\<run_id>
  .venv\\Scripts\\python.exe .dsh\\skills\\dpvr-frames-bug-report\\scripts\\collect.py runs\\<run_id> --fail
  .venv\\Scripts\\python.exe .dsh\\skills\\dpvr-frames-bug-report\\scripts\\collect.py runs\\<run_id> DPVRFrames_1115

只读：不改 run 目录、不改用例表。输出是取证事实，不是结论；分诊仍要人看截图和 logcat。
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from html import unescape
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def line(*args) -> None:
    print(*args)


def head(title: str) -> None:
    print()
    print(f"===== {title} =====")


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except Exception as exc:  # 损坏的中间产物不应中断取证
        print(f"[跳过 {path.name}：{exc}]")
        return None


def load_results(run: Path) -> tuple[list[dict], str]:
    data = read_json(run / "results.json")
    if isinstance(data, list):
        return data, "results.json"
    db = run / "results.sqlite"
    if db.is_file():
        try:
            con = sqlite3.connect(db)
            con.row_factory = sqlite3.Row
            rows = [dict(r) for r in con.execute("SELECT * FROM results")]
            con.close()
            return rows, "results.sqlite"
        except Exception as exc:
            print(f"[读取 results.sqlite 失败：{exc}]")
    return [], "无（本轮可能未正常收尾）"


def repo_root(run: Path) -> Path:
    resolved = run.resolve()
    if resolved.parent.name == "runs":
        return resolved.parent.parent
    for parent in resolved.parents:
        if (parent / "cases" / "registry.json").is_file():
            return parent
    return Path.cwd()


def load_registry(root: Path) -> list[dict]:
    entries: list[dict] = []
    for rel in ("G1G3G6全量/cases/registry.json", "G1G3G6冒烟/cases/registry.json"):
        path = root / rel
        if not path.is_file():
            continue
        data = read_json(path)
        if isinstance(data, list):
            entries.extend(data)
    return entries


def load_report_mapping(run: Path) -> dict[tuple[str, str], str]:
    """report.html 在轮次结束时生成，记录的是当轮 用例编号 → 自动化编号。

    注册表之后可能重排编号，不能拿当前 registry 反查历史 run 的证据目录。
    """
    page = run / "report.html"
    if not page.is_file():
        return {}
    text = page.read_text(encoding="utf-8", errors="replace")
    # 已执行的行把自动化编号渲染成 <a>，未执行的才是纯文本。
    found = re.findall(
        r"<tr[^>]*><td>([^<]*)</td><td>([^<]*)</td><td>(?:<a[^>]*>)?(DPVRFrames_\d+)",
        text)
    return {(unescape(sheet), unescape(case)): auto for sheet, case, auto in found}


def automation_of(record: dict, registry: list[dict], mapping: dict | None = None) -> str:
    if mapping:
        runtime = mapping.get((str(record.get("sheet")), str(record.get("id"))))
        if runtime:
            return runtime
    if record.get("automation_id"):
        return str(record["automation_id"])
    for entry in registry:
        if entry.get("id") == record.get("id") and entry.get("sheet") == record.get("sheet"):
            return str(entry.get("automation_id") or record.get("id"))
    return str(record.get("id") or "?")


def resolve_case(key: str, records: list[dict], registry: list[dict],
                 mapping: dict | None = None) -> dict | None:
    for record in records:
        if key in (record.get("automation_id"), record.get("id")):
            return record
    if mapping:
        for (sheet, case), auto in mapping.items():
            if key == auto:
                for record in records:
                    if record.get("sheet") == sheet and record.get("id") == case:
                        return record
    for entry in registry:
        if key in (entry.get("automation_id"), entry.get("id")):
            return {
                "sheet": entry.get("sheet"),
                "id": entry.get("id"),
                "automation_id": entry.get("automation_id"),
                "status": "（未执行/未记录）",
                "detail": "",
                "duration": None,
            }
    return None


def find_evidence(run: Path, auto_id: str, case_id: str, detail: str) -> tuple[Path | None, str]:
    """注册表可能在该轮之后重排编号，证据目录名以轮次当时为准。"""
    direct = run / "evidence" / auto_id
    if direct.is_dir():
        return direct, "自动化编号"
    alternate = run / "evidence" / case_id
    if alternate.is_dir():
        return alternate, "用例编号"
    root = run / "evidence"
    first = (detail.splitlines()[0].strip() if detail else "")[:60]
    if len(first) >= 8 and root.is_dir():
        hits = []
        for folder in root.iterdir():
            if not folder.is_dir():
                continue
            other = (read_json(folder / "result.json") or {}).get("detail") or ""
            if other.strip().startswith(first):
                hits.append(folder)
        if len(hits) == 1:
            return hits[0], "按 detail 匹配"
        if len(hits) > 1:
            return None, "detail 命中多个目录：" + "、".join(p.name for p in hits)
    return None, "未找到"


def print_case(run: Path, record: dict, registry: list[dict], mapping: dict | None = None,
               evidence: Path | None = None) -> None:
    auto_id = automation_of(record, registry, mapping)
    case_id = record.get("id") or "?"
    sheet = record.get("sheet") or "?"
    status = record.get("status") or "?"
    duration = record.get("duration")
    detail = (record.get("detail") or "").strip()
    dur = f"{float(duration):.1f}s" if isinstance(duration, (int, float)) else "?"

    head(f"{auto_id}  |  {sheet} / {case_id}  |  {status}  |  {dur}")
    if evidence is not None:
        folder, how = evidence, "手动指定"
    else:
        folder, how = find_evidence(run, auto_id, case_id, detail)
    if folder is None:
        print(f"证据目录：{how}（检查 working 目录或 merge 前的批次证据）")
        return
    print(f"证据目录：{folder}（{how}）")
    if folder.name.startswith("DPVRFrames_") and folder.name != auto_id:
        print(f"  ⚠ 证据目录编号 {folder.name} 与当前注册表编号 {auto_id} 不同："
              f"轮次后改过编号，写单以证据目录为准。")

    files = sorted(p for p in folder.iterdir() if p.is_file())
    images = [p for p in files if p.suffix.lower() == ".png"]
    xmls = [p for p in files if p.suffix.lower() == ".xml"]
    print(f"文件：{len(files)} 个（截图 {len(images)} / 页面树 {len(xmls)}）")
    for p in files:
        if p.suffix.lower() not in (".png", ".xml"):
            print(f"  - {p.name}  {p.stat().st_size / 1024:.0f} KB")

    result = read_json(folder / "result.json") or {}
    evidence_status = result.get("status")
    print(f"result.json：{evidence_status or '?'}，setup_failed={result.get('setup_failed')}")
    if evidence_status and status not in ("?", "（未执行/未记录）") and evidence_status != status:
        print(f"  ⚠ 结果表（{status}）与证据（{evidence_status}）不一致："
              f"常见于会话崩溃重试、中断收尾或注册表在该轮后改过编号，写单前先确认以哪个为准。")
    if detail:
        print("detail（前 40 行）：")
        for row in detail.splitlines()[:40]:
            print(f"  {row}")

    steps = folder / "steps.jsonl"
    print_steps(steps)

    if images:
        print("失败现场截图候选（按文件名顺序，越靠后越接近结束）：")
        for p in images[-5:]:
            print(f"  - {p.name}  {p.stat().st_size / 1024:.0f} KB")

    logcat = folder / "case-logcat.txt"
    if logcat.is_file():
        summarize_logcat(logcat)
    phone_logcat = folder / "phone-logcat.txt"
    if phone_logcat.is_file():
        summarize_logcat(phone_logcat, label="phone-logcat")

    log = folder / "pytest.log"
    if log.is_file():
        rows = log.read_text(encoding="utf-8", errors="replace").splitlines()
        print("pytest.log 尾部：")
        for row in rows[-20:]:
            print(f"  {row}")


def print_steps(steps: Path) -> None:
    if not steps.is_file():
        return
    print("步骤时间线：")
    for raw in steps.read_text(encoding="utf-8", errors="replace").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            event = json.loads(raw)
        except Exception:
            print(f"  {raw[:200]}")
            continue
        stamp = event.get("time")
        clock = datetime.fromtimestamp(stamp).strftime("%H:%M:%S") if isinstance(stamp, (int, float)) else "--:--:--"
        payload = event.get("detail")
        if isinstance(payload, dict):
            payload = json.dumps(payload, ensure_ascii=False)
        payload = str(payload or "").replace("\n", " ⏎ ")
        print(f"  {clock}  {event.get('event', '?')}  {payload[:200]}")


def summarize_logcat(path: Path, label: str = "case-logcat") -> None:
    size = path.stat().st_size
    window = 4 * 1024 * 1024
    with path.open("rb") as stream:
        if size > window:
            stream.seek(-window, 2)
        text = stream.read().decode("utf-8", "replace")
    rows = text.splitlines()
    marks = ("FATAL EXCEPTION", "ANR in", "errorCode", "AndroidRuntime", " E ", "Exception")
    hits = [row for row in rows if any(mark in row for mark in marks)]
    print(f"{label}：文件 {size / 1024 / 1024:.1f} MB，扫描尾部 {len(rows)} 行，命中 {len(hits)} 行")
    if not hits:
        print("  （尾部没有 FATAL/ANR/Exception/errorCode 行，换更早的时间窗或看全文）")
        return
    normalized: Counter[str] = Counter()
    samples: dict[str, str] = {}
    for row in hits:
        key = re.sub(r"\d+", "N", row.strip())[:200]
        normalized[key] += 1
        samples.setdefault(key, row.strip())
    for key, count in normalized.most_common(10):
        print(f"  {count:>4} x  {samples[key][:180]}")


def print_single(folder: Path) -> None:
    """work/tmp/p1run/<用例编号>/ 这种单条交互式执行目录。"""
    result = read_json(folder / "result.json") or {}
    head(f"{result.get('id', folder.name)}  |  {result.get('sheet', '?')}  |  {result.get('status', '?')}  |  "
         f"{result.get('seconds', '?')}s")
    print(f"目录：{folder}")
    print(f"APP：{result.get('app_version', '?')}")
    detail = (result.get("detail") or "").strip()
    if detail:
        print("detail：")
        for row in detail.splitlines()[:40]:
            print(f"  {row}")
    evidence = folder / "evidence"
    if evidence.is_dir():
        files = sorted(p for p in evidence.iterdir() if p.is_file())
        images = [p for p in files if p.suffix.lower() == ".png"]
        print(f"证据：{len(files)} 个文件（截图 {len(images)}）")
        for p in files:
            if p.suffix.lower() not in (".png", ".xml"):
                print(f"  - {p.name}  {p.stat().st_size / 1024:.0f} KB")
        print("截图（按文件名顺序，越靠后越接近结束）：")
        for p in images[-5:]:
            print(f"  - {p.name}  {p.stat().st_size / 1024:.0f} KB")
        print_steps(evidence / "steps.jsonl")
        if (evidence / "case-logcat.txt").is_file():
            summarize_logcat(evidence / "case-logcat.txt")
    else:
        print("证据目录：未找到")
    log = folder / "pytest.log"
    if log.is_file():
        rows = log.read_text(encoding="utf-8", errors="replace").splitlines()
        print("pytest.log 尾部：")
        for row in rows[-20:]:
            print(f"  {row}")
    print()
    print("提示：单条执行没有 steps.jsonl 和整段 logcat，时间线靠截图文件名和 pytest.log 还原；")
    print("     要按帧取证就重跑一条（工作台或 run_one.py），别用推断补时间。")


def main() -> int:
    parser = argparse.ArgumentParser(description="汇总一轮执行中写 Bug 单需要的证据事实。")
    parser.add_argument("run", help="runs/<run_id> 目录，或 work/tmp/p1run/<用例编号> 目录")
    parser.add_argument("cases", nargs="*", help="自动化编号（DPVRFrames_xxxx）或用例编号，如 Cam_038")
    parser.add_argument("--fail", action="store_true", help="列出本轮 FAIL/ERROR/BLOCKED 用例")
    parser.add_argument("--evidence", help="直接指定证据目录（注册表重排编号后找不到时用）")
    args = parser.parse_args()

    run = Path(args.run)
    if not run.is_dir():
        print(f"目录不存在：{run}")
        return 1
    if not (run / "manifest.json").is_file() and (run / "result.json").is_file():
        print_single(run)
        return 0

    manifest = read_json(run / "manifest.json") or {}
    context = read_json(run / "context.json") or {}
    records, source = load_results(run)
    root = repo_root(run)
    registry = load_registry(root)
    mapping = load_report_mapping(run)

    head("运行")
    print(f"轮次：{run.name}")
    print(f"状态：{manifest.get('state', '?')}（{manifest.get('started', '?')} → {manifest.get('finished', '?')}）")
    print(f"导出：{manifest.get('export', '?')}  {manifest.get('export_error', '')}".rstrip())
    print(f"APP：{manifest.get('app_version') or context.get('app_version') or '?'}")
    print(f"手机：{manifest.get('phone') or context.get('phone') or '?'}")
    print(f"眼镜：{manifest.get('glasses_name') or context.get('glasses_name') or '?'}")
    print(f"结果来源：{source}，共 {len(records)} 条")
    print(f"编号映射：{'report.html（轮次当时）' if mapping else '当前注册表'}"
          + (f"，{len(mapping)} 条" if mapping else ""))

    if records:
        counts = Counter(str(r.get("status")) for r in records)
        print("状态计数：" + "  ".join(f"{k} {v}" for k, v in counts.most_common()))

    todo = [r for r in records if r.get("status") in ("FAIL", "ERROR", "BLOCKED")]
    if args.fail or not args.cases:
        head("待分诊用例（FAIL/ERROR/BLOCKED）")
        if not todo:
            print("没有需要分诊的用例。")
        for record in todo:
            detail = (record.get("detail") or "").strip().splitlines()
            first = detail[0][:120] if detail else ""
            print(f"{automation_of(record, registry, mapping)}  {record.get('status')}  "
                  f"[{record.get('sheet')} / {record.get('id')}]  {first}")

    evidence = Path(args.evidence) if args.evidence else None
    if evidence is not None and not evidence.is_dir():
        print(f"\n[--evidence 指定的目录不存在：{evidence}]")
        evidence = None
    selected: list[dict] = []
    for key in args.cases:
        record = resolve_case(key, records, registry, mapping)
        if record is None:
            print(f"\n[未找到 {key}：既不在 results 里，也不在注册表里]")
            continue
        selected.append(record)
    for record in selected:
        print_case(run, record, registry, mapping, evidence)

    print()
    print("提示：状态只是线索。写单前确认三件事——失败截图能看出问题、logcat 能解释原因、同一现象能再次出现。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
