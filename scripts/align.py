#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成原文与译文的段落/句级对齐数据（支持精确对齐与动态规划容错对齐）。

特性：
- 源文按空行分段，自动剔除 Markdown 标题、分隔星号与文末 `[^N]:` 脚注定义行；
- 译文按 `target_paragraph_spans` 提取正文段与精确字符偏移，自动剥离段首/段尾结构命令与注释行；
- 段落数一致时逐段精确配对（`align_mode="exact"`, `aligned=True`）；
- 段落数不一致时使用基于长度比例的单调动态规划把源文段归并对齐到译文段（`align_mode="approx"`, `aligned=False`），保证每一段译文 `p0001..pNNNN` 均可安全展示与编辑；
- 若单文件项目无逐章源文（如 `source/fulltext.md`），支持 `allow_missing_source=True` 退回单栏译文编辑模式（`align_mode="target_only"`）。

用法：
    python scripts/align.py --project . --unit ch00
    python scripts/align.py --project . --all --json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _common import CJK, STRUCT_LINE as STRUCT, read_text as _read_text  # noqa: E402

LEADING_ENV_WRAP = re.compile(
    r"^\\(?:begin\{(?:quote|quotation|flushright|flushleft|verse)\}|vspace\*?\{[^{}]*\})\s*$"
)
TRAILING_STRUCT = re.compile(
    r"^(?:%|\\(?:cleardoublepage|newpage|vspace\*?|thispagestyle|pagestyle)\b|\\end\{(?:quote|quotation|flushright|flushleft|verse|chapterquote)\}\s*$)"
)
SCENE_BREAK_MD = re.compile(r"^(?:\*\s*\*\s*\*+|-\s*-\s*-+|_\s*_\s*_+)$")
FOOTNOTE_DEF_MD = re.compile(r"^\[\^[^\]]+\]:")
ABBREV_TAIL = re.compile(
    r"(?:\b(?:Mr|Mrs|Ms|Dr|Prof|St|Jr|Sr|Rev|Fr|Gen|Col|Lt|Sgt|vs|cf|al|ed|eds|vol|no|pp|ch|fig|eq)"
    r"|\b[A-Z])\.$"
)
EN_SENT_CANDIDATE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\u201c\"'(])")


def read_text(path: Path) -> str:
    return _read_text(path, normalize_newlines=True)


def extract_source_footnotes(text: str) -> dict[str, str]:
    notes: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"^\[\^([^\]]+)\]:\s*(.*)$", line.strip())
        if m:
            notes[m.group(1)] = m.group(2).strip()
    return notes


def split_source(text: str) -> list[str]:
    blocks = re.split(r"\n\s*\n", text)
    out = []
    for block in blocks:
        lines = []
        for line in block.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                continue
            if SCENE_BREAK_MD.match(stripped):
                continue
            if FOOTNOTE_DEF_MD.match(stripped):
                continue
            lines.append(line)
        cleaned = "\n".join(lines).strip()
        if cleaned:
            out.append(cleaned)
    return out


def target_paragraph_spans(text: str) -> list[dict]:
    """返回译文正文段落在原文件中的精确字符区间 `[{start, end, raw}]`。

    只剥离块首连续的结构/注释行与块尾纯注释/分页行，保留块内部（如 figure/equation 内）
    的 `\\label` 或行内注释，确保任意章节都不会因块内宏报错，且与 `split_target` 完全同源。
    """
    raw_spans: list[tuple[int, int]] = []
    start = 0
    for match in re.finditer(r"\n[ \t\r]*\n", text):
        raw_spans.append((start, match.start()))
        start = match.end()
    raw_spans.append((start, len(text)))

    out: list[dict] = []
    for block_start, block_end in raw_spans:
        line_records: list[tuple[int, int, str]] = []
        for line in re.finditer(r"[^\n]*\n?", text[block_start:block_end]):
            raw_line = line.group(0)
            if not raw_line or not raw_line.strip():
                continue
            l_start = block_start + line.start()
            l_end = block_start + line.end()
            line_records.append((l_start, l_end, raw_line.strip()))

        while line_records and (STRUCT.match(line_records[0][2]) or LEADING_ENV_WRAP.match(line_records[0][2])):
            line_records.pop(0)
        while line_records and TRAILING_STRUCT.match(line_records[-1][2]):
            line_records.pop()

        if not line_records:
            continue

        first = line_records[0][0]
        last = line_records[-1][1]
        body = text[first:last].rstrip()
        if body:
            out.append({"start": first, "end": first + len(body), "raw": body})
    return out


