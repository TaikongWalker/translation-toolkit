#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查项目目录与命名是否符合 docs/06-项目结构.md。

用法：
    python scripts/check_structure.py
    python scripts/check_structure.py --project projects/acid-communism
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
CHAPTER = re.compile(r"^(?:ch\d{2}(?:-\d{2})?|conclusion)\.tex$")
REQUIRED = [
    "project.json",
    "main.tex",
    "preamble.tex",
    "chapters",
    "frontmatter",
    "backmatter",
    "glossary/terms.csv",
    "notes/context.md",
    "notes/style.md",
    "notes/decisions.md",
    "notes/progress.csv",
    "source/README.md",
]


def check_project(project: Path) -> list[str]:
    issues = []
    if not SLUG.match(project.name):
        issues.append(f"项目目录不是 kebab-case：{project.name}")

    for rel in REQUIRED:
        if not (project / rel).exists():
            issues.append(f"缺少 {rel}")

    chapters = project / "chapters"
    if chapters.is_dir():
        for tex in sorted(chapters.glob("*.tex")):
            if not CHAPTER.match(tex.name):
                issues.append(f"章节命名不符合 chNN/chNN-MM/conclusion：{tex.name}")
        if (chapters / "_todo").is_dir():
            for tex in sorted((chapters / "_todo").glob("*.tex")):
                if not CHAPTER.match(tex.name):
                    issues.append(f"_todo 章节命名不符合约定：{tex.name}")
    return issues


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="检查项目结构与命名")
    parser.add_argument("--project", help="只检查指定项目目录")
    args = parser.parse_args()

    if args.project:
        projects = [Path(args.project).resolve()]
    else:
        projects_dir = ROOT / "projects"
        projects = sorted(
            path for path in projects_dir.iterdir()
            if path.is_dir() and not path.name.startswith(".")
        ) if projects_dir.is_dir() else []

    total = 0
    for project in projects:
        issues = check_project(project)
        if issues:
            total += len(issues)
            print(f"\n{project.name}")
            for issue in issues:
                print(f"  - {issue}")
        else:
            print(f"{project.name}: OK")

    print(f"\n问题：{total}")
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
