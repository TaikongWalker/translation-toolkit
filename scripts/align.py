#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成原文与译文的段落/句级对齐数据。

第一阶段只做段落对齐：
- 源文按空行分段，去掉 Markdown 标题；
- 译文按空行分段，去掉 `\\chapter` / `\\markboth` / `\\part` 等结构行；
- 段落数一致时逐段配对；
- 段落数不一致时标记 `aligned=false`，不猜测。

在每段内部再按标点切句，生成 target→source 的句级映射，供对照阅读页
高亮使用。句数不一致时按比例映射，并在 stats 中标记。

用法：
    python scripts/align.py --project . --unit ch00
    python scripts/align.py --project . --all --json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

CJK = re.compile(r"[\u4e00-\u9fff]")
STRUCT = re.compile(r"^\\(?:chapter\*?|markboth|part|addcontentsline)\b")
EN_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\u201c\"'(])")


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")


def split_source(text: str) -> list[str]:
    blocks = re.split(r"\n\s*\n", text)
    out = []
    for block in blocks:
        lines = [line for line in block.splitlines() if not line.lstrip().startswith("#")]
        block = "\n".join(lines).strip()
        if block:
            out.append(block)
    return out


def split_target(text: str) -> list[str]:
    blocks = re.split(r"\n\s*\n", text)
    out = []
    for block in blocks:
        lines = [line for line in block.splitlines() if not STRUCT.match(line.strip())]
        block = "\n".join(lines).strip()
        if block:
            out.append(block)
    return out


def split_zh(text: str) -> list[str]:
    """按中文句末标点切句；不切进 \\zhu{...} 等花括号内，句末引号归前句。"""
    out = []
    start = 0
    depth = 0
    i = 0
    n = len(text)
    closers = "”’」』）)】〕"
    while i < n:
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif depth == 0 and ch in "。！？；":
            j = i + 1
            while j < n and text[j] in closers:
                j += 1
            segment = text[start:j].strip()
            if segment:
                out.append(segment)
            start = j
            i = j
            continue
        i += 1
    tail = text[start:].strip()
    if tail:
        out.append(tail)
    return out


def split_sentences(text: str, target: bool) -> list[str]:
    if target:
        return split_zh(text)
    return [part.strip() for part in EN_SENT.split(text) if part.strip()]


def proportional_map(source_count: int, target_count: int) -> list[list[int]]:
    if source_count <= 0 or target_count <= 0:
        return []
    mapping = []
    for t in range(target_count):
        s = min(source_count - 1, int(t * source_count / target_count))
        mapping.append([t, s])
    return mapping


def build_unit(project: Path, unit: str) -> dict:
    source_path = project / "source" / f"{unit}.md"
    target_path = project / "chapters" / f"{unit}.tex"
    if not source_path.exists():
        raise FileNotFoundError(f"找不到源文：{source_path}")
    if not target_path.exists():
        raise FileNotFoundError(f"找不到译文：{target_path}")

    source_text = read_text(source_path)
    target_text = read_text(target_path)
    source_paras = split_source(source_text)
    target_paras = split_target(target_text)

    paragraphs = []
    sentence_mismatch = 0
    if len(source_paras) == len(target_paras):
        for index, (source, target) in enumerate(zip(source_paras, target_paras), start=1):
            source_sentences = split_sentences(source, False)
            target_sentences = split_sentences(target, True)
            if len(source_sentences) != len(target_sentences):
                sentence_mismatch += 1
            paragraphs.append({
                "id": f"p{index:04d}",
                "source": source,
                "target": target,
                "source_sentences": source_sentences,
                "target_sentences": target_sentences,
                "sentence_map": proportional_map(len(source_sentences), len(target_sentences)),
            })

    return {
        "ok": len(source_paras) == len(target_paras),
        "unit": unit,
        "source_file": str(source_path),
        "target_file": str(target_path),
        "source_sha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest(),
        "target_sha256": hashlib.sha256(target_text.encode("utf-8")).hexdigest(),
        "aligned": len(source_paras) == len(target_paras),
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
        units = [p.stem for p in sorted((project / "source").glob("*.md"))
                 if p.stem.startswith(("ch", "conclusion"))]

    results = []
    out_dir = project / args.out
    for unit in units:
        try:
            result = build_unit(project, unit)
        except OSError as exc:
            results.append({"ok": False, "unit": unit, "error": str(exc)})
            continue
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{unit}.json"
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
        result["path"] = str(out_path)
        results.append(result)

    if args.json:
        print(json.dumps({"ok": all(r.get("aligned") for r in results), "results": results},
                         ensure_ascii=False, separators=(",", ":")))
    else:
        for result in results:
            if not result.get("ok"):
                print(f"[失败] {result['unit']}：{result.get('error', '段落数不一致')}")
                continue
            stats = result["stats"]
            print(f"[对齐] {result['unit']}：{stats['paragraphs']} 段，"
                  f"{stats['sentence_mismatch_paragraphs']} 段句数不一致 → {result['path']}")

    return 0 if all(r.get("aligned") for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
