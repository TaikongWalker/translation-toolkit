#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全书整体核对：逐章比对原文与译文的脚注、节、图、字数及占位残留。

用法：
    python scripts/global_check.py --project projects/everything-was-forever

退出码：0 = 全部通过；1 = 有阻断性问题（缺章、占位、数量不符）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

CJK = re.compile(r"[\u4e00-\u9fff]")
BACKMATTER_HEADING = re.compile(
    r"^(?:注|注释|参考文献|引用文献|书目|索引|notes?|references?|bibliography|index)$",
    re.IGNORECASE,
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def is_backmatter_heading(title: str) -> bool:
    return bool(BACKMATTER_HEADING.match(title.strip().strip("：:.")))


def stats_source(path: Path) -> dict:
    text = read(path)

    def headings(level: int) -> list[str]:
        prefix = "#" * level + " "
        return [
            ln[len(prefix):].strip()
            for ln in text.splitlines()
            if ln.startswith(prefix) and not is_backmatter_heading(ln[len(prefix):].strip())
        ]

    # 各项目抽取时的节标题层级不同：多数用 ##，Leeds 用 ###。
    sections = headings(2) or headings(3)
    # 部分抽取结果把章/篇标题也写成节标题（全大写，如 MILITARY CYBERNETICS），
    # 首个全大写标题按章题处理，不参与节数对照。
    if sections and sections[0].isupper():
        sections = sections[1:]
    return {
        "footnotes": len(re.findall(r"(?m)^\[\^[^\]]+\]:", text)),
        "figures": len(re.findall(r"!\[[^\]]*\]\(", text)),
        "sections": len(sections),
    }


def stats_target(path: Path) -> dict:
    text = read(path)
    numbered = starred = 0
    for star, title in re.findall(r"\\section\s*(\*?)\s*\{([^{}]*)\}", text):
        if is_backmatter_heading(title):
            continue
        if star:
            starred += 1
        else:
            numbered += 1
    # 有编号节时只对照编号节（原文的加粗小标题可排成 \section*）；
    # 整章都用不编号节时（如结论章），以 \section* 计数。
    sections = numbered if numbered else starred
    return {
        "chars": len(CJK.findall(text)),
        "footnotes": len(re.findall(r"\\footnote\s*\{", text)),
        "figures": len(re.findall(r"\\begin\{figure\}", text)),
        "sections": sections,
        "todo": len(re.findall(r"%%\s*TODO|\\todo\{", text)),
        "placeholder": "（待译）" in text,
        "empty": not text.strip(),
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="全书整体核对")
    parser.add_argument("--project", default=".")
    parser.add_argument("--partial", action="store_true",
                        help="允许未译章节（缺失或占位）跳过，不计入错误")
    args = parser.parse_args()
    project = Path(args.project).resolve()
    source_dir = project / "source"
    chapters_dir = project / "chapters"

    rows = []
    errors = 0
    skipped = 0
    for md in sorted(source_dir.glob("*.md")):
        if md.name.lower() == "readme.md":
            continue
        stem = md.stem
        if stem == "conclusion":
            target = chapters_dir / "conclusion.tex"
        elif re.fullmatch(r"ch\d+(?:-\d+)?", stem):
            target = chapters_dir / f"{stem}.tex"
        else:
            continue
        if not target.exists():
            skeleton = chapters_dir / "_todo" / f"{stem}.tex"
            if args.partial and skeleton.exists():
                rows.append((stem, "—", "—", "—", "—", "—", "—", "未译，跳过", "SKIP"))
                skipped += 1
            else:
                rows.append((stem, "缺文件", "-", "-", "-", "-", "-", "-", "ERROR"))
                errors += 1
            continue
        s = stats_source(md)
        t = stats_target(target)
        if (t["placeholder"] or t["empty"]) and args.partial:
            rows.append((
                stem,
                str(t["chars"]),
                f"{s['sections']}→{t['sections']}",
                f"{s['footnotes']}→{t['footnotes']}",
                f"{s['figures']}→{t['figures']}",
                str(t["todo"]),
                "是" if t["placeholder"] else "否",
                "未译/占位，跳过",
                "SKIP",
            ))
            skipped += 1
            continue
        problems = []
        if t["placeholder"] or t["empty"]:
            problems.append("仍是占位/空文件")
        if s["footnotes"] != t["footnotes"]:
            problems.append(f"脚注 {s['footnotes']}→{t['footnotes']}")
        if s["figures"] != t["figures"]:
            problems.append(f"图 {s['figures']}→{t['figures']}")
        if s["sections"] != t["sections"]:
            problems.append(f"节 {s['sections']}→{t['sections']}")
        if t["todo"]:
            problems.append(f"TODO {t['todo']}")
        status = "OK" if not problems else "ERROR"
        if problems:
            errors += 1
        rows.append((
            stem,
            str(t["chars"]),
            f"{s['sections']}→{t['sections']}",
            f"{s['footnotes']}→{t['footnotes']}",
            f"{s['figures']}→{t['figures']}",
            str(t["todo"]),
            "是" if t["placeholder"] else "否",
            "；".join(problems) if problems else "—",
            status,
        ))

    if not rows:
        print("未找到可对照的章节源文件（source/chNN.md 或 source/conclusion.md）。")
        return 0

    headers = ["章", "中文字数", "节（原→译）", "脚注（原→译）",
               "图（原→译）", "TODO", "占位", "问题", "状态"]
    widths = [12, 10, 12, 12, 12, 6, 6, 40, 6]
    print("=" * 100)
    print("全书整体核对")
    print("=" * 100)
    print("".join(h.ljust(w) for h, w in zip(headers, widths)))
    print("-" * 100)
    for row in rows:
        print("".join(str(c).ljust(w) for c, w in zip(row, widths)))
    print("-" * 100)
    total_chars = sum(int(r[1]) for r in rows if r[1].isdigit())
    print(f"合计中文字数：{total_chars:,}")
    print(f"问题章节：{errors}")
    if skipped:
        print(f"跳过章节：{skipped}（未译或占位）")
    if errors:
        print("结论：存在数量不符或占位残留，需修正后再编译。")
    elif skipped:
        print("结论：已译章节数量与原文一致；未译章节已跳过。")
    else:
        print("结论：各章数量与原文一致，可以进入编译与通读检查。")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
