#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨平台构建翻译项目 PDF（功能与 scripts/build.ps1 对齐）。

流程：
    1. prepare.py 生成 LaTeX 元信息、章序与术语对照表
    2. backmatter.py 生成参考文献与索引（若存在 source/backmatter/）
    3. latexmk -xelatex 编译 main.tex -> build/main.pdf
    4. 复制到 dist/<slug>.pdf（被占用时回退时间戳副本）与 deliverables/<slug>/<slug>.pdf
    5. check.py 执行自动质量检查（可用 --no-check 跳过，--strict 失败时返回非零退出码）

用法：
    python scripts/build.py --project projects/my-book
    python scripts/build.py --project . --clean --open
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
WORKSPACE = SCRIPT_DIR.parent


def step(msg: str) -> None:
    print(f"\n==> {msg}", flush=True)


def open_file(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        opener = shutil.which("xdg-open")
        if opener:
            subprocess.Popen([opener, str(path)])
        else:
            webbrowser.open(path.as_uri())


def parse_pages(log_path: Path) -> str:
    if not log_path.exists():
        return "?"
    text = log_path.read_text(encoding="utf-8", errors="replace")
    matches = re.findall(r"Output written on .*?\((\d+) pages?", text)
    return matches[-1] if matches else "?"


def build_project(
    project: Path,
    clean: bool = False,
    open_after: bool = False,
    no_check: bool = False,
    strict: bool = False,
) -> int:
    project = project.resolve()
    main_tex = project / "main.tex"
    project_json = project / "project.json"
    if not main_tex.exists():
        print(f"[ERROR] main.tex not found in {project}")
        return 1
    if not project_json.exists():
        print(f"[ERROR] project.json not found in {project}")
        return 1

    slug = project.name or "book"
    try:
        meta = json.loads(project_json.read_text(encoding="utf-8-sig"))
        if meta.get("slug"):
            slug = str(meta["slug"])
    except (OSError, json.JSONDecodeError):
        print("[WARN] Could not parse project.json; using folder name as slug.")

    build_dir = project / "build"
    if clean and build_dir.exists():
        step("Clean build directory")
        shutil.rmtree(build_dir, ignore_errors=True)

    step("Prepare metadata and glossary")
    code = subprocess.run(
        [sys.executable, str(SCRIPT_DIR / "prepare.py"), "--project", str(project)]
    ).returncode
    if code != 0:
        print("[ERROR] prepare.py failed.")
        return code

    step("Generate bibliography and index")
    bm_code = subprocess.run(
        [sys.executable, str(SCRIPT_DIR / "backmatter.py"), "--project", str(project)]
    ).returncode
    if bm_code != 0:
        print("[WARN] backmatter.py failed; bibliography/index may be stale.")

    build_dir.mkdir(parents=True, exist_ok=True)

    if not shutil.which("latexmk"):
        print("[ERROR] latexmk not found on PATH. Install TeX Live / TinyTeX first.")
        return 1

    step("Compile with XeLaTeX (latexmk)")
    latex_code = subprocess.run(
        [
            "latexmk",
            "-xelatex",
            "-interaction=nonstopmode",
            "-halt-on-error",
            "-file-line-error",
            "-synctex=1",
            "-outdir=build",
            "main.tex",
        ],
        cwd=str(project),
    ).returncode

    pdf_source = build_dir / "main.pdf"
    log_path = build_dir / "main.log"
    if latex_code != 0 or not pdf_source.exists():
        print(f"[ERROR] LaTeX compilation failed (exit {latex_code}).")
        if log_path.exists():
            print("--- last 60 lines of main.log ---")
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            print("\n".join(lines[-60:]))
        return 1

    step("Copy PDF to dist")
    dist_dir = project / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    pdf_target = dist_dir / f"{slug}.pdf"
    try:
        shutil.copyfile(pdf_source, pdf_target)
    except OSError:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
        pdf_target = dist_dir / f"{slug}-{stamp}.pdf"
        shutil.copyfile(pdf_source, pdf_target)
        print(f"[WARN] dist PDF is locked; wrote {pdf_target} instead.")

    pages = parse_pages(log_path)
    print(f"[OK] PDF: {pdf_target} ({pages} pages)")

    deliverable_dir = WORKSPACE / "deliverables" / slug
    deliverable_dir.mkdir(parents=True, exist_ok=True)
    deliverable_pdf = deliverable_dir / f"{slug}.pdf"
    try:
        shutil.copyfile(pdf_source, deliverable_pdf)
        print(f"[OK] Deliverable: {deliverable_pdf}")
    except OSError as exc:
        print(f"[WARN] Could not copy to deliverables/: {exc}")

    if not no_check:
        step("Quality check")
        check_code = subprocess.run(
            [sys.executable, str(SCRIPT_DIR / "check.py"), "--project", str(project)]
        ).returncode
        if check_code != 0:
            print("[WARN] Quality check reported errors. Review the output above.")
            if strict:
                return check_code

    if open_after:
        open_file(pdf_target)

    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="跨平台构建翻译项目 PDF")
    parser.add_argument("--project", "-p", default=".", help="项目目录，默认当前目录")
    parser.add_argument("--clean", action="store_true", help="编译前清空 build/")
    parser.add_argument("--open", action="store_true", help="构建成功后打开 PDF")
    parser.add_argument("--no-check", action="store_true", help="跳过 check.py 质量检查")
    parser.add_argument("--strict", action="store_true", help="质量检查不通过时返回非零退出码")
    args = parser.parse_args()

    target = Path(args.project)
    if not target.exists():
        print(f"[ERROR] Project path not found: {args.project}")
        return 1

    return build_project(
        target,
        clean=args.clean,
        open_after=args.open,
        no_check=args.no_check,
        strict=args.strict,
    )


if __name__ == "__main__":
    raise SystemExit(main())
