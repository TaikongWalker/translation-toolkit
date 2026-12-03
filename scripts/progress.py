#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""项目进度与翻译成本预估。

按原文词数加权的进度，比单纯数章节更接近实际工作量。对 manifest 中有逐章
词数的项目（如 Underworld、Everything Was Forever）可精确到章；对只有一个
fulltext.md 的项目，退回按进度表状态估算。

用法：
    python scripts/progress.py --all
    python scripts/progress.py --project projects/underworld
    python scripts/progress.py --project projects/underworld --detail
    python scripts/progress.py --project projects/underworld \
        --price-in 0.27 --price-out 1.10

成本口径：只估算“剩余首译”和“已译部分复核”的 API token 费用，不含审校、
润色、重试与人工时间。默认 1 原文词 ≈ 1.4 输入 token，1 译文汉字 ≈ 1.5 输出
token；复核默认把已译原文与译文一起读入，输出按译文的 30% 估算。可用参数调整。
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

CJK = re.compile(r"[\u4e00-\u9fff]")
WORDS = re.compile(r"[A-Za-z][A-Za-z'’\-]*")
BODY_STEM = re.compile(r"^(?:ch\d+(?:-\d+)?|conclusion)$", re.IGNORECASE)
NOT_STARTED = {"", "未译", "待译", "todo", "pending", "未开始"}


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def cjk_count(text: str) -> int:
    return len(CJK.findall(text))


def word_count(text: str) -> int:
    return len(WORDS.findall(text))


def as_int(value: str | None) -> int:
    digits = re.sub(r"[^\d]", "", value or "")
    return int(digits) if digits else 0


def load_progress(project: Path) -> list[dict]:
    path = project / "notes" / "progress.csv"
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def progress_by_stem(rows: list[dict]) -> dict[str, dict]:
    by_stem = {}
    for row in rows:
        rel = (row.get("file") or "").strip()
        if rel:
            by_stem[Path(rel).stem] = row
    return by_stem


def body_units(project: Path) -> tuple[list[dict], str | None]:
    """返回正文单元及来源：manifest / source。"""
    manifest = project / "source" / "manifest.csv"
    if manifest.exists():
        with manifest.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        if rows and "file" in rows[0] and "words" in rows[0]:
            units = []
            for row in rows:
                stem = Path(row["file"]).stem
                if BODY_STEM.match(stem):
                    units.append({
                        "stem": stem,
                        "file": row["file"],
                        "words": as_int(row.get("words")),
                    })
            if units:
                return units, "manifest"

    units = []
    source = project / "source"
    if source.is_dir():
        for md in sorted(source.glob("*.md")):
            if BODY_STEM.match(md.stem):
                units.append({
                    "stem": md.stem,
                    "file": md.name,
                    "words": word_count(read_text(md)),
                })
    return units, ("source" if units else None)


def is_translated(row: dict | None) -> bool:
    if not row:
        return False
    return (row.get("status") or "").strip() not in NOT_STARTED and as_int(row.get("zh_chars")) > 0


def project_stats(project: Path) -> dict:
    rows = load_progress(project)
    by_stem = progress_by_stem(rows)
    units, basis = body_units(project)

    project_json = project / "project.json"
    title = project.name
    if project_json.exists():
        try:
            title = json.loads(read_text(project_json)).get("title") or project.name
        except json.JSONDecodeError:
            pass

    stats = {
        "slug": project.name,
        "title": title,
        "rows": rows,
        "status_counts": Counter((r.get("status") or "未译").strip() or "未译" for r in rows),
        "basis": basis,
        "units": [],
        "total_words": None,
        "translated_words": None,
        "translated_cjk": sum(as_int(r.get("zh_chars")) for r in rows),
        "remaining_words": None,
        "progress": None,
        "done_units": 0,
        "total_units": 0,
    }

    if units:
        total_words = sum(u["words"] for u in units)
        translated_words = 0
        translated_cjk = 0
        done = 0
        for unit in units:
            row = by_stem.get(unit["stem"])
            unit["status"] = (row.get("status") or "未译").strip() if row else "未译"
            unit["zh_chars"] = as_int(row.get("zh_chars")) if row else 0
            unit["translated"] = is_translated(row)
            if unit["translated"]:
                translated_words += unit["words"]
                translated_cjk += unit["zh_chars"]
                done += 1
            stats["units"].append(unit)
        stats.update({
            "total_words": total_words,
            "translated_words": translated_words,
            "translated_cjk": translated_cjk,
            "remaining_words": total_words - translated_words,
            "progress": translated_words / total_words if total_words else None,
            "done_units": done,
            "total_units": len(units),
        })
        stats["status_counts"] = Counter(u["status"] for u in units)
    else:
        # 单文件项目：只能按进度表里的单元状态估算。
        done = sum(1 for row in rows if is_translated(row))
        total = len(rows)
        stats["done_units"] = done
        stats["total_units"] = total
        stats["progress"] = done / total if total else None
        fulltext = project / "source" / "fulltext.md"
        if fulltext.exists():
            total_words = word_count(read_text(fulltext))
            stats["total_words"] = total_words
            stats["translated_words"] = round(total_words * stats["progress"]) if stats["progress"] is not None else None
            stats["remaining_words"] = (total_words - stats["translated_words"]
                                        if stats["translated_words"] is not None else None)

    stats["cjk_per_word"] = (
        stats["translated_cjk"] / stats["translated_words"]
        if stats["translated_words"] else None
    )
    return stats


