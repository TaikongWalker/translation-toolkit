#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双语对照出版级导出引擎（HTML / EPUB3 / Markdown / 印刷级 XeLaTeX PDF）。

复用 align.py 与 compare_service.py 的对齐与 LaTeX 清洗能力，支持整书或单章导出，
输出统一写入工作区 `deliverables/<slug>/`：
- `<slug>-bilingual.html`：独立可打印双语网页（支持左右双栏/上下逐段切换、目录导航、注释显隐）
- `<slug>-bilingual.epub`：纯 Python 标准库生成的 EPUB 3.0 双语电子书（零外部依赖）
- `<slug>-bilingual.md`  ：逐段双语对照 Markdown（含章末注释）
- `<slug>-bilingual.pdf` ：XeLaTeX 印刷级左右双栏/上下对照 PDF（支持自动分页与目录）

用法：
    python scripts/bilingual_export.py --project projects/acid-communism --format html
    python scripts/bilingual_export.py --project projects/acid-communism --format epub
    python scripts/bilingual_export.py --project projects/acid-communism --format pdf --layout side
    python scripts/bilingual_export.py --project projects/acid-communism --format all --json
"""

from __future__ import annotations

import argparse
import datetime
import html as html_mod
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
import zipfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _common import load_json, read_text  # noqa: E402
import align as align_mod  # noqa: E402
import compare_service as cmp_service  # noqa: E402


BILINGUAL_FORMATS = ("html", "epub", "md", "pdf")


def _extract_chapter_title(tex_text: str, md_text: str, fallback: str) -> str:
    m = re.search(r"\\chapter\*?(?:\[[^\]]*\])?\{([^{}]+)\}", tex_text)
    if m:
        title = cmp_service.clean_tex_plain(m.group(1)).strip()
        if title:
            return title
    m_mark = re.search(r"\\markboth\{([^{}]+)\}", tex_text)
    if m_mark:
        title = cmp_service.clean_tex_plain(m_mark.group(1)).strip()
        if title:
            return title
    for line in md_text.splitlines():
        s = line.strip()
        if s.startswith("#"):
            return s.lstrip("#").strip()
    return fallback


def _render_target_with_markers(raw_para: str, zhu_start: int, fn_start: int) -> tuple[str, list[dict[str, Any]], int, int]:
    """将单段译文中的 \\zhu{} / \\footnote{} 替换为纯标记 [译注N]/[原注N] 并提取注释条目。"""
    notes, next_zhu, next_fn = cmp_service.extract_paragraph_notes(raw_para, zhu_start, fn_start)
    if not notes:
        return cmp_service.clean_tex_plain(raw_para).strip(), [], next_zhu, next_fn

    parts: list[str] = []
    cursor = 0
    for note in notes:
        if cursor < note["start"]:
            parts.append(cmp_service.clean_tex_plain(raw_para[cursor:note["start"]]))
        parts.append(f"〔{note['label']}〕")
        cursor = note["end"]
    if cursor < len(raw_para):
        parts.append(cmp_service.clean_tex_plain(raw_para[cursor:]))
    return "".join(parts).strip(), notes, next_zhu, next_fn


def _clean_source_plain(text: str) -> str:
    """清理英文源文中的轻度 Markdown 符号，保持段落自然可读。"""
    s = re.sub(r"^\s*>\s?", "", text, flags=re.M)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    return s.strip()


def _resolve_translation_model(project: Path, meta: dict[str, Any], model_override: str = "") -> str:
    """按优先级确定本书/本次导出的翻译模型型号：显式指定 > project.json > 本地 llm_config.json。"""
    if (model_override or "").strip():
        return model_override.strip()
    meta_model = str(meta.get("translation_model") or meta.get("model") or "").strip()
    if meta_model:
        return meta_model
    workspace_root = project.parent.parent if project.parent.name == "projects" else project
    llm_cfg = load_json(workspace_root / "dashboard" / "llm_config.json", {})
    cfg_model = str(llm_cfg.get("model") or "").strip()
    return cfg_model


def collect_bilingual_book(project: Path, unit: str | None = None, model_override: str = "") -> dict[str, Any]:
    """收集整书或单章的结构化双语对齐数据，供各格式渲染器共享。"""
    meta = load_json(project / "project.json", {})
    slug = str(meta.get("slug") or project.name)
    title = str(meta.get("title") or slug)
    orig_title = str(meta.get("title_original") or meta.get("original_title") or "")
    author = str(meta.get("author") or "")
    translator = str(meta.get("translator") or "")
    translation_model = _resolve_translation_model(project, meta, model_override=model_override)

    chapters_dir = project / "chapters"
    if not chapters_dir.exists():
        raise FileNotFoundError(f"找不到章节目录：{chapters_dir}")

    if unit:
        tex_path = chapters_dir / f"{unit}.tex"
        if not tex_path.exists():
            raise FileNotFoundError(f"找不到章节：chapters/{unit}.tex")
        tex_files = [tex_path]
    else:
        tex_files = sorted(chapters_dir.glob("*.tex"))
        if not tex_files:
            raise FileNotFoundError(f"项目中没有可导出的章节：{chapters_dir}")

    chapters: list[dict[str, Any]] = []
    total_paragraphs = 0
    total_notes = 0

    for tex_path in tex_files:
        u = tex_path.stem
        md_path = project / "source" / f"{u}.md"
        tex_raw = read_text(tex_path, normalize_newlines=True)
        md_raw = read_text(md_path, normalize_newlines=True) if md_path.exists() else ""
        ch_title = _extract_chapter_title(tex_raw, md_raw, u)

        aligned = align_mod.build_unit(project, u, allow_missing_source=True)
        zhu_no = 1
        fn_no = 1
        ch_notes: list[dict[str, Any]] = []
        ch_paras: list[dict[str, Any]] = []

        for p in aligned.get("paragraphs", []):
            src_plain = _clean_source_plain(p.get("source", ""))
            tgt_marked, p_notes, zhu_no, fn_no = _render_target_with_markers(
                p.get("target", ""), zhu_no, fn_no
            )
            ch_notes.extend(p_notes)
            ch_paras.append({
                "id": p["id"],
                "source": src_plain,
                "target": tgt_marked,
                "notes": p_notes,
            })

        total_paragraphs += len(ch_paras)
        total_notes += len(ch_notes)
        chapters.append({
            "unit": u,
            "title": ch_title,
            "align_mode": aligned.get("align_mode", "approx"),
            "paragraphs": ch_paras,
            "notes": ch_notes,
        })

    return {
        "slug": slug,
        "title": title,
        "original_title": orig_title,
        "author": author,
        "translator": translator,
        "translation_model": translation_model,
        "generated_at": datetime.date.today().isoformat(),
        "unit": unit or "",
        "chapter_count": len(chapters),
        "paragraph_count": total_paragraphs,
        "note_count": total_notes,
        "chapters": chapters,
    }


def _html_with_sup_notes(text: str, unit_prefix: str) -> str:
    escaped = html_mod.escape(text).replace("\n", "<br>")
    return re.sub(
        r"〔((?:译注|原注)\d+)〕",
        lambda m: f'<sup class="note-ref"><a href="#{unit_prefix}-{m.group(1)}">[{m.group(1)}]</a></sup>',
        escaped,
    )


def render_bilingual_markdown(book: dict[str, Any]) -> str:
    lines: list[str] = [f"# {book['title']}（中英双语对照版）", ""]
    meta_bits = []
    if book["original_title"]:
        meta_bits.append(f"原书：*{book['original_title']}*")
    if book["author"]:
        meta_bits.append(f"作者：{book['author']}")
    if book["translator"]:
        meta_bits.append(f"译者：{book['translator']}")
    if book.get("translation_model"):
        meta_bits.append(f"翻译模型：{book['translation_model']}")
    meta_bits.append(f"导出日期：{book['generated_at']}")
    lines.append(" · ".join(meta_bits))
    lines.extend(["", "---", ""])

    for ch in book["chapters"]:
        lines.append(f"## {ch['title']}")
        lines.append("")
        for p in ch["paragraphs"]:
            if p["source"]:
                for sline in p["source"].splitlines():
                    lines.append(f"> {sline}")
                lines.append("")
            if p["target"]:
                lines.append(p["target"])
                lines.append("")
        if ch["notes"]:
            lines.append("### 本章注释")
            lines.append("")
            for n in ch["notes"]:
                lines.append(f"- **{n['label']}**：{n['content_display']}")
            lines.append("")
        lines.extend(["---", ""])

    return "\n".join(lines)


def render_bilingual_html(book: dict[str, Any], default_layout: str = "side") -> str:
    layout_cls = "layout-interleaved" if default_layout == "interleaved" else "layout-side"
    toc_items = "\n".join(
        f'<li><a href="#ch-{html_mod.escape(ch["unit"])}">{html_mod.escape(ch["title"])}</a></li>'
        for ch in book["chapters"]
    )

    chapter_blocks: list[str] = []
    for ch in book["chapters"]:
        uid = html_mod.escape(ch["unit"])
        rows_html: list[str] = []
        for p in ch["paragraphs"]:
            src_html = html_mod.escape(p["source"]).replace("\n", "<br>") if p["source"] else '<span class="empty-src">—</span>'
            tgt_html = _html_with_sup_notes(p["target"], uid)
            rows_html.append(
                f'<div class="pair" id="{uid}-{p["id"]}">'
                f'<div class="col-en">{src_html}</div>'
                f'<div class="col-zh">{tgt_html}</div>'
                f'</div>'
            )

        notes_html = ""
        if ch["notes"]:
            items = "\n".join(
                f'<li id="{uid}-{html_mod.escape(n["label"])}">'
                f'<strong>[{html_mod.escape(n["label"])}]</strong> '
                f'{html_mod.escape(n["content_display"])}</li>'
                for n in ch["notes"]
            )
            notes_html = f'<section class="chapter-notes"><h3>本章注释</h3><ol>{items}</ol></section>'

        chapter_blocks.append(
            f'<article class="chapter" id="ch-{uid}">'
            f'<header class="chapter-head"><span class="unit-tag">{uid}</span><h2>{html_mod.escape(ch["title"])}</h2></header>'
            f'<div class="pairs">{"".join(rows_html)}</div>'
            f'{notes_html}'
            f'</article>'
        )

    subtitle_parts = [
        p for p in (
            book["original_title"],
            book["author"],
            f"译：{book['translator']}" if book["translator"] else "",
            f"模型：{book['translation_model']}" if book.get("translation_model") else "",
        ) if p
    ]
    subtitle = " · ".join(subtitle_parts)
    model_badge = (
        f'<span style="padding:2px 8px;border:1px solid var(--line);border-radius:999px;font-size:11px;color:var(--accent);background:#faf5ec">模型：{html_mod.escape(book["translation_model"])}</span>'
        if book.get("translation_model") else ""
    )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html_mod.escape(book['title'])} · 中英双语对照版</title>
<style>
:root {{
  --bg: #f6f3ec;
  --paper: #fffdf8;
  --ink: #22211d;
  --muted: #6e6b62;
  --line: #e4dfd2;
  --accent: #7a4b2a;
  --font-size: 16px;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: "Noto Serif SC", "Songti SC", "SimSun", Georgia, serif;
  line-height: 1.85;
  font-size: var(--font-size);
}}
.toolbar {{
  position: sticky; top: 0; z-index: 20;
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  padding: 10px 20px;
  background: rgba(255, 253, 248, 0.95);
  border-bottom: 1px solid var(--line);
  font-family: system-ui, -apple-system, "Microsoft YaHei", sans-serif;
  font-size: 13px;
}}
.toolbar strong {{ font-size: 14px; margin-right: auto; }}
.toolbar button {{
  padding: 5px 11px; border: 1px solid var(--line); border-radius: 5px;
  background: var(--paper); color: var(--ink); cursor: pointer; font-size: 12px;
}}
.toolbar button:hover {{ border-color: var(--accent); color: var(--accent); }}
.shell {{
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr);
  max-width: 1380px;
  margin: 0 auto;
}}
.toc {{
  position: sticky; top: 48px; height: calc(100vh - 48px); overflow-y: auto;
  padding: 20px 16px; border-right: 1px solid var(--line);
  font-family: system-ui, -apple-system, "Microsoft YaHei", sans-serif;
  font-size: 13px;
}}
.toc h3 {{ margin: 0 0 10px; font-size: 12px; color: var(--muted); letter-spacing: 0.08em; text-transform: uppercase; }}
.toc ol {{ margin: 0; padding-left: 18px; }}
.toc li {{ margin-bottom: 6px; }}
.toc a {{ color: var(--ink); text-decoration: none; }}
.toc a:hover {{ color: var(--accent); text-decoration: underline; }}
.book {{
  background: var(--paper);
  padding: 40px 48px 80px;
  min-width: 0;
}}
.book-cover {{
  text-align: center;
  padding: 28px 0 36px;
  border-bottom: 2px solid var(--line);
  margin-bottom: 40px;
}}
.book-cover h1 {{ margin: 0 0 10px; font-size: 2em; letter-spacing: 0.04em; }}
.book-cover .meta {{ color: var(--muted); font-size: 0.92em; }}
.chapter {{ margin-bottom: 56px; page-break-before: always; }}
.chapter:first-of-type {{ page-break-before: auto; }}
.chapter-head {{
  border-bottom: 1px solid var(--line);
  padding-bottom: 10px;
  margin-bottom: 22px;
}}
.unit-tag {{
  font-family: ui-monospace, Consolas, monospace;
  font-size: 11px; color: var(--muted);
}}
.chapter-head h2 {{ margin: 4px 0 0; font-size: 1.45em; }}
.pair {{
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 28px;
  padding: 12px 0;
  border-bottom: 1px dotted var(--line);
  break-inside: avoid;
}}
.col-en {{
  font-family: "Palatino Linotype", "Book Antiqua", Georgia, serif;
  color: #3f3d37;
  font-size: 0.95em;
  line-height: 1.78;
}}
.col-zh {{ text-align: justify; }}
.empty-src {{ color: #bbb5a8; }}
body.layout-interleaved .pair {{
  grid-template-columns: 1fr;
  gap: 6px;
  padding: 14px 0;
}}
body.layout-interleaved .col-en {{
  padding-left: 12px;
  border-left: 3px solid var(--line);
  font-size: 0.92em;
}}
.note-ref a {{
  color: var(--accent); text-decoration: none; font-size: 0.78em;
  font-family: system-ui, sans-serif;
}}
.chapter-notes {{
  margin-top: 24px; padding-top: 14px;
  border-top: 1px solid var(--line);
  font-size: 0.88em; color: var(--muted);
}}
.chapter-notes h3 {{ margin: 0 0 8px; font-size: 1em; color: var(--ink); }}
.chapter-notes ol {{ margin: 0; padding-left: 20px; list-style: none; }}
.chapter-notes li {{ margin-bottom: 6px; }}
body.hide-notes .chapter-notes,
body.hide-notes .note-ref {{ display: none; }}
@media (max-width: 900px) {{
  .shell {{ grid-template-columns: 1fr; }}
  .toc {{ display: none; }}
  .book {{ padding: 24px 18px 48px; }}
  .pair {{ grid-template-columns: 1fr; gap: 8px; }}
}}
@media print {{
  body {{ background: #fff; font-size: 10.5pt; }}
  .toolbar, .toc {{ display: none !important; }}
  .shell {{ display: block; max-width: none; }}
  .book {{ padding: 0; box-shadow: none; }}
  .pair {{ border-bottom: 0.5pt solid #e0dcd2; padding: 7pt 0; gap: 18pt; }}
}}
</style>
</head>
<body class="{layout_cls}">
<div class="toolbar">
  <strong>{html_mod.escape(book['title'])} · 中英双语对照版</strong>
  {model_badge}
  <button type="button" id="toggle-layout">切换：上下逐段</button>
  <button type="button" id="toggle-notes">隐藏注释</button>
  <button type="button" id="font-dec">A-</button>
  <button type="button" id="font-inc">A+</button>
  <button type="button" onclick="window.print()">打印 / 存为 PDF</button>
</div>
<div class="shell">
  <aside class="toc">
    <h3>目录（{book['chapter_count']} 章）</h3>
    <ol>{toc_items}</ol>
  </aside>
  <main class="book">
    <section class="book-cover">
      <h1>{html_mod.escape(book['title'])}</h1>
      <div class="meta">{html_mod.escape(subtitle)}</div>
      <div class="meta" style="margin-top:8px">中英双语对照版 · {book['chapter_count']} 章 · {book['paragraph_count']} 段 · {book['note_count']} 条注释 · {book['generated_at']}</div>
    </section>
    {"".join(chapter_blocks)}
  </main>
</div>
<script>
(() => {{
  let size = 16;
  const layBtn = document.getElementById("toggle-layout");
  layBtn.addEventListener("click", () => {{
    const inter = document.body.classList.toggle("layout-interleaved");
    document.body.classList.toggle("layout-side", !inter);
    layBtn.textContent = inter ? "切换：左右双栏" : "切换：上下逐段";
  }});
  const noteBtn = document.getElementById("toggle-notes");
  noteBtn.addEventListener("click", () => {{
    const hidden = document.body.classList.toggle("hide-notes");
    noteBtn.textContent = hidden ? "显示注释" : "隐藏注释";
  }});
  document.getElementById("font-dec").addEventListener("click", () => {{
    size = Math.max(13, size - 1);
    document.documentElement.style.setProperty("--font-size", size + "px");
  }});
  document.getElementById("font-inc").addEventListener("click", () => {{
    size = Math.min(22, size + 1);
    document.documentElement.style.setProperty("--font-size", size + "px");
  }});
}})();
</script>
</body>
</html>
"""


