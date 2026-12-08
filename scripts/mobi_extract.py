#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 MOBI 抽取为按章拆分的 Markdown 原文档案。

MOBI 解析交给成熟的 KindleUnpack（PyPI 包 ``mobi``），本脚本只负责：
- 调用 KindleUnpack 解包为 HTML + 图片；
- 复用 ``epub_extract.ChapterConverter`` 把 HTML 转成 Markdown；
- 按 ``PART`` / ``PROLOGUE`` / ``EPILOGUE`` 标题与居中数字章号分章；
- 生成与 ``epub_extract.py`` 相同格式的 ``manifest.csv``。

依赖：
    python -m pip install mobi

用法：
    python scripts/mobi_extract.py --mobi book.mobi --out projects/my-book/source
    python scripts/mobi_extract.py --mobi book.mobi --out source --clean
    python scripts/mobi_extract.py --mobi book.mobi --out source --split part
"""

from __future__ import annotations

import argparse
import csv
import re
import shutil
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

# 允许 python -I 直接运行（隔离模式不会把脚本目录加入 sys.path）
sys.path.insert(0, str(Path(__file__).resolve().parent))

from epub_extract import ChapterConverter, local, normalize_entities  # noqa: E402


# ----------------------------------------------------------------------
# 调用 KindleUnpack
# ----------------------------------------------------------------------
def unpack_mobi(path: Path) -> tuple[Path, Path, Path | None]:
    """返回 (解包目录, 正文 HTML, 图片目录)。"""
    try:
        from mobi import extract
    except ImportError:
        # `python -I` 不加载 user site-packages，手动补一次
        import site
        user_site = site.getusersitepackages()
        if user_site and user_site not in sys.path:
            sys.path.append(user_site)
        try:
            from mobi import extract
        except ImportError as exc:
            raise RuntimeError(
                "缺少 MOBI 解析库。请先运行：python -m pip install mobi"
            ) from exc

    result = extract(str(path))
    if isinstance(result, tuple):
        base = Path(result[0])
        html = Path(result[1]) if len(result) > 1 and result[1] else None
    else:
        base = Path(result)
        html = None

    if not html or not html.exists():
        candidates = []
        for sub in ("mobi8", "mobi7"):
            candidates += sorted((base / sub).glob("*.html"))
        candidates += sorted(base.glob("mobi*/*.html"))
        candidates = [p for p in candidates if p.stat().st_size > 1024]
        if not candidates:
            raise RuntimeError(f"KindleUnpack 未生成 HTML：{base}")
        # 合并文件优先取 KF8（mobi8）
        candidates.sort(key=lambda p: ("mobi8" not in p.parts, -p.stat().st_size))
        html = candidates[0]

    images = html.parent / "Images"
    return base, html, images if images.is_dir() else None


def read_opf_metadata(base: Path, html: Path) -> dict[str, str]:
    opf = html.parent / "content.opf"
    meta = {"title": "", "author": "", "publisher": ""}
    if not opf.exists():
        return meta
    try:
        root = ET.fromstring(opf.read_text(encoding="utf-8", errors="replace"))
    except ET.ParseError:
        return meta
    for el in root.iter():
        tag = local(el.tag)
        text = (el.text or "").strip()
        if tag == "title" and text and not meta["title"]:
            meta["title"] = text
        elif tag == "creator" and text and not meta["author"]:
            meta["author"] = text
        elif tag == "publisher" and text and not meta["publisher"]:
            meta["publisher"] = text
    return meta


# ----------------------------------------------------------------------
# 分章标记
# ----------------------------------------------------------------------
PART_RE = re.compile(
    r"<p\b[^>]*>(?:(?!</p>).)*?<font\s+size=\"5\"[^>]*>(?:(?!</p>).)*?</p>",
    re.I | re.S,
)
SECTION_RE = re.compile(
    r"<p\b[^>]*align=\"center\"[^>]*>\s*<i>\s*<b>\s*(\d{1,2})\s*</b>\s*</i>\s*</p>",
    re.I | re.S,
)
TAG_RE = re.compile(r"<[^>]+>")
PAGEBREAK_RE = re.compile(r"<mbp:pagebreak\s*/?>", re.I)
HEADING_RE = re.compile(r"<(h[12])\b[^>]*>(.*?)</\1>", re.I | re.S)


def plain(html: str) -> str:
    text = TAG_RE.sub(" ", html)
    text = normalize_entities(text)
    return re.sub(r"\s+", " ", text).strip()


def find_markers(html: str) -> list[dict]:
    markers = []
    for match in PART_RE.finditer(html):
        text = plain(match.group(0))
        if not re.search(r"\b(PART|PROLOGUE|EPILOGUE|INTRODUCTION|APPENDIX)\b", text, re.I):
            continue
        markers.append({
            "kind": "part", "start": match.start(), "end": match.end(), "text": text,
        })
    for match in SECTION_RE.finditer(html):
        markers.append({
            "kind": "section", "start": match.start(), "end": match.end(),
            "text": match.group(1),
        })
    markers.sort(key=lambda m: m["start"])
    cleaned = []
    for marker in markers:
        if cleaned and marker["start"] < cleaned[-1]["end"]:
            continue
        cleaned.append(marker)
    return cleaned


def classify_part(text: str) -> tuple[str, int | None]:
    upper = text.upper()
    if "PROLOGUE" in upper:
        return "prologue", None
    if "EPILOGUE" in upper:
        return "epilogue", None
    match = re.search(r"\bPART\s+(\d+)\b", upper)
    if match:
        return "part", int(match.group(1))
    return "part", None


def output_name(kind: str, part_no: int | None, section_no: str | None) -> str:
    if kind == "front":
        return "frontmatter/front.md"
    if kind == "prologue":
        return "ch00.md"
    if kind == "epilogue":
        return "conclusion.md"
    if part_no is None:
        return "ch01.md"
    if section_no:
        return f"ch{part_no:02d}-{int(section_no):02d}.md"
    return f"ch{part_no:02d}.md"


# ----------------------------------------------------------------------
# HTML → Markdown
# ----------------------------------------------------------------------
def preprocess(html: str) -> str:
    # 去掉原始文档外壳，统一由 convert_segment 包裹
    html = re.sub(r"<head\b[^>]*>.*?</head>", "", html, flags=re.I | re.S)
    html = re.sub(r"</?(?:html|body)\b[^>]*>", "", html, flags=re.I)
    # KindleUnpack 写出的图片路径：Images/xxx → images/xxx
    html = re.sub(
        r'src="(?:\.\./)*(?:Images|images)/([^"]+)"',
        r'src="images/\1"', html, flags=re.I,
    )
    # 首字下沉：<font size="6"><b>H</b></font>e → He
    html = re.sub(
        r'<font\s+size="6"[^>]*>\s*<b>\s*(.)\s*</b>\s*</font>',
        r"\1", html, flags=re.I | re.S,
    )
    # 其余 font 只保留内容
    html = re.sub(r"</?font\b[^>]*>", "", html, flags=re.I)
    # 分页符保留为分隔线，便于人工核对
    html = PAGEBREAK_RE.sub("\n<hr/>\n", html)
    html = re.sub(r"<br\s*/?>(?:\s*</br>)?", "<br/>", html, flags=re.I)
    return html


def convert_segment(html: str, marker: dict | None) -> tuple[str, int, ChapterConverter]:
    """把一段 HTML 转成 Markdown；返回 (文本, 段落数, 转换器)。"""
    prefix = ""
    if marker:
        # 每个文件只有一个主标题；PART/章号都提升为 h1
        prefix = f"<h1>{marker['text']}</h1>"
        html = html[marker["end"] - marker["start"]:]

    body = preprocess(html)
    wrapped = f"<html><body>{prefix}{body}</body></html>"
    wrapped = normalize_entities(wrapped)
    wrapped = re.sub(
        r"&(?!#\d+;|#x[0-9A-Fa-f]+;|amp;|lt;|gt;|quot;|apos;)", "&amp;", wrapped
    )
    try:
        root = ET.fromstring(wrapped)
    except ET.ParseError:
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", wrapped)
        root = ET.fromstring(cleaned)

    converter = ChapterConverter(set())
    converter.process(root)
    return converter.render(), converter.paragraphs, converter


# ----------------------------------------------------------------------
# 主流程
# ----------------------------------------------------------------------
def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="从 MOBI 抽取 Markdown 原文")
    parser.add_argument("--mobi", required=True, help="MOBI / PRC / AZW 文件")
    parser.add_argument("--out", required=True, help="输出目录（通常是项目/source）")
    parser.add_argument("--clean", action="store_true", help="先清空输出目录中的 md 与 images")
    parser.add_argument(
        "--split", choices=["auto", "part", "section", "pagebreak", "none"],
        default="auto", help="分章方式（默认 auto：优先 PART/数字章号）",
    )
    args = parser.parse_args()

    mobi_path = Path(args.mobi).resolve()
    out = Path(args.out).resolve()
    if not mobi_path.exists():
        print(f"[错误] 找不到 {mobi_path}")
        return 1

    try:
        base, html_path, images_dir = unpack_mobi(mobi_path)
        html = html_path.read_text(encoding="utf-8", errors="replace")
        meta = read_opf_metadata(base, html_path)
    except (RuntimeError, OSError, ET.ParseError) as exc:
        print(f"[错误] {exc}")
        return 1

    out.mkdir(parents=True, exist_ok=True)
    target_images = out / "images"
    target_images.mkdir(parents=True, exist_ok=True)

    if args.clean:
        for pattern in ("*.md", "frontmatter/*.md", "backmatter/*.md"):
            for path in out.glob(pattern):
                path.unlink()
        if target_images.exists():
            shutil.rmtree(target_images)
        target_images.mkdir(parents=True)

    if images_dir:
        for path in images_dir.iterdir():
            if path.is_file():
                shutil.copy2(path, target_images / path.name)

    if args.split == "part":
        # PART 内部不拆文件，数字章号降为 h2
        html = SECTION_RE.sub(lambda m: f"<h2>{m.group(1)}</h2>", html)

    markers = find_markers(html) if args.split in ("auto", "section", "part") else []
    if args.split == "part":
        markers = [m for m in markers if m["kind"] == "part"]

    rows = []

    def emit(segment: str, marker: dict | None, rel: str, label: str) -> None:
        text, paragraphs, converter = convert_segment(segment, marker)
        if not text.strip():
            return
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        rows.append({
            "file": rel.replace("\\", "/"),
            "title": label,
            "words": converter.word_count(),
            "paragraphs": paragraphs,
            "figures": converter.figures,
            "footnotes": len(converter.footnotes),
            "tables": converter.tables,
            "source_file": html_path.name,
        })
        print(f"  {rel:38} {label[:44]:44} "
              f"{converter.word_count():>6} 词 {len(converter.footnotes):>3} 注 "
              f"{converter.figures:>2} 图")

    if args.split == "none" or not markers:
        if args.split in ("auto", "pagebreak"):
            chunks = PAGEBREAK_RE.split(html)
            if args.split == "auto" and len(chunks) < 3:
                headings = list(HEADING_RE.finditer(html))
                if len(headings) > 1:
                    chunks = []
                    for i, match in enumerate(headings):
                        end = headings[i + 1].start() if i + 1 < len(headings) else len(html)
                        chunks.append(html[match.start():end])
            if len(chunks) > 1:
                for i, chunk in enumerate(chunks, start=1):
                    emit(chunk, None, f"ch{i:02d}.md", f"第 {i} 节")
            else:
                emit(html, None, "ch01.md", meta["title"] or mobi_path.stem)
        else:
            emit(html, None, "ch01.md", meta["title"] or mobi_path.stem)
    else:
        first = markers[0]["start"]
        if first > 0:
            emit(html[:first], None, output_name("front", None, None), "front matter")

        current_part_no: int | None = None
        current_part_text = ""

        for i, marker in enumerate(markers):
            start = marker["start"]
            end = markers[i + 1]["start"] if i + 1 < len(markers) else len(html)
            segment = html[start:end]

            if marker["kind"] == "part":
                kind, part_no = classify_part(marker["text"])
                current_part_no = part_no
                current_part_text = marker["text"]

                # 若下一个就是章号，本段只有 PART 标题，交给该章文件承载
                next_marker = markers[i + 1] if i + 1 < len(markers) else None
                if (next_marker and next_marker["kind"] == "section"
                        and not html[marker["end"]:next_marker["start"]].strip()):
                    continue

                rel = output_name(kind, part_no, None)
                if kind == "part" and not part_no:
                    rel = f"ch{i:02d}.md"
                emit(segment, marker, rel, marker["text"])
                continue

            label = (f"{current_part_text} / {marker['text']}"
                     if current_part_text else marker["text"])
            rel = output_name("part", current_part_no, marker["text"])
            emit(segment, {**marker, "text": label}, rel, label)

    manifest = out / "manifest.csv"
    with manifest.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["file", "title", "words", "paragraphs",
                        "figures", "footnotes", "tables", "source_file"],
        )
        writer.writeheader()
        writer.writerows(rows)

    total_words = sum(r["words"] for r in rows)
    total_notes = sum(r["footnotes"] for r in rows)
    total_figs = sum(r["figures"] for r in rows)
    print("-" * 70)
    print(f"完成：{len(rows)} 个文件，{total_words} 词，"
          f"{total_notes} 条脚注，{total_figs} 幅图")
    print(f"书名：{meta['title'] or '—'}  作者：{meta['author'] or '—'}")
    print(f"输出：{out}")
    print(f"清单：{manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
