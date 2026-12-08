#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨平台新建翻译项目。

用法：
    python scripts/new_project.py --name my-book --title "书名"
    python scripts/new_project.py --name my-book --title "书名" --source ~/books/book.epub
    python scripts/new_project.py --name my-essay --title "我的文章" --source-lang en

Windows 上仍可使用 scripts/new-project.ps1；两者参数与行为保持一致。
"""

from __future__ import annotations

import argparse
import datetime
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
WORKSPACE = SCRIPT_DIR.parent
EXTRACT_EXTS = {
    ".epub", ".pdf", ".txt", ".text", ".md", ".markdown",
    ".html", ".htm", ".xhtml", ".docx", ".odt", ".rtf", ".fb2",
    ".mobi", ".azw3", ".azw",
}


class NewProjectError(Exception):
    pass


def step(message: str) -> None:
    print(f"==> {message}", flush=True)


def run(cmd: list[str]) -> int:
    proc = subprocess.run(cmd)
    return proc.returncode


def create(args: argparse.Namespace) -> int:
    template = WORKSPACE / "templates" / "project"
    target = WORKSPACE / "projects" / args.name

    if not template.is_dir():
        raise NewProjectError(f"Template not found: {template}")
    if target.exists():
        raise NewProjectError(f"Project already exists: {target}")

    step(f"Create project: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(template, target)

    for sub in ("build", "dist"):
        shutil.rmtree(target / sub, ignore_errors=True)
    (target / "build").mkdir(parents=True, exist_ok=True)
    (target / "dist").mkdir(parents=True, exist_ok=True)

    for path in (target / "chapters").glob("*.tex"):
        path.unlink()
    for path in (target / "figures").iterdir():
        if path.is_file():
            path.unlink()

    (target / "glossary" / "terms.csv").write_text(
        "source,target,category,status,notes,forbidden,first_seen\n",
        encoding="utf-8", newline="",
    )
    (target / "notes" / "progress.csv").write_text(
        "unit,file,status,zh_chars,todo,updated,notes\n",
        encoding="utf-8", newline="",
    )

    init_args = [
        sys.executable, str(SCRIPT_DIR / "init_project.py"),
        "--dir", str(target), "--slug", args.name, "--title", args.title,
        "--source-lang", args.source_lang, "--year", args.year,
    ]
    if args.subtitle:
        init_args += ["--subtitle", args.subtitle]
    if args.author:
        init_args += ["--author", args.author]
    if args.translator:
        init_args += ["--translator", args.translator]

    step("Update project.json")
    code = run(init_args)
    if code != 0:
        return code

    if args.source:
        source = Path(args.source).expanduser()
        if not source.exists():
            raise NewProjectError(f"Source file not found: {source}")
        ext = source.suffix.lower()
        if ext in EXTRACT_EXTS:
            step(f"Extract source ({ext})")
            code = run([
                sys.executable, str(SCRIPT_DIR / "extract.py"),
                "--input", str(source), "--out", str(target / "source"), "--clean",
            ])
            if code == 0:
                step("Scaffold chapter files")
                code = run([
                    sys.executable, str(SCRIPT_DIR / "scaffold.py"),
                    "--project", str(target),
                ])
            if code != 0:
                return code
        else:
            print(f"[WARN] Unsupported source format '{ext}'. Copied to source/; "
                  "convert it to TXT/DOCX/EPUB first (see docs/01-工作流.md stage 0).")
            shutil.copyfile(source, target / "source" / source.name)

    step("Prepare LaTeX metadata")
    code = run([sys.executable, str(SCRIPT_DIR / "prepare.py"), "--project", str(target)])
    if code != 0:
        return code

    print()
    print(f"[OK] Project created: {target}")
    print("Next:")
    print("  1. Fill notes/context.md (stage 1)")
    print(f"  2. Build the glossary (stage 2): python scripts/term_candidates.py --project \"{target}\"")
    print("  3. Pilot translation (stage 3), then chapters (stage 4)")
    print(f"  4. Build PDF: python scripts/build.py --project \"{target}\" --open")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="从 templates/project 新建翻译项目（跨平台）")
    parser.add_argument("--name", required=True, help="项目目录名（小写 kebab-case）")
    parser.add_argument("--title", default="", help="书名")
    parser.add_argument("--subtitle", default="", help="副标题")
    parser.add_argument("--author", default="", help="作者")
    parser.add_argument("--translator", default="", help="译者")
    parser.add_argument("--source-lang", default="en", help="原文语言，默认 en")
    parser.add_argument("--year", default=str(datetime.date.today().year), help="年份")
    parser.add_argument("--source", default="", help="原文文件；可自动抽取")
    args = parser.parse_args()

    try:
        return create(args)
    except NewProjectError as exc:
        print(f"[ERROR] {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
