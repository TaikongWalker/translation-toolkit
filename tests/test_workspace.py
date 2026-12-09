#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工作区结构、LaTeX 模板语法、看板安全与编辑往返回归测试。

运行：
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = ROOT / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import _common  # noqa: E402
import align  # noqa: E402
import check_structure  # noqa: E402
import compare_service  # noqa: E402
import dashboard_server  # noqa: E402
import export as export_mod  # noqa: E402
import llm_service  # noqa: E402


def strip_tex_comments(text: str) -> str:
    out = []
    for line in text.splitlines():
        i = 0
        while i < len(line):
            if line[i] == "%" and (i == 0 or line[i - 1] != "\\"):
                break
            i += 1
        out.append(line[:i])
    return "\n".join(out)


def count_following_groups(text: str, pos: int, max_groups: int = 3) -> int:
    """从 pos 起跳过空白，统计连续的 {...} 参数组个数。"""
    count = 0
    n = len(text)
    i = pos
    while count < max_groups:
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n or text[i] != "{":
            break
        depth = 0
        while i < n:
            if text[i] == "{" and (i == 0 or text[i - 1] != "\\"):
                depth += 1
            elif text[i] == "}" and (i == 0 or text[i - 1] != "\\"):
                depth -= 1
                if depth == 0:
                    i += 1
                    count += 1
                    break
            i += 1
        else:
            break
    return count