def estimate(stats: dict, args) -> dict:
    if stats["remaining_words"] is None:
        return {}
    ratio = stats["cjk_per_word"] or args.cjk_per_word
    remaining_cjk = stats["remaining_words"] * ratio
    input_tokens = stats["remaining_words"] * args.tokens_per_word
    output_tokens = remaining_cjk * args.tokens_per_char
    result = {
        "remaining_cjk": remaining_cjk,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost": None,
    }
    if args.price_in is not None and args.price_out is not None:
        result["cost"] = (
            input_tokens / 1_000_000 * args.price_in
            + output_tokens / 1_000_000 * args.price_out
        )
    return result


def review_estimate(stats: dict, args) -> dict:
    words = stats["translated_words"]
    cjk = stats["translated_cjk"] or 0
    if not words or not cjk:
        return {}
    input_tokens = words * args.tokens_per_word + cjk * args.review_input_per_char
    output_tokens = cjk * args.review_output_ratio
    price_in = args.review_price_in if args.review_price_in is not None else args.price_in
    price_out = args.review_price_out if args.review_price_out is not None else args.price_out
    result = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost": None,
    }
    if price_in is not None and price_out is not None:
        result["cost"] = (
            input_tokens / 1_000_000 * price_in
            + output_tokens / 1_000_000 * price_out
        )
    return result
    return "—" if value is None else f"{round(value):,}"


def fmt_int(value) -> str:
    return "—" if value is None else f"{round(value):,}"


def fmt_pct(value) -> str:
    return "—" if value is None else f"{value * 100:.1f}%"


def disp_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def pad(text: str, width: int) -> str:
    text = str(text)
    return text + " " * max(0, width - disp_width(text))


def print_table(headers: list[str], rows: list[list[str]], widths: list[int]) -> None:
    print("".join(pad(h, w) for h, w in zip(headers, widths)))
    print("-" * sum(widths))
    for row in rows:
        print("".join(pad(c, w) for c, w in zip(row, widths)))


