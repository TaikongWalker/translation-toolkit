#!/usr/bin/env python3
"""全书批量质检扫描与安全机械标点自动修复服务。

复用 compare_service.check_paragraph_issues（A2/A4/A5/A6/A10/A13）与 align.target_paragraph_spans，
将每个问题精确落到 (unit, paragraph_id)，支持前端批量质检中心一键直达段落修复，
并提供零误伤的 A4/A6 机械标点自动修复（自动跳过 LaTeX 命令、% 注释与 \\term 英文参数，修改前自动备份）。
"""

from __future__ import annotations

import datetime
import re
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

from _common import read_text

import align as align_mod
import check as check_mod
import compare_service as cmp_service

CJK = check_mod.CJK
AUTOFIXABLE_CODES = {"A4", "A6"}

RULE_LABELS = {
    "A2": "术语禁用变体",
    "A4": "半角标点",
    "A5": "英文引号",
    "A6": "省略号/破折号",
    "A10": "遗留 TODO",
    "A13": "粗话/习语直译",
}


def _make_snippet(raw_para: str, match_text: str, radius: int = 28) -> str:
    visible = cmp_service.clean_tex_plain(raw_para)
    if not visible:
        return raw_para[:80]
    if match_text:
        idx = visible.find(match_text)
        if idx >= 0:
            left = visible[max(0, idx - radius):idx]
            right = visible[idx + len(match_text):min(len(visible), idx + len(match_text) + radius)]
            prefix = "…" if idx > radius else ""
            suffix = "…" if idx + len(match_text) + radius < len(visible) else ""
            return f"{prefix}{left}{match_text}{right}{suffix}"
    return visible[:90] + ("…" if len(visible) > 90 else "")


def scan_project_qa(project: Path) -> dict[str, Any]:
    """扫描项目全部 chapters/*.tex，返回按章、按段、按规则聚合的质检报告。"""
    chapters_dir = project / "chapters"
    tex_files = sorted(chapters_dir.glob("*.tex")) if chapters_dir.exists() else []
    glossary = cmp_service.load_project_glossary(project)

    by_code: Counter[str] = Counter()
    total_issues = 0
    errors = 0
    warns = 0
    auto_fixable_total = 0
    affected_paragraphs = 0
    units_out: list[dict[str, Any]] = []

    for tex_path in tex_files:
        unit = tex_path.stem
        raw = read_text(tex_path, normalize_newlines=True)
        spans = align_mod.target_paragraph_spans(raw)
        unit_items: list[dict[str, Any]] = []
        unit_by_code: Counter[str] = Counter()
        unit_errors = 0
        unit_warns = 0
        unit_autofix = 0

        for idx, sp in enumerate(spans, start=1):
            pid = f"p{idx:04d}"
            issues = cmp_service.check_paragraph_issues(sp["raw"], glossary)
            if not issues:
                continue
            affected_paragraphs += 1
            for item in issues:
                code = item["code"]
                sev = item["severity"]
                can_fix = code in AUTOFIXABLE_CODES
                by_code[code] += 1
                unit_by_code[code] += 1
                total_issues += 1
                if sev == "ERROR":
                    errors += 1
                    unit_errors += 1
                else:
                    warns += 1
                    unit_warns += 1
                if can_fix:
                    auto_fixable_total += 1
                    unit_autofix += 1
                unit_items.append({
                    "unit": unit,
                    "paragraph_id": pid,
                    "paragraph_no": idx,
                    "code": code,
                    "rule_label": RULE_LABELS.get(code, code),
                    "severity": sev,
                    "message": item["message"],
                    "match": item.get("match", ""),
                    "snippet": _make_snippet(sp["raw"], item.get("match", "")),
                    "auto_fixable": can_fix,
                })

        if unit_items:
            units_out.append({
                "unit": unit,
                "file": f"chapters/{tex_path.name}",
                "paragraph_count": len(spans),
                "issue_count": len(unit_items),
                "error_count": unit_errors,
                "warn_count": unit_warns,
                "auto_fixable": unit_autofix,
                "by_code": dict(unit_by_code),
                "items": unit_items,
            })

    return {
        "ok": True,
        "project": project.name,
        "chapter_count": len(tex_files),
        "stats": {
            "total_issues": total_issues,
            "errors": errors,
            "warns": warns,
            "affected_units": len(units_out),
            "affected_paragraphs": affected_paragraphs,
            "auto_fixable": auto_fixable_total,
            "by_code": dict(by_code),
        },
        "rule_labels": RULE_LABELS,
        "units": units_out,
    }