class WorkspaceStructureTests(unittest.TestCase):
    def test_no_legacy_duplicate_dirs(self) -> None:
        self.assertTrue((ROOT / "templates" / "project").is_dir())
        self.assertFalse((ROOT / "_template").exists(), "_template 应合并进 templates/project")
        self.assertFalse((ROOT / "成品").exists(), "成品/ 应统一归入 deliverables/")

    def test_all_projects_pass_check_structure(self) -> None:
        projects_dir = ROOT / "projects"
        for proj in sorted(p for p in projects_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
            with self.subTest(project=proj.name):
                issues = check_structure.check_project(proj)
                self.assertEqual(issues, [])

    def test_powershell_scripts_have_utf8_bom(self) -> None:
        ps1_files = list((ROOT / "scripts").glob("*.ps1")) + list((ROOT / "launcher").glob("*.ps1"))
        self.assertGreaterEqual(len(ps1_files), 3)
        for path in ps1_files:
            with self.subTest(script=path.as_posix()):
                self.assertTrue(
                    path.read_bytes().startswith(b"\xef\xbb\xbf"),
                    f"{path} 必须使用 UTF-8 with BOM（兼容 Windows PowerShell 5.1）",
                )

    def test_iffileexists_always_has_three_arguments(self) -> None:
        targets = (
            list((ROOT / "templates" / "project").rglob("*.tex"))
            + list((ROOT / "projects").rglob("main.tex"))
            + list((ROOT / "projects").rglob("backmatter/*.tex"))
        )
        plugin_tpl = ROOT / "plugins" / "dsh-babel-notes" / "template"
        if plugin_tpl.is_dir():
            targets += list(plugin_tpl.rglob("*.tex"))

        pattern = re.compile(r"\\IfFileExists\b")
        for tex in targets:
            cleaned = strip_tex_comments(_common.read_text(tex))
            for m in pattern.finditer(cleaned):
                arity = count_following_groups(cleaned, m.end(), 3)
                self.assertEqual(
                    arity,
                    3,
                    f"{tex.relative_to(ROOT)} 中 \\IfFileExists 只有 {arity} 个花括号参数（必须为 3 个）",
                )

    def test_plugin_scripts_remain_in_sync(self) -> None:
        plugin_scripts = ROOT / "plugins" / "dsh-babel-notes" / "scripts"
        if not plugin_scripts.is_dir():
            self.skipTest("未安装本地插件子仓库")
        for name in ("check.py", "prepare.py", "term_candidates.py"):
            with self.subTest(script=name):
                a = _common.read_text(SCRIPT_DIR / name, normalize_newlines=True)
                b = _common.read_text(plugin_scripts / name, normalize_newlines=True)
                self.assertEqual(a, b, f"plugins/dsh-babel-notes/scripts/{name} 与 scripts/{name} 不一致")


class DashboardSecurityAndEditTests(unittest.TestCase):
    def test_resolve_project_blocks_traversal_and_dot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "projects" / "valid-book").mkdir(parents=True)

            resolved = dashboard_server.resolve_project(ws, "valid-book")
            self.assertEqual(resolved, (ws / "projects" / "valid-book").resolve())

            for bad in ("", ".", "..", "../projects", "a/b", "a\\b", ".hidden"):
                with self.subTest(slug=bad):
                    with self.assertRaises(ValueError):
                        dashboard_server.resolve_project(ws, bad)

            with self.assertRaises(FileNotFoundError):
                dashboard_server.resolve_project(ws, "missing-book")

    def test_same_origin_csrf_guard(self) -> None:
        def check(headers: dict[str, str]) -> bool:
            dummy = object.__new__(dashboard_server.DashboardHandler)
            dummy.headers = headers  # type: ignore[assignment]
            return dummy.is_same_origin()

        self.assertTrue(check({"Host": "127.0.0.1:8787", "Origin": "http://127.0.0.1:8787"}))
        self.assertTrue(check({"Host": "localhost:8787"}))
        self.assertFalse(check({"Host": "127.0.0.1:8787", "Origin": "https://evil.example"}))
        self.assertFalse(check({"Host": "127.0.0.1:8787", "Origin": "null"}))
        self.assertFalse(check({"Host": "127.0.0.1:8787", "Sec-Fetch-Site": "cross-site"}))
        self.assertFalse(check({"Host": "rebind.evil.example:8787"}))

    def test_alignment_and_save_paragraph_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "demo"
            (proj / "source").mkdir(parents=True)
            (proj / "chapters").mkdir(parents=True)
            (proj / "source" / "ch01.md").write_text(
                "# Chapter 1\n\nFirst paragraph here.\n\nSecond paragraph here.\n",
                encoding="utf-8",
            )
            (proj / "chapters" / "ch01.tex").write_text(
                "\\chapter{第一章}\n\n第一段译文。\n\n第二段旧译文。\n",
                encoding="utf-8",
            )

            data = align.build_unit(proj, "ch01")
            self.assertTrue(data["aligned"])
            self.assertEqual(len(data["paragraphs"]), 2)

            res = dashboard_server.save_paragraph(proj, "ch01", "p0002", "第二段新译文\\zhu{顺畅}。")
            self.assertTrue(res["ok"])
            saved = (proj / "chapters" / "ch01.tex").read_text(encoding="utf-8")
            self.assertIn("\\chapter{第一章}", saved)
            self.assertIn("第一段译文。", saved)
            self.assertIn("第二段新译文\\zhu{顺畅}。", saved)
            self.assertTrue((proj / "notes" / "archive" / "ch01-pre-compare.tex").exists())

            with self.assertRaises(ValueError):
                dashboard_server.save_paragraph(proj, "ch01", "p0002", "未闭合花括号 {")
            with self.assertRaises(ValueError):
                dashboard_server.save_paragraph(proj, "ch01", "p0002", "段内空行\n\n不允许")

    def test_note_insert_update_delete_and_lookup_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "novel"
            (proj / "source").mkdir(parents=True)
            (proj / "chapters").mkdir(parents=True)
            (proj / "glossary").mkdir(parents=True)
            (proj / "notes").mkdir(parents=True)

            (proj / "glossary" / "terms.csv").write_text(
                "source,target,category,status,notes,forbidden,first_seen\n"
                "Durocher,杜罗彻,人名,final,巨人队经理,杜洛埃,ch01\n",
                encoding="utf-8",
            )
            (proj / "notes" / "progress.csv").write_text(
                "unit,file,status,zh_chars,todo,updated,notes\n"
                "ch01,chapters/ch01.tex,初译,10,0,2026-12-01,\n",
                encoding="utf-8",
            )
            (proj / "source" / "ch01.md").write_text(
                "# Chapter 1\n\nLook at Durocher on the dugout steps. He says nothing.\n\n"
                "Extra split paragraph in source.\n",
                encoding="utf-8",
            )
            target_tex = proj / "chapters" / "ch01.tex"
            target_tex.write_text(
                "% 源文件：source/ch01.md\n\\chapter{第一章}\n\n"
                "看杜罗彻站在休息区台阶上。他一言不发。\n",
                encoding="utf-8",
            )

            # 1. 段数不等（源 2 段 vs 译 1 段）仍能通过动态规划容错对齐打开
            enriched = compare_service.build_enriched_alignment(proj, "ch01")
            self.assertEqual(enriched["align_mode"], "approx")
            self.assertEqual(len(enriched["paragraphs"]), 1)
            p1 = enriched["paragraphs"][0]
            self.assertEqual(len(p1["terms"]), 1)
            self.assertEqual(p1["terms"][0]["target"], "杜罗彻")

            # 2. 划词查询 Durocher 能返回术语表匹配与平行例句
            lookup = compare_service.lookup_selection(proj, "Durocher", current_unit="ch01")
            self.assertEqual(lookup["primary_target"], "杜罗彻")
            self.assertGreaterEqual(len(lookup["concordance"]), 1)

            # 3. 按锚点词“杜罗彻”插入译注 -> 自动生成行内 note token 且更新 progress.csv
            ins = compare_service.mutate_paragraph_note(
                proj, "ch01", target_tex, "p0001",
                action="insert", content="利奥·杜罗彻，绰号唇王。", anchor="杜罗彻",
            )
            self.assertTrue(ins["ok"])
            self.assertIn("杜罗彻\\zhu{利奥·杜罗彻，绰号唇王。}", target_tex.read_text(encoding="utf-8"))
            self.assertEqual(len(ins["paragraph"]["notes"]), 1)
            self.assertEqual(ins["paragraph"]["notes"][0]["label"], "译注1")
            # 检查句级 token 中包含 note 徽章且不泄露裸 \zhu
            flat_tokens = [t for sent in ins["paragraph"]["target_sentences_tokens"] for t in sent]
            self.assertTrue(any(t["type"] == "note" and t["label"] == "译注1" for t in flat_tokens))
            self.assertNotIn("\\zhu", ins["paragraph"]["target_display"])

            # 4. 修改与删除该条译注
            upd = compare_service.mutate_paragraph_note(
                proj, "ch01", target_tex, "p0001",
                action="update", note_index=0, content="修订后的译注文本。",
            )
            self.assertIn("\\zhu{修订后的译注文本。}", target_tex.read_text(encoding="utf-8"))
            self.assertEqual(upd["paragraph"]["notes"][0]["content"], "修订后的译注文本。")

            rem = compare_service.mutate_paragraph_note(
                proj, "ch01", target_tex, "p0001",
                action="delete", note_index=0,
            )
            self.assertNotIn("\\zhu", target_tex.read_text(encoding="utf-8"))
            self.assertEqual(len(rem["paragraph"]["notes"]), 0)

            # 5. 顺手登记新术语
            t_res = compare_service.upsert_glossary_term(
                proj, source="dugout", target="球员休息区", category="术语", status="final", first_seen="ch01"
            )
            self.assertTrue(t_res["ok"])
            lookup2 = compare_service.lookup_selection(proj, "dugout", current_unit="ch01")
            self.assertEqual(lookup2["primary_target"], "球员休息区")

    def test_live_http_editor_qa_status_and_csrf(self) -> None:
        import json
        import threading
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            proj = ws / "projects" / "demo-book"
            (proj / "source").mkdir(parents=True)
            (proj / "chapters").mkdir(parents=True)
            (proj / "glossary").mkdir(parents=True)
            (proj / "notes").mkdir(parents=True)
            (proj / "project.json").write_text('{"slug":"demo-book","title":"测试书"}', encoding="utf-8")
            (proj / "glossary" / "terms.csv").write_text(
                "source,target,category,status,notes,forbidden,first_seen\n"
                "Durocher,杜罗彻,人名,final,巨人队经理,杜洛埃,ch01\n",
                encoding="utf-8",
            )
            (proj / "notes" / "progress.csv").write_text(
                "unit,file,status,zh_chars,todo,updated,notes\n"
                "ch01,chapters/ch01.tex,初译,20,0,2026-12-01,\n",
                encoding="utf-8",
            )
            (proj / "source" / "ch01.md").write_text("# 1\n\nHoly shit, Durocher said.\n", encoding="utf-8")
            (proj / "chapters" / "ch01.tex").write_text(
                "\\chapter{第一章}\n\n“神圣的狗屎，”杜洛埃说。\n", encoding="utf-8"
            )

            class LocalHandler(dashboard_server.DashboardHandler):
                workspace = ws

            server = ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. GET /api/alignment 检测出 A2 + A13
                with urllib.request.urlopen(f"{base}/api/alignment?project=demo-book&unit=ch01") as resp:
                    al = json.loads(resp.read().decode("utf-8"))
                codes = {x["code"] for x in al["paragraphs"][0]["issues"]}
                self.assertIn("A2", codes)
                self.assertIn("A13", codes)
                self.assertEqual(al["unit_status"], "初译")

                # 2. POST /api/paragraph 修复后质检清零且出现 modified 快照
                req = urllib.request.Request(
                    f"{base}/api/paragraph",
                    data=json.dumps({
                        "project": "demo-book", "unit": "ch01", "id": "p0001",
                        "target": "“我操，”杜罗彻说。",
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": base},
                    method="POST",
                )
                with urllib.request.urlopen(req) as resp:
                    saved = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(saved["paragraph"]["issues"], [])
                self.assertTrue(saved["paragraph"]["modified"])
                self.assertIn("神圣的狗屎", saved["paragraph"]["original_target"])

                # 3. POST /api/unit-status 更新进度表状态
                req_st = urllib.request.Request(
                    f"{base}/api/unit-status",
                    data=json.dumps({"project": "demo-book", "unit": "ch01", "status": "已润色"}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": base},
                    method="POST",
                )
                with urllib.request.urlopen(req_st) as resp:
                    st_res = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(st_res["status"], "已润色")
                self.assertEqual(compare_service.read_unit_status(proj, "ch01"), "已润色")

                # 4. 跨站 Origin 必须被 403 拒绝
                bad_req = urllib.request.Request(
                    f"{base}/api/unit-status",
                    data=json.dumps({"project": "demo-book", "unit": "ch01", "status": "终检完成"}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(bad_req)
                self.assertEqual(ctx.exception.code, 403)
            finally:
                server.shutdown()
                server.server_close()

    def test_llm_config_masking_and_selection_translate(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            pub = llm_service.save_llm_config(ws, {
                "base_url": "https://api.deepseek.com/v1/",
                "model": "deepseek-chat",
                "api_key": "sk-secret-1234567890",
                "auto_translate": True,
            })
            self.assertTrue(pub["ready"])
            self.assertTrue(pub["has_key"])
            self.assertNotIn("api_key", pub)
            self.assertEqual(pub["key_hint"], "sk-s…7890")
            self.assertEqual(pub["base_url"], "https://api.deepseek.com/v1")

            # 留空 api_key 更新模型名时应保留原有密钥
            pub2 = llm_service.save_llm_config(ws, {
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-reasoner",
                "api_key": "",
            })
            self.assertTrue(pub2["has_key"])
            self.assertEqual(pub2["model"], "deepseek-reasoner")

            # 解析围栏 JSON 与纯文本降级
            fenced = '```json\n{"translation":"我操","counterpart_in_target":"我操","meaning":"美式强烈粗口感叹","alternatives":["我靠","妈呀"],"note_draft":"此处为美式棒球场常见粗口。"}\n```'
            with mock.patch.object(llm_service, "call_chat_completion", return_value=fenced):
                res = llm_service.translate_selection(
                    ws,
                    selection="Holy shit",
                    side="src",
                    source_context="Holy shit, he said.",
                    target_context="“我操，”他说。",
                    book_title="地下世界",
                )
            self.assertEqual(res["translation"], "我操")
            self.assertEqual(res["counterpart_in_target"], "我操")
            self.assertEqual(res["alternatives"], ["我靠", "妈呀"])
            self.assertIn("粗口", res["note_draft"])

            # 清除密钥
            pub3 = llm_service.save_llm_config(ws, {
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "clear_key": True,
            })
            self.assertFalse(pub3["has_key"] and pub3["key_source"] == "file")

    def test_polish_sentence_replace_and_split_merge(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            proj = ws / "projects" / "demo"
            (proj / "source").mkdir(parents=True)
            (proj / "chapters").mkdir(parents=True)
            llm_service.save_llm_config(ws, {
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "qwen2.5:7b",
                "api_key": "",
            })
            (proj / "source" / "ch01.md").write_text("# 1\n\nFirst sentence. Second sentence.\n", encoding="utf-8")
            tex = proj / "chapters" / "ch01.tex"
            tex.write_text("\\chapter{第一章}\n\n第一句原文。第二句生硬译文\\zhu{保留译注}。\n", encoding="utf-8")

            # 1. AI 单句润色 + 精准替换单句
            reply = '{"polished":"第二句自然译文\\\\zhu{保留译注}。","reason":"去掉翻译腔并保留译注"}'
            with mock.patch.object(llm_service, "call_chat_completion", return_value=reply):
                p_res = llm_service.polish_text(
                    ws,
                    source_text="Second sentence.",
                    target_text="第二句生硬译文\\zhu{保留译注}。",
                    scope="sentence",
                    style="colloquial",
                    previous_draft="旧候选。",
                )
            self.assertEqual(p_res["polished"], "第二句自然译文\\zhu{保留译注}。")

            rep = compare_service.replace_sentence_in_paragraph(
                proj, "ch01", tex, "p0001", sentence_index=1, new_sentence=p_res["polished"]
            )
            self.assertTrue(rep["ok"])
            self.assertIn("第一句原文。第二句自然译文\\zhu{保留译注}。", tex.read_text(encoding="utf-8"))

            # 2. 按空行拆段 -> 2 段，再合段回 1 段
            sp = compare_service.save_paragraph_tex(
                proj, "ch01", tex, "p0001", "第一句原文。\n\n第二句自然译文\\zhu{保留译注}。", allow_split=True
            )
            self.assertEqual(sp["split_count"], 2)
            self.assertEqual(sp["stats"]["target_paragraphs"], 2)

            mg = compare_service.merge_with_next_paragraph(proj, "ch01", tex, "p0001")
            self.assertEqual(mg["stats"]["target_paragraphs"], 1)

    def test_content_anchor_alignment_duplicate_spans_and_manual_override(self) -> None:
        # 1. 内容锚点 + 1-to-k 拆段对齐：1 段多对白拆为 3 段译文时，前后单句保持精确对齐
        src = [
            '"What does he know?"',
            '"Quite a lot, it turns out." "Why did he hide it?" she whispered. "He is bored with us."',
            '"I guess he had it in him all along."',
        ]
        tgt = [
            "“他知道什么？”",
            "“结果证明，他知道的还不少。”",
            "“他为什么瞒着我们？”她低声说。",
            "“他多半是烦我们了。”",
            "“我猜他肚子里一直有这些东西。”",
        ]
        groups = align.align_source_to_target(src, tgt)
        self.assertEqual(groups[0], [0])
        self.assertEqual(groups[1], [1])
        self.assertEqual(groups[4], [2])

        # 2. 加权句级对齐：1 个长英文句拆成 2 个中文句 + 1 个短英文句对应第 3 个中文句
        s_sents = [
            "In 1951 Marvin drove all the way across the misty bridge to reach the old baseball stadium near the river.",
            "He stopped.",
        ]
        t_sents = [
            "1951年，马文一路驱车穿过雾气弥漫的大桥。",
            "他赶到了河畔那座古老的棒球场。",
            "他停了下来。",
        ]
        s_map = align.align_sentences(s_sents, t_sents, [("marvin", "马文")])
        self.assertEqual(s_map, [[0, 0], [1, 0], [2, 1]])

        # 3. 段落内重复短句与重复词：单句替换和插注不得误伤第 1 处
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "source").mkdir()
            (proj / "chapters").mkdir()
            (proj / "source" / "ch01.md").write_text("# 1\n\nAlpha one.\n\nBeta two.\n", encoding="utf-8")
            tex = proj / "chapters" / "ch01.tex"
            tex.write_text(
                "\\chapter{第一章}\n\n"
                "真的吗？他问。真的吗？\n\n"
                "第二段正文。\n",
                encoding="utf-8",
            )
            # 替换第 3 句（index=2）的“真的吗？”，第 1 句必须保持不变
            rep = compare_service.replace_sentence_in_paragraph(
                proj, "ch01", tex, "p0001", sentence_index=2, new_sentence="当真如此？"
            )
            self.assertTrue(rep["ok"])
            self.assertIn("真的吗？他问。当真如此？", tex.read_text(encoding="utf-8"))

            # 同一词在两句都出现时，指定 sentence_index=1 应插在第 2 句的词后
            tex.write_text("\\chapter{第一章}\n\n棒球很重要。他又买了棒球。\n\n第二段。\n", encoding="utf-8")
            ins_at = compare_service.find_insert_offset_in_para("棒球很重要。他又买了棒球。", anchor="棒球", sentence_index=1)
            self.assertEqual("棒球很重要。他又买了棒球。"[:ins_at], "棒球很重要。他又买了棒球")

            # 4. 手动微调对齐持久化与重置
            adj1 = compare_service.adjust_alignment_override(proj, "ch01", "p0001", "move_down")
            self.assertTrue(adj1["ok"])
            self.assertEqual(adj1["alignment"]["align_mode"], "manual")
            self.assertTrue(adj1["alignment"]["has_override"])
            self.assertEqual(adj1["alignment"]["paragraphs"][0]["source_indices"], [])
            self.assertEqual(adj1["alignment"]["paragraphs"][1]["source_indices"], [1, 2])

            adj2 = compare_service.adjust_alignment_override(proj, "ch01", "p0002", "move_up")
            self.assertEqual(adj2["alignment"]["paragraphs"][0]["source_indices"], [1])
            self.assertEqual(adj2["alignment"]["paragraphs"][1]["source_indices"], [2])

            rst = compare_service.adjust_alignment_override(proj, "ch01", "", "reset")
            self.assertFalse(rst["alignment"]["has_override"])
            self.assertEqual(rst["alignment"]["align_mode"], "exact")

    def test_glossary_crud_and_safe_global_replace(self) -> None:
        import glossary_service

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "projects" / "demo"
            (proj / "chapters").mkdir(parents=True)
            (proj / "glossary").mkdir(parents=True)
            ch1 = proj / "chapters" / "ch01.tex"
            ch1.write_text(
                "% 注释中的 山上学院 不应被替换\n"
                "\\chapter{第一章}\n\n"
                "他在山上学院教书，也在山丘学院开会\\zhu{注：山上学院旧称}。\n"
                "这里提到美国环境和美国环境系。\n",
                encoding="utf-8",
            )
            ch2 = proj / "chapters" / "ch02.tex"
            ch2.write_text("\\chapter{第二章}\n\n山上学院的钟声响了。\n", encoding="utf-8")

            # 1. 新增术语 + 禁用变体残留扫描
            add_res = glossary_service.save_glossary_term(proj, {
                "source": "College-on-the-Hill",
                "target": "山丘学院",
                "category": "机构",
                "status": "final",
                "forbidden": "山上学院",
                "notes": "主场景",
            })
            self.assertTrue(add_res["ok"])
            listed = glossary_service.list_glossary(proj, include_usage=True)
            self.assertEqual(listed["stats"]["total"], 1)
            self.assertEqual(listed["stats"]["with_forbidden_hits"], 1)
            self.assertEqual(listed["terms"][0]["forbidden_hit_total"], 3)

            # 2. 不包含注释时的安全预览：跳过 % 行注释和 \zhu{} 内部
            prev_no_notes = glossary_service.preview_global_replace(
                proj, "山上学院", "山丘学院", include_notes=False
            )
            self.assertEqual(prev_no_notes["total_matches"], 2)
            self.assertEqual(prev_no_notes["affected_units"], 2)

            # 3. 防止重叠重复替换：美国环境 -> 美国环境系，不把已有的“美国环境系”变成“美国环境系系”
            ov = glossary_service.apply_global_replace(proj, "美国环境", "美国环境系", units=["ch01"])
            self.assertEqual(ov["replaced_count"], 1)
            self.assertIn("这里提到美国环境系和美国环境系。", ch1.read_text(encoding="utf-8"))

            # 4. 执行全书替换 + 自动备份 + 同步更新术语表并加入禁用变体
            ap = glossary_service.apply_global_replace(
                proj,
                find_text="山丘学院",
                replace_text="高丘学院",
                include_notes=True,
                update_term_index=0,
                add_old_to_forbidden=True,
            )
            self.assertEqual(ap["replaced_count"], 1)
            self.assertTrue(ap["term_updated"])
            self.assertTrue(ap["backup_dir"])
            self.assertTrue((proj / ap["backup_dir"] / "ch01.tex").exists())
            # % 注释行保持原样
            self.assertTrue(ch1.read_text(encoding="utf-8").startswith("% 注释中的 山上学院 不应被替换\n"))

            listed2 = glossary_service.list_glossary(proj, include_usage=True)
            self.assertEqual(listed2["terms"][0]["target"], "高丘学院")
            self.assertIn("山丘学院", listed2["terms"][0]["forbidden"])

            # 5. 删除词条
            del_res = glossary_service.delete_glossary_term(proj, 0)
            self.assertTrue(del_res["ok"])
            self.assertEqual(del_res["remaining"], 0)

    def test_batch_qa_scan_and_safe_autofix(self) -> None:
        import qa_service

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "projects" / "demo"
            (proj / "chapters").mkdir(parents=True)
            (proj / "glossary").mkdir(parents=True)
            ch1 = proj / "chapters" / "ch01.tex"
            ch1.write_text(
                "% 注释里半角,标点...和--都不应改动\n"
                "\\chapter{第一章}\n\n"
                "第一段正常中文，毫无问题。\n\n"
                "他说,这事儿太离谱了...真的--而且\\term{噪声}{noise, test}要保留。\n",
                encoding="utf-8",
            )

            scan1 = qa_service.scan_project_qa(proj)
            self.assertTrue(scan1["ok"])
            self.assertEqual(scan1["stats"]["affected_units"], 1)
            self.assertEqual(scan1["stats"]["affected_paragraphs"], 1)
            self.assertGreaterEqual(scan1["stats"]["auto_fixable"], 2)
            # 精确落到 p0002
            pids = {item["paragraph_id"] for item in scan1["units"][0]["items"]}
            self.assertEqual(pids, {"p0002"})

            fix = qa_service.autofix_project_qa(proj, codes=["A4", "A6"])
            self.assertTrue(fix["ok"])
            self.assertGreaterEqual(fix["fixed_count"], 3)
            self.assertTrue((proj / fix["backup_dir"] / "ch01.tex").exists())

            after = ch1.read_text(encoding="utf-8")
            self.assertIn("% 注释里半角,标点...和--都不应改动\n", after)
            self.assertIn("他说，这事儿太离谱了……真的——而且\\term{噪声}{noise, test}要保留。", after)

            scan2 = qa_service.scan_project_qa(proj)
            self.assertEqual(scan2["stats"]["auto_fixable"], 0)

    def test_no_quote_or_vspace_leak_and_pagebroken_realign(self) -> None:
        raw_tex = (
            "\\begin{quote}\n"
            "\\vspace{0.4em}\n"
            "“一个可能自由的世界的幽灵。”\n"
            "\\end{quote}"
        )
        plain = compare_service.clean_tex_plain(raw_tex)
        self.assertNotIn("quote", plain)
        self.assertNotIn("0.4em", plain)
        self.assertIn("一个可能自由的世界的幽灵", plain)

        notes, _, _ = compare_service.extract_paragraph_notes(raw_tex)
        _, tok_plain, _ = compare_service.tokenize_target_sentence(raw_tex, notes, 0)
        self.assertNotIn("quote", tok_plain)
        self.assertNotIn("0.4em", tok_plain)

        cq_tex = "\\begin{chapterquote}{——德勒兹}\n模仿是个糟糕的概念。\n\\end{chapterquote}"
        cq_plain = compare_service.clean_tex_plain(cq_tex)
        self.assertNotIn("chapterquote", cq_plain)
        self.assertIn("——德勒兹", cq_plain)
        self.assertIn("模仿是个糟糕的概念", cq_plain)

        # PDF 跨页切块源文应自动检测并拼接按句重组
        broken_src = [
            "First sentence here. Second sentence starts and continues in",
            "the next page cleanly. Third sentence ends here.",
        ]
        tgt = ["第一句。", "第二句在下一页继续。", "第三句结束。", "第四段。"]
        self.assertTrue(align.is_pagebroken_or_unsplit_source(broken_src, tgt))
        stitched = align.stitch_source_to_sentences(broken_src)
        self.assertEqual(len(stitched), 3)

    def test_bilingual_export_html_md_epub_and_latex(self) -> None:
        import xml.etree.ElementTree as ET
        import zipfile
        import bilingual_export

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            proj = ws / "projects" / "demo"
            (proj / "source").mkdir(parents=True)
            (proj / "chapters").mkdir(parents=True)
            (proj / "project.json").write_text(
                '{"slug":"demo","title":"测试书","original_title":"Test Book","author":"Author","translator":"译者"}\n',
                encoding="utf-8",
            )
            (proj / "source" / "ch01.md").write_text("# Chapter 1\n\nHello world.\n\nSecond paragraph.\n", encoding="utf-8")
            (proj / "chapters" / "ch01.tex").write_text(
                "\\chapter{第一章}\n\n"
                "\\begin{quote}\n你好世界\\zhu{第一条译注}。\n\\end{quote}\n\n"
                "第二段正文\\footnote{原注内容}。\n",
                encoding="utf-8",
            )

            for fmt in ("html", "md", "epub"):
                res = bilingual_export.export_bilingual(proj, fmt=fmt, layout="side", model="Gemini 4 Hydrogen")
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["translation_model"], "Gemini 4 Hydrogen")
                out_path = Path(res["results"][0]["output"])
                self.assertTrue(out_path.exists())
                if fmt == "html":
                    content = out_path.read_text(encoding="utf-8")
                    self.assertIn("Hello world.", content)
                    self.assertIn("你好世界", content)
                    self.assertIn("第一条译注", content)
                    self.assertIn("Gemini 4 Hydrogen", content)
                    self.assertNotIn("\\begin{quote}", content)
                elif fmt == "md":
                    content = out_path.read_text(encoding="utf-8")
                    self.assertIn("> Hello world.", content)
                    self.assertIn("**译注1**", content)
                    self.assertIn("翻译模型：Gemini 4 Hydrogen", content)
                elif fmt == "epub":
                    with zipfile.ZipFile(out_path, "r") as zf:
                        names = zf.namelist()
                        self.assertEqual(names[0], "mimetype")
                        self.assertIn("META-INF/container.xml", names)
                        self.assertIn("OEBPS/content.opf", names)
                        self.assertIn("OEBPS/nav.xhtml", names)
                        self.assertIn("OEBPS/ch001.xhtml", names)
                        self.assertIn("Gemini 4 Hydrogen", zf.read("OEBPS/title.xhtml").decode("utf-8"))
                        # 验证所有 XML/XHTML 良构
                        for xml_name in ("META-INF/container.xml", "OEBPS/content.opf", "OEBPS/nav.xhtml", "OEBPS/ch001.xhtml"):
                            ET.fromstring(zf.read(xml_name))

            book = bilingual_export.collect_bilingual_book(proj, model_override="Gemini 4 Hydrogen")
            tex_src = bilingual_export.render_bilingual_latex(book, layout="side")
            self.assertIn("\\begin{longtable}", tex_src)
            self.assertIn("Hello world.", tex_src)
            self.assertIn("你好世界", tex_src)
            self.assertIn("翻译模型：Gemini 4 Hydrogen", tex_src)


class ExportAndCliIsolationTests(unittest.TestCase):
    def test_export_convert_fragment(self) -> None:
        raw = "正文\\term{述行性}{performativity}与注释\\zhu{译注内容}。% 尾注注释\n"
        out = export_mod.convert_fragment(raw, {}, {"booktitle": "测试书"})
        self.assertIn("述行性（\\textit{performativity}）", out)
        self.assertIn("\\footnote{译者注：译注内容}", out)
        self.assertNotIn("尾注注释", out)

    def test_check_a13_detects_literal_slang(self) -> None:
        import check as check_mod
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "chapters").mkdir()
            tex = proj / "chapters" / "ch01.tex"
            tex.write_text("他说：“神圣的狗屎，看在上帝的份上，亲我屁股吧。”\n", encoding="utf-8")
            checker = check_mod.Checker(proj, summary=True, max_details=0)
            checker.check_chapter("ch01", None, tex, [])
            self.assertEqual(checker.counts.get("A13"), 3)

    def test_obsidian_csv_parser_with_bom_and_quotes(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("本机未安装 Node.js")
        js_path = ROOT / "obsidian" / "main.js"
        src = js_path.read_text(encoding="utf-8")
        end_idx = src.index("function el(")
        snippet = (
            src[src.index("function parseCSVRows("):end_idx]
            + "\nconst rows = parseCSV('\\uFEFFsource,target,notes\\n\"alpha, beta\",\"甲，乙\",\"含 \"\"引号\"\" 与,逗号\"\\n');"
            + "\nconsole.log(JSON.stringify(rows));"
        )
        proc = subprocess.run([node, "-e", snippet], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        import json
        parsed = json.loads(proc.stdout.strip())
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["source"], "alpha, beta")
        self.assertEqual(parsed[0]["target"], "甲，乙")
        self.assertEqual(parsed[0]["notes"], '含 "引号" 与,逗号')

    def test_frontend_js_syntax(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("本机未安装 Node.js")
        for js_name in ("app.js", "compare.js", "glossary.js", "qa.js", "../obsidian/main.js"):
            js_file = (ROOT / "dashboard" / js_name).resolve()
            proc = subprocess.run([node, "--check", str(js_file)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"{js_file.name} 语法错误: {proc.stderr}")

    def test_isolated_python_mode_works(self) -> None:
        for cmd in (
            [sys.executable, "-I", str(SCRIPT_DIR / "check_structure.py")],
            [sys.executable, "-I", str(SCRIPT_DIR / "progress.py"), "--all"],
        ):
            proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)


if __name__ == "__main__":
    unittest.main()