def print_project(stats: dict, args) -> None:
    print(f"\n{stats['title']}（{stats['slug']}）")
    print("=" * 78)
    counts = "，".join(f"{k} {v}" for k, v in stats["status_counts"].most_common())
    print(f"状态分布：{counts or '—'}")
    if stats["basis"] == "manifest":
        print("词数口径：source/manifest.csv（正文单元）")
    elif stats["basis"] == "source":
        print("词数口径：source/*.md（正文单元）")
    else:
        print("词数口径：单文件 fulltext.md，按进度表估算")

    print(f"正文原文：{fmt_int(stats['total_words'])} 词")
    print(f"已译原文：{fmt_int(stats['translated_words'])} 词（{fmt_pct(stats['progress'])}）")
    print(f"已译汉字：{fmt_int(stats['translated_cjk'])} 字")
    print(f"剩余原文：{fmt_int(stats['remaining_words'])} 词")

    est = estimate(stats, args)
    if est:
        print(f"预计剩余译文：约 {fmt_int(est['remaining_cjk'])} 字")
        print(f"预计 token：输入 {fmt_int(est['input_tokens'])} / 输出 {fmt_int(est['output_tokens'])}")
        if est["cost"] is not None:
            print(f"预计首译成本：${est['cost']:.2f}"
                  f"（输入 ${args.price_in:g} / 输出 ${args.price_out:g} 每百万 token）")
            print("（仅首译；不含审校、润色、重试与提示词开销）")
        else:
            print("预计成本：未提供单价；用 --price-in/--price-out 折算")

    rev = review_estimate(stats, args)
    if rev:
        print(f"复核范围：已译 {fmt_int(stats['translated_words'])} 词 / {fmt_int(stats['translated_cjk'])} 字")
        print(f"预计复核 token：输入 {fmt_int(rev['input_tokens'])} / 输出 {fmt_int(rev['output_tokens'])}"
              f"（输出按 {args.review_output_ratio:.0%} 估算）")
        if rev["cost"] is not None:
            rp_in = args.review_price_in if args.review_price_in is not None else args.price_in
            rp_out = args.review_price_out if args.review_price_out is not None else args.price_out
            print(f"预计复核成本：${rev['cost']:.2f}"
                  f"（输入 ${rp_in:g} / 输出 ${rp_out:g} 每百万 token）")
            print("（仅已译部分；不含多轮返工、事实核查与人工时间）")
        else:
            print("预计复核成本：未提供单价；用 --review-price-in/--review-price-out 折算")

    if args.detail:
        print()
        if stats["units"]:
            rows = []
            for u in stats["units"]:
                rows.append([
                    u["stem"],
                    fmt_int(u["words"]),
                    u["status"],
                    fmt_int(u["zh_chars"]),
                    "100%" if u["translated"] else "0%",
                ])
            print_table(
                ["单元", "原文词数", "状态", "已译汉字", "进度"],
                rows, [14, 10, 10, 10, 7],
            )
        else:
            rows = [
                [r.get("unit", ""), (r.get("status") or "").strip(),
                 fmt_int(as_int(r.get("zh_chars")))]
                for r in stats["rows"]
            ]
            print_table(["单元", "状态", "已译汉字"], rows, [14, 10, 10])


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="项目进度与翻译成本预估")
    parser.add_argument("--project", help="项目目录；省略则统计 projects/ 下全部项目")
    parser.add_argument("--all", action="store_true", help="统计全部项目（默认行为）")
    parser.add_argument("--detail", action="store_true", help="显示逐单元明细")
    parser.add_argument("--price-in", type=float, default=None, help="输入价格：美元/百万 token")
    parser.add_argument("--price-out", type=float, default=None, help="输出价格：美元/百万 token")
    parser.add_argument("--review-price-in", type=float, default=None,
                        help="复核输入价格；省略时沿用 --price-in")
    parser.add_argument("--review-price-out", type=float, default=None,
                        help="复核输出价格；省略时沿用 --price-out")
    parser.add_argument("--review-output-ratio", type=float, default=0.3,
                        help="复核输出占已译汉字的比例（默认 0.3）")
    parser.add_argument("--review-input-per-char", type=float, default=1.0,
                        help="复核时每已译汉字的输入 token 数（默认 1.0）")
    parser.add_argument("--tokens-per-word", type=float, default=1.4,
                        help="每原文词的输入 token 数（默认 1.4）")
    parser.add_argument("--tokens-per-char", type=float, default=1.5,
                        help="每译文汉字的输出 token 数（默认 1.5）")
    parser.add_argument("--cjk-per-word", type=float, default=1.5,
                        help="无历史数据时每原文词对应的译文汉字数（默认 1.5）")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    projects_root = root / "projects"
    if args.project:
        projects = [Path(args.project).resolve()]
    else:
        projects = sorted(p for p in projects_root.iterdir() if p.is_dir()) if projects_root.is_dir() else []

    stats_list = [project_stats(p) for p in projects]

    if len(stats_list) > 1 or args.all:
        print("项目进度总览")
        widths = [26, 10, 10, 7, 10, 10, 14]
        print("=" * sum(widths))
        rows = []
        for s in stats_list:
            est = estimate(s, args)
            rows.append([
                s["slug"],
                fmt_int(s["total_words"]),
                fmt_int(s["translated_words"]),
                fmt_pct(s["progress"]),
                fmt_int(s["translated_cjk"]),
                fmt_int(s["remaining_words"]),
                fmt_int(est.get("remaining_cjk")),
            ])
        print_table(
            ["项目", "正文词数", "已译词数", "进度", "已译汉字", "剩余词数", "预计剩余汉字"],
            rows, widths,
        )
        if args.price_in is not None and args.price_out is not None:
            total_cost = sum(estimate(s, args).get("cost") or 0 for s in stats_list)
            print(f"\n全部项目剩余首译成本合计：${total_cost:.2f}")
        rp_in = args.review_price_in if args.review_price_in is not None else args.price_in
        rp_out = args.review_price_out if args.review_price_out is not None else args.price_out
        if rp_in is not None and rp_out is not None:
            review_total = sum(review_estimate(s, args).get("cost") or 0 for s in stats_list)
            print(f"全部项目已译部分复核成本合计：${review_total:.2f}")

    if args.project or args.detail:
        for s in stats_list:
            print_project(s, args)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
