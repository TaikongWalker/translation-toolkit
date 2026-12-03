#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫描翻译工作区，启动本地看板或导出 JSON。

用法：
    python scripts/dashboard_server.py --workspace .
    python scripts/dashboard_server.py --workspace . --port 8787
    python scripts/dashboard_server.py --workspace . --export dashboard/data.json

只读：不修改任何项目文件。本地服务只绑定 127.0.0.1。
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import threading
import webbrowser
from collections import Counter
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = Path(__file__).resolve().parent
DASHBOARD_DIR = ROOT / "dashboard"
SCHEMA_VERSION = 1

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

try:
    import estimate as estimator  # type: ignore
except ImportError:  # 旧版安装可能没有 estimate.py
    estimator = None

try:
    import review as review_mod  # type: ignore
except ImportError:
    review_mod = None

ESTIMATE_DEFAULTS = {
    "budget": 6000,
    "concurrency": 10,
    "wpm": 400,
    "overhead": 5,
    "passes": 1,
    "compare": "5,10,20",
}

CJK = re.compile(r"[\u4e00-\u9fff]")
WORDS = re.compile(r"[A-Za-z][A-Za-z'’\-]*")
BODY_STEM = re.compile(r"^(?:ch\d+(?:-\d+)?|conclusion)$", re.IGNORECASE)
NOT_STARTED = {"", "未译", "待译", "todo", "pending", "未开始"}

try:
    import pymupdf  # type: ignore
except ImportError:
    pymupdf = None

try:
    from pypdf import PdfReader  # type: ignore
except ImportError:
    PdfReader = None


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(read_text(path))
    except (json.JSONDecodeError, OSError):
        return default


def as_int(value) -> int:
    digits = re.sub(r"[^\d]", "", str(value or ""))
    return int(digits) if digits else 0


def word_count(text: str) -> int:
    return len(WORDS.findall(text))


def cjk_count(text: str) -> int:
    return len(CJK.findall(text))


def norm_stem(value: str) -> str:
    value = (value or "").strip()
    match = re.fullmatch(r"ch(\d+)(?:-(\d+))?", value, re.IGNORECASE)
    if match:
        parts = [f"{int(part):02d}" for part in match.groups() if part is not None]
        return "ch" + "-".join(parts)
    return value


def progress_rows(project: Path) -> list[dict]:
    path = project / "notes" / "progress.csv"
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def index_progress(rows: list[dict]) -> dict[str, dict]:
    by_stem = {}
    for row in rows:
        for raw in (Path(row.get("file") or "").stem, row.get("unit") or ""):
            stem = norm_stem(raw)
            if stem:
                by_stem.setdefault(stem, row)
    return by_stem


def is_front_matter(unit: dict) -> bool:
    text = f"{unit.get('file', '')} {unit.get('stem', '')}".lower()
    keys = (
        "frontmatter", "backmatter", "title", "copyright", "contents",
        "dedication", "acknowledg", "bibliography", "index", "afterword",
        "glossary", "fulltext",
    )
    return any(key in text for key in keys)


def manifest_units(project: Path) -> tuple[list[dict], str | None]:
    path = project / "source" / "manifest.csv"
    if not path.exists():
        return [], None
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows or "file" not in rows[0] or "words" not in rows[0]:
        return [], None

    units = []
    for row in rows:
        rel = (row.get("file") or "").strip()
        if not rel:
            continue
        stem = norm_stem(Path(rel).stem)
        units.append({
            "stem": stem,
            "title": (row.get("title") or stem).strip() or stem,
            "file": rel,
            "words": as_int(row.get("words")),
        })
    body = [u for u in units if BODY_STEM.match(u["stem"])]
    if body:
        return body, "manifest"
    body = [u for u in units if not is_front_matter(u)]
    return (body, "manifest") if body else ([], None)