def split_target(text: str) -> list[str]:
    return [span["raw"] for span in target_paragraph_spans(text)]


def split_en(text: str) -> list[str]:
    # 剔除行内 [^1] 标记对句末判断的干扰，但保留原字面
    parts: list[str] = []
    last = 0
    for m in EN_SENT_CANDIDATE.finditer(text):
        prefix = text[last:m.start()].rstrip("”’\"')\\] ")
        # 去掉末尾 [^12] 再测缩写
        prefix_clean = re.sub(r"\[\^[^\]]+\]$", "", prefix)
        if ABBREV_TAIL.search(prefix_clean):
            continue
        seg = text[last:m.start()].strip()
        if seg:
            parts.append(seg)
        last = m.end()
    tail = text[last:].strip()
    if tail:
        parts.append(tail)
    return parts


def split_zh_spans(text: str) -> list[tuple[int, int, str]]:
    """按中文句末标点切句并返回每句精确字符区间 [(start, end, text), ...]。"""
    out: list[tuple[int, int, str]] = []
    start = 0
    depth = 0
    i = 0
    n = len(text)
    closers = "”’」』）)】〕"
    while i < n:
        ch = text[i]
        if ch == "{" and (i == 0 or text[i - 1] != "\\"):
            depth += 1
        elif ch == "}" and (i == 0 or text[i - 1] != "\\"):
            depth = max(0, depth - 1)
        elif depth == 0 and ch in "。！？；":
            j = i + 1
            while j < n and text[j] in closers:
                j += 1
            while True:
                k = j
                while k < n and text[k] in " \t":
                    k += 1
                macro = re.match(r"\\(?:zhu|footnote)\s*\{", text[k:])
                if not macro:
                    break
                brace_idx = k + macro.end() - 1
                b_depth = 0
                p = brace_idx
                while p < n:
                    if text[p] == "{" and (p == 0 or text[p - 1] != "\\"):
                        b_depth += 1
                    elif text[p] == "}" and (p == 0 or text[p - 1] != "\\"):
                        b_depth -= 1
                        if b_depth == 0:
                            p += 1
                            break
                    p += 1
                j = p
            # 去除首尾空白但保留精确偏移
            s_idx = start
            while s_idx < j and text[s_idx].isspace():
                s_idx += 1
            e_idx = j
            while e_idx > s_idx and text[e_idx - 1].isspace():
                e_idx -= 1
            if e_idx > s_idx:
                out.append((s_idx, e_idx, text[s_idx:e_idx]))
            start = j
            i = j
            continue
        i += 1
    s_idx = start
    while s_idx < n and text[s_idx].isspace():
        s_idx += 1
    e_idx = n
    while e_idx > s_idx and text[e_idx - 1].isspace():
        e_idx -= 1
    if e_idx > s_idx:
        out.append((s_idx, e_idx, text[s_idx:e_idx]))
    return out


def split_zh(text: str) -> list[str]:
    """按中文句末标点切句；不切进 \\zhu{...} / \\footnote{...} 等花括号内，句末引号归前句。"""
    return [seg for _, _, seg in split_zh_spans(text)]


def split_sentences(text: str, target: bool) -> list[str]:
    if not text.strip():
        return []
    if target:
        return split_zh(text)
    return split_en(text)


NUM_RE = re.compile(r"\b\d+(?:[.,]\d+)?\b")
LATIN_TAG_RE = re.compile(r"\b[A-Z][A-Za-z0-9\-]{2,}\b")


