#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫描翻译工作区，启动本地看板或导出 JSON。

用法：
    python scripts/dashboard_server.py --workspace .
    python scripts/dashboard_server.py --workspace . --port 8787
    python scripts/dashboard_server.py --workspace . --export dashboard/data.json

默认只读；对照页的段落保存与导出会把改动写入项目目录，
写入前备份到 notes/archive/。本地服务只绑定 127.0.0.1。
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
import threading
import webbrowser
from collections import Counter
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    _BUNDLE_ROOT = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    ROOT = _BUNDLE_ROOT
    SCRIPT_DIR = _BUNDLE_ROOT / "scripts"
    DASHBOARD_DIR = _BUNDLE_ROOT / "dashboard"
else:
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

try:
    import align as align_mod  # type: ignore
except ImportError:  # 旧版安装可能没有 align.py
    align_mod = None

try:
    import compare_service as cmp_service  # type: ignore
except ImportError:
    cmp_service = None

try:
    import llm_service as llm_mod  # type: ignore
except ImportError:
    llm_mod = None

try:
    import glossary_service as glossary_mod  # type: ignore
except ImportError:
    glossary_mod = None

try:
    import qa_service as qa_mod  # type: ignore
except ImportError:
    qa_mod = None

try:
    import bilingual_export as bilingual_mod  # type: ignore
except ImportError:
    bilingual_mod = None

from _common import (  # noqa: E402
    BODY_STEM,
    CJK,
    NOT_STARTED,
    STRUCT_LINE as STRUCT,
    WORDS,
    as_int,
    cjk_count,
    load_json,
    norm_stem,
    read_csv_rows,
    read_text,
    word_count,
)

ESTIMATE_DEFAULTS = {
    "budget": 6000,
    "concurrency": 10,
    "wpm": 400,
    "overhead": 5,
    "passes": 1,
    "compare": "5,10,20",
}

try:
    import pymupdf  # type: ignore
except ImportError:
    pymupdf = None

try:
    from pypdf import PdfReader  # type: ignore
except ImportError:
    PdfReader = None


def progress_rows(project: Path) -> list[dict]:
    return read_csv_rows(project / "notes" / "progress.csv")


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


def longest_session(entries, gap_minutes: int = 30) -> float | None:
    """把提交时间按间隔聚类，返回最长连续段（小时），不累加并行任务。"""
    if not entries:
        return None
    stamps = sorted(stamp for stamp, _ in entries)
    start = prev = stamps[0]
    best = 0.0
    for stamp in stamps[1:]:
        if (stamp - prev).total_seconds() > gap_minutes * 60:
            best = max(best, (prev - start).total_seconds())
            start = stamp
        prev = stamp
    best = max(best, (prev - start).total_seconds())
    return round(best / 3600, 1)