def source_units(project: Path) -> tuple[list[dict], str | None]:
    source = project / "source"
    if not source.is_dir():
        return [], None
    units = []
    for md in sorted(source.glob("*.md")):
        if md.stem.lower() in {"readme", "fulltext"}:
            continue
        units.append({
            "stem": norm_stem(md.stem),
            "title": md.stem,
            "file": md.name,
            "words": word_count(read_text(md)),
        })
    body = [u for u in units if BODY_STEM.match(u["stem"])]
    if body:
        return body, "source"
    body = [u for u in units if not is_front_matter(u)]
    return (body, "source") if body else ([], None)


def progress_units(rows: list[dict]) -> list[dict]:
    units = []
    seen = set()
    for row in rows:
        stem = norm_stem(Path(row.get("file") or "").stem) or norm_stem(row.get("unit") or "")
        if not stem or stem in seen:
            continue
        seen.add(stem)
        units.append({
            "stem": stem,
            "title": (row.get("unit") or stem).strip() or stem,
            "file": row.get("file") or "",
            "words": None,
        })
    return units


def chapter_units(project: Path) -> list[dict]:
    chapters = project / "chapters"
    if not chapters.is_dir():
        return []
    units = []
    for tex in sorted(chapters.glob("*.tex")):
        if "_todo" in tex.parts:
            continue
        units.append({
            "stem": norm_stem(tex.stem),
            "title": tex.stem,
            "file": f"chapters/{tex.name}",
            "words": None,
        })
    return units