def write_bilingual_epub(book: dict[str, Any], out_path: Path) -> None:
    """使用 Python 标准库生成标准 EPUB 3.0 中英双语对照电子书。"""
    book_uuid = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'babel-bilingual/' + book['slug'])}"
    modified = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    style_css = """@charset "utf-8";
body {
  font-family: "Noto Serif SC", "Songti SC", serif;
  line-height: 1.75;
  color: #222;
  margin: 0;
  padding: 0 4%;
}
h1, h2, h3 { font-weight: 600; line-height: 1.35; }
.cover { text-align: center; margin-top: 18%; }
.cover .meta { color: #666; font-size: 0.9em; margin-top: 0.6em; }
.pair { margin: 0 0 1.1em 0; padding-bottom: 0.8em; border-bottom: 1px dotted #d8d4c8; }
.en {
  font-family: Georgia, "Times New Roman", serif;
  font-size: 0.92em;
  color: #4a4842;
  margin: 0 0 0.45em 0;
  padding-left: 0.7em;
  border-left: 2px solid #c9c2b2;
}
.zh { margin: 0; text-indent: 0; }
.note-ref { font-size: 0.75em; color: #7a4b2a; }
.notes { margin-top: 1.6em; padding-top: 0.8em; border-top: 1px solid #ccc; font-size: 0.86em; color: #555; }
.notes p { margin: 0.35em 0; }
"""

    def xhtml_doc(doc_title: str, body_html: str) -> str:
        return (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh-CN">\n'
            '<head>\n'
            f'  <title>{html_mod.escape(doc_title)}</title>\n'
            '  <link rel="stylesheet" type="text/css" href="style.css"/>\n'
            '</head>\n'
            f'<body>\n{body_html}\n</body>\n'
            '</html>\n'
        )

    subtitle_parts = [
        p for p in (
            book["original_title"],
            book["author"],
            f"译：{book['translator']}" if book["translator"] else "",
            f"翻译模型：{book['translation_model']}" if book.get("translation_model") else "",
        ) if p
    ]
    cover_body = (
        '<div class="cover">'
        f'<h1>{html_mod.escape(book["title"])}</h1>'
        f'<p class="meta">中英双语对照版</p>'
        f'<p class="meta">{html_mod.escape(" · ".join(subtitle_parts))}</p>'
        f'<p class="meta">{book["chapter_count"]} 章 · {book["paragraph_count"]} 段 · {book["generated_at"]}</p>'
        '</div>'
    )

    manifest_items = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="style.css" media-type="text/css"/>',
        '<item id="titlepage" href="title.xhtml" media-type="application/xhtml+xml"/>',
    ]
    spine_items = ['<itemref idref="titlepage"/>']
    nav_links = ['<li><a href="title.xhtml">扉页</a></li>']
    ncx_points = [
        '<navPoint id="np-0" playOrder="1"><navLabel><text>扉页</text></navLabel><content src="title.xhtml"/></navPoint>'
    ]

    chapter_files: list[tuple[str, str]] = []
    for idx, ch in enumerate(book["chapters"], start=1):
        fname = f"ch{idx:03d}.xhtml"
        item_id = f"ch{idx:03d}"
        manifest_items.append(f'<item id="{item_id}" href="{fname}" media-type="application/xhtml+xml"/>')
        spine_items.append(f'<itemref idref="{item_id}"/>')
        safe_title = html_mod.escape(ch["title"])
        nav_links.append(f'<li><a href="{fname}">{safe_title}</a></li>')
        ncx_points.append(
            f'<navPoint id="np-{idx}" playOrder="{idx + 1}"><navLabel><text>{safe_title}</text></navLabel><content src="{fname}"/></navPoint>'
        )

        body_parts = [f'<h2>{safe_title}</h2>']
        for p in ch["paragraphs"]:
            en_p = f'<p class="en">{html_mod.escape(p["source"]).replace(chr(10), "<br/>")}</p>' if p["source"] else ""
            zh_txt = html_mod.escape(p["target"]).replace("\n", "<br/>")
            zh_txt = re.sub(r"〔((?:译注|原注)\d+)〕", r'<sup class="note-ref">[\1]</sup>', zh_txt)
            zh_p = f'<p class="zh">{zh_txt}</p>'
            body_parts.append(f'<div class="pair">{en_p}{zh_p}</div>')

        if ch["notes"]:
            note_ps = "".join(
                f'<p><strong>[{html_mod.escape(n["label"])}]</strong> {html_mod.escape(n["content_display"])}</p>'
                for n in ch["notes"]
            )
            body_parts.append(f'<div class="notes"><h3>本章注释</h3>{note_ps}</div>')

        chapter_files.append((fname, xhtml_doc(ch["title"], "\n".join(body_parts))))

    nav_xhtml = xhtml_doc(
        "目录",
        f'<nav epub:type="toc" id="toc"><h1>目录</h1><ol>{"".join(nav_links)}</ol></nav>',
    )
    toc_ncx = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        '  <head>\n'
        f'    <meta name="dtb:uid" content="{book_uuid}"/>\n'
        '  </head>\n'
        f'  <docTitle><text>{html_mod.escape(book["title"])}</text></docTitle>\n'
        f'  <navMap>{"".join(ncx_points)}</navMap>\n'
        '</ncx>\n'
    )
    content_opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <dc:identifier id="bookid">{book_uuid}</dc:identifier>\n'
        f'    <dc:title>{html_mod.escape(book["title"])}（中英双语对照版）</dc:title>\n'
        '    <dc:language>zh-CN</dc:language>\n'
        f'    <dc:creator>{html_mod.escape(book["author"] or "Unknown")}</dc:creator>\n'
        + (f'    <dc:contributor>{html_mod.escape("翻译模型：" + book["translation_model"])}</dc:contributor>\n' if book.get("translation_model") else "")
        + f'    <meta property="dcterms:modified">{modified}</meta>\n'
        '  </metadata>\n'
        f'  <manifest>\n    {chr(10).join("    " + x for x in manifest_items)}\n  </manifest>\n'
        f'  <spine toc="ncx">\n    {chr(10).join("    " + x for x in spine_items)}\n  </spine>\n'
        '</package>\n'
    )
    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        '  <rootfiles>\n'
        '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
        '  </rootfiles>\n'
        '</container>\n'
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w") as zf:
        # EPUB 规范要求 mimetype 作为首个条目且不压缩
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", content_opf, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", toc_ncx, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/style.css", style_css, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/title.xhtml", xhtml_doc(book["title"], cover_body), compress_type=zipfile.ZIP_DEFLATED)
        for fname, content in chapter_files:
            zf.writestr(f"OEBPS/{fname}", content, compress_type=zipfile.ZIP_DEFLATED)