def build_report(project: Path) -> dict:
    """项目整体报告：规模、进度、审校、抽样、时间线、token 估算。"""
    rows = progress_rows(project)
    statuses = [(row.get("status") or "").strip() or "未译" for row in rows]
    counts = Counter(statuses)

    paragraphs = 0
    sentences = 0
    notes = 0
    cjk = 0
    for tex in sorted((project / "chapters").glob("*.tex")):
        text = read_text(tex)
        cjk += cjk_count(text)
        notes += len(re.findall(r"\\zhu\s*\{", text))
        sentences += len(re.findall(r"[。！？；]", text))
        if align_mod is not None:
            try:
                paragraphs += len(align_mod.split_target(text))
            except Exception:
                paragraphs += len([b for b in re.split(r"\n\s*\n", text) if b.strip()])
        else:
            paragraphs += len([b for b in re.split(r"\n\s*\n", text) if b.strip()])

    total_words = sum(as_int(row.get("source_words")) for row in rows) or None
    if total_words is None:
        manifest = project / "source" / "manifest.csv"
        if manifest.exists():
            with manifest.open(encoding="utf-8-sig", newline="") as fh:
                total_words = sum(as_int(row.get("words")) for row in csv.DictReader(fh))

    review = None
    if review_mod is not None:
        try:
            review = review_mod.scan_project(project)
        except Exception:
            review = None

    sampling = None
    samples = sorted((project / "notes" / "audit").glob("sample-*.json"))
    if samples:
        data = load_json(samples[-1], {})
        sampled = as_int(data.get("sampled_paragraphs"))
        sampling = {
            "date": data.get("date") or samples[-1].stem.replace("sample-", ""),
            "sampled": sampled,
            "total": paragraphs,
            "ratio": round(sampled / paragraphs, 4) if paragraphs else None,
            "units": as_int(data.get("units")),
        }

    timeline = {"first": None, "last": None, "span_hours": None, "commits": None,
                "session_hours": None,
                "review_first": None, "review_last": None, "review_span_hours": None,
                "review_session_hours": None, "review_commits": None}
    try:
        proc = subprocess.run(
            ["git", "log", "--format=%aI|%s"],
            cwd=project, capture_output=True, text=True, timeout=10,
        )
        if proc.returncode == 0:
            entries = []
            for line in proc.stdout.splitlines():
                if "|" not in line:
                    continue
                stamp, subject = line.split("|", 1)
                try:
                    entries.append((datetime.fromisoformat(stamp), subject))
                except ValueError:
                    continue
            if entries:
                entries.sort(key=lambda item: item[0])
                first, last = entries[0][0], entries[-1][0]
                timeline.update({
                    "first": first.isoformat(timespec="minutes"),
                    "last": last.isoformat(timespec="minutes"),
                    "span_hours": round((last - first).total_seconds() / 3600, 1),
                    "session_hours": longest_session(entries),
                    "commits": len(entries),
                })
                review_entries = [
                    item for item in entries
                    if re.search(r"审校|润色|采用|译注|review|校对", item[1])
                ]
                if review_entries:
                    rfirst, rlast = review_entries[0][0], review_entries[-1][0]
                    timeline.update({
                        "review_first": rfirst.isoformat(timespec="minutes"),
                        "review_last": rlast.isoformat(timespec="minutes"),
                        "review_span_hours": round((rlast - rfirst).total_seconds() / 3600, 1),
                        "review_session_hours": longest_session(review_entries),
                        "review_commits": len(review_entries),
                    })
    except Exception:
        pass

    tokens = {
        "input": round((total_words or 0) * 1.4),
        "output": round(cjk * 1.5),
    }

    pdf_count, _ = pdf_pages(project)
    return {
        "ok": True,
        "project": project.name,
        "pdf_pages": pdf_count,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "scale": {
            "units": len(rows),
            "words": total_words,
            "cjk": cjk,
            "paragraphs": paragraphs,
            "sentences": sentences,
            "notes": notes,
        },
        "progress": {
            "counts": dict(counts),
            "translated": sum(1 for s in statuses if s and s not in NOT_STARTED),
        },
        "review": review["totals"] if review else None,
        "sampling": sampling,
        "timeline": timeline,
        "tokens": tokens,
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


UNIT_RE = re.compile(r"^(?:ch\d+(?:-\d+)?|conclusion)$", re.IGNORECASE)
PROJECT_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
ALLOWED_EXPORTS = {"tex", "md", "txt"}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
WRITE_LOCK = threading.RLock()


def resolve_project(workspace: Path, slug: str) -> Path:
    slug = (slug or "").strip()
    if not slug or not PROJECT_SLUG_RE.fullmatch(slug):
        raise ValueError("项目名不合法")
    root = (workspace / "projects").resolve()
    project = (root / slug).resolve()
    if project == root or root not in project.parents:
        raise ValueError("项目路径越界")
    if not project.is_dir():
        raise FileNotFoundError(f"项目不存在：{slug}")
    return project


def resolve_unit(unit: str, project: Path, need_source: bool = True) -> tuple[Path, Path]:
    unit = (unit or "").strip()
    if not UNIT_RE.fullmatch(unit):
        raise ValueError("单元名不合法")
    source = project / "source" / f"{unit}.md"
    target = project / "chapters" / f"{unit}.tex"
    if need_source and not source.exists():
        raise FileNotFoundError(f"找不到源文：{source.name}")
    if not target.exists():
        raise FileNotFoundError(f"找不到译文：chapters/{unit}.tex")
    return source, target


def tex_inline(text: str) -> str:
    """把译文里的常见行内命令转成对照页可读文本。"""
    if cmp_service is not None:
        return cmp_service.clean_tex_plain(text)
    text = re.sub(r"\\zhu\s*\{([^{}]*)\}", lambda m: "〔" + m.group(1) + "〕", text)
    text = re.sub(r"\\(?:emph|textit|textbf|textsc|texttt)\s*\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\[a-zA-Z@]+\*?(?:\[[^\]]*\])?", "", text)
    return text.replace("{", "").replace("}", "").replace("~", " ")


def paragraph_spans(text: str) -> list[dict]:
    """返回译文正文段落在原文件中的字符区间（与 align.target_paragraph_spans 同源）。"""
    if align_mod is not None and hasattr(align_mod, "target_paragraph_spans"):
        return align_mod.target_paragraph_spans(text)
    raise RuntimeError("缺少 scripts/align.py")


def build_alignment(project: Path, unit: str) -> dict:
    if cmp_service is None:
        raise RuntimeError("缺少 scripts/compare_service.py，无法生成对照数据")
    return cmp_service.build_enriched_alignment(project, unit, write_lock=WRITE_LOCK)


def save_paragraph(
    project: Path,
    unit: str,
    paragraph_id: str,
    new_text: str,
    allow_split: bool = False,
    sentence_index: int | None = None,
) -> dict:
    if cmp_service is None:
        raise RuntimeError("缺少 scripts/compare_service.py")
    _, target = resolve_unit(unit, project, need_source=False)
    if sentence_index is not None:
        return cmp_service.replace_sentence_in_paragraph(
            project, unit, target, paragraph_id, sentence_index, new_text, write_lock=WRITE_LOCK
        )
    return cmp_service.save_paragraph_tex(
        project, unit, target, paragraph_id, new_text, allow_split=allow_split, write_lock=WRITE_LOCK
    )


def build_project_pdf(project: Path) -> dict:
    """调用 scripts/build.py 编译当前项目 PDF，返回页数与在线预览 URL。"""
    script = SCRIPT_DIR / "build.py"
    if not script.exists():
        raise RuntimeError("缺少 scripts/build.py")
    proc = subprocess.run(
        [sys.executable, str(script), "--project", str(project), "--no-check"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
    )
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        raise RuntimeError(out[-1200:] or f"PDF 编译失败（退出码 {proc.returncode}）")
    m = re.search(r"\[OK\] PDF: .*?\((\d+|\?) pages\)", out)
    pages = int(m.group(1)) if m and m.group(1).isdigit() else None
    ts = int(datetime.now().timestamp())
    return {
        "ok": True,
        "pages": pages,
        "pdf_url": f"/api/pdf?project={project.name}&t={ts}",
        "output": out[-1200:],
    }


def export_unit(project: Path, unit: str, fmt: str, rel_path: str | None) -> dict:
    fmt = (fmt or "tex").lower()
    if fmt not in ALLOWED_EXPORTS:
        raise ValueError("导出格式只支持 tex / md / txt")
    _, target = resolve_unit(unit, project, need_source=False)

    if rel_path:
        rel = Path(rel_path)
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError("导出路径必须是项目内的相对路径")
        if rel.suffix.lower().lstrip(".") != fmt:
            rel = rel.with_suffix("." + fmt)
    else:
        rel = Path("exports") / f"{unit}.{fmt}"

    output = (project / rel).resolve()
    if project not in output.parents and output != project:
        raise ValueError("导出路径越界")

    raw = target.read_text(encoding="utf-8", errors="replace")
    if fmt == "tex":
        content = raw
    else:
        data = build_alignment(project, unit)
        paragraphs = [p["target_display"] for p in data.get("paragraphs", [])]
        if fmt == "md":
            title = f"# {unit}"
            content = title + "\n\n" + "\n\n".join(paragraphs) + "\n"
        else:
            content = "\n\n".join(paragraphs) + "\n"

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(content, encoding="utf-8", newline="")
    return {
        "ok": True,
        "path": output.relative_to(project).as_posix(),
        "bytes": len(content.encode("utf-8")),
    }


BOOK_EXPORT_FORMATS = {"md", "html", "epub", "docx", "all"}


def export_book(project: Path, fmt: str) -> dict:
    """调用 scripts/export.py，把书稿导出为 Pandoc 格式。"""
    fmt = (fmt or "").lower()
    if fmt not in BOOK_EXPORT_FORMATS:
        raise ValueError("导出格式只支持 md / html / epub / docx / all")
    script = SCRIPT_DIR / "export.py"
    if not script.exists():
        raise RuntimeError("缺少 scripts/export.py")
    proc = subprocess.run(
        [sys.executable, str(script), "--project", str(project), "--format", fmt, "--json"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
    )
    text = (proc.stdout or "").strip()
    start = text.find("{")
    if start < 0:
        raise RuntimeError((proc.stderr or text or "导出失败").strip()[-800:])
    try:
        payload = json.loads(text[start:])
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"导出输出无法解析：{exc}") from exc
    payload["stderr"] = (proc.stderr or "").strip()[-800:]
    return payload


PROJECT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")


def import_project(workspace: Path, payload: dict) -> dict:
    """调用 new_project.py 建项目并抽取原文。"""
    name = str(payload.get("name", "")).strip().lower()
    title = str(payload.get("title", "")).strip()
    author = str(payload.get("author", "")).strip()
    source = str(payload.get("source", "")).strip()
    source_lang = str(payload.get("source_lang", "en")).strip() or "en"
    if not PROJECT_NAME_RE.fullmatch(name):
        raise ValueError("项目名只能用小写字母、数字和连字符，2—41 个字符")
    if not title:
        raise ValueError("书名不能为空")
    target = workspace / "projects" / name
    if target.exists():
        raise ValueError(f"项目已存在：{name}")
    script = SCRIPT_DIR / "new_project.py"
    if not script.exists():
        raise RuntimeError("缺少 scripts/new_project.py")
    if source:
        source_path = Path(source).expanduser()
        if not source_path.exists():
            raise FileNotFoundError(f"原文文件不存在：{source_path}")
        source = str(source_path.resolve())
    cmd = [
        sys.executable, str(script), "--name", name, "--title", title,
        "--source-lang", source_lang,
    ]
    if author:
        cmd += ["--author", author]
    if source:
        cmd += ["--source", source]
    proc = subprocess.run(
        cmd, cwd=workspace, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=900,
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        raise RuntimeError(output.strip()[-1200:] or "创建项目失败")
    return {"ok": True, "project": name, "output": output.strip()[-2000:]}


class DashboardHandler(SimpleHTTPRequestHandler):
    workspace: Path
    write_lock = WRITE_LOCK

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DASHBOARD_DIR), **kwargs)

    def is_same_origin(self) -> bool:
        host = (self.headers.get("Host") or "").strip()
        if host:
            host_name = urlparse(f"http://{host}").hostname or ""
            if host_name.lower() not in LOCAL_HOSTS:
                return False
        sec_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sec_site == "cross-site":
            return False
        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            if origin.lower() == "null":
                return False
            origin_host = (urlparse(origin).hostname or "").lower()
            if origin_host not in LOCAL_HOSTS:
                return False
        return True

    def send_json(self, code: int, obj) -> None:
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 4_000_000:
            raise ValueError("请求体为空或过大")
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("请求体不是合法 JSON") from exc
        if not isinstance(body, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return body

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/alignment":
            try:
                query = parse_qs(parsed.query)
                slug = (query.get("project") or [""])[0]
                unit = (query.get("unit") or [""])[0]
                project = resolve_project(self.workspace, slug)
                resolve_unit(unit, project, need_source=False)
                self.send_json(200, build_alignment(project, unit))
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/lookup":
            try:
                if cmp_service is None:
                    raise RuntimeError("缺少 scripts/compare_service.py")
                query = parse_qs(parsed.query)
                slug = (query.get("project") or [""])[0]
                q = (query.get("q") or [""])[0]
                unit = (query.get("unit") or [""])[0]
                project = resolve_project(self.workspace, slug)
                self.send_json(200, cmp_service.lookup_selection(project, q, current_unit=unit))
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/bilingual-preview":
            try:
                query = parse_qs(parsed.query)
                slug = (query.get("project") or [""])[0]
                unit = (query.get("unit") or [""])[0].strip()
                project = resolve_project(self.workspace, slug)
                meta = load_json(project / "project.json", {})
                out_slug = str(meta.get("slug") or project.name)
                fname = f"{unit}-bilingual.html" if unit else f"{out_slug}-bilingual.html"
                html_path = self.workspace / "deliverables" / out_slug / fname
                if not html_path.exists():
                    raise FileNotFoundError(f"尚未导出双语 HTML：{fname}，请先点击导出按钮")
                raw = html_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/qa-scan":
            try:
                if qa_mod is None:
                    raise RuntimeError("缺少 scripts/qa_service.py")
                query = parse_qs(parsed.query)
                slug = (query.get("project") or [""])[0]
                project = resolve_project(self.workspace, slug)
                self.send_json(200, qa_mod.scan_project_qa(project))
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/glossary":
            try:
                if glossary_mod is None:
                    raise RuntimeError("缺少 scripts/glossary_service.py")
                query = parse_qs(parsed.query)
                slug = (query.get("project") or [""])[0]
                project = resolve_project(self.workspace, slug)
                self.send_json(200, glossary_mod.list_glossary(project, include_usage=True))
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/llm-config":
            try:
                if llm_mod is None:
                    raise RuntimeError("缺少 scripts/llm_service.py")
                self.send_json(200, llm_mod.public_llm_config(self.workspace))
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/pdf":
            try:
                query = parse_qs(parsed.query)
                slug = (query.get("project") or [""])[0]
                project = resolve_project(self.workspace, slug)
                meta = load_json(project / "project.json", {})
                pdf_slug = str(meta.get("slug") or project.name)
                pdf_path = project / "dist" / f"{pdf_slug}.pdf"
                if not pdf_path.exists():
                    pdfs = sorted((project / "dist").glob("*.pdf")) if (project / "dist").exists() else []
                    if not pdfs:
                        raise FileNotFoundError("尚未生成 PDF，请先点击「编译 PDF」")
                    pdf_path = pdfs[0]
                raw = pdf_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", f'inline; filename="{pdf_path.name}"')
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/report":
            try:
                query = parse_qs(parsed.query)
                slug = (query.get("project") or [""])[0]
                project = resolve_project(self.workspace, slug)
                self.send_json(200, build_report(project))
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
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
        if not self.is_same_origin():
            self.send_json(403, {"error": "拒绝跨站请求（仅允许本机同源访问）"})
            return
        path = urlparse(self.path).path
        if path == "/api/paragraph":
            try:
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                raw_si = body.get("sentence_index")
                sent_idx = int(raw_si) if raw_si is not None and str(raw_si) != "" else None
                with self.write_lock:
                    result = save_paragraph(
                        project,
                        str(body.get("unit", "")),
                        str(body.get("id", "")),
                        str(body.get("target", "")),
                        allow_split=bool(body.get("allow_split", False)),
                        sentence_index=sent_idx,
                    )
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/paragraph-merge":
            try:
                if cmp_service is None:
                    raise RuntimeError("缺少 scripts/compare_service.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                unit = str(body.get("unit", ""))
                _, target = resolve_unit(unit, project, need_source=False)
                with self.write_lock:
                    result = cmp_service.merge_with_next_paragraph(
                        project, unit, target, str(body.get("id", "")), write_lock=self.write_lock
                    )
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/llm-polish":
            try:
                if llm_mod is None or cmp_service is None:
                    raise RuntimeError("缺少 scripts/llm_service.py 或 scripts/compare_service.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                unit = str(body.get("unit", ""))
                pid = str(body.get("id", ""))
                scope = str(body.get("scope", "paragraph")).strip() or "paragraph"
                style = str(body.get("style", "natural")).strip() or "natural"
                instruction = str(body.get("instruction", ""))
                previous_draft = str(body.get("previous_draft", ""))

                meta = load_json(project / "project.json", {})
                book_title = str(meta.get("title") or project.name)

                src_txt = str(body.get("source_text") or "")
                tgt_txt = str(body.get("target_text") or "")
                glossary_hits: list[dict] = []
                if unit and pid:
                    try:
                        resolve_unit(unit, project, need_source=False)
                        al = build_alignment(project, unit)
                        para = next((p for p in al.get("paragraphs", []) if p.get("id") == pid), None)
                        if para:
                            glossary_hits = para.get("terms", [])
                            if not src_txt:
                                src_txt = para.get("source", "")
                            if not tgt_txt:
                                tgt_txt = para.get("target", "")
                    except Exception:
                        pass

                result = llm_mod.polish_text(
                    workspace=self.workspace,
                    source_text=src_txt,
                    target_text=tgt_txt,
                    scope=scope,
                    style=style,
                    instruction=instruction,
                    book_title=book_title,
                    glossary_hits=glossary_hits,
                    previous_draft=previous_draft,
                )
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(502, {"error": str(exc)})
            return
        if path == "/api/build-pdf":
            try:
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                with self.write_lock:
                    result = build_project_pdf(project)
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except subprocess.TimeoutExpired:
                self.send_json(504, {"error": "PDF 编译超时（超过 5 分钟）"})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/alignment-adjust":
            try:
                if cmp_service is None:
                    raise RuntimeError("缺少 scripts/compare_service.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                unit = str(body.get("unit", ""))
                resolve_unit(unit, project, need_source=False)
                with self.write_lock:
                    result = cmp_service.adjust_alignment_override(
                        project=project,
                        unit=unit,
                        paragraph_id=str(body.get("id", "")),
                        action=str(body.get("action", "")),
                        write_lock=None,
                    )
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/note":
            try:
                if cmp_service is None:
                    raise RuntimeError("缺少 scripts/compare_service.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                unit = str(body.get("unit", ""))
                _, target = resolve_unit(unit, project, need_source=False)
                raw_note_idx = body.get("note_index")
                note_idx = int(raw_note_idx) if raw_note_idx is not None and str(raw_note_idx) != "" else None
                raw_sent_idx = body.get("sentence_index")
                sent_idx = int(raw_sent_idx) if raw_sent_idx is not None and str(raw_sent_idx) != "" else None
                with self.write_lock:
                    result = cmp_service.mutate_paragraph_note(
                        project=project,
                        unit=unit,
                        target_path=target,
                        paragraph_id=str(body.get("id", "")),
                        action=str(body.get("action", "")),
                        note_index=note_idx,
                        content=str(body.get("content", "")),
                        anchor=str(body.get("anchor", "")),
                        sentence_index=sent_idx,
                        kind=str(body.get("kind", "zhu")),
                        write_lock=None,
                    )
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/qa-autofix":
            try:
                if qa_mod is None:
                    raise RuntimeError("缺少 scripts/qa_service.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                units = body.get("units")
                codes = body.get("codes")
                unit_list = [str(u) for u in units] if isinstance(units, list) else None
                code_list = [str(c) for c in codes] if isinstance(codes, list) else None
                with self.write_lock:
                    result = qa_mod.autofix_project_qa(project, units=unit_list, codes=code_list)
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/glossary/term":
            try:
                if glossary_mod is None:
                    raise RuntimeError("缺少 scripts/glossary_service.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                with self.write_lock:
                    result = glossary_mod.save_glossary_term(project, body)
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/glossary/delete":
            try:
                if glossary_mod is None:
                    raise RuntimeError("缺少 scripts/glossary_service.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                raw_idx = body.get("row_index")
                if raw_idx is None or str(raw_idx).strip() == "":
                    raise ValueError("缺少 row_index")
                with self.write_lock:
                    result = glossary_mod.delete_glossary_term(project, int(raw_idx))
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/glossary/replace-preview":
            try:
                if glossary_mod is None:
                    raise RuntimeError("缺少 scripts/glossary_service.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                units = body.get("units")
                unit_list = [str(u) for u in units] if isinstance(units, list) else None
                result = glossary_mod.preview_global_replace(
                    project=project,
                    find_text=str(body.get("find", "")),
                    replace_text=str(body.get("replace", "")),
                    units=unit_list,
                    include_notes=bool(body.get("include_notes", True)),
                )
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/glossary/replace-apply":
            try:
                if glossary_mod is None:
                    raise RuntimeError("缺少 scripts/glossary_service.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                units = body.get("units")
                unit_list = [str(u) for u in units] if isinstance(units, list) else None
                raw_idx = body.get("update_term_index")
                term_idx = int(raw_idx) if raw_idx is not None and str(raw_idx).strip() != "" else None
                with self.write_lock:
                    result = glossary_mod.apply_global_replace(
                        project=project,
                        find_text=str(body.get("find", "")),
                        replace_text=str(body.get("replace", "")),
                        units=unit_list,
                        include_notes=bool(body.get("include_notes", True)),
                        update_term_index=term_idx,
                        add_old_to_forbidden=bool(body.get("add_old_to_forbidden", False)),
                    )
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/term":
            try:
                if cmp_service is None:
                    raise RuntimeError("缺少 scripts/compare_service.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                with self.write_lock:
                    result = cmp_service.upsert_glossary_term(
                        project=project,
                        source=str(body.get("source", "")),
                        target=str(body.get("target", "")),
                        category=str(body.get("category", "术语")),
                        status=str(body.get("status", "draft")),
                        notes=str(body.get("notes", "")),
                        first_seen=str(body.get("first_seen", "")),
                    )
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/unit-status":
            try:
                if cmp_service is None:
                    raise RuntimeError("缺少 scripts/compare_service.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                unit = str(body.get("unit", ""))
                resolve_unit(unit, project, need_source=False)
                with self.write_lock:
                    result = cmp_service.update_unit_status(
                        project=project,
                        unit=unit,
                        status=str(body.get("status", "")),
                    )
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/bilingual-preview":
            try:
                query = parse_qs(parsed.query)
                slug = (query.get("project") or [""])[0]
                unit = (query.get("unit") or [""])[0].strip()
                project = resolve_project(self.workspace, slug)
                meta = load_json(project / "project.json", {})
                out_slug = str(meta.get("slug") or project.name)
                fname = f"{unit}-bilingual.html" if unit else f"{out_slug}-bilingual.html"
                html_path = self.workspace / "deliverables" / out_slug / fname
                if not html_path.exists():
                    raise FileNotFoundError(f"尚未导出双语 HTML：{fname}，请先点击导出按钮")
                raw = html_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/qa-scan":
            try:
                if qa_mod is None:
                    raise RuntimeError("缺少 scripts/qa_service.py")
                query = parse_qs(parsed.query)
                slug = (query.get("project") or [""])[0]
                project = resolve_project(self.workspace, slug)
                self.send_json(200, qa_mod.scan_project_qa(project))
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/glossary":
            try:
                if glossary_mod is None:
                    raise RuntimeError("缺少 scripts/glossary_service.py")
                query = parse_qs(parsed.query)
                slug = (query.get("project") or [""])[0]
                project = resolve_project(self.workspace, slug)
                self.send_json(200, glossary_mod.list_glossary(project, include_usage=True))
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/llm-config":
            try:
                if llm_mod is None:
                    raise RuntimeError("缺少 scripts/llm_service.py")
                body = self.read_json_body()
                with self.write_lock:
                    result = llm_mod.save_llm_config(self.workspace, body)
                self.send_json(200, result)
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/llm-translate":
            try:
                if llm_mod is None or cmp_service is None:
                    raise RuntimeError("缺少 scripts/llm_service.py 或 scripts/compare_service.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                unit = str(body.get("unit", ""))
                pid = str(body.get("id", ""))
                selection = str(body.get("selection", "")).strip()
                side = str(body.get("side", "src")).strip() or "src"

                meta = load_json(project / "project.json", {})
                book_title = str(meta.get("title") or project.name)

                src_ctx = str(body.get("source_context") or "")
                tgt_ctx = str(body.get("target_context") or "")
                glossary_hits: list[dict] = []
                if unit and pid and (not src_ctx or not tgt_ctx):
                    try:
                        resolve_unit(unit, project, need_source=False)
                        al = build_alignment(project, unit)
                        para = next((p for p in al.get("paragraphs", []) if p.get("id") == pid), None)
                        if para:
                            src_ctx = src_ctx or para.get("source", "")
                            tgt_ctx = tgt_ctx or para.get("target_display", "")
                            glossary_hits = para.get("terms", [])
                    except Exception:
                        pass
                if not glossary_hits and selection:
                    try:
                        lk = cmp_service.lookup_selection(project, selection, current_unit=unit, limit=1)
                        glossary_hits = lk.get("glossary", [])
                    except Exception:
                        pass

                result = llm_mod.translate_selection(
                    workspace=self.workspace,
                    selection=selection,
                    side=side,
                    source_context=src_ctx,
                    target_context=tgt_ctx,
                    book_title=book_title,
                    glossary_hits=glossary_hits,
                )
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(502, {"error": str(exc)})
            return
        if path == "/api/import":
            try:
                body = self.read_json_body()
                with self.write_lock:
                    result = import_project(self.workspace, body)
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except subprocess.TimeoutExpired:
                self.send_json(504, {"error": "导入超时"})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/export":
            try:
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                result = export_unit(
                    project,
                    str(body.get("unit", "")),
                    str(body.get("format", "tex")),
                    body.get("path") or None,
                )
                self.send_json(200, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/export-bilingual":
            try:
                if bilingual_mod is None:
                    raise RuntimeError("缺少 scripts/bilingual_export.py")
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                unit = str(body.get("unit") or "").strip()
                if unit:
                    resolve_unit(unit, project, need_source=False)
                fmt = str(body.get("format") or "html").strip().lower()
                layout = str(body.get("layout") or "side").strip().lower()
                model = str(body.get("model") or "").strip()
                with self.write_lock:
                    result = bilingual_mod.export_bilingual(
                        project, fmt=fmt, unit=unit or None, layout=layout, model=model
                    )
                if any(r.get("format") == "html" and r.get("ok") for r in result.get("results", [])):
                    q = f"project={project.name}" + (f"&unit={unit}" if unit else "")
                    result["preview_url"] = f"/api/bilingual-preview?{q}"
                self.send_json(200 if result.get("ok") else 500, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except subprocess.TimeoutExpired:
                self.send_json(504, {"error": "双语 PDF 编译超时（超过 5 分钟）"})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if path == "/api/export-book":
            try:
                body = self.read_json_body()
                project = resolve_project(self.workspace, body.get("project", ""))
                with self.write_lock:
                    result = export_book(project, str(body.get("format", "md")))
                self.send_json(200 if result.get("ok") else 500, result)
            except FileNotFoundError as exc:
                self.send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            except subprocess.TimeoutExpired:
                self.send_json(504, {"error": "导出超时"})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return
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
