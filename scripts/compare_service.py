#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双栏对照编辑器后端服务：内联 LaTeX/注释解析、术语双向词级匹配、划词查询与注释增删改。

核心能力：
1. 将译文段落中的 \\zhu{...}、\\footnote{...}、\\term{...}{...}、\\todo{...} 等解析为结构化 token，
   阅读态无需裸露 LaTeX 代码，注释以行内徽章渲染并支持按段落独立增删改；
2. 加载 glossary/terms.csv 与段内括注，生成原文↔译文词级对应表；
3. 提供跨章节平行语料检索与术语库联合划词查询（/api/lookup）；
4. 段落或注释保存后自动备份到 notes/archive/，并同步刷新 notes/progress.csv 的字数与更新时间。
"""

from __future__ import annotations

import csv
import datetime
import json
import re
import shutil
from pathlib import Path
from typing import Any

import align as align_mod
import check as check_mod
from _common import cjk_count, norm_stem, read_csv_rows, read_text

INLINE_PAREN_TERM = re.compile(
    r"([\u4e00-\u9fff][\u4e00-\u9fff·]{0,14})[（(]([A-Za-z][A-Za-z0-9'’\-\s.]{1,40})[）)]"
)
MACRO_TERM_RE = re.compile(r"\\term\s*\{([^{}]+)\}\s*\{([^{}]+)\}")


def take_brace_group(text: str, open_idx: int) -> tuple[str, int]:
    """给定 text[open_idx] == '{'，返回 (花括号内部文本, 闭合 '}' 之后的下标)。"""
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "{" and (i == 0 or text[i - 1] != "\\"):
            depth += 1
        elif ch == "}" and (i == 0 or text[i - 1] != "\\"):
            depth -= 1
            if depth == 0:
                return text[open_idx + 1:i], i + 1
        i += 1
    return text[open_idx + 1:], n


DROP_1ARG_CMDS = {
    "begin", "end", "vspace", "vspace*", "hspace", "hspace*",
    "label", "ref", "pageref", "pagestyle", "thispagestyle",
    "cite", "bibliographystyle", "bibliography", "include", "input",
}
DROP_2ARG_CMDS = {
    "setcounter", "setlength", "addtolength", "renewcommand", "newcommand",
}


def clean_tex_plain(text: str) -> str:
    """将常见行内格式命令转为干净可读文本（用于注释正文、摘要与导出）。"""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "\\":
            if i + 1 < n and text[i + 1] == "\\":
                k = i + 2
                if k < n and text[k] == "*":
                    k += 1
                if k < n and text[k] == "[":
                    cb = text.find("]", k)
                    if cb >= 0:
                        k = cb + 1
                out.append("\n")
                i = k
                continue
            # 转义符号
            if i + 1 < n and text[i + 1] in "%&_#$":
                out.append(text[i + 1])
                i += 2
                continue
            m = re.match(r"\\([A-Za-z@]+\*?)\s*", text[i:])
            if m:
                cmd = m.group(1)
                k = i + m.end()
                if k < n and text[k] == "[":
                    close_b = text.find("]", k)
                    if close_b >= 0:
                        k = close_b + 1
                if cmd == "begin" and k < n and text[k] == "{":
                    env, k = take_brace_group(text, k)
                    while k < n and text[k] in " \t":
                        k += 1
                    if k < n and text[k] == "[":
                        cb = text.find("]", k)
                        if cb >= 0:
                            k = cb + 1
                    if env.strip() == "chapterquote" and k < n and text[k] == "{":
                        attr, k = take_brace_group(text, k)
                        attr_clean = clean_tex_plain(attr).strip()
                        if attr_clean:
                            out.append(attr_clean + "\n")
                    if k < n and text[k] == "\n":
                        k += 1
                    i = k
                    continue
                if cmd in DROP_1ARG_CMDS and k < n and text[k] == "{":
                    _, k = take_brace_group(text, k)
                    if k < n and text[k] == "\n":
                        k += 1
                    i = k
                    continue
                if cmd in DROP_2ARG_CMDS and k < n and text[k] == "{":
                    _, k = take_brace_group(text, k)
                    while k < n and text[k] in " \t":
                        k += 1
                    if k < n and text[k] == "{":
                        _, k = take_brace_group(text, k)
                    if k < n and text[k] == "\n":
                        k += 1
                    i = k
                    continue
                if cmd == "term" and k < n and text[k] == "{":
                    arg1, k = take_brace_group(text, k)
                    while k < n and text[k] in " \t":
                        k += 1
                    if k < n and text[k] == "{":
                        arg2, k = take_brace_group(text, k)
                        out.append(f"{clean_tex_plain(arg1)}（{clean_tex_plain(arg2)}）")
                        i = k
                        continue
                if cmd in {"emph", "textit", "textbf", "textsc", "texttt", "orig", "bookorig", "mbox"} and k < n and text[k] == "{":
                    arg, k = take_brace_group(text, k)
                    out.append(clean_tex_plain(arg))
                    i = k
                    continue
                if cmd == "zhu" and k < n and text[k] == "{":
                    arg, k = take_brace_group(text, k)
                    out.append(f"〔译注：{clean_tex_plain(arg)}〕")
                    i = k
                    continue
                if cmd == "footnote" and k < n and text[k] == "{":
                    arg, k = take_brace_group(text, k)
                    out.append(f"〔原注：{clean_tex_plain(arg)}〕")
                    i = k
                    continue
                if cmd == "todo" and k < n and text[k] == "{":
                    arg, k = take_brace_group(text, k)
                    out.append(f"【TODO：{clean_tex_plain(arg)}】")
                    i = k
                    continue
                i = k
                continue
        if text[i] in "{}":
            i += 1
            continue
        out.append(text[i])
        i += 1
    rendered = "".join(out).replace("~", " ").replace("---", "—").replace("--", "–")
    return rendered


def extract_anchor_before(plain_prefix: str) -> str:
    """取注释紧前方的短锚点词，方便编辑器显示该注释挂在哪个词后。"""
    cleaned = plain_prefix.rstrip(" \t\n，。！？；：、“”‘’（）()[]")
    if not cleaned:
        return ""
    m = re.search(r"([A-Za-z0-9][A-Za-z0-9'’\-\s]{0,20}|[\u4e00-\u9fff·]{1,8})$", cleaned)
    return (m.group(1).strip() if m else cleaned[-6:].strip())


def extract_paragraph_notes(raw_para: str, zhu_start_no: int = 1, fn_start_no: int = 1) -> tuple[list[dict], int, int]:
    """扫描段落内全部顶层 \\zhu{...} 与 \\footnote{...}，返回精确偏移与编号。"""
    notes: list[dict] = []
    i = 0
    n = len(raw_para)
    zhu_no = zhu_start_no
    fn_no = fn_start_no
    plain_so_far: list[str] = []

    while i < n:
        m = re.match(r"\\(zhu|footnote)\s*\{", raw_para[i:])
        if m:
            kind = m.group(1)
            brace_open = i + m.end() - 1
            content, end_idx = take_brace_group(raw_para, brace_open)
            if kind == "zhu":
                label = f"译注{zhu_no}"
                num = zhu_no
                zhu_no += 1
            else:
                label = f"原注{fn_no}"
                num = fn_no
                fn_no += 1
            anchor = extract_anchor_before(clean_tex_plain("".join(plain_so_far)))
            notes.append({
                "index": len(notes),
                "kind": kind,
                "number": num,
                "label": label,
                "anchor": anchor,
                "content": content.strip(),
                "content_display": clean_tex_plain(content.strip()),
                "start": i,
                "end": end_idx,
            })
            i = end_idx
            continue
        plain_so_far.append(raw_para[i])
        i += 1
    return notes, zhu_no, fn_no


def tokenize_target_sentence(
    sentence_tex: str,
    para_notes: list[dict],
    note_cursor: int,
) -> tuple[list[dict], str, int]:
    """将单句译文解析为前端可直接渲染的 token 序列（隐藏裸 LaTeX，将注释变为行内徽章 token）。"""
    tokens: list[dict] = []
    plain_parts: list[str] = []
    buf: list[str] = []

    def flush_buf() -> None:
        if buf:
            txt = "".join(buf).replace("~", " ").replace("---", "—").replace("--", "–")
            if txt:
                tokens.append({"type": "text", "text": txt})
                plain_parts.append(txt)
            buf.clear()

    i = 0
    n = len(sentence_tex)
    cursor = note_cursor
    while i < n:
        ch = sentence_tex[i]
        if ch == "\\":
            if i + 1 < n and sentence_tex[i + 1] == "\\":
                k = i + 2
                if k < n and sentence_tex[k] == "*":
                    k += 1
                if k < n and sentence_tex[k] == "[":
                    cb = sentence_tex.find("]", k)
                    if cb >= 0:
                        k = cb + 1
                buf.append("\n")
                i = k
                continue
            if i + 1 < n and sentence_tex[i + 1] in "%&_#$":
                buf.append(sentence_tex[i + 1])
                i += 2
                continue
            m_note = re.match(r"\\(zhu|footnote)\s*\{", sentence_tex[i:])
            if m_note:
                flush_buf()
                kind = m_note.group(1)
                brace_open = i + m_note.end() - 1
                content, end_idx = take_brace_group(sentence_tex, brace_open)
                if cursor < len(para_notes):
                    n_obj = para_notes[cursor]
                    cursor += 1
                    n_idx = n_obj["index"]
                    label = n_obj["label"]
                else:
                    n_idx = cursor
                    cursor += 1
                    label = "译注" if kind == "zhu" else "原注"
                tokens.append({
                    "type": "note",
                    "note_index": n_idx,
                    "kind": kind,
                    "label": label,
                    "preview": clean_tex_plain(content.strip())[:80],
                })
                i = end_idx
                continue

            m_cmd = re.match(r"\\([A-Za-z@]+\*?)\s*", sentence_tex[i:])
            if m_cmd:
                cmd = m_cmd.group(1)
                k = i + m_cmd.end()
                if k < n and sentence_tex[k] == "[":
                    cb = sentence_tex.find("]", k)
                    if cb >= 0:
                        k = cb + 1
                if cmd == "begin" and k < n and sentence_tex[k] == "{":
                    env, k = take_brace_group(sentence_tex, k)
                    while k < n and sentence_tex[k] in " \t":
                        k += 1
                    if k < n and sentence_tex[k] == "[":
                        cb = sentence_tex.find("]", k)
                        if cb >= 0:
                            k = cb + 1
                    if env.strip() == "chapterquote" and k < n and sentence_tex[k] == "{":
                        attr, k = take_brace_group(sentence_tex, k)
                        attr_clean = clean_tex_plain(attr).strip()
                        if attr_clean:
                            buf.append(attr_clean + "\n")
                    if k < n and sentence_tex[k] == "\n":
                        k += 1
                    i = k
                    continue
                if cmd in DROP_1ARG_CMDS and k < n and sentence_tex[k] == "{":
                    _, k = take_brace_group(sentence_tex, k)
                    if k < n and sentence_tex[k] == "\n":
                        k += 1
                    i = k
                    continue
                if cmd in DROP_2ARG_CMDS and k < n and sentence_tex[k] == "{":
                    _, k = take_brace_group(sentence_tex, k)
                    while k < n and sentence_tex[k] in " \t":
                        k += 1
                    if k < n and sentence_tex[k] == "{":
                        _, k = take_brace_group(sentence_tex, k)
                    if k < n and sentence_tex[k] == "\n":
                        k += 1
                    i = k
                    continue
                if cmd == "term" and k < n and sentence_tex[k] == "{":
                    flush_buf()
                    arg1, k = take_brace_group(sentence_tex, k)
                    while k < n and sentence_tex[k] in " \t":
                        k += 1
                    if k < n and sentence_tex[k] == "{":
                        arg2, k = take_brace_group(sentence_tex, k)
                        t_disp = clean_tex_plain(arg1)
                        s_disp = clean_tex_plain(arg2)
                        tokens.append({
                            "type": "term_macro",
                            "target": t_disp,
                            "source": s_disp,
                        })
                        plain_parts.append(f"{t_disp}（{s_disp}）")
                        i = k
                        continue
                if cmd == "todo" and k < n and sentence_tex[k] == "{":
                    flush_buf()
                    arg, k = take_brace_group(sentence_tex, k)
                    t_disp = clean_tex_plain(arg)
                    tokens.append({"type": "todo", "text": t_disp})
                    plain_parts.append(f"【TODO：{t_disp}】")
                    i = k
                    continue
                if cmd in {"emph", "textit", "textbf", "textsc", "texttt", "orig", "bookorig"} and k < n and sentence_tex[k] == "{":
                    flush_buf()
                    arg, k = take_brace_group(sentence_tex, k)
                    t_disp = clean_tex_plain(arg)
                    style = "bold" if cmd == "textbf" else ("code" if cmd == "texttt" else "emph")
                    tokens.append({"type": style, "text": t_disp})
                    plain_parts.append(t_disp)
                    i = k
                    continue
                if cmd == "mbox" and k < n and sentence_tex[k] == "{":
                    arg, k = take_brace_group(sentence_tex, k)
                    buf.append(clean_tex_plain(arg))
                    i = k
                    continue
                i = k
                continue
        if ch in "{}":
            i += 1
            continue
        buf.append(ch)
        i += 1

    flush_buf()
    return tokens, "".join(plain_parts), cursor


def load_project_glossary(project: Path) -> list[dict]:
    rows = read_csv_rows(project / "glossary" / "terms.csv")
    terms = []
    for idx, row in enumerate(rows):
        src = (row.get("source") or "").strip()
        tgt = (row.get("target") or "").strip()
        if not src and not tgt:
            continue
        # 术语表 source 有时形如 "foo / bar" 或 "Foo (bar)"，提取主词与候选变体
        variants = [v.strip() for v in re.split(r"[/|｜;；]", src) if v.strip()]
        base_no_paren = re.sub(r"\s*\([^)]*\)", "", src).strip()
        if base_no_paren and base_no_paren not in variants:
            variants.append(base_no_paren)
        terms.append({
            "id": f"t{idx}",
            "source": src,
            "target": tgt,
            "variants": variants,
            "category": (row.get("category") or "术语").strip(),
            "status": (row.get("status") or "draft").strip(),
            "notes": (row.get("notes") or "").strip(),
            "forbidden": (row.get("forbidden") or "").strip(),
            "first_seen": (row.get("first_seen") or "").strip(),
        })
    return terms


def match_paragraph_terms(source_text: str, target_plain: str, raw_target: str, glossary: list[dict]) -> list[dict]:
    """找出当前段落在原文或译文中命中的术语及段内显式对译词对，供前端做词级双向高亮。"""
    matched: list[dict] = []
    seen_pairs: set[tuple[str, str]] = set()
    src_lower = source_text.lower()

    for term in glossary:
        tgt = term["target"]
        in_target = bool(tgt and len(tgt) >= 1 and tgt in target_plain)
        hit_variant = ""
        for var in term["variants"]:
            if len(var) < 2:
                continue
            v_low = var.lower()
            if v_low in src_lower:
                # 英文整词或词根前缀边界检查，避免 "ai" 命中 "said"
                if re.search(rf"(?<![A-Za-z]){re.escape(var)}(?:s|es|ed|ing|'s|’s)?(?![A-Za-z])", source_text, re.I):
                    hit_variant = var
                    break
        in_source = bool(hit_variant)
        if in_source or in_target:
            key = (term["source"].lower(), tgt)
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            matched.append({
                "id": term["id"],
                "source": term["source"],
                "source_match": hit_variant or term["source"],
                "target": tgt,
                "category": term["category"],
                "status": term["status"],
                "notes": term["notes"],
                "forbidden": term["forbidden"],
                "in_source": in_source,
                "in_target": in_target,
            })

    # 补充段内 \term{译名}{原文} 或 “译名（English）” 自带词对
    extra_idx = 0
    for zh_w, en_w in MACRO_TERM_RE.findall(raw_target) + INLINE_PAREN_TERM.findall(target_plain):
        zh_w, en_w = zh_w.strip(), en_w.strip()
        key = (en_w.lower(), zh_w)
        if not zh_w or not en_w or key in seen_pairs:
            continue
        seen_pairs.add(key)
        in_src = bool(re.search(rf"(?<![A-Za-z]){re.escape(en_w)}(?![A-Za-z])", source_text, re.I))
        matched.append({
            "id": f"inline_{extra_idx}",
            "source": en_w,
            "source_match": en_w,
            "target": zh_w,
            "category": "段内括注",
            "status": "inline",
            "notes": "",
            "forbidden": "",
            "in_source": in_src,
            "in_target": True,
        })
        extra_idx += 1

    return matched


def check_paragraph_issues(raw_para: str, glossary: list[dict]) -> list[dict]:
    """对单段译文执行实时质检（复用 scripts/check.py 的 A2/A4/A5/A6/A10/A13 规则）。"""
    if not raw_para.strip():
        return []
    issues: list[dict] = []
    seen: set[tuple[str, str]] = set()
    visible = check_mod.strip_latex(raw_para)
    cjk = check_mod.CJK

    def push(code: str, message: str, match: str = "") -> None:
        key = (code, match or message)
        if key in seen:
            return
        seen.add(key)
        issues.append({
            "code": code,
            "severity": check_mod.SEVERITY.get(code, "WARN"),
            "message": message,
            "match": match,
        })

    # A10 TODO
    for m in re.finditer(r"%%\s*TODO[^\n]*|\\todo\{[^{}]*\}", raw_para):
        push("A10", "遗留待办标记 TODO", m.group(0)[:40])

    # A4 半角标点
    for pattern, label in (
        (rf"[{cjk}]\s*[,;:!?]", "中文后使用半角标点"),
        (rf"[,;:!?]\s*[{cjk}]", "半角标点后接中文"),
        (rf"[{cjk}]\s*\.(?!\d)", "中文后使用半角句点"),
    ):
        for m in re.finditer(pattern, visible):
            push("A4", f"{label}「{m.group(0)}」", m.group(0))

    # A5 英文引号
    for m in re.finditer(r'"', visible):
        push("A5", "出现英文双引号 \"", '"')
    for m in re.finditer(rf"'[{cjk}]|[{cjk}]'", visible):
        push("A5", f"出现英文单引号「{m.group(0)}」", m.group(0))

    # A6 省略号 / 破折号
    for m in re.finditer(rf"\.{{3,}}|[{cjk}]\s*\.\.\.", visible):
        push("A6", "请用……代替 ...", m.group(0))
    for m in re.finditer(rf"[{cjk}]\s*--|(?<!-)\-\-\s*[{cjk}]", visible):
        push("A6", "请用——代替 --", m.group(0))

    # A2 术语禁用变体
    for term in glossary:
        forbidden_raw = term.get("forbidden") or ""
        if not forbidden_raw:
            continue
        target = term.get("target") or ""
        scan = visible.replace(target, "〔正确译名〕") if target else visible
        for variant in re.split(r"[|｜]", forbidden_raw):
            variant = variant.strip()
            if variant and variant in scan:
                push("A2", f"使用禁用变体「{variant}」（应为「{target}」）", variant)

    # A13 粗话/感叹词/习语硬直译
    for pat, advice in check_mod.LITERAL_SLANG_PATTERNS:
        for m in pat.finditer(visible):
            push("A13", f"「{m.group(0)}」{advice}", m.group(0))

    return issues


def enrich_paragraph(
    paragraph: dict,
    glossary: list[dict],
    zhu_start_no: int = 1,
    fn_start_no: int = 1,
    original_raw: str | None = None,
) -> tuple[dict, int, int]:
    """为单个对齐段落附加结构化注释、句级富 token、双向术语匹配表、实时质检与修改标记。"""
    raw_target = paragraph.get("target", "")
    notes, next_zhu, next_fn = extract_paragraph_notes(raw_target, zhu_start_no, fn_start_no)

    sentences_tokens: list[list[dict]] = []
    sentences_display: list[str] = []
    cursor = 0
    for sent_tex in paragraph.get("target_sentences", []):
        toks, plain, cursor = tokenize_target_sentence(sent_tex, notes, cursor)
        sentences_tokens.append(toks)
        sentences_display.append(plain)

    target_display = "".join(sentences_display) if sentences_display else clean_tex_plain(raw_target)
    terms = match_paragraph_terms(paragraph.get("source", ""), target_display, raw_target, glossary)
    issues = check_paragraph_issues(raw_target, glossary)

    paragraph["notes"] = notes
    paragraph["target_display"] = target_display
    paragraph["target_sentences_display"] = sentences_display
    paragraph["target_sentences_tokens"] = sentences_tokens
    paragraph["source_sentences_display"] = paragraph.get("source_sentences", [])
    paragraph["terms"] = terms
    paragraph["issues"] = issues
    if original_raw is not None and original_raw != raw_target:
        paragraph["modified"] = True
        paragraph["original_target"] = original_raw
    else:
        paragraph["modified"] = False
    return paragraph, next_zhu, next_fn


def read_unit_status(project: Path, unit: str) -> str:
    norm_u = norm_stem(unit)
    for row in read_csv_rows(project / "notes" / "progress.csv"):
        r_unit = norm_stem(row.get("unit") or "")
        r_file = norm_stem(Path(row.get("file") or "").stem)
        if norm_u in {r_unit, r_file}:
            return (row.get("status") or "").strip()
    return ""


def build_enriched_alignment(project: Path, unit: str, write_lock=None) -> dict:
    """生成带结构化注释、双向术语词表与实时质检的完整章节对照数据。"""
    data = align_mod.build_unit(project, unit, allow_missing_source=True)
    out_dir = project / "notes" / "alignment"
    if write_lock is not None:
        with write_lock:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / f"{unit}.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    else:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{unit}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    backup_path = project / "notes" / "archive" / f"{unit}-pre-compare.tex"
    orig_paras: list[str] | None = None
    if backup_path.exists():
        orig_paras = align_mod.split_target(read_text(backup_path, normalize_newlines=True))

    glossary = load_project_glossary(project)
    zhu_no = 1
    fn_no = 1
    total_notes = 0
    total_issues = 0
    issue_paragraphs = 0
    modified_paragraphs = 0
    paras = data.get("paragraphs", [])
    same_len_backup = orig_paras is not None and len(orig_paras) == len(paras)

    for idx, para in enumerate(paras):
        orig_raw = orig_paras[idx] if same_len_backup and orig_paras is not None else None
        _, zhu_no, fn_no = enrich_paragraph(para, glossary, zhu_no, fn_no, original_raw=orig_raw)
        total_notes += len(para.get("notes", []))
        p_issues = para.get("issues", [])
        if p_issues:
            total_issues += len(p_issues)
            issue_paragraphs += 1
        if para.get("modified"):
            modified_paragraphs += 1

    data["stats"]["notes"] = total_notes
    data["stats"]["issues"] = total_issues
    data["stats"]["issue_paragraphs"] = issue_paragraphs
    data["stats"]["modified_paragraphs"] = modified_paragraphs
    data["unit_status"] = read_unit_status(project, unit)
    data["glossary_count"] = len(glossary)
    return data


def ensure_backup(project: Path, unit: str, target_path: Path) -> None:
    backup_dir = project / "notes" / "archive"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"{unit}-pre-compare.tex"
    if not backup.exists():
        shutil.copyfile(target_path, backup)


def sync_progress_csv(project: Path, unit: str, target_text: str) -> None:
    """编辑章节后同步更新 notes/progress.csv 中对应单元的汉字数与更新日期。"""
    progress_path = project / "notes" / "progress.csv"
    if not progress_path.exists():
        return
    with progress_path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    if not fieldnames or "zh_chars" not in fieldnames:
        return

    # 剥离注释行统计可见汉字
    no_comments = re.sub(r"(?<!\\)%.*$", "", target_text, flags=re.M)
    chars = cjk_count(no_comments)
    today = datetime.date.today().isoformat()
    norm_u = norm_stem(unit)
    changed = False

    for row in rows:
        r_unit = norm_stem(row.get("unit") or "")
        r_file = norm_stem(Path(row.get("file") or "").stem)
        if norm_u in {r_unit, r_file}:
            row["zh_chars"] = str(chars)
            if "updated" in fieldnames:
                row["updated"] = today
            changed = True
            break

    if changed:
        with progress_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


def update_unit_status(project: Path, unit: str, status: str) -> dict:
    """在编辑器内直接推进章节状态，写回 notes/progress.csv。"""
    status = (status or "").strip()
    if not status or len(status) > 24:
        raise ValueError("章节状态不合法")
    target_path = project / "chapters" / f"{unit}.tex"
    if not target_path.exists():
        raise FileNotFoundError(f"找不到译文：chapters/{unit}.tex")

    progress_path = project / "notes" / "progress.csv"
    progress_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["unit", "file", "status", "zh_chars", "todo", "updated", "notes"]
    rows: list[dict[str, Any]] = []
    if progress_path.exists():
        with progress_path.open(encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames:
                fieldnames = list(reader.fieldnames)
            rows = list(reader)

    tex_raw = read_text(target_path, normalize_newlines=True)
    no_comments = re.sub(r"(?<!\\)%.*$", "", tex_raw, flags=re.M)
    chars = cjk_count(no_comments)
    todo_cnt = len(re.findall(r"%%\s*TODO|\\todo\{", tex_raw))
    today = datetime.date.today().isoformat()
    norm_u = norm_stem(unit)

    matched = False
    for row in rows:
        r_unit = norm_stem(row.get("unit") or "")
        r_file = norm_stem(Path(row.get("file") or "").stem)
        if norm_u in {r_unit, r_file}:
            row["status"] = status
            if "zh_chars" in fieldnames:
                row["zh_chars"] = str(chars)
            if "todo" in fieldnames:
                row["todo"] = str(todo_cnt)
            if "updated" in fieldnames:
                row["updated"] = today
            matched = True
            break

    if not matched:
        new_row = {k: "" for k in fieldnames}
        new_row.update({
            "unit": unit,
            "file": f"chapters/{unit}.tex",
            "status": status,
            "zh_chars": str(chars),
            "todo": str(todo_cnt),
            "updated": today,
        })
        rows.append(new_row)

    with progress_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    return {
        "ok": True,
        "unit": unit,
        "status": status,
        "zh_chars": chars,
        "updated": today,
    }


def parse_paragraph_index(paragraph_id: str) -> int:
    match = re.fullmatch(r"p(\d{4,})", paragraph_id or "")
    if not match:
        raise ValueError("段落 ID 不合法")
    return int(match.group(1)) - 1


def validate_paragraph_tex(new_text: str) -> str:
    new_text = (new_text or "").strip()
    if not new_text:
        raise ValueError("段落不能为空")
    if re.search(r"\n[ \t\r]*\n", new_text):
        raise ValueError("段落内不能有空行；需要拆段请直接编辑 tex 文件")
    # 检查未转义花括号是否配平
    depth = 0
    for idx, ch in enumerate(new_text):
        if ch == "{" and (idx == 0 or new_text[idx - 1] != "\\"):
            depth += 1
        elif ch == "}" and (idx == 0 or new_text[idx - 1] != "\\"):
            depth -= 1
            if depth < 0:
                raise ValueError("花括号不平衡（存在多余的 '}'），未保存")
    if depth != 0:
        raise ValueError("花括号不平衡（存在未闭合的 '{'），未保存")
    return new_text


def sanitize_note_content(content: str) -> str:
    """清理用户输入或修改的注释正文，禁止空行与未配平花括号。"""
    cleaned = re.sub(r"\s*\n+\s*", " ", (content or "").strip())
    if not cleaned:
        raise ValueError("注释内容不能为空")
    # 若用户未写 LaTeX 命令却输入了裸 { 或 }，检查配平
    depth = 0
    for idx, ch in enumerate(cleaned):
        if ch == "{" and (idx == 0 or cleaned[idx - 1] != "\\"):
            depth += 1
        elif ch == "}" and (idx == 0 or cleaned[idx - 1] != "\\"):
            depth -= 1
            if depth < 0:
                raise ValueError("注释内花括号不平衡")
    if depth != 0:
        raise ValueError("注释内花括号不平衡")
    return cleaned


def compute_note_offsets_before(spans: list[dict], target_index: int) -> tuple[int, int]:
    """统计前序段落已占用的 \\zhu 与 \\footnote 编号，确保单段局部刷新时编号与整章一致。"""
    zhu_no = 1
    fn_no = 1
    for idx in range(target_index):
        _, zhu_no, fn_no = extract_paragraph_notes(spans[idx]["raw"], zhu_no, fn_no)
    return zhu_no, fn_no


def write_updated_paragraph(
    project: Path,
    unit: str,
    target_path: Path,
    full_text: str,
    spans: list[dict],
    index: int,
    new_para_tex: str,
    write_lock=None,
) -> dict:
    new_para_tex = validate_paragraph_tex(new_para_tex)
    ensure_backup(project, unit, target_path)
    span = spans[index]
    updated_full = full_text[:span["start"]] + new_para_tex + full_text[span["end"]:]
    target_path.write_text(updated_full, encoding="utf-8", newline="")
    sync_progress_csv(project, unit, updated_full)

    # 重新构建最新对齐并提取该段富数据，支持前端无损局部刷新
    data = build_enriched_alignment(project, unit, write_lock=write_lock)
    updated_para = data["paragraphs"][index] if index < len(data["paragraphs"]) else None
    return {
        "ok": True,
        "unit": unit,
        "id": f"p{index + 1:04d}",
        "paragraph": updated_para,
        "stats": data["stats"],
        "target_sha256": data["target_sha256"],
    }


def clear_alignment_override(project: Path, unit: str) -> None:
    override_path = project / "notes" / "alignment" / f"{unit}.override.json"
    if override_path.exists():
        override_path.unlink()


def save_paragraph_tex(
    project: Path,
    unit: str,
    target_path: Path,
    paragraph_id: str,
    new_text: str,
    allow_split: bool = False,
    write_lock=None,
) -> dict:
    index = parse_paragraph_index(paragraph_id)
    text = read_text(target_path, normalize_newlines=True)
    spans = align_mod.target_paragraph_spans(text)
    if not 0 <= index < len(spans):
        raise ValueError(f"找不到段落 {paragraph_id}（共 {len(spans)} 段）")
    if allow_split and re.search(r"\n[ \t\r]*\n", (new_text or "").strip()):
        parts = [validate_paragraph_tex(p) for p in re.split(r"\n[ \t\r]*\n+", new_text.strip()) if p.strip()]
        if not parts:
            raise ValueError("拆分后内容不能为空")
        ensure_backup(project, unit, target_path)
        span = spans[index]
        joined = "\n\n".join(parts)
        updated_full = text[:span["start"]] + joined + text[span["end"]:]
        target_path.write_text(updated_full, encoding="utf-8", newline="")
        clear_alignment_override(project, unit)
        sync_progress_csv(project, unit, updated_full)
        data = build_enriched_alignment(project, unit, write_lock=write_lock)
        return {
            "ok": True,
            "unit": unit,
            "id": paragraph_id,
            "split_count": len(parts),
            "stats": data["stats"],
            "target_sha256": data["target_sha256"],
        }
    return write_updated_paragraph(
        project, unit, target_path, text, spans, index, new_text, write_lock=write_lock
    )


def merge_with_next_paragraph(
    project: Path,
    unit: str,
    target_path: Path,
    paragraph_id: str,
    write_lock=None,
) -> dict:
    """将当前译文段与下一译文段合并为一段，用于修正错位拆段。"""
    index = parse_paragraph_index(paragraph_id)
    text = read_text(target_path, normalize_newlines=True)
    spans = align_mod.target_paragraph_spans(text)
    if not 0 <= index < len(spans) - 1:
        raise ValueError("当前段落已是最后一段，无法与下一段合并")
    cur = spans[index]
    nxt = spans[index + 1]
    between = text[cur["end"]:nxt["start"]]
    # 如果两段之间夹着 \section / \chapter 等结构命令，禁止跨节合并
    if re.search(r"\\(?:chapter|part|section|subsection|subsubsection)\b", between):
        raise ValueError("两段之间包含章节标题命令，不能跨节合并")

    ensure_backup(project, unit, target_path)
    merged = cur["raw"].rstrip() + nxt["raw"].lstrip()
    validate_paragraph_tex(merged)
    updated_full = text[:cur["start"]] + merged + text[nxt["end"]:]
    target_path.write_text(updated_full, encoding="utf-8", newline="")
    clear_alignment_override(project, unit)
    sync_progress_csv(project, unit, updated_full)
    data = build_enriched_alignment(project, unit, write_lock=write_lock)
    return {
        "ok": True,
        "unit": unit,
        "id": paragraph_id,
        "stats": data["stats"],
        "target_sha256": data["target_sha256"],
    }


def replace_sentence_in_paragraph(
    project: Path,
    unit: str,
    target_path: Path,
    paragraph_id: str,
    sentence_index: int,
    new_sentence: str,
    write_lock=None,
) -> dict:
    """将 AI 单句重译结果按精确字符区间替换回段落中的指定句子（避免重复短句误替换首处）。"""
    index = parse_paragraph_index(paragraph_id)
    text = read_text(target_path, normalize_newlines=True)
    spans = align_mod.target_paragraph_spans(text)
    if not 0 <= index < len(spans):
        raise ValueError(f"找不到段落 {paragraph_id}")
    raw_para = spans[index]["raw"]
    sent_spans = align_mod.split_zh_spans(raw_para)
    if not 0 <= sentence_index < len(sent_spans):
        raise ValueError(f"找不到第 {sentence_index + 1} 句（本段共 {len(sent_spans)} 句）")
    s_start, s_end, _ = sent_spans[sentence_index]
    clean_new = validate_paragraph_tex(new_sentence)
    new_para = raw_para[:s_start] + clean_new + raw_para[s_end:]
    return write_updated_paragraph(
        project, unit, target_path, text, spans, index, new_para, write_lock=write_lock
    )


def find_insert_offset_in_para(raw_para: str, anchor: str = "", sentence_index: int | None = None) -> int:
    """在译文段落中定位新注释的最佳插入位置（优先指定句内锚点词后，其次全段锚点词后，再其次指定句末，最后段末）。"""
    anchor = (anchor or "").strip()
    sent_range: tuple[int, int] | None = None
    if sentence_index is not None and sentence_index >= 0:
        sent_spans = align_mod.split_zh_spans(raw_para)
        if 0 <= sentence_index < len(sent_spans):
            sent_range = (sent_spans[sentence_index][0], sent_spans[sentence_index][1])

    if anchor:
        # 跳过已有 \zhu{...} / \footnote{...} 内部，只在正文区间找锚点词
        notes, _, _ = extract_paragraph_notes(raw_para)
        blocked = [(n["start"], n["end"]) for n in notes]

        def in_blocked(pos: int) -> bool:
            return any(s <= pos < e for s, e in blocked)

        def search_anchor_in(bound_start: int, bound_end: int) -> int | None:
            # 优先匹配 \term{anchor}{...} 整体末尾
            for m_term in re.finditer(r"\\term\s*\{([^{}]*)\}\s*\{([^{}]*)\}", raw_para):
                if m_term.start() < bound_start or m_term.end() > bound_end:
                    continue
                if not in_blocked(m_term.start()) and (anchor in m_term.group(1) or anchor.lower() == m_term.group(2).lower()):
                    return m_term.end()

            pos = bound_start
            while pos < bound_end:
                hit = raw_para.find(anchor, pos, bound_end)
                if hit < 0:
                    break
                if not in_blocked(hit):
                    end_pos = hit + len(anchor)
                    # 若后面紧跟括注原文 “（English）”，插在右括号后更自然
                    m_paren = re.match(r"[（(][A-Za-z0-9'’\-\s.]{1,40}[）)]", raw_para[end_pos:])
                    if m_paren:
                        end_pos += m_paren.end()
                    return end_pos
                pos = hit + 1
            return None

        if sent_range is not None:
            hit_in_sent = search_anchor_in(sent_range[0], sent_range[1])
            if hit_in_sent is not None:
                return hit_in_sent

        hit_in_para = search_anchor_in(0, len(raw_para))
        if hit_in_para is not None:
            return hit_in_para

    if sent_range is not None:
        return sent_range[1]

    return len(raw_para)


def adjust_alignment_override(
    project: Path,
    unit: str,
    paragraph_id: str,
    action: str,
    write_lock=None,
) -> dict:
    """手动微调源文段落归属（move_up / move_down）或重置自动对齐（reset），持久化到 notes/alignment/<unit>.override.json。"""
    action = (action or "").strip().lower()
    override_path = project / "notes" / "alignment" / f"{unit}.override.json"

    if action == "reset":
        if write_lock is not None:
            with write_lock:
                clear_alignment_override(project, unit)
        else:
            clear_alignment_override(project, unit)
        data = build_enriched_alignment(project, unit, write_lock=write_lock)
        return {"ok": True, "action": "reset", "alignment": data}

    if action not in {"move_up", "move_down"}:
        raise ValueError("不支持的对齐调整操作（仅支持 move_up / move_down / reset）")

    index = parse_paragraph_index(paragraph_id)
    current = align_mod.build_unit(project, unit, allow_missing_source=True)
    paras = current.get("paragraphs", [])
    if not 0 <= index < len(paras):
        raise ValueError(f"找不到段落 {paragraph_id}（共 {len(paras)} 段）")

    # build_unit 输出的 source_indices 为 1-based，持久化 override 使用 0-based 索引
    groups = [[i - 1 for i in p.get("source_indices", []) if isinstance(i, int) and i >= 1] for p in paras]
    if action == "move_up":
        if index == 0:
            raise ValueError("已是第一段，无法将源文移到上一段")
        if not groups[index]:
            raise ValueError("当前段落没有可上移的源文")
        moved = groups[index].pop(0)
        groups[index - 1].append(moved)
        groups[index - 1].sort()
    else:
        if index >= len(groups) - 1:
            raise ValueError("已是最后一段，无法将源文移到下一段")
        if not groups[index]:
            raise ValueError("当前段落没有可下移的源文")
        moved = groups[index].pop(-1)
        groups[index + 1].insert(0, moved)
        groups[index + 1].sort()

    payload = {
        "unit": unit,
        "source_paragraphs": current["stats"]["source_paragraphs"],
        "target_paragraphs": current["stats"]["target_paragraphs"],
        "groups": groups,
    }
    if write_lock is not None:
        with write_lock:
            override_path.parent.mkdir(parents=True, exist_ok=True)
            override_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    else:
        override_path.parent.mkdir(parents=True, exist_ok=True)
        override_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    data = build_enriched_alignment(project, unit, write_lock=write_lock)
    return {"ok": True, "action": action, "alignment": data}


def mutate_paragraph_note(
    project: Path,
    unit: str,
    target_path: Path,
    paragraph_id: str,
    action: str,
    note_index: int | None = None,
    content: str = "",
    anchor: str = "",
    sentence_index: int | None = None,
    kind: str = "zhu",
    write_lock=None,
) -> dict:
    """对段落内单条注释执行新增（insert）、修改（update）或删除（delete）。"""
    index = parse_paragraph_index(paragraph_id)
    text = read_text(target_path, normalize_newlines=True)
    spans = align_mod.target_paragraph_spans(text)
    if not 0 <= index < len(spans):
        raise ValueError(f"找不到段落 {paragraph_id}（共 {len(spans)} 段）")

    raw_para = spans[index]["raw"]
    notes, _, _ = extract_paragraph_notes(raw_para)
    action = (action or "").strip().lower()
    macro_name = "footnote" if kind == "footnote" else "zhu"

    if action == "insert":
        clean_body = sanitize_note_content(content)
        macro_str = f"\\{macro_name}{{{clean_body}}}"
        ins_at = find_insert_offset_in_para(raw_para, anchor=anchor, sentence_index=sentence_index)
        new_para = raw_para[:ins_at] + macro_str + raw_para[ins_at:]
    elif action == "update":
        if note_index is None or not (0 <= note_index < len(notes)):
            raise ValueError("找不到要修改的注释编号")
        clean_body = sanitize_note_content(content)
        target_note = notes[note_index]
        keep_kind = target_note["kind"]
        macro_str = f"\\{keep_kind}{{{clean_body}}}"
        new_para = raw_para[:target_note["start"]] + macro_str + raw_para[target_note["end"]:]
    elif action == "delete":
        if note_index is None or not (0 <= note_index < len(notes)):
            raise ValueError("找不到要删除的注释编号")
        target_note = notes[note_index]
        new_para = raw_para[:target_note["start"]] + raw_para[target_note["end"]:]
    else:
        raise ValueError("不支持的注释操作（仅支持 insert / update / delete）")

    result = write_updated_paragraph(
        project, unit, target_path, text, spans, index, new_para, write_lock=write_lock
    )
    # 由于整章重算了编号，返回最新段落的注释列表
    result["action"] = action
    return result


def lookup_selection(project: Path, query: str, current_unit: str = "", limit: int = 6) -> dict:
    """划词查询：联合检索项目术语表、段内括注对译词与全书平行双语例句。"""
    q = re.sub(r"\s+", " ", (query or "").strip())
    if not q:
        raise ValueError("查询词不能为空")
    if len(q) > 120:
        q = q[:120]

    q_low = q.lower()
    is_cjk_query = bool(re.search(r"[\u4e00-\u9fff]", q))
    glossary = load_project_glossary(project)

    exact_matches: list[dict] = []
    partial_matches: list[dict] = []

    # 简单英语词形还原候选（复数/过去式/进行时）
    stems = {q_low}
    if not is_cjk_query and len(q_low) > 3:
        for suf in ("'s", "’s", "es", "s", "ed", "ing"):
            if q_low.endswith(suf) and len(q_low) - len(suf) >= 2:
                stems.add(q_low[:-len(suf)])
        if q_low.endswith("ies") and len(q_low) > 4:
            stems.add(q_low[:-3] + "y")

    for term in glossary:
        src_low = term["source"].lower()
        var_lows = {v.lower() for v in term["variants"]}
        tgt = term["target"]
        if is_cjk_query:
            if q == tgt:
                exact_matches.append(term)
            elif q in tgt or (tgt and tgt in q) or q in term["notes"]:
                partial_matches.append(term)
        else:
            if stems & (var_lows | {src_low}):
                exact_matches.append(term)
            elif any(q_low in v or v in q_low for v in var_lows if len(v) >= 3):
                partial_matches.append(term)

    glossary_hits = (exact_matches + partial_matches)[:8]

    # 扫描已译章节寻找双语平行例句与自动提取的括注译名
    concordance: list[dict] = []
    discovered_targets: list[str] = []

    chapters_dir = project / "chapters"
    source_dir = project / "source"
    tex_files = sorted(chapters_dir.glob("*.tex")) if chapters_dir.exists() else []
    # 优先检索当前章节
    if current_unit:
        tex_files.sort(key=lambda p: (0 if p.stem == current_unit else 1, p.name))

    if not is_cjk_query:
        en_pat = re.compile(rf"(?<![A-Za-z]){re.escape(q)}(?:s|es|ed|ing|'s|’s)?(?![A-Za-z])", re.I)
    else:
        en_pat = None

    for tex_path in tex_files:
        if len(concordance) >= limit:
            break
        unit_name = tex_path.stem
        md_path = source_dir / f"{unit_name}.md"
        tgt_text = read_text(tex_path, normalize_newlines=True)
        src_text = read_text(md_path, normalize_newlines=True) if md_path.exists() else ""

        # 快速粗筛：当前章不包含查询词则直接跳过，保证大书（如 40 万字《地下世界》）也在数十毫秒内返回
        if is_cjk_query:
            if q not in tgt_text:
                continue
        else:
            if q_low not in src_text.lower() and q_low not in tgt_text.lower():
                continue

        # 提取正文中形如 \term{译名}{query} 或 译名（query） 的显式对译
        if not is_cjk_query:
            for zh_w, en_w in MACRO_TERM_RE.findall(tgt_text) + INLINE_PAREN_TERM.findall(tgt_text):
                if en_w.strip().lower() in stems and zh_w.strip() not in discovered_targets:
                    discovered_targets.append(zh_w.strip())

        src_paras = align_mod.split_source(src_text) if src_text else []
        tgt_paras = align_mod.split_target(tgt_text)
        term_pairs = align_mod.load_term_pairs(project)
        override_groups = align_mod.load_alignment_override(project, unit_name, len(src_paras), len(tgt_paras))
        groups = override_groups if override_groups is not None else align_mod.align_source_to_target(src_paras, tgt_paras, term_pairs)

        for idx, (t_raw, s_indices) in enumerate(zip(tgt_paras, groups), start=1):
            s_joined = " ".join(src_paras[i] for i in s_indices)
            if is_cjk_query:
                t_plain = clean_tex_plain(t_raw)
                if q not in t_plain:
                    continue
            else:
                assert en_pat is not None
                if not en_pat.search(s_joined) and q_low not in t_raw.lower():
                    continue
                t_plain = clean_tex_plain(t_raw)

            # 进一步缩窄到命中的单句，阅读更聚焦
            s_sents = align_mod.split_sentences(s_joined, False)
            t_sents = align_mod.split_sentences(t_raw, True)
            s_map = align_mod.align_sentences(s_sents, t_sents, term_pairs)

            s_snippet = s_joined[:220]
            t_snippet = t_plain[:220]
            if not is_cjk_query and en_pat is not None and s_sents:
                hit_s_idx = next((i for i, s_item in enumerate(s_sents) if en_pat.search(s_item)), -1)
                if hit_s_idx >= 0:
                    s_snippet = s_sents[hit_s_idx]
                    mapped_t = [t_i for t_i, s_i in s_map if s_i == hit_s_idx]
                    if mapped_t:
                        t_snippet = "".join(clean_tex_plain(t_sents[t_i]) for t_i in mapped_t)
            elif is_cjk_query and t_sents:
                hit_t_idx = next((i for i, t_item in enumerate(t_sents) if q in clean_tex_plain(t_item)), -1)
                if hit_t_idx >= 0:
                    t_snippet = clean_tex_plain(t_sents[hit_t_idx])
                    mapped_s = [s_i for t_i, s_i in s_map if t_i == hit_t_idx]
                    if mapped_s and s_sents:
                        s_snippet = " ".join(s_sents[s_i] for s_i in mapped_s)

            concordance.append({
                "unit": unit_name,
                "paragraph_id": f"p{idx:04d}",
                "source": s_snippet,
                "target": t_snippet,
            })
            if len(concordance) >= limit:
                break

    primary_target = ""
    suggested_note = ""
    if exact_matches:
        primary_target = exact_matches[0]["target"]
        if exact_matches[0]["notes"]:
            suggested_note = f"{primary_target}（{exact_matches[0]['source']}），{exact_matches[0]['notes']}"
        else:
            suggested_note = f"原文作 {exact_matches[0]['source']}，此处译为“{primary_target}”。"
    elif discovered_targets:
        primary_target = discovered_targets[0]
        suggested_note = f"原文作 {q}。"
    elif partial_matches:
        primary_target = partial_matches[0]["target"]
        suggested_note = partial_matches[0]["notes"] or f"参见术语“{primary_target}”（{partial_matches[0]['source']}）。"
    else:
        suggested_note = f"原文作 {q}，" if not is_cjk_query else f"关于“{q}”，"

    return {
        "ok": True,
        "query": q,
        "is_cjk": is_cjk_query,
        "primary_target": primary_target,
        "discovered_targets": discovered_targets,
        "glossary": glossary_hits,
        "concordance": concordance,
        "suggested_note": suggested_note,
    }


def upsert_glossary_term(
    project: Path,
    source: str,
    target: str,
    category: str = "术语",
    status: str = "draft",
    notes: str = "",
    first_seen: str = "",
) -> dict:
    """将划词弹窗中的新术语登记或更新到项目的 glossary/terms.csv。"""
    source = (source or "").strip()
    target = (target or "").strip()
    if not source or not target:
        raise ValueError("术语原文与译名均不能为空")
    allowed_cats = {"人名", "地名", "机构", "作品", "术语", "其他"}
    if category not in allowed_cats:
        category = "术语"
    if status not in {"final", "draft"}:
        status = "draft"

    terms_path = project / "glossary" / "terms.csv"
    terms_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["source", "target", "category", "status", "notes", "forbidden", "first_seen"]
    rows = read_csv_rows(terms_path)
    if terms_path.exists():
        with terms_path.open(encoding="utf-8-sig", newline="") as fh:
            r = csv.DictReader(fh)
            if r.fieldnames:
                fieldnames = list(r.fieldnames)

    updated = False
    for row in rows:
        if (row.get("source") or "").strip().lower() == source.lower():
            row["target"] = target
            row["category"] = category
            row["status"] = status
            if notes:
                row["notes"] = notes
            if first_seen and not row.get("first_seen"):
                row["first_seen"] = first_seen
            updated = True
            break

    if not updated:
        new_row: dict[str, Any] = {k: "" for k in fieldnames}
        new_row.update({
            "source": source,
            "target": target,
            "category": category,
            "status": status,
            "notes": notes,
            "first_seen": first_seen,
        })
        rows.append(new_row)

    with terms_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    return {
        "ok": True,
        "updated": updated,
        "term": {
            "source": source,
            "target": target,
            "category": category,
            "status": status,
            "notes": notes,
            "first_seen": first_seen,
        },
    }
