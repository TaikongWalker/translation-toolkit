#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""汇总双语审校报告，必要时推进 progress.csv 状态。

报告约定：`notes/reviews/<unit>.md` 中有一张 Markdown 表，表头含“严重度”，
单元格使用“阻断 / 重要 / 次要”。

用法：
    python scripts/review.py status --project .
    python scripts/review.py status --project . --json
    python scripts/review.py apply --project . --unit ch00
    python scripts/review.py apply --project . --unit ch00 --force
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path

SEVERITIES = ("阻断", "重要", "次要")


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def split_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def is_separator(cells: list[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells)


def parse_report(path: Path) -> dict:
    text = read_text(path)
    header: list[str] | None = None
    severity_index = None
    counts = Counter()
    rows = 0
    resolved = 0
    total_rows = 0

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = split_row(stripped)
        if header is None:
            if any("严重" in cell for cell in cells):
                header = cells
                severity_index = next(i for i, cell in enumerate(cells) if "严重" in cell)
            continue
        if is_separator(cells):
            continue
        if severity_index is None or severity_index >= len(cells):
            continue
        value = cells[severity_index]
        matched = next((s for s in SEVERITIES if s in value), None)
        if matched:
            total_rows += 1
            if any(marker in value for marker in ("已修", "已修复", "fixed", "resolved")):
                resolved += 1
                continue
            counts[matched] += 1
            rows += 1

    return {
        "unit": path.stem,
        "file": str(path),
        "rows": rows,
        "total_rows": total_rows,
        "resolved": resolved,
        "blocking": counts["阻断"],
        "major": counts["重要"],
        "minor": counts["次要"],
        "ok": counts["阻断"] == 0 and total_rows > 0,
    }


def scan_project(project: Path) -> dict:
    directory = project / "notes" / "reviews"
    units = []
    if directory.is_dir():
        for path in sorted(directory.glob("*.md")):
            if path.name.lower().startswith("readme"):
                continue
            units.append(parse_report(path))
    totals = {
        "units": len(units),
        "reports": len(units),
        "rows": sum(u["rows"] for u in units),
        "total_rows": sum(u["total_rows"] for u in units),
        "resolved": sum(u["resolved"] for u in units),
        "blocking": sum(u["blocking"] for u in units),
        "major": sum(u["major"] for u in units),
        "minor": sum(u["minor"] for u in units),
    }
    totals["ok"] = totals["units"] > 0 and totals["blocking"] == 0
    return {"ok": totals["ok"], "directory": str(directory), "totals": totals, "units": units}


def apply_status(project: Path, unit: str, force: bool, target_status: str = "审校") -> dict:
    report = project / "notes" / "reviews" / f"{unit}.md"
    if not report.exists():
        return {"ok": False, "error": f"没有审校报告：{report}"}

    parsed = parse_report(report)
    if parsed["blocking"] and not force:
        return {
            "ok": False,
            "error": f"{unit} 仍有 {parsed['blocking']} 条阻断问题；先修复，或用 --force",
            "report": parsed,
        }

    progress = project / "notes" / "progress.csv"
    if not progress.exists():
        return {"ok": False, "error": f"找不到 {progress}"}
    with progress.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
        fields = list(rows[0].keys()) if rows else ["unit", "file", "status", "zh_chars", "todo", "updated", "notes"]

    target = None
    for row in rows:
        stem = Path(row.get("file") or "").stem
        if stem == unit or (row.get("unit") or "").strip() == unit:
            target = row
            break
    if target is None:
        return {"ok": False, "error": f"progress.csv 里没有单元 {unit}"}

    target["status"] = target_status
    target["updated"] = date.today().isoformat()
    note = f"审校完成：阻断 {parsed['blocking']} / 重要 {parsed['major']} / 次要 {parsed['minor']}"
    target["notes"] = (target.get("notes") or "").strip()
    target["notes"] = (target["notes"] + "；" if target["notes"] else "") + note

    with progress.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    return {"ok": True, "unit": unit, "status": target_status, "report": parsed}


def main() -> int:
    parser = argparse.ArgumentParser(description="汇总审校报告并推进进度状态")
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="汇总 notes/reviews/*.md")
    status.add_argument("--project", "-p", default=".")
    status.add_argument("--json", action="store_true")

    apply_cmd = sub.add_parser("apply", help="把无阻断单元推进到“审校”")
    apply_cmd.add_argument("--project", "-p", default=".")
    apply_cmd.add_argument("--unit", required=True)
    apply_cmd.add_argument("--force", action="store_true", help="即使有阻断也推进")
    apply_cmd.add_argument("--to", choices=["审校", "润色"], default="审校",
                           help="推进到的状态，默认审校")
    apply_cmd.add_argument("--json", action="store_true")

    args = parser.parse_args()
    project = Path(args.project).expanduser().resolve()

    if args.command == "status":
        result = scan_project(project)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        else:
            t = result["totals"]
            print(f"\n审校报告：{t['units']} 个单元，{t['rows']} 条问题")
            print(f"阻断 {t['blocking']} / 重要 {t['major']} / 次要 {t['minor']}")
            for unit in result["units"]:
                print(f"  {unit['unit']:<12} 阻断 {unit['blocking']:>2}  "
                      f"重要 {unit['major']:>2}  次要 {unit['minor']:>2}")
        return 0 if result["totals"]["units"] else 1

    result = apply_status(project, args.unit, args.force, args.to)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    elif result["ok"]:
        print(f"[review] {args.unit} → {result['status']}；报告问题数 {result['report']['rows']}")
    else:
        print(f"[错误] {result['error']}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