def _escape_latex(text: str) -> str:
    rep = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    out = "".join(rep.get(ch, ch) for ch in text)
    out = out.replace("\n", r"\\ ")
    return out


def render_bilingual_latex(book: dict[str, Any], layout: str = "side") -> str:
    """生成可直接由 XeLaTeX 编译的出版级双语对照 LaTeX 源码（不依赖额外宏包）。"""
    title_tex = _escape_latex(book["title"])
    orig_tex = _escape_latex(book["original_title"])
    author_tex = _escape_latex(book["author"])
    trans_tex = _escape_latex(book["translator"])
    model_tex = _escape_latex(book.get("translation_model") or "")

    lines: list[str] = [
        r"\documentclass[10pt,a4paper,oneside]{ctexbook}",
        r"\usepackage[top=2.2cm,bottom=2.2cm,left=1.8cm,right=1.8cm]{geometry}",
        r"\usepackage{longtable}",
        r"\usepackage{array}",
        r"\usepackage{xcolor}",
        r"\usepackage{fancyhdr}",
        r"\usepackage[hidelinks]{hyperref}",
        r"\setCJKmainfont{SimSun}[AutoFakeBold=2.2]",
        r"\setCJKsansfont{SimHei}",
        r"\setmainfont{Georgia}",
        r"\definecolor{inkmuted}{HTML}{55524B}",
        r"\definecolor{rulegray}{HTML}{D8D3C8}",
        r"\definecolor{accentbrown}{HTML}{7A4B2A}",
        r"\pagestyle{fancy}",
        r"\fancyhf{}",
        f"\\fancyhead[L]{{\\footnotesize\\color{{inkmuted}}{title_tex} · 中英双语对照版}}",
        r"\fancyhead[R]{\footnotesize\color{inkmuted}\leftmark}",
        r"\fancyfoot[C]{\footnotesize\thepage}",
        r"\renewcommand{\headrulewidth}{0.4pt}",
        r"\setlength{\LTpre}{6pt}",
        r"\setlength{\LTpost}{10pt}",
        r"\renewcommand{\arraystretch}{1.35}",
        r"\begin{document}",
        r"\begin{titlepage}",
        r"\centering",
        r"\vspace*{4.5cm}",
        f"{{\\Huge\\bfseries {title_tex}\\par}}",
        r"\vspace{0.8cm}",
        f"{{\\Large\\itshape\\color{{inkmuted}} {orig_tex}\\par}}" if orig_tex else "",
        r"\vspace{1.2cm}",
        r"{\large 中英双语对照版\par}",
        r"\vspace{1.5cm}",
        f"{{\\normalsize {author_tex}\\par}}" if author_tex else "",
        f"{{\\normalsize 译者：{trans_tex}\\par}}" if trans_tex else "",
        f"{{\\normalsize\\color{{accentbrown}} 翻译模型：{model_tex}\\par}}" if model_tex else "",
        r"\vfill",
        f"{{\\small\\color{{inkmuted}} {book['chapter_count']} 章 · {book['paragraph_count']} 段 · {book['generated_at']}\\par}}",
        r"\end{titlepage}",
        r"\tableofcontents",
        r"\clearpage",
    ]

    for ch in book["chapters"]:
        ch_title = _escape_latex(ch["title"])
        lines.append(f"\\chapter*{{{ch_title}}}")
        lines.append(f"\\addcontentsline{{toc}}{{chapter}}{{{ch_title}}}")
        lines.append(f"\\markboth{{{ch_title}}}{{{ch_title}}}")

        if layout == "interleaved":
            for p in ch["paragraphs"]:
                if p["source"]:
                    lines.append(f"{{\\small\\color{{inkmuted}} {_escape_latex(p['source'])}}}\\par\\vspace{{2pt}}")
                if p["target"]:
                    tgt_esc = _escape_latex(p["target"])
                    tgt_esc = re.sub(r"〔((?:译注|原注)\d+)〕", r"\\textsuperscript{\\color{accentbrown}[\\1]}", tgt_esc)
                    lines.append(f"{tgt_esc}\\par\\vspace{{8pt}}")
        else:
            lines.append(r"\begin{longtable}{@{}p{0.465\textwidth}@{\hspace{0.03\textwidth}\color{rulegray}\vrule width 0.4pt\hspace{0.03\textwidth}}p{0.465\textwidth}@{}}")
            for p in ch["paragraphs"]:
                en_cell = f"{{\\small\\color{{inkmuted}}\\raggedright {_escape_latex(p['source'])}}}" if p["source"] else r"{\color{rulegray}—}"
                tgt_esc = _escape_latex(p["target"])
                tgt_esc = re.sub(r"〔((?:译注|原注)\d+)〕", r"\\textsuperscript{\\color{accentbrown}[\\1]}", tgt_esc)
                zh_cell = f"{{\\raggedright {tgt_esc}}}"
                lines.append(f"{en_cell} & {zh_cell} \\\\[4pt]")
            lines.append(r"\end{longtable}")

        if ch["notes"]:
            lines.append(r"\vspace{6pt}{\small\bfseries 本章注释}\par\vspace{4pt}")
            for n in ch["notes"]:
                lines.append(
                    f"{{\\footnotesize\\color{{inkmuted}}\\textbf{{[{_escape_latex(n['label'])}]}}\\,{_escape_latex(n['content_display'])}}}\\par\\vspace{{2pt}}"
                )
        lines.append(r"\clearpage")

    lines.append(r"\end{document}")
    return "\n".join(line for line in lines if line is not None) + "\n"


