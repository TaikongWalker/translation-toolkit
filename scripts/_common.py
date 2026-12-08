#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工作区脚本共享的基础工具（仅依赖 Python 标准库）。

注意：需发布到独立插件包（plugins/dsh-babel-notes）的单文件脚本
（check.py / prepare.py / term_candidates.py）保持自包含，不依赖本模块。
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

CJK = re.compile(r"[\u4e00-\u9fff]")
WORDS = re.compile(r"[A-Za-z][A-Za-z'’\-]*")
BODY_STEM = re.compile(r"^(?:ch\d+(?:-\d+)?|conclusion)$", re.IGNORECASE)
STRUCT_LINE = re.compile(
    r"^(?:%|\\(?:"
    r"chapter\*?|part\*?|section\*?|subsection\*?|subsubsection\*?|"
    r"markboth|addcontentsline|label|thispagestyle|pagestyle|"
    r"cleardoublepage|newpage|setcounter|vspace|noindent\s*\\rule"
    r")\b)"
)
NOT_STARTED = {"", "未译", "待译", "todo", "pending", "未开始"}


def read_text(path: Path, normalize_newlines: bool = False) -> str:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if normalize_newlines:
        return text.replace("\r\n", "\n")
    return text


def load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(read_text(path))
    except (json.JSONDecodeError, OSError):
        return default


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def cjk_count(text: str) -> int:
    return len(CJK.findall(text))


def word_count(text: str) -> int:
    return len(WORDS.findall(text))


def as_int(value: Any) -> int:
    digits = re.sub(r"[^\d]", "", str(value or ""))
    return int(digits) if digits else 0


def norm_stem(value: str) -> str:
    value = (value or "").strip()
    match = re.fullmatch(r"ch(\d+)(?:-(\d+))?", value, re.IGNORECASE)
    if match:
        parts = [f"{int(part):02d}" for part in match.groups() if part is not None]
        return "ch" + "-".join(parts)
    return value