def extract_anchor_features(
    text: str,
    is_target: bool,
    term_pairs: list[tuple[str, str]] | None = None,
) -> dict:
    """提取跨语言内容锚点：数字、共享大写专名/缩写、问叹号、对白引号与命中的术语对 ID。"""
    nums = set(NUM_RE.findall(text))
    tags = {w.lower() for w in LATIN_TAG_RE.findall(text)}
    stripped = text.strip()
    is_quote = bool(stripped) and (
        stripped[0] in '“"‘\'' or stripped[-1] in '”"’\''
    )
    has_q = ("？" in text or "?" in text)
    has_excl = ("！" in text or "!" in text)
    term_ids: set[int] = set()
    if term_pairs:
        if is_target:
            for tid, (_, tgt) in enumerate(term_pairs):
                if tgt and tgt in text:
                    term_ids.add(tid)
        else:
            low = text.lower()
            for tid, (src, _) in enumerate(term_pairs):
                if src and len(src) >= 3 and src in low:
                    term_ids.add(tid)
    return {
        "nums": nums,
        "tags": tags,
        "quote": is_quote,
        "q": has_q,
        "excl": has_excl,
        "terms": term_ids,
    }


def content_anchor_bonus(s_feat: dict, t_feat: dict) -> float:
    """计算源文与译文块之间的内容锚点得分（正数=匹配，负数=独有强锚点错位惩罚）。"""
    bonus = 0.0
    s_terms, t_terms = s_feat["terms"], t_feat["terms"]
    shared_terms = len(s_terms & t_terms)
    unmatched_terms = len(s_terms ^ t_terms)
    if shared_terms:
        bonus += min(3.6, shared_terms * 1.15)
    if unmatched_terms:
        bonus -= min(2.4, unmatched_terms * 0.48)

    s_nums, t_nums = s_feat["nums"], t_feat["nums"]
    shared_nums = len(s_nums & t_nums)
    unmatched_nums = len(s_nums ^ t_nums)
    if shared_nums:
        bonus += min(2.4, shared_nums * 0.95)
    if unmatched_nums:
        bonus -= min(1.6, unmatched_nums * 0.35)

    shared_tags = len(s_feat["tags"] & t_feat["tags"])
    if shared_tags:
        bonus += min(1.4, shared_tags * 0.55)
    if s_feat["quote"] == t_feat["quote"]:
        bonus += 0.18
    else:
        bonus -= 0.25
    if s_feat["q"] and t_feat["q"]:
        bonus += 0.35
    elif s_feat["q"] != t_feat["q"]:
        bonus -= 0.18
    if s_feat["excl"] and t_feat["excl"]:
        bonus += 0.2
    return bonus


def align_sentences(
    source_sents: list[str],
    target_sents: list[str],
    term_pairs: list[tuple[str, str]] | None = None,
) -> list[list[int]]:
    """基于累计字符权重 + 标点/数字/术语锚点的句级对齐（替代纯序号等比切分）。"""
    sc = len(source_sents)
    tc = len(target_sents)
    if sc <= 0 or tc <= 0:
        return []
    if sc == tc:
        return [[i, i] for i in range(tc)]

    s_w = [max(3.0, source_weight(s)) for s in source_sents]
    t_w = [max(3.0, visible_target_weight(t)) for t in target_sents]
    s_tot = sum(s_w) or 1.0
    t_tot = sum(t_w) or 1.0

    s_mid = []
    acc = 0.0
    for w in s_w:
        s_mid.append((acc + w * 0.5) / s_tot)
        acc += w

    t_mid = []
    acc = 0.0
    for w in t_w:
        t_mid.append((acc + w * 0.5) / t_tot)
        acc += w

    s_feats = [extract_anchor_features(s, False, term_pairs) for s in source_sents]
    t_feats = [extract_anchor_features(t, True, term_pairs) for t in target_sents]

    # 单调匹配：每条译文句匹配一个最合理的源文句（不回退）
    mapping: list[list[int]] = []
    min_s = 0
    for ti in range(tc):
        best_s = min_s
        best_score = 1e9
        for si in range(min_s, sc):
            pos_cost = abs(t_mid[ti] - s_mid[si]) * 3.0
            bonus = content_anchor_bonus(s_feats[si], t_feats[ti]) * 0.25
            score = pos_cost - bonus
            if score < best_score:
                best_score = score
                best_s = si
        mapping.append([ti, best_s])
        min_s = best_s
    return mapping


def proportional_map(source_count: int, target_count: int) -> list[list[int]]:
    if source_count <= 0 or target_count <= 0:
        return []
    mapping = []
    for t in range(target_count):
        s = min(source_count - 1, int(t * source_count / target_count))
        mapping.append([t, s])
    return mapping


