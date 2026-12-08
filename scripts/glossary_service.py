#!/usr/bin/env python3
"""项目术语表（glossary/terms.csv）管理与安全全书全局替换服务。

设计原则：
- 纯 Python 标准库，无第三方依赖
- 替换时严格跳过 LaTeX 命令名（如 \\section）与 % 行注释，避免误伤排版源码
- 防止新词包含旧词时的重叠重复替换（例如把「美国环境」替换为「美国环境系」时跳过已是「美国环境系」的位置）
- 批量替换前自动在 notes/archive/glossary-replace-<timestamp>/ 创建完整快照备份
"""

from __future__ import annotations

import csv
import datetime
import re
import shutil
from pathlib import Path
from typing import Any

from _common import read_text

try:
    import compare_service as cmp_service
except ImportError:
    cmp_service = None  # type: ignore[assignment]


DEFAULT_FIELDNAMES = ["source", "target", "category", "status", "notes", "forbidden", "first_seen"]
ALLOWED_CATEGORIES = {"人名", "地名", "机构", "作品", "术语", "其他"}
ALLOWED_STATUSES = {"final", "draft", "deprecated"}


def _read_glossary_file(project: Path) -> tuple[list[str], list[dict[str, str]]]:
    terms_path = project / "glossary" / "terms.csv"
    if not terms_path.exists():
        return list(DEFAULT_FIELDNAMES), []
    with terms_path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames = list(reader.fieldnames or DEFAULT_FIELDNAMES)
        for col in DEFAULT_FIELDNAMES:
            if col not in fieldnames:
                fieldnames.append(col)
        rows = [{k: (row.get(k) or "") for k in fieldnames} for row in reader]
    return fieldnames, rows