def _protected_tex_spans(text: str) -> list[tuple[int, int]]:
    """保护不应被自动标点修复改动的区域：% 注释、LaTeX 命令、\\label/\\ref/\\url、\\term 第二参数。"""
    spans: list[tuple[int, int]] = []
    # % 注释至行尾
    for m in re.finditer(r"(?<!\\)%[^\n]*", text):
        spans.append((m.start(), m.end()))
    # LaTeX 命令名
    for m in re.finditer(r"\\[A-Za-z@]+\*?", text):
        spans.append((m.start(), m.end()))
    # \label{...} \ref{...} \url{...} \begin{...} \end{...}
    for m in re.finditer(r"\\(?:label|ref|pageref|url|href|begin|end|includegraphics)\s*\{[^{}]*\}", text):
        spans.append((m.start(), m.end()))
    # \term{译名}{英文原文} 的英文参数
    for m in re.finditer(r"\\term\s*\{[^{}]*\}\s*(\{[^{}]*\})", text):
        spans.append((m.start(1), m.end(1)))
    if not spans:
        return []
    spans.sort()
    merged = [spans[0]]
    for s, e in spans[1:]:
        ps, pe = merged[-1]
        if s <= pe:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def _fix_segment_typography(seg: str, enable_a4: bool, enable_a6: bool) -> tuple[str, int]:
    """对单段安全纯文本执行机械标点修正，返回 (新文本, 修正次数)。"""
    count = 0
    out = seg

    if enable_a6:
        # 省略号 ... -> ……（连续 3 个及以上英文句点）
        out, n1 = re.subn(rf"(?<=[{CJK}])\s*\.{{3,}}|\.{{3,}}(?=\s*[{CJK}])", "……", out)
        count += n1
        # 破折号 -- -> ——（仅紧邻中文，避免改动英文连字符或 CLI 参数）
        out, n2 = re.subn(rf"(?<=[{CJK}])\s*--(?![-])|(?<![-])--\s*(?=[{CJK}])", "——", out)
        count += n2

    if enable_a4:
        punct_map = {",": "，", ";": "；", ":": "：", "!": "！", "?": "？"}

        def repl_after_cjk(m: re.Match[str]) -> str:
            return punct_map[m.group(1)]

        out, n3 = re.subn(rf"(?<=[{CJK}])([,;!?])", repl_after_cjk, out)
        count += n3
        # 冒号仅在中文与中文/引号之间替换，避免误伤时间 12:30 或 URL
        out, n4 = re.subn(rf"(?<=[{CJK}]):(?=[{CJK}“「（])", "：", out)
        count += n4
        # 半角标点后直接跟中文（非数字后，避免 3,000 或 1.5）
        out, n5 = re.subn(rf"(?<![0-9A-Za-z])([,;!?])(?=[{CJK}])", repl_after_cjk, out)
        count += n5

    return out, count


def _autofix_tex_text(text: str, enable_a4: bool, enable_a6: bool) -> tuple[str, int]:
    protected = _protected_tex_spans(text)
    if not protected:
        return _fix_segment_typography(text, enable_a4, enable_a6)

    parts: list[str] = []
    total_fixed = 0
    cursor = 0
    for ps, pe in protected:
        if cursor < ps:
            fixed_seg, cnt = _fix_segment_typography(text[cursor:ps], enable_a4, enable_a6)
            parts.append(fixed_seg)
            total_fixed += cnt
        parts.append(text[ps:pe])
        cursor = pe
    if cursor < len(text):
        fixed_seg, cnt = _fix_segment_typography(text[cursor:], enable_a4, enable_a6)
        parts.append(fixed_seg)
        total_fixed += cnt
    return "".join(parts), total_fixed


def autofix_project_qa(
    project: Path,
    units: list[str] | None = None,
    codes: list[str] | None = None,
) -> dict[str, Any]:
    """一键修复安全的机械标点问题（A4/A6），写前自动备份到 notes/archive/qa-autofix-<时间戳>/。"""
    wanted_codes = {str(c).strip().upper() for c in (codes or ["A4", "A6"])} & AUTOFIXABLE_CODES
    if not wanted_codes:
        raise ValueError("仅支持自动修复安全机械标点规则（A4 / A6）")

    enable_a4 = "A4" in wanted_codes
    enable_a6 = "A6" in wanted_codes

    chapters_dir = project / "chapters"
    all_files = sorted(chapters_dir.glob("*.tex")) if chapters_dir.exists() else []
    if units:
        wanted_units = {str(u).strip() for u in units if str(u).strip()}
        all_files = [p for p in all_files if p.stem in wanted_units]

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = project / "notes" / "archive" / f"qa-autofix-{stamp}"
    modified_units: list[dict[str, Any]] = []
    total_fixed = 0

    for tex_path in all_files:
        raw = read_text(tex_path, normalize_newlines=True)
        updated, cnt = _autofix_tex_text(raw, enable_a4=enable_a4, enable_a6=enable_a6)
        if cnt <= 0 or updated == raw:
            continue

        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tex_path, backup_dir / tex_path.name)
        pre_cmp = project / "notes" / "archive" / f"{tex_path.stem}-pre-compare.tex"
        if not pre_cmp.exists():
            pre_cmp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(tex_path, pre_cmp)

        tex_path.write_text(updated, encoding="utf-8", newline="")
        cmp_service.sync_progress_csv(project, tex_path.stem, updated)
        total_fixed += cnt
        modified_units.append({"unit": tex_path.stem, "fixed": cnt})

    return {
        "ok": True,
        "fixed_count": total_fixed,
        "modified_units": modified_units,
        "backup_dir": str(backup_dir.relative_to(project)).replace("\\", "/") if modified_units else "",
    }