def visible_target_weight(tex: str) -> float:
    """估算译文段落对应的正文体量（剥离长 \\footnote / \\zhu 内容，避免注释拉偏段落对齐）。"""
    out = []
    i = 0
    n = len(tex)
    while i < n:
        m = re.match(r"\\(?:footnote|zhu)\s*\{", tex[i:])
        if m:
            p = i + m.end() - 1
            depth = 0
            while p < n:
                if tex[p] == "{" and (p == 0 or tex[p - 1] != "\\"):
                    depth += 1
                elif tex[p] == "}" and (p == 0 or tex[p - 1] != "\\"):
                    depth -= 1
                    if depth == 0:
                        p += 1
                        break
                p += 1
            i = p
            continue
        out.append(tex[i])
        i += 1
    cleaned = re.sub(r"\\[A-Za-z@]+\*?", "", "".join(out))
    cjk = len(CJK.findall(cleaned))
    latin = len(re.findall(r"[A-Za-z0-9]", cleaned))
    return max(4.0, cjk * 2.8 + latin * 0.8)


def source_weight(md: str) -> float:
    cleaned = re.sub(r"\[\^[^\]]+\]", "", md)
    return max(4.0, float(len(cleaned)))


def load_term_pairs(project: Path | None) -> list[tuple[str, str]]:
    """读取项目 glossary/terms.csv 的 (source_lower, target) 对（含西文人名姓氏拆分），用作跨语言对齐锚点。"""
    if project is None:
        return []
    terms_path = project / "glossary" / "terms.csv"
    if not terms_path.exists():
        return []
    import csv
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add_pair(s: str, t: str) -> None:
        if len(s) >= 3 and len(t) >= 2 and (s, t) not in seen:
            seen.add((s, t))
            pairs.append((s, t))

    try:
        with terms_path.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                src = re.sub(r"\s*\([^)]*\)", "", (row.get("source") or "")).strip().lower()
                tgt = (row.get("target") or "").strip()
                add_pair(src, tgt)
                # 西文全名（如 Herbert Marcuse -> 赫伯特·马尔库塞）补充姓氏对（marcuse -> 马尔库塞）
                if " " in src and "·" in tgt:
                    s_last = src.split()[-1].strip(".,;:'\"’")
                    t_last = tgt.split("·")[-1].strip()
                    if len(s_last) >= 4 and len(t_last) >= 2:
                        add_pair(s_last, t_last)
    except OSError:
        return []
    return pairs