def _write_glossary_file(project: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    terms_path = project / "glossary" / "terms.csv"
    terms_path.parent.mkdir(parents=True, exist_ok=True)
    with terms_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def _split_forbidden(raw: str) -> list[str]:
    return [v.strip() for v in re.split(r"[|｜]", raw or "") if v.strip()]


def _compute_protected_ranges(text: str, include_notes: bool = True) -> list[tuple[int, int]]:
    """计算不应被全局替换命中的区间：LaTeX 命令名、% 注释，以及可选的 \\zhu/\\footnote 内容。"""
    ranges: list[tuple[int, int]] = []
    n = len(text)

    # 1. 未转义的 % 注释至行尾
    for m in re.finditer(r"(?<!\\)%[^\n]*", text):
        ranges.append((m.start(), m.end()))

    # 2. LaTeX 命令名本身（如 \section、\textit、\zhu），避免英文词误改命令
    for m in re.finditer(r"\\[A-Za-z@]+\*?", text):
        ranges.append((m.start(), m.end()))

    # 3. 若不包含注释内部，跳过 \zhu{...} 和 \footnote{...} 的花括号体
    if not include_notes:
        i = 0
        while i < n:
            m = re.match(r"\\(?:zhu|footnote)\s*\{", text[i:])
            if m:
                start = i
                p = i + m.end() - 1
                depth = 0
                while p < n:
                    if text[p] == "{" and (p == 0 or text[p - 1] != "\\"):
                        depth += 1
                    elif text[p] == "}" and (p == 0 or text[p - 1] != "\\"):
                        depth -= 1
                        if depth == 0:
                            p += 1
                            break
                    p += 1
                ranges.append((start, p))
                i = p
                continue
            i += 1

    if not ranges:
        return []
    ranges.sort()
    merged: list[tuple[int, int]] = [ranges[0]]
    for s, e in ranges[1:]:
        ps, pe = merged[-1]
        if s <= pe:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def _overlaps_protected(start: int, end: int, protected: list[tuple[int, int]]) -> bool:
    for ps, pe in protected:
        if pe <= start:
            continue
        if ps >= end:
            break
        return True
    return False


def _find_safe_matches(
    text: str,
    find_text: str,
    replace_text: str | None = None,
    include_notes: bool = True,
) -> list[tuple[int, int]]:
    """在单章 tex 文本中找出所有安全的匹配区间 (start, end)。"""
    if not find_text:
        return []
    protected = _compute_protected_ranges(text, include_notes=include_notes)

    # 若新词包含旧词（如 "美国环境" -> "美国环境系"），先标记已存在的完整新词位置，避免重叠重复替换
    already_replaced: list[tuple[int, int]] = []
    if replace_text and replace_text != find_text and find_text in replace_text:
        pos = 0
        rlen = len(replace_text)
        while True:
            hit = text.find(replace_text, pos)
            if hit < 0:
                break
            already_replaced.append((hit, hit + rlen))
            pos = hit + rlen

    def inside_already(s: int, e: int) -> bool:
        for as_, ae in already_replaced:
            if as_ <= s and e <= ae:
                return True
        return False

    matches: list[tuple[int, int]] = []
    flen = len(find_text)
    pos = 0
    while True:
        hit = text.find(find_text, pos)
        if hit < 0:
            break
        end = hit + flen
        if not _overlaps_protected(hit, end, protected) and not inside_already(hit, end):
            matches.append((hit, end))
            pos = end
        else:
            pos = hit + 1
    return matches


def _build_snippet(text: str, start: int, end: int, replace_text: str, radius: int = 24) -> dict[str, Any]:
    line_no = text.count("\n", 0, start) + 1
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end < 0:
        line_end = len(text)
    left = text[max(line_start, start - radius):start]
    right = text[end:min(line_end, end + radius)]
    matched = text[start:end]
    return {
        "line": line_no,
        "left": ("…" if start - radius > line_start else "") + left,
        "match": matched,
        "replacement": replace_text,
        "right": right + ("…" if end + radius < line_end else ""),
    }


def list_glossary(project: Path, include_usage: bool = True) -> dict[str, Any]:
    """读取项目术语表，并统计各词条与禁用变体在 chapters/*.tex 中的真实出现情况。"""
    _, rows = _read_glossary_file(project)

    chapters_dir = project / "chapters"
    chapter_texts: list[tuple[str, str]] = []
    if include_usage and chapters_dir.exists():
        for tex_path in sorted(chapters_dir.glob("*.tex")):
            raw = read_text(tex_path, normalize_newlines=True)
            # 去掉 % 注释行用于快速频次统计
            visible = re.sub(r"(?<!\\)%[^\n]*", "", raw)
            chapter_texts.append((tex_path.stem, visible))

    terms: list[dict[str, Any]] = []
    by_status = {"final": 0, "draft": 0, "deprecated": 0, "other": 0}
    categories_set: set[str] = set()
    with_forbidden_hits = 0

    for idx, row in enumerate(rows):
        source = (row.get("source") or "").strip()
        target = (row.get("target") or "").strip()
        category = (row.get("category") or "术语").strip() or "术语"
        status = (row.get("status") or "draft").strip() or "draft"
        notes = (row.get("notes") or "").strip()
        forbidden = (row.get("forbidden") or "").strip()
        first_seen = (row.get("first_seen") or "").strip()

        categories_set.add(category)
        if status in by_status:
            by_status[status] += 1
        else:
            by_status["other"] += 1

        target_hits = 0
        target_units: list[str] = []
        forbidden_hits: list[dict[str, Any]] = []

        if include_usage and chapter_texts:
            if target:
                for unit, vis in chapter_texts:
                    c = vis.count(target)
                    if c > 0:
                        target_hits += c
                        target_units.append(unit)

            for variant in _split_forbidden(forbidden):
                if variant == target:
                    continue
                v_total = 0
                v_units: list[str] = []
                for unit, vis in chapter_texts:
                    # 若正确译名包含禁用变体（如 "美国环境系" 包含 "美国环境"），先屏蔽正确译名
                    scan = vis.replace(target, "\x00") if target and variant in target else vis
                    c = scan.count(variant)
                    if c > 0:
                        v_total += c
                        v_units.append(unit)
                if v_total > 0:
                    forbidden_hits.append({
                        "variant": variant,
                        "count": v_total,
                        "units": v_units,
                    })

        if forbidden_hits:
            with_forbidden_hits += 1

        terms.append({
            "row_index": idx,
            "source": source,
            "target": target,
            "category": category,
            "status": status,
            "notes": notes,
            "forbidden": forbidden,
            "first_seen": first_seen,
            "target_hits": target_hits,
            "target_unit_count": len(target_units),
            "forbidden_hits": forbidden_hits,
            "forbidden_hit_total": sum(item["count"] for item in forbidden_hits),
        })

    return {
        "ok": True,
        "project": project.name,
        "chapter_count": len(chapter_texts),
        "stats": {
            "total": len(terms),
            "final": by_status["final"],
            "draft": by_status["draft"],
            "deprecated": by_status["deprecated"],
            "with_forbidden_hits": with_forbidden_hits,
        },
        "categories": sorted(categories_set | ALLOWED_CATEGORIES),
        "terms": terms,
    }


def save_glossary_term(project: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """新增或按 row_index 编辑 glossary/terms.csv 中的单条术语。"""
    source = str(payload.get("source") or "").strip()
    target = str(payload.get("target") or "").strip()
    if not source or not target:
        raise ValueError("术语原文与译名均不能为空")

    category = str(payload.get("category") or "术语").strip()
    if category not in ALLOWED_CATEGORIES:
        category = "术语"

    status = str(payload.get("status") or "draft").strip()
    if status not in ALLOWED_STATUSES:
        status = "draft"

    notes = str(payload.get("notes") or "").strip()
    forbidden = "|".join(_split_forbidden(str(payload.get("forbidden") or "")))
    first_seen = str(payload.get("first_seen") or "").strip()

    raw_idx = payload.get("row_index")
    row_index: int | None = None
    if raw_idx is not None and str(raw_idx).strip() != "":
        row_index = int(raw_idx)

    fieldnames, rows = _read_glossary_file(project)
    updated = False

    if row_index is not None:
        if not 0 <= row_index < len(rows):
            raise ValueError(f"术语行号越界：{row_index}")
        rows[row_index].update({
            "source": source,
            "target": target,
            "category": category,
            "status": status,
            "notes": notes,
            "forbidden": forbidden,
            "first_seen": first_seen,
        })
        updated = True
    else:
        # 新增时若已存在相同 source（不区分大小写），直接覆盖更新
        for i, row in enumerate(rows):
            if (row.get("source") or "").strip().lower() == source.lower():
                row.update({
                    "source": source,
                    "target": target,
                    "category": category,
                    "status": status,
                    "notes": notes,
                    "forbidden": forbidden,
                    "first_seen": first_seen or row.get("first_seen", ""),
                })
                row_index = i
                updated = True
                break
        if not updated:
            new_row = {k: "" for k in fieldnames}
            new_row.update({
                "source": source,
                "target": target,
                "category": category,
                "status": status,
                "notes": notes,
                "forbidden": forbidden,
                "first_seen": first_seen,
            })
            rows.append(new_row)
            row_index = len(rows) - 1

    _write_glossary_file(project, fieldnames, rows)
    return {
        "ok": True,
        "updated": updated,
        "row_index": row_index,
        "term": rows[row_index] if row_index is not None else {},
    }


def delete_glossary_term(project: Path, row_index: int) -> dict[str, Any]:
    """按 row_index 删除 glossary/terms.csv 中的单条术语。"""
    fieldnames, rows = _read_glossary_file(project)
    if not 0 <= row_index < len(rows):
        raise ValueError(f"术语行号越界：{row_index}")
    removed = rows.pop(row_index)
    _write_glossary_file(project, fieldnames, rows)
    return {
        "ok": True,
        "deleted": removed,
        "remaining": len(rows),
    }


def _iter_target_chapters(project: Path, units: list[str] | None = None) -> list[Path]:
    chapters_dir = project / "chapters"
    if not chapters_dir.exists():
        return []
    all_files = sorted(chapters_dir.glob("*.tex"))
    if not units:
        return all_files
    wanted = {str(u).strip() for u in units if str(u).strip()}
    return [p for p in all_files if p.stem in wanted]


def preview_global_replace(
    project: Path,
    find_text: str,
    replace_text: str,
    units: list[str] | None = None,
    include_notes: bool = True,
    max_snippets_per_unit: int = 8,
) -> dict[str, Any]:
    """扫描项目 chapters/*.tex，返回安全全局替换的逐章预览与上下文片段（不修改任何文件）。"""
    find_text = (find_text or "").strip()
    replace_text = (replace_text or "").strip()
    if not find_text:
        raise ValueError("查找词不能为空")
    if not replace_text:
        raise ValueError("替换为不能为空")
    if find_text == replace_text:
        raise ValueError("新旧译名相同，无需替换")

    chapter_previews: list[dict[str, Any]] = []
    total_matches = 0

    for tex_path in _iter_target_chapters(project, units):
        raw = read_text(tex_path, normalize_newlines=True)
        matches = _find_safe_matches(raw, find_text, replace_text=replace_text, include_notes=include_notes)
        if not matches:
            continue
        total_matches += len(matches)
        snippets = [
            _build_snippet(raw, s, e, replace_text)
            for s, e in matches[:max_snippets_per_unit]
        ]
        chapter_previews.append({
            "unit": tex_path.stem,
            "file": f"chapters/{tex_path.name}",
            "count": len(matches),
            "snippets": snippets,
            "truncated": max(0, len(matches) - len(snippets)),
        })

    return {
        "ok": True,
        "find": find_text,
        "replace": replace_text,
        "include_notes": include_notes,
        "total_matches": total_matches,
        "affected_units": len(chapter_previews),
        "chapters": chapter_previews,
    }


def apply_global_replace(
    project: Path,
    find_text: str,
    replace_text: str,
    units: list[str] | None = None,
    include_notes: bool = True,
    update_term_index: int | None = None,
    add_old_to_forbidden: bool = False,
) -> dict[str, Any]:
    """执行全书安全全局替换：自动备份、写回章节、同步 progress.csv，并可选同步更新术语表。"""
    find_text = (find_text or "").strip()
    replace_text = (replace_text or "").strip()
    if not find_text:
        raise ValueError("查找词不能为空")
    if not replace_text:
        raise ValueError("替换为不能为空")
    if find_text == replace_text:
        raise ValueError("新旧译名相同，无需替换")

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = project / "notes" / "archive" / f"glossary-replace-{stamp}"
    modified_units: list[dict[str, Any]] = []
    total_replaced = 0

    for tex_path in _iter_target_chapters(project, units):
        raw = read_text(tex_path, normalize_newlines=True)
        matches = _find_safe_matches(raw, find_text, replace_text=replace_text, include_notes=include_notes)
        if not matches:
            continue

        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tex_path, backup_dir / tex_path.name)

        # 同时保留对照页首次编辑备份（如尚未存在）
        pre_cmp = project / "notes" / "archive" / f"{tex_path.stem}-pre-compare.tex"
        if not pre_cmp.exists():
            pre_cmp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(tex_path, pre_cmp)

        parts: list[str] = []
        cursor = 0
        for s, e in matches:
            parts.append(raw[cursor:s])
            parts.append(replace_text)
            cursor = e
        parts.append(raw[cursor:])
        updated = "".join(parts)

        tex_path.write_text(updated, encoding="utf-8", newline="")
        if cmp_service is not None:
            cmp_service.sync_progress_csv(project, tex_path.stem, updated)

        total_replaced += len(matches)
        modified_units.append({
            "unit": tex_path.stem,
            "count": len(matches),
        })

    term_updated = False
    if update_term_index is not None:
        fieldnames, rows = _read_glossary_file(project)
        if 0 <= update_term_index < len(rows):
            row = rows[update_term_index]
            row["target"] = replace_text
            if add_old_to_forbidden and find_text != replace_text:
                existing = _split_forbidden(row.get("forbidden") or "")
                if find_text not in existing:
                    existing.append(find_text)
                row["forbidden"] = "|".join(existing)
            _write_glossary_file(project, fieldnames, rows)
            term_updated = True

    return {
        "ok": True,
        "find": find_text,
        "replace": replace_text,
        "replaced_count": total_replaced,
        "modified_units": modified_units,
        "backup_dir": str(backup_dir.relative_to(project)).replace("\\", "/") if modified_units else "",
        "term_updated": term_updated,
    }
