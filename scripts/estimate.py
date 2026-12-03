#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按字数与章节预估翻译体量、agent 数量与工时。

在真正开译前回答三个问题：

1. 这本书要切成多少个任务？
2. 按并发跑，需要几轮、多少个 agent？
3. 大概要多少 agent 工时和墙钟时间？

切分按段落边界进行，不拆段；单段超过预算时保留整段，避免破坏原文。
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

from progress import body_units, is_translated, load_progress, progress_by_stem, read_text, word_count

HEADING = re.compile(r"^\s{0,3}#{1,6}\s")


def split_paragraphs(text: str) -> list[str]:
    """按空行切段，去掉 Markdown 标题行。"""
    blocks = re.split(r"\n\s*\n", text)
    paragraphs = []
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        lines = [line for line in block.splitlines() if not HEADING.match(line)]
        block = "\n".join(lines).strip()
        if block:
            paragraphs.append(block)
    return paragraphs


def pack_paragraphs(paragraphs: list[str], budget: int) -> list[dict]:
    """贪心装箱：按段落累计词数，超过预算就另起一块。"""
    chunks: list[dict] = []
    current: list[str] = []
    current_words = 0

    def flush() -> None:
        nonlocal current, current_words
        if current:
            chunks.append({
                "paragraphs": len(current),
                "words": current_words,
                "preview": current[0][:40],
            })
            current = []
            current_words = 0

    for paragraph in paragraphs:
        words = word_count(paragraph)
        if current and current_words + words > budget:
            flush()
        current.append(paragraph)
        current_words += words
        # 单段本身超过预算，不强行拆段
        if words >= budget:
            flush()
    flush()
    return chunks


def schedule(tasks: list[dict], concurrency: int, wpm: float, overhead: float) -> float:
    """按顺序把任务分给当前最空的 agent，返回最大负载（分钟）。"""
    workers = [0.0] * max(1, concurrency)
    for task in tasks:
        idx = min(range(len(workers)), key=workers.__getitem__)
        workers[idx] += overhead + (task["words"] / wpm if wpm else 0)
    return max(workers) if workers else 0.0


def plan_project(project: Path, args: argparse.Namespace) -> dict:
    if not project.is_dir():
        raise ValueError(f"项目目录不存在：{project}")

    units, basis = body_units(project)
    if not units:
        fulltext = project / "source" / "fulltext.md"
        if fulltext.exists():
            units = [{
                "stem": "fulltext",
                "file": "fulltext.md",
                "words": word_count(read_text(fulltext)),
            }]
            basis = "fulltext"
    by_stem = progress_by_stem(load_progress(project))
    selected = []
    for unit in units:
        done = is_translated(by_stem.get(unit["stem"]))
        if done and not args.all:
            continue
        if args.unit and unit["stem"] != args.unit:
            continue
        selected.append(unit)

    if args.max_units:
        selected = selected[:args.max_units]

    total_words = 0
    total_paragraphs = 0
    total_chunks = 0
    unit_rows = []
    tasks = []

    for unit in selected:
        path = project / "source" / unit["file"]
        if path.exists():
            paragraphs = split_paragraphs(read_text(path))
        else:
            paragraphs = []
        words = unit["words"] or sum(word_count(p) for p in paragraphs)
        if not paragraphs:
            # 没有可读原文时按词数估算块数，并补出等量占位任务
            chunk_count = max(1, math.ceil(words / args.budget)) if words else 0
            paragraph_count = 0
            per = round(words / chunk_count) if chunk_count else 0
            for _ in range(chunk_count):
                tasks.append({
                    "unit": unit["stem"],
                    "words": per,
                    "paragraphs": 0,
                    "preview": "",
                })
        else:
            chunks = pack_paragraphs(paragraphs, args.budget)
            chunk_count = len(chunks)
            paragraph_count = len(paragraphs)
            for chunk in chunks:
                tasks.append({
                    "unit": unit["stem"],
                    "words": chunk["words"],
                    "paragraphs": chunk["paragraphs"],
                    "preview": chunk["preview"],
                })

        total_words += words
        total_paragraphs += paragraph_count
        total_chunks += chunk_count
        est_cjk = round(words * args.char_ratio)
        est_minutes = chunk_count * args.overhead + (words / args.wpm if args.wpm else 0)
        unit_rows.append({
            "unit": unit["stem"],
            "file": unit["file"],
            "words": words,
            "paragraphs": paragraph_count,
            "chunks": chunk_count,
            "est_cjk": est_cjk,
            "est_minutes": round(est_minutes, 1),
        })

    # 没有逐段任务时（例如源文缺失），按单元词数补出等量任务
    # （上面的缺失分支已补占位任务，这里只兜底 total_chunks 与 tasks 不一致的情况）
    if len(tasks) < total_chunks:
        for row in unit_rows:
            missing = row["chunks"] - sum(1 for t in tasks if t["unit"] == row["unit"])
            per = round(row["words"] / row["chunks"]) if row["chunks"] else 0
            for _ in range(max(0, missing)):
                tasks.append({
                    "unit": row["unit"],
                    "words": per,
                    "paragraphs": 0,
                    "preview": "",
                })

    tasks = tasks * max(1, args.passes)
    agents = len(tasks)
    waves = math.ceil(agents / args.concurrency) if args.concurrency else agents

    agent_minutes = sum(
        args.overhead + (task["words"] / args.wpm if args.wpm else 0) for task in tasks
    )
    wall_minutes = schedule(tasks, args.concurrency, args.wpm, args.overhead)

    compare_values = []
    for raw in str(args.compare).split(","):
        raw = raw.strip()
        if raw.isdigit() and int(raw) > 0:
            compare_values.append(int(raw))
    wall_by_concurrency = {
        str(c): round(schedule(tasks, c, args.wpm, args.overhead), 1)
        for c in compare_values
    }

    title = project.name
    project_json = project / "project.json"
    if project_json.exists():
        try:
            title = json.loads(read_text(project_json)).get("title") or title
        except json.JSONDecodeError:
            pass

    return {
        "ok": True,
        "project": project.name,
        "title": title,
        "basis": basis,
        "assumptions": {
            "words_per_agent": args.budget,
            "concurrency": args.concurrency,
            "words_per_minute": args.wpm,
            "overhead_minutes": args.overhead,
            "cjk_per_word": args.char_ratio,
            "passes": args.passes,
        },
        "totals": {
            "units": len(selected),
            "words": total_words,
            "paragraphs": total_paragraphs,
            "chunks": total_chunks,
            "agents": agents,
            "waves": waves,
            "est_cjk": round(total_words * args.char_ratio),
            "agent_minutes": round(agent_minutes, 1),
            "wall_minutes": round(wall_minutes, 1),
            "wall_minutes_by_concurrency": wall_by_concurrency,
        },
        "units": unit_rows,
    }


