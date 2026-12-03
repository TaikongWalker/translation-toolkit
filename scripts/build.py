#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨平台构建入口：生成元数据与术语表、编译 PDF、复制成品、运行质检。

用法：
    python scripts/build.py --project projects/my-book
    python scripts/build.py --project projects/my-book --clean --open
    python scripts/build.py --project projects/my-book --json

Windows 上仍可使用 scripts/build.ps1；两者参数与输出保持一致。
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
WORKSPACE = SCRIPT_DIR.parent


class BuildError(Exception):
    """构建过程中的可报告错误。"""

    def __init__(self, message: str, log_tail: list[str] | None = None) -> None:
        super().__init__(message)
        self.log_tail = log_tail or []


def say(message: str) -> None:
    print(message, flush=True)


def step(message: str, as_json: bool) -> None:
    if not as_json:
        print(f"\n==> {message}", flush=True)


def run(cmd: list[str], *, cwd: Path | None = None, capture: bool = False,
        check: bool = False) -> subprocess.CompletedProcess:
    """运行子进程；统一 UTF-8，避免 Windows 代码页干扰。"""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True if capture else None,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=check,
    )


def find_latexmk() -> str:
    found = shutil.which("latexmk")
    if found:
        return found
    raise BuildError(
        "latexmk not found. Install TeX Live (Linux), MacTeX (macOS) or MiKTeX/TeX Live (Windows)."
    )


def open_path(path: Path) -> None:
    system = platform.system()
    try:
        if system == "Windows":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif system == "Darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError:
        webbrowser.open(path.as_uri())


def read_pages(log_path: Path) -> int | None:
    if not log_path.exists():
        return None
    text = log_path.read_text(encoding="utf-8", errors="replace")
    matches = re.findall(r"Output written on .*?\((\d+) pages?", text)
    return int(matches[-1]) if matches else None


def copy_pdf(source: Path, target: Path) -> tuple[Path, bool]:
    """复制 PDF；目标被占用时改写时间戳副本。返回 (最终路径, 是否改名)。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copyfile(source, target)
        return target, False
    except PermissionError:
        stamp = time.strftime("%Y%m%d-%H%M")
        fallback = target.with_name(f"{target.stem}-{stamp}{target.suffix}")
        shutil.copyfile(source, fallback)
        return fallback, True


def build(args: argparse.Namespace) -> int:
    project = Path(args.project).expanduser().resolve()
    main_tex = project / "main.tex"
    project_json = project / "project.json"
    if not main_tex.exists():
        raise BuildError(f"main.tex not found in {project}")
    if not project_json.exists():
        raise BuildError(f"project.json not found in {project}")

    slug = "book"
    try:
        meta = json.loads(project_json.read_text(encoding="utf-8-sig"))
        slug = str(meta.get("slug") or slug)
    except (json.JSONDecodeError, OSError):
        if not args.json:
            say("[WARN] Could not parse project.json; using 'book' as slug.")

    if args.clean:
        step("Clean build directory", args.json)
        shutil.rmtree(project / "build", ignore_errors=True)

    step("Prepare metadata and glossary", args.json)
    proc = run([sys.executable, str(SCRIPT_DIR / "prepare.py"), "--project", str(project)],
               capture=args.json)
    if proc.returncode != 0:
        raise BuildError(f"prepare.py failed (exit {proc.returncode})")
    if not args.json and proc.stdout:
        say(proc.stdout.rstrip())

    step("Generate bibliography and index", args.json)
    proc = run([sys.executable, str(SCRIPT_DIR / "backmatter.py"), "--project", str(project)],
               capture=args.json)
    if proc.returncode != 0 and not args.json:
        say("[WARN] backmatter.py failed; bibliography/index may be stale.")
    elif not args.json and proc.stdout:
        say(proc.stdout.rstrip())

    (project / "build").mkdir(parents=True, exist_ok=True)

    step("Compile with XeLaTeX (latexmk)", args.json)
    latexmk = find_latexmk()
    cmd = [
        latexmk, "-xelatex", "-interaction=nonstopmode", "-halt-on-error",
        "-file-line-error", "-synctex=1", "-outdir=build", "main.tex",
    ]
    proc = run(cmd, cwd=project, capture=args.json)
    if not args.json and proc.stdout:
        say(proc.stdout.rstrip())
    if not args.json and proc.stderr:
        say(proc.stderr.rstrip())

    pdf_source = project / "build" / "main.pdf"
    if proc.returncode != 0 or not pdf_source.exists():
        log = project / "build" / "main.log"
        tail: list[str] = []
        if log.exists():
            tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]
        if args.json:
            raise BuildError(
                f"LaTeX compilation failed (exit {proc.returncode})", log_tail=tail,
            )
        say(f"[ERROR] LaTeX compilation failed (exit {proc.returncode}).")
        if tail:
            say("--- last 60 lines of main.log ---")
            say("\n".join(tail))
        return 1

    step("Copy PDF to dist", args.json)
    target, renamed = copy_pdf(pdf_source, project / "dist" / f"{slug}.pdf")
    if renamed and not args.json:
        say(f"[WARN] dist PDF is locked (open in a viewer); wrote {target} instead.")
    pages = read_pages(project / "build" / "main.log")
    if not args.json:
        say(f"[OK] PDF: {target} ({pages if pages is not None else '?'} pages)")

    step("Copy to deliverables", args.json)
    product = WORKSPACE / "成品" / slug
    product_pdf, _ = copy_pdf(pdf_source, product / f"{slug}.pdf")
    if not args.json:
        say(f"[OK] product: {product_pdf}")

    check_code = 0
    check_summary: dict | None = None
    if not args.no_check:
        step("Quality check", args.json)
        if args.json:
            proc = run([sys.executable, str(SCRIPT_DIR / "check.py"), "--project", str(project), "--json"],
                       capture=True)
            check_code = proc.returncode
            try:
                result = json.loads(proc.stdout)
                check_summary = result.get("summary")
            except json.JSONDecodeError:
                check_summary = None
        else:
            proc = run([sys.executable, str(SCRIPT_DIR / "check.py"), "--project", str(project)])
            check_code = proc.returncode
            if proc.stdout:
                say(proc.stdout.rstrip())
        if check_code != 0 and not args.json:
            say("[WARN] Quality check reported errors. Review the output above.")

    final_exit = check_code if args.strict else 0

    if args.json:
        payload = {
            "ok": final_exit == 0,
            "exit_code": final_exit,
            "pdf": str(target),
            "product": str(product_pdf),
            "pages": pages,
            "check": check_summary or {
                "ok": check_code == 0,
                "error": None,
                "warn": None,
                "info": None,
            },
        }
        print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))

    if args.open:
        open_path(target)

    return final_exit


def main() -> int:
    parser = argparse.ArgumentParser(description="构建翻译项目为 PDF（跨平台）")
    parser.add_argument("--project", "-p", default=".", help="项目目录，默认当前目录")
    parser.add_argument("--clean", action="store_true", help="先清空 build/")
    parser.add_argument("--open", action="store_true", help="构建后打开 PDF")
    parser.add_argument("--no-check", action="store_true", help="跳过质检")
    parser.add_argument("--strict", action="store_true", help="质检有错误时以非零退出")
    parser.add_argument("--json", action="store_true", help="输出单行 JSON")
    args = parser.parse_args()

    try:
        return build(args)
    except BuildError as exc:
        if args.json:
            payload = {"ok": False, "exit_code": 1, "error": str(exc)}
            if exc.log_tail:
                payload["log_tail"] = exc.log_tail
            print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        else:
            print(f"[ERROR] {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