def pdf_pages(project: Path) -> tuple[int | None, bool]:
    pdfs = sorted(
        (project / "dist").glob("*.pdf"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not pdfs:
        return None, False
    pdf = pdfs[0]
    if pymupdf is not None:
        try:
            with pymupdf.open(pdf) as doc:
                return doc.page_count, True
        except Exception:
            pass
    if PdfReader is not None:
        try:
            return len(PdfReader(str(pdf)).pages), True
        except Exception:
            pass
    return None, True


def status_is_final(status: str) -> bool:
    return "终检" in status or "定稿" in status or status.strip() == "完成"


def status_is_review(status: str) -> bool:
    return any(key in status for key in ("复核", "审校", "润色"))


def project_stage(statuses: list[str], progress: float | None) -> str:
    if not statuses:
        return "未开始"
    if progress is not None and progress >= 0.999:
        if all(status_is_final(s) for s in statuses):
            return "终检完成"
        if all(status_is_review(s) or status_is_final(s) for s in statuses):
            return "独立复核完成"
        return "初译完成"
    if any(s not in NOT_STARTED for s in statuses):
        return "初译"
    return "未开始"


def build_estimate(project: Path, cjk_per_word: float | None) -> dict | None:
    """用 estimate.py 计算剩余与全书的切分、agent 数和工时。"""
    if estimator is None:
        return None

    ratio = cjk_per_word or 1.5

    def run(all_units: bool) -> dict:
        args = argparse.Namespace(
            budget=ESTIMATE_DEFAULTS["budget"],
            concurrency=ESTIMATE_DEFAULTS["concurrency"],
            wpm=ESTIMATE_DEFAULTS["wpm"],
            overhead=ESTIMATE_DEFAULTS["overhead"],
            passes=ESTIMATE_DEFAULTS["passes"],
            char_ratio=ratio,
            compare=ESTIMATE_DEFAULTS["compare"],
            all=all_units,
            unit=None,
            max_units=0,
        )
        plan = estimator.plan_project(project, args)
        totals = dict(plan["totals"])
        totals["agent_hours"] = round(totals["agent_minutes"] / 60, 2)
        totals["wall_hours"] = round(totals["wall_minutes"] / 60, 2)
        totals["wall_hours_by_concurrency"] = {
            key: round(value / 60, 2)
            for key, value in totals.get("wall_minutes_by_concurrency", {}).items()
        }
        units = {
            row["unit"]: {
                "chunks": row["chunks"],
                "est_minutes": row["est_minutes"],
                "est_cjk": row["est_cjk"],
            }
            for row in plan["units"]
        }
        return {"assumptions": plan["assumptions"], "totals": totals, "units": units}

    try:
        return {"remaining": run(False), "full": run(True)}
    except Exception:
        return None


def build_project(project: Path) -> dict:
    warnings = []
    project_json = project / "project.json"
    meta = load_json(project_json, {})
    if not project_json.exists():
        warnings.append("缺少 project.json，标题使用目录名")

    rows = progress_rows(project)
    by_stem = index_progress(rows)

    units, basis = manifest_units(project)
    if not units:
        units, basis = source_units(project)
    if not units:
        units = chapter_units(project)
        basis = "chapters" if units else None
    if not units:
        units = progress_units(rows)
        basis = "progress" if units else None

    has_manifest = (project / "source" / "manifest.csv").exists()
    has_progress = (project / "notes" / "progress.csv").exists()
    fulltext = project / "source" / "fulltext.md"

    if not has_progress:
        warnings.append("缺少 notes/progress.csv，状态按章节文件推断")

    total_words = None
    unit_words_known = bool(units) and all(u["words"] is not None for u in units)
    if unit_words_known:
        total_words = sum(u["words"] for u in units)
    elif units:
        known = sum(u["words"] or 0 for u in units)
        total_words = known or None

    single_file = fulltext.exists() and not unit_words_known
    if single_file:
        total_words = word_count(read_text(fulltext))
        basis = "fulltext"
        warnings.append("单文件项目：按 fulltext.md 与进度表估算")
    else:
        if not has_manifest and total_words is not None:
            warnings.append("缺少 source/manifest.csv，词数按源文件统计")
        if total_words is None and fulltext.exists():
            total_words = word_count(read_text(fulltext))
            warnings.append("缺少逐章词数，按 fulltext.md 估算")
        if total_words is None:
            md_files = [
                md for md in sorted((project / "source").glob("*.md"))
                if md.stem.lower() not in {"readme", "fulltext"}
            ]
            if md_files:
                total_words = sum(word_count(read_text(md)) for md in md_files)
                warnings.append("缺少 manifest，按 source/*.md 估算词数")
        if units and not unit_words_known:
            warnings.append("缺少逐章词数，按进度表估算")

    translated_words = 0
    translated_cjk = 0
    done = 0
    missing_progress = False

    for unit in units:
        row = by_stem.get(unit["stem"])
        status = (row.get("status") or "").strip() if row else ""
        zh_chars = as_int(row.get("zh_chars")) if row else 0
        tex = project / "chapters" / f"{unit['stem']}.tex"
        tex_cjk = cjk_count(read_text(tex)) if tex.exists() else 0

        if not status:
            if tex_cjk:
                status = "已译"
                zh_chars = zh_chars or tex_cjk
                missing_progress = True
            else:
                status = "未译"
        elif zh_chars == 0 and tex_cjk:
            zh_chars = tex_cjk

        translated = status not in NOT_STARTED and zh_chars > 0
        if translated:
            done += 1
            translated_cjk += zh_chars
            if unit["words"] is not None:
                translated_words += unit["words"]

        unit.update({
            "status": status,
            "zh_chars": zh_chars,
            "translated": translated,
            "progress": 1 if translated else 0,
        })

    if missing_progress:
        warnings.append("部分章节缺少 progress.csv 记录，已按 tex 字数推断")

    if units and not unit_words_known:
        translated_words = round(total_words * done / len(units)) if total_words else None
    elif not units:
        translated_words = None

    remaining_words = (
        total_words - translated_words
        if total_words is not None and translated_words is not None
        else None
    )
    progress = None
    if total_words and translated_words is not None:
        progress = translated_words / total_words
    elif units:
        progress = done / len(units)

    cjk_per_word = (
        translated_cjk / translated_words
        if translated_words else None
    )

    review_data = None
    if review_mod is not None:
        try:
            review_data = review_mod.scan_project(project)
        except Exception:
            review_data = None

    estimate = build_estimate(project, cjk_per_word)
    if estimate and remaining_words is not None and remaining_words <= 0:
        # 全书已完成：剩余编排归零，详情页改用全书口径展示
        totals = estimate["remaining"]["totals"]
        for key in ("units", "words", "paragraphs", "chunks", "agents", "waves", "est_cjk"):
            totals[key] = 0
        totals["agent_minutes"] = 0.0
        totals["wall_minutes"] = 0.0
        totals["agent_hours"] = 0.0
        totals["wall_hours"] = 0.0
        totals["wall_minutes_by_concurrency"] = {
            key: 0.0 for key in totals.get("wall_minutes_by_concurrency", {})
        }
        totals["wall_hours_by_concurrency"] = {
            key: 0.0 for key in totals.get("wall_hours_by_concurrency", {})
        }
        estimate["remaining"]["units"] = {}
    if estimate:
        full_units = estimate["full"]["units"]
        remaining_units = estimate["remaining"]["units"]
        for unit in units:
            info = remaining_units.get(unit["stem"]) or full_units.get(unit["stem"])
            if info:
                unit["estimate_chunks"] = info["chunks"]
                unit["estimate_minutes"] = info["est_minutes"]

    pdf_count, pdf_found = pdf_pages(project)
    if not pdf_found:
        warnings.append("未找到 dist/*.pdf")
    elif pdf_count is None:
        warnings.append("无法读取 PDF 页数（需 pymupdf 或 pypdf）")

    statuses = [u["status"] for u in units] or [
        (row.get("status") or "未译").strip() for row in rows
    ]
    updated = [
        (row.get("updated") or "").strip()
        for row in rows
        if (row.get("updated") or "").strip()
    ]

    # 去重并保持顺序
    warnings = list(dict.fromkeys(warnings))

    return {
        "slug": project.name,
        "title": meta.get("title") or project.name,
        "author": meta.get("author") or "",
        "version": str(meta.get("version") or ""),
        "stage": project_stage(statuses, progress),
        "basis": basis or "progress",
        "last_updated": max(updated) if updated else None,
        "pdf_pages": pdf_count,
        "total_words": total_words,
        "translated_words": translated_words,
        "translated_cjk": translated_cjk,
        "remaining_words": remaining_words,
        "cjk_per_word": cjk_per_word,
        "progress": progress,
        "unit_counts": dict(Counter(statuses)),
        "estimate": estimate,
        "review": review_data,
        "units": [
            {
                "id": u["stem"],
                "title": u["title"],
                "words": u["words"],
                "status": u["status"],
                "zh_chars": u["zh_chars"],
                "translated": u["translated"],
                "progress": u["progress"],
                "estimate_chunks": u.get("estimate_chunks"),
                "estimate_minutes": u.get("estimate_minutes"),
            }
            for u in units
        ],
        "warnings": warnings,
    }


def empty_project(project: Path, error: Exception) -> dict:
    return {
        "slug": project.name,
        "title": project.name,
        "author": "",
        "version": "",
        "stage": "读取失败",
        "basis": "progress",
        "last_updated": None,
        "pdf_pages": None,
        "total_words": None,
        "translated_words": None,
        "translated_cjk": 0,
        "remaining_words": None,
        "cjk_per_word": None,
        "progress": None,
        "unit_counts": {},
        "units": [],
        "warnings": [f"读取失败：{error}"],
    }


def build_workspace_data(workspace: Path) -> dict:
    projects_dir = workspace / "projects"
    projects = []
    skipped = 0

    if projects_dir.is_dir():
        for path in sorted(projects_dir.iterdir()):
            if not path.is_dir() or path.name.startswith("."):
                continue
            has_data = (
                (path / "project.json").exists()
                or (path / "notes" / "progress.csv").exists()
                or (path / "chapters").is_dir()
            )
            if not has_data:
                skipped += 1
                continue
            try:
                projects.append(build_project(path))
            except Exception as exc:  # 单个项目失败不影响其他项目
                projects.append(empty_project(path, exc))

    total_words = sum(p["total_words"] or 0 for p in projects)
    translated_words = sum(p["translated_words"] or 0 for p in projects)
    translated_cjk = sum(p["translated_cjk"] or 0 for p in projects)
    remaining_words = sum(p["remaining_words"] or 0 for p in projects)
    page_values = [p["pdf_pages"] for p in projects if p["pdf_pages"] is not None]
    pages = sum(page_values) if page_values else None

    estimate_tasks = 0
    estimate_agents = 0
    estimate_minutes = 0.0
    for project in projects:
        totals = ((project.get("estimate") or {}).get("remaining") or {}).get("totals") or {}
        estimate_tasks += totals.get("chunks") or 0
        estimate_agents += totals.get("agents") or 0
        estimate_minutes += totals.get("agent_minutes") or 0

    config = load_json(workspace / "dashboard.config.json", {})
    defaults = {
        "price_in": None,
        "price_out": None,
        "tokens_per_word": 1.4,
        "tokens_per_char": 1.5,
        "review_price_in": None,
        "review_price_out": None,
        "review_output_ratio": 0.3,
        "review_input_per_char": 1.0,
    }
    if isinstance(config.get("defaults"), dict):
        for key in defaults:
            if key in config["defaults"]:
                defaults[key] = config["defaults"][key]

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "workspace": {
            "label": workspace.name or "workspace",
            "project_count": len(projects),
            "skipped_count": skipped,
        },
        "totals": {
            "projects": len(projects),
            "total_words": total_words,
            "translated_words": translated_words,
            "translated_cjk": translated_cjk,
            "remaining_words": remaining_words,
            "pdf_pages": pages,
            "progress": (translated_words / total_words) if total_words else None,
            "estimate": {
                "tasks": estimate_tasks,
                "agents": estimate_agents,
                "agent_hours": round(estimate_minutes / 60, 2),
                "concurrency": ESTIMATE_DEFAULTS["concurrency"],
                "wall_hours": round(
                    estimate_minutes / 60 / ESTIMATE_DEFAULTS["concurrency"], 2
                ),
            },
        },
        "defaults": defaults,
        "projects": projects,
    }


class DashboardHandler(SimpleHTTPRequestHandler):
    workspace: Path

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DASHBOARD_DIR), **kwargs)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/data":
            try:
                payload = json.dumps(
                    build_workspace_data(self.workspace),
                    ensure_ascii=False,
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except Exception as exc:
                payload = json.dumps(
                    {"error": str(exc)}, ensure_ascii=False
                ).encode("utf-8")
                self.send_response(500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            return
        if path == "/api/health":
            payload = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        super().do_GET()

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/shutdown":
            payload = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        self.send_error(405)

    def log_message(self, format, *args):
        pass


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="翻译工作区本地看板")
    parser.add_argument("--workspace", default=str(ROOT), help="工作区路径")
    parser.add_argument("--port", type=int, default=8787, help="本地端口，默认 8787")
    parser.add_argument("--export", help="只导出 JSON 到指定路径，不启动服务")
    parser.add_argument("--open", action="store_true", help="启动后打开浏览器")
    args = parser.parse_args()

    workspace = Path(args.workspace).expanduser().resolve()
    if not workspace.is_dir():
        print(f"工作区不存在：{workspace}")
        return 1

    if args.export:
        output = Path(args.export).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        data = build_workspace_data(workspace)
        output.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"已导出：{output}")
        print(f"项目数：{data['workspace']['project_count']}")
        return 0

    if not DASHBOARD_DIR.is_dir():
        print(f"找不到前端目录：{DASHBOARD_DIR}")
        return 1

    DashboardHandler.workspace = workspace
    server = ThreadingHTTPServer(("127.0.0.1", args.port), DashboardHandler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"工作区：{workspace}")
    print(f"看板：{url}")
    print("Ctrl+C 停止")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