def fmt_int(value: float | int) -> str:
    return f"{int(round(value)):,}"


def fmt_hours(minutes: float) -> str:
    return f"{minutes / 60:.1f} 小时"


def print_plan(plan: dict, detail: bool) -> None:
    totals = plan["totals"]
    a = plan["assumptions"]
    print(f"\n{plan['title']}（{plan['project']}）")
    print("=" * 72)
    print(f"原文口径：{plan['basis'] or '—'}")
    print(f"待译单元：{totals['units']}；原文 {fmt_int(totals['words'])} 词；"
          f"预计译文 {fmt_int(totals['est_cjk'])} 字")
    print(f"分段预算：{fmt_int(a['words_per_agent'])} 词/任务；"
          f"实际 {totals['chunks']} 个任务 × {a['passes']} 轮")
    print(f"并发：{a['concurrency']}；约 {totals['waves']} 轮")
    print(f"单任务耗时：词数 / {a['words_per_minute']} 词每分钟 + "
          f"{a['overhead_minutes']} 分钟开销")
    print(f"总 agent 工时：{fmt_hours(totals['agent_minutes'])}")
    print(f"预计墙钟：{fmt_hours(totals['wall_minutes'])}（并发 {a['concurrency']}）")
    by_c = totals.get("wall_minutes_by_concurrency") or {}
    if by_c:
        parts = [f"{c} → {fmt_hours(minutes)}" for c, minutes in by_c.items()]
        print("并发对照：" + "；".join(parts))
    print("口径：agent 工时是总劳动量；墙钟是按并发分摊后的日历时间。")

    if detail:
        print()
        headers = ["单元", "原文词数", "段数", "任务", "预计汉字", "工时(分)"]
        rows = [
            [
                row["unit"],
                fmt_int(row["words"]),
                fmt_int(row["paragraphs"]),
                str(row["chunks"]),
                fmt_int(row["est_cjk"]),
                f"{row['est_minutes']:.0f}",
            ]
            for row in plan["units"]
        ]
        widths = [12, 10, 8, 6, 10, 9]
        print("".join(h.ljust(w) for h, w in zip(headers, widths)))
        print("-" * sum(widths))
        for row in rows:
            print("".join(c.ljust(w) for c, w in zip(row, widths)))

    print("\n估算口径：按段落边界切分，不拆段；时间只含首译生成与单任务开销，")
    print("不含审校、事实核查、重试和人工阅读。")


def main() -> int:
    parser = argparse.ArgumentParser(description="按字数与章节预估翻译任务、agent 数与工时")
    parser.add_argument("--project", "-p", default=".", help="项目目录，默认当前目录")
    parser.add_argument("--budget", type=int, default=6000, help="每个 agent 的原文词数预算，默认 6000")
    parser.add_argument("--concurrency", "-c", type=int, default=10, help="并发 agent 数，默认 10")
    parser.add_argument("--compare", default="5,10,20", help="并发对照，逗号分隔，默认 5,10,20")
    parser.add_argument("--wpm", type=float, default=400, help="单个 agent 每分钟翻译词数，默认 400")
    parser.add_argument("--overhead", type=float, default=5, help="每个任务的准备与收尾分钟数，默认 5")
    parser.add_argument("--char-ratio", type=float, default=1.5, help="每原文词预计汉字数，默认 1.5")
    parser.add_argument("--passes", type=int, default=1, help="翻译轮数，默认 1（初译）")
    parser.add_argument("--unit", help="只估算指定单元，例如 ch05-02")
    parser.add_argument("--max-units", type=int, default=0, help="只估算前 N 个单元，0 表示不限")
    parser.add_argument("--all", action="store_true", help="连已译单元一起估算")
    parser.add_argument("--detail", action="store_true", help="显示逐单元明细")
    parser.add_argument("--json", action="store_true", help="输出单行 JSON")
    args = parser.parse_args()

    if args.concurrency < 1 or args.budget < 1:
        print("[ERROR] --concurrency 与 --budget 必须为正数")
        return 1

    project = Path(args.project).expanduser().resolve()
    try:
        plan = plan_project(project, args)
    except (ValueError, OSError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, separators=(",", ":")))
        else:
            print(f"[ERROR] {exc}")
        return 1

    if args.json:
        print(json.dumps(plan, ensure_ascii=False, separators=(",", ":")))
    else:
        print_plan(plan, args.detail)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