def align_source_to_target(
    source_paras: list[str],
    target_paras: list[str],
    term_pairs: list[tuple[str, str]] | None = None,
) -> list[list[int]]:
    """把 source_paras[0..M-1] 单调分配到 target_paras[0..N-1] 上。

    采用 Gale-Church 双向对齐（1-to-1、k-to-1 合段、1-to-k 拆段、0-to-1 独立译文段），
    并融合内容锚点（术语表词对、数字、拉丁专名、引号与问叹号），避免纯长度 DP 在连续短对白处漂移。
    """
    m = len(source_paras)
    n = len(target_paras)
    if n == 0:
        return []
    if m == 0:
        return [[] for _ in range(n)]
    if m == n:
        return [[i] for i in range(n)]

    s_w = [source_weight(s) for s in source_paras]
    t_w = [visible_target_weight(t) for t in target_paras]
    total_s = sum(s_w) or 1.0
    total_t = sum(t_w) or 1.0
    scale = total_t / total_s

    s_pref = [0.0] * (m + 1)
    for i in range(m):
        s_pref[i + 1] = s_pref[i] + s_w[i] * scale

    t_pref = [0.0] * (n + 1)
    for j in range(n):
        t_pref[j + 1] = t_pref[j] + t_w[j]

    s_feats = [extract_anchor_features(s, False, term_pairs) for s in source_paras]
    t_feats = [extract_anchor_features(t, True, term_pairs) for t in target_paras]

    def merge_feats(feats: list[dict], lo: int, hi: int) -> dict:
        if hi - lo == 1:
            return feats[lo]
        nums: set[str] = set()
        tags: set[str] = set()
        terms: set[int] = set()
        q = excl = quote = False
        for k in range(lo, hi):
            f = feats[k]
            nums |= f["nums"]
            tags |= f["tags"]
            terms |= f["terms"]
            q = q or f["q"]
            excl = excl or f["excl"]
            quote = quote or f["quote"]
        return {"nums": nums, "tags": tags, "terms": terms, "q": q, "excl": excl, "quote": quote}

    import math
    many_to_one = m > n * 1.5

    def pair_cost(s_lo: int, s_hi: int, t_lo: int, t_hi: int, penalty: float) -> float:
        src_len = s_pref[s_hi] - s_pref[s_lo]
        tgt_len = t_pref[t_hi] - t_pref[t_lo]
        span_units = 1 if many_to_one else max(1, (t_hi - t_lo), (s_hi - s_lo))
        diff = abs(src_len - tgt_len) / max(24.0, (src_len + tgt_len) * 0.5)
        log_ratio = abs(math.log((src_len + 15.0) / (tgt_len + 15.0)))
        # 多段拆分/合并时，若长度严重不匹配则按跨度放大惩罚，防止用假 1-to-k 吞并译文多出的段落
        len_cost = diff + (log_ratio * 0.85 * span_units if span_units > 1 else log_ratio * 0.35)
        sf = merge_feats(s_feats, s_lo, s_hi)
        tf = merge_feats(t_feats, t_lo, t_hi)
        bonus = content_anchor_bonus(sf, tf)
        # 锚点奖励抵消长度误差，错位惩罚推动边界对齐（many_to_one 模式下赋予更高锚点权重）
        if many_to_one:
            anchor_adj = max(-1.25, min(1.8, -bonus * 0.48))
        else:
            anchor_adj = max(-0.75, min(0.85, -bonus * 0.34))
        drift = abs(s_pref[s_hi] - t_pref[t_hi]) / max(120.0, total_t) * 0.45
        return max(0.02, len_cost + penalty + drift + anchor_adj)

    inf = 1e18
    band = max(32, abs(m - n) * 2 + 24) if not many_to_one else max(48, int(m * 0.25))
    max_take = max(14, int(m / max(1, n) * 4) + 6) if many_to_one else max(4, (m // max(1, n)) + 3)
    max_split = 1 if many_to_one else max(5, (n // max(1, m)) + 3)

    # dp[j][i] = 前 j 个译文段覆盖前 i 个源文段的最小代价
    # back[j][i] = (prev_j, prev_i)
    dp: list[dict[int, float]] = [{} for _ in range(n + 1)]
    back: list[dict[int, tuple[int, int]]] = [{} for _ in range(n + 1)]
    dp[0][0] = 0.0

    for j in range(1, n + 1):
        expected_i = round(j * m / n)
        i_min = max(0, expected_i - band)
        i_max = min(m, expected_i + band)
        if j == n:
            i_min = i_max = m

        for i in range(i_min, i_max + 1):
            best = inf
            best_prev: tuple[int, int] | None = None

            # 1) 1-to-1 与 k-to-1（多源段/多源句合入 1 译文段）
            k_lo = max(0, i - max_take)
            if j == n:
                k_lo = min(k_lo, max(0, m - max_take - abs(m - n)))
            for prev_i in range(k_lo, i):
                prev_cost = dp[j - 1].get(prev_i)
                if prev_cost is None:
                    continue
                take = i - prev_i
                if many_to_one:
                    pen = 0.02 * (take - 1)
                else:
                    pen = 0.0 if take == 1 else 0.42 * (take - 1)
                c = prev_cost + pair_cost(prev_i, i, j - 1, j, pen)
                if c < best:
                    best = c
                    best_prev = (j - 1, prev_i)

            # 2) 1-to-k（1 源段拆为 k 个译文段，k >= 2）
            if i >= 1:
                for split_k in range(2, min(max_split, j) + 1):
                    prev_j = j - split_k
                    prev_cost = dp[prev_j].get(i - 1)
                    if prev_cost is None:
                        continue
                    pen = 0.36 * (split_k - 1)
                    c = prev_cost + pair_cost(i - 1, i, prev_j, j, pen)
                    if c < best:
                        best = c
                        best_prev = (prev_j, i - 1)

            # 3) 0-to-1（译文独立段，无对应源文，如译者加小标题）
            prev_zero = dp[j - 1].get(i)
            if prev_zero is not None:
                drift = abs(s_pref[i] - t_pref[j]) / max(120.0, total_t) * 0.6
                c = prev_zero + 1.35 + drift
                if c < best:
                    best = c
                    best_prev = (j - 1, i)

            if best_prev is not None:
                dp[j][i] = best
                back[j][i] = best_prev

    if m not in dp[n]:
        groups: list[list[int]] = [[] for _ in range(n)]
        for i in range(m):
            mid = (s_pref[i] + s_pref[i + 1]) * 0.5
            best_j = min(range(n), key=lambda idx: abs(((t_pref[idx] + t_pref[idx + 1]) * 0.5) - mid))
            groups[best_j].append(i)
        return groups

    groups = [[] for _ in range(n)]
    cur_j, cur_i = n, m
    while cur_j > 0:
        prev_j, prev_i = back[cur_j][cur_i]
        # 若为 1-to-k（cur_j - prev_j >= 2 且 cur_i - prev_i == 1），源文挂在拆段的第一段 prev_j 上
        if cur_j - prev_j >= 2 and cur_i - prev_i == 1:
            groups[prev_j] = [prev_i]
            for mid_j in range(prev_j + 1, cur_j):
                groups[mid_j] = []
        else:
            groups[cur_j - 1] = list(range(prev_i, cur_i))
        cur_j, cur_i = prev_j, prev_i
    return groups


def load_alignment_override(project: Path, unit: str, source_count: int, target_count: int) -> list[list[int]] | None:
    """读取用户手动微调并持久化的对齐表（notes/alignment/<unit>.override.json）。"""
    path = project / "notes" / "alignment" / f"{unit}.override.json"
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        groups = raw.get("groups")
        if (
            isinstance(groups, list)
            and len(groups) == target_count
            and raw.get("source_paragraphs") == source_count
        ):
            cleaned: list[list[int]] = []
            for g in groups:
                if not isinstance(g, list):
                    return None
                cleaned.append([int(x) for x in g if 0 <= int(x) < source_count])
            return cleaned
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    return None


def is_pagebroken_or_unsplit_source(source_paras: list[str], target_paras: list[str]) -> bool:
    """判断源文是否为 PDF 逐页切块或未分段的整块文本（如 acid-communism/ch01, ch02）。"""
    m = len(source_paras)
    n = len(target_paras)
    if m == 0 or n < 4:
        return False
    if m < n * 0.65:
        return True
    if m >= 3:
        broken_joins = 0
        for i in range(m - 1):
            tail = source_paras[i].rstrip()
            head = source_paras[i + 1].lstrip()
            if tail and head and tail[-1] not in '.!?"”’):' and head[0].islower():
                broken_joins += 1
        if broken_joins / (m - 1) >= 0.25:
            return True
    return False


def stitch_source_to_sentences(source_paras: list[str]) -> list[str]:
    """将 PDF 逐页截断的源文块在内存中无缝拼接后按英文句子切分，供细粒度对齐。"""
    if not source_paras:
        return []
    merged_parts: list[str] = [source_paras[0].strip()]
    for blk in source_paras[1:]:
        nxt = blk.strip()
        if not nxt:
            continue
        prev = merged_parts[-1]
        if prev.endswith("-") and nxt and nxt[0].islower():
            merged_parts[-1] = prev[:-1] + nxt
        elif prev and prev[-1].isalpha() and nxt and nxt[0].islower():
            # PDF 跨页断词或跨页断句：若末尾片段像半个词（无空格或很短音节），保持单空格以免破坏正常词边界
            merged_parts[-1] = prev + " " + nxt
        else:
            merged_parts.append(nxt)
    joined = "\n\n".join(merged_parts)
    sents: list[str] = []
    for chunk in joined.split("\n\n"):
        sents.extend(split_en(chunk))
    return [s for s in sents if s.strip()]


def build_unit(project: Path, unit: str, allow_missing_source: bool = False) -> dict:
    source_path = project / "source" / f"{unit}.md"
    target_path = project / "chapters" / f"{unit}.tex"
    has_source = source_path.exists()
    if not has_source and not allow_missing_source:
        raise FileNotFoundError(f"找不到源文：{source_path}")
    if not target_path.exists():
        raise FileNotFoundError(f"找不到译文：{target_path}")

    source_text = read_text(source_path) if has_source else ""
    target_text = read_text(target_path)
    raw_source_paras = split_source(source_text) if has_source else []
    target_paras = split_target(target_text)
    source_footnotes = extract_source_footnotes(source_text) if has_source else {}
    term_pairs = load_term_pairs(project)

    # 若源文是 PDF 逐页切块/未分段文本，自动在内存中拼接并按句重组，彻底解决大面积空行与错位
    source_resegmented = False
    source_paras = raw_source_paras
    if has_source and is_pagebroken_or_unsplit_source(raw_source_paras, target_paras):
        stitched = stitch_source_to_sentences(raw_source_paras)
        if len(stitched) > len(raw_source_paras):
            source_paras = stitched
            source_resegmented = True

    override = load_alignment_override(project, unit, len(source_paras), len(target_paras)) if has_source else None
    exact = has_source and not source_resegmented and len(source_paras) == len(target_paras) and override is None
    if not has_source:
        align_mode = "target_only"
    elif override is not None:
        align_mode = "manual"
    elif exact:
        align_mode = "exact"
    else:
        align_mode = "approx"

    groups = override if override is not None else align_source_to_target(source_paras, target_paras, term_pairs=term_pairs)
    paragraphs = []
    sentence_mismatch = 0
    joiner = " " if source_resegmented else "\n\n"

    for index, (target, src_indices) in enumerate(zip(target_paras, groups), start=1):
        source = joiner.join(source_paras[i] for i in src_indices)
        source_sentences = split_sentences(source, False)
        target_sentences = split_sentences(target, True)
        if source_sentences and len(source_sentences) != len(target_sentences):
            sentence_mismatch += 1
        paragraphs.append({
            "id": f"p{index:04d}",
            "source": source,
            "target": target,
            "source_indices": [i + 1 for i in src_indices],
            "source_sentences": source_sentences,
            "target_sentences": target_sentences,
            "sentence_map": align_sentences(source_sentences, target_sentences, term_pairs=term_pairs),
        })

    return {
        "ok": True,
        "unit": unit,
        "source_file": str(source_path) if has_source else "",
        "target_file": str(target_path),
        "source_sha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest() if has_source else "",
        "target_sha256": hashlib.sha256(target_text.encode("utf-8")).hexdigest(),
        "aligned": exact or (override is not None),
        "align_mode": align_mode,
        "has_override": override is not None,
        "source_footnotes": source_footnotes,
        "stats": {
            "source_paragraphs": len(source_paras),
            "target_paragraphs": len(target_paras),
            "paragraphs": len(paragraphs),
            "source_chars": len(source_text),
            "target_cjk": len(CJK.findall(target_text)),
            "sentence_mismatch_paragraphs": sentence_mismatch,
        },
        "paragraphs": paragraphs,
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="生成原文/译文段落与句级对齐")
    parser.add_argument("--project", "-p", default=".")
    parser.add_argument("--unit", help="单元名，如 ch00")
    parser.add_argument("--all", action="store_true", help="处理所有已有译文的单元")
    parser.add_argument("--out", default="notes/alignment")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    project = Path(args.project).expanduser().resolve()
    units = [args.unit] if args.unit else []
    if args.all:
        units = [
            p.stem for p in sorted((project / "chapters").glob("*.tex"))
            if p.stem.startswith(("ch", "conclusion"))
        ]

    results = []
    out_dir = project / args.out
    for unit in units:
        try:
            result = build_unit(project, unit, allow_missing_source=True)
        except OSError as exc:
            results.append({"ok": False, "unit": unit, "error": str(exc)})
            continue
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{unit}.json"
        out_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        result["path"] = str(out_path)
        results.append(result)

    if args.json:
        print(json.dumps(
            {"ok": all(r.get("ok") for r in results), "results": results},
            ensure_ascii=False,
            separators=(",", ":"),
        ))
    else:
        for result in results:
            if not result.get("ok"):
                print(f"[失败] {result['unit']}：{result.get('error', '读取失败')}")
                continue
            stats = result["stats"]
            mode = result.get("align_mode", "exact")
            print(
                f"[{mode}] {result['unit']}：源 {stats['source_paragraphs']} / 译 {stats['target_paragraphs']} 段，"
                f"{stats['sentence_mismatch_paragraphs']} 段句数不一致 → {result['path']}"
            )

    return 0 if all(r.get("ok") for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