def compile_bilingual_pdf(project: Path, book: dict[str, Any], out_pdf: Path, layout: str = "side") -> dict[str, Any]:
    xelatex = shutil.which("xelatex")
    if not xelatex:
        raise RuntimeError("未找到 xelatex，无法编译双语对照 PDF")

    build_dir = project / "build" / "bilingual"
    build_dir.mkdir(parents=True, exist_ok=True)
    stem = out_pdf.stem
    tex_file = build_dir / f"{stem}.tex"
    tex_file.write_text(render_bilingual_latex(book, layout=layout), encoding="utf-8")

    # 运行两次 xelatex 以生成完整目录
    for _ in range(2):
        proc = subprocess.run(
            [xelatex, "-interaction=nonstopmode", "-halt-on-error", tex_file.name],
            cwd=str(build_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        if proc.returncode != 0:
            tail = "\n".join((proc.stdout or proc.stderr or "").splitlines()[-20:])
            raise RuntimeError(f"XeLaTeX 编译失败：\n{tail}")

    built_pdf = build_dir / f"{stem}.pdf"
    if not built_pdf.exists():
        raise RuntimeError("XeLaTeX 未生成目标 PDF 文件")
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(built_pdf, out_pdf)
    return {"bytes": out_pdf.stat().st_size}


def export_bilingual(
    project: Path,
    fmt: str = "html",
    unit: str | None = None,
    layout: str = "side",
    model: str = "",
) -> dict[str, Any]:
    """统一入口：将项目整书或单章导出为双语对照 HTML / EPUB / MD / PDF / all。"""
    fmt = (fmt or "html").strip().lower()
    if fmt == "all":
        targets = list(BILINGUAL_FORMATS)
    elif fmt in BILINGUAL_FORMATS:
        targets = [fmt]
    else:
        raise ValueError(f"不支持的双语导出格式：{fmt}（可选 html / epub / md / pdf / all）")

    layout = "interleaved" if (layout or "").strip().lower() == "interleaved" else "side"
    book = collect_bilingual_book(project, unit=unit or None, model_override=model)

    workspace_root = project.parent.parent if project.parent.name == "projects" else project
    out_dir = workspace_root / "deliverables" / book["slug"]
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"{unit}-bilingual" if unit else f"{book['slug']}-bilingual"

    results: list[dict[str, Any]] = []
    for target_fmt in targets:
        out_path = out_dir / f"{prefix}.{target_fmt}"
        try:
            if target_fmt == "html":
                out_path.write_text(render_bilingual_html(book, default_layout=layout), encoding="utf-8")
            elif target_fmt == "md":
                out_path.write_text(render_bilingual_markdown(book), encoding="utf-8")
            elif target_fmt == "epub":
                write_bilingual_epub(book, out_path)
            elif target_fmt == "pdf":
                compile_bilingual_pdf(project, book, out_path, layout=layout)
            results.append({
                "format": target_fmt,
                "ok": True,
                "output": str(out_path),
                "bytes": out_path.stat().st_size,
            })
        except Exception as exc:
            results.append({
                "format": target_fmt,
                "ok": False,
                "output": str(out_path),
                "error": str(exc),
            })

    return {
        "ok": all(r["ok"] for r in results),
        "project": book["slug"],
        "unit": unit or "",
        "layout": layout,
        "translation_model": book.get("translation_model", ""),
        "chapters": book["chapter_count"],
        "paragraphs": book["paragraph_count"],
        "notes": book["note_count"],
        "results": results,
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="双语对照出版级导出（HTML / EPUB / MD / PDF）")
    parser.add_argument("--project", required=True, help="项目目录路径")
    parser.add_argument("--format", default="html", choices=[*BILINGUAL_FORMATS, "all"], help="导出格式")
    parser.add_argument("--unit", default="", help="仅导出单个章节（留空为整书）")
    parser.add_argument("--layout", default="side", choices=["side", "interleaved"], help="版式：side（左右双栏）/ interleaved（上下逐段）")
    parser.add_argument("--model", default="", help="标注翻译所用模型型号（留空自动读取 project.json 或 llm_config.json）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()

    res = export_bilingual(
        Path(args.project).expanduser().resolve(),
        fmt=args.format,
        unit=args.unit or None,
        layout=args.layout,
        model=args.model,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        for r in res["results"]:
            if r["ok"]:
                print(f"[OK] {r['format']:4s} -> {r['output']} ({r['bytes']} bytes)")
            else:
                print(f"[FAIL] {r['format']:4s} -> {r.get('error')}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
