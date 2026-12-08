#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""大模型 API 划词直译与译注草稿服务（仅依赖 Python 标准库）。

支持任意 OpenAI Chat Completions 兼容接口（DeepSeek / OpenAI / OpenRouter /
Kimi / 通义千问 / 本地 Ollama 等）。配置保存在工作区 `dashboard/llm_config.json`
（已被 .gitignore 排除，不入库），也支持通过环境变量提供。
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

PRESETS = [
    {
        "id": "gemini-4-hydrogen",
        "label": "Gemini 4 Hydrogen",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-4-hydrogen",
    },
    {
        "id": "gemini-4-carbon",
        "label": "Gemini 4 Carbon",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-4-carbon",
    },
    {
        "id": "gemini-pro",
        "label": "Gemini 2.5 Pro",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-pro",
    },
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    {
        "id": "openrouter",
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "google/gemini-4-hydrogen",
    },
    {
        "id": "ollama",
        "label": "本地 Ollama",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
    },
]

SYSTEM_PROMPT = """你是一位精通英汉文学与学术翻译的资深译者助手。用户正在双栏对照编辑器中阅读/润色译稿，并划选了一个词或短语。
请结合给定的当前段落上下文，给出地道、灵动、符合中文阅读习惯的直译与释义：
- 粗话、感叹词、俚语与英语成语严禁字面硬译或老式译制腔（如 holy shit 应译“我操”而非“神圣的狗屎”）；
- 若术语表已提供定名，必须优先尊重术语表定名；
- 只输出一个合法 JSON 对象，不要附加多余解释，字段如下：
{
  "translation": "最贴合本句语境的中文直译/对应译法（简短精炼）",
  "counterpart_in_target": "在所给当前译文段中已与之对应的词（原样摘自译文段；若译文里未出现则留空字符串）",
  "meaning": "结合本句语境的简明释义、语气或文化背景说明（1-2句，不超过70字）",
  "alternatives": ["备选译法1", "备选译法2"],
  "note_draft": "适合直接放进 \\zhu{} 的译者注草稿（客观简明，不超过45字，不含“译者注：”前缀）"
}"""


def config_path(workspace: Path) -> Path:
    return workspace / "dashboard" / "llm_config.json"


def mask_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "***"
    return f"{key[:4]}…{key[-4:]}"


def is_local_url(url: str) -> bool:
    u = (url or "").lower()
    return "127.0.0.1" in u or "localhost" in u or "[::1]" in u


def load_llm_config(workspace: Path) -> dict[str, Any]:
    path = config_path(workspace)
    file_cfg: dict[str, Any] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                file_cfg = loaded
        except (OSError, json.JSONDecodeError):
            file_cfg = {}

    env_key = (
        os.environ.get("BABEL_LLM_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_API_KEY")
        or os.environ.get("DEEPSEEK_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or ""
    ).strip()
    env_base = os.environ.get("BABEL_LLM_BASE_URL", "").strip()
    if not env_base:
        if os.environ.get("DEEPSEEK_API_KEY") and not os.environ.get("OPENAI_API_KEY"):
            env_base = "https://api.deepseek.com/v1"
        else:
            env_base = "https://api.deepseek.com/v1"
    env_model = os.environ.get("BABEL_LLM_MODEL", "").strip() or (
        "deepseek-chat" if "deepseek" in env_base else "gpt-4o-mini"
    )

    base_url = str(file_cfg.get("base_url") or env_base).strip().rstrip("/")
    model = str(file_cfg.get("model") or env_model).strip()
    api_key = str(file_cfg.get("api_key") or "").strip()
    key_source = "file" if api_key else ("env" if env_key else "none")
    if not api_key:
        api_key = env_key

    return {
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "key_source": key_source,
        "auto_translate": bool(file_cfg.get("auto_translate", False)),
    }


def public_llm_config(workspace: Path) -> dict[str, Any]:
    cfg = load_llm_config(workspace)
    has_key = bool(cfg["api_key"])
    ready = bool(cfg["base_url"] and cfg["model"] and (has_key or is_local_url(cfg["base_url"])))
    return {
        "ok": True,
        "ready": ready,
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "has_key": has_key,
        "key_hint": mask_key(cfg["api_key"]),
        "key_source": cfg["key_source"],
        "auto_translate": cfg["auto_translate"],
        "presets": PRESETS,
    }


def save_llm_config(workspace: Path, payload: dict[str, Any]) -> dict[str, Any]:
    existing = load_llm_config(workspace)
    base_url = str(payload.get("base_url") or "").strip().rstrip("/")
    model = str(payload.get("model") or "").strip()
    if not base_url or not re.match(r"^https?://", base_url, re.I):
        raise ValueError("接口地址（Base URL）必须以 http:// 或 https:// 开头")
    if not model:
        raise ValueError("模型名称不能为空")

    clear_key = bool(payload.get("clear_key", False))
    incoming_key = str(payload.get("api_key") or "").strip()
    if clear_key:
        api_key = ""
    elif incoming_key:
        api_key = incoming_key
    else:
        # 仅保留原文件中的 key（不把环境变量写回磁盘）
        path = config_path(workspace)
        old_file_key = ""
        if path.exists():
            try:
                old_file_key = str(json.loads(path.read_text(encoding="utf-8-sig")).get("api_key") or "").strip()
            except (OSError, json.JSONDecodeError):
                old_file_key = ""
        api_key = old_file_key

    auto_translate = (
        bool(payload["auto_translate"])
        if "auto_translate" in payload
        else existing.get("auto_translate", False)
    )

    out = {
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "auto_translate": auto_translate,
    }
    path = config_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return public_llm_config(workspace)


def parse_llm_json(content: str) -> dict[str, Any]:
    text = (content or "").strip()
    # 剥离 ```json ... ``` 代码围栏
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S | re.I)
    if fenced:
        text = fenced.group(1).strip()
    else:
        brace_start = text.find("{")
        brace_end = text.rfind("}")
        if brace_start >= 0 and brace_end > brace_start:
            text = text[brace_start:brace_end + 1]

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            alts = parsed.get("alternatives")
            if not isinstance(alts, list):
                alts = []
            return {
                "translation": str(parsed.get("translation") or "").strip(),
                "counterpart_in_target": str(parsed.get("counterpart_in_target") or "").strip(),
                "meaning": str(parsed.get("meaning") or "").strip(),
                "alternatives": [str(x).strip() for x in alts if str(x).strip()][:4],
                "note_draft": str(parsed.get("note_draft") or "").strip(),
            }
    except json.JSONDecodeError:
        pass

    # 若本地小模型未按 JSON 输出，优雅降级为纯文本直译展示
    first_line = next((l.strip() for l in (content or "").splitlines() if l.strip()), "")
    return {
        "translation": first_line[:60],
        "counterpart_in_target": "",
        "meaning": (content or "").strip()[:240],
        "alternatives": [],
        "note_draft": "",
    }


def call_chat_completion(
    cfg: dict[str, Any],
    messages: list[dict[str, str]],
    timeout: int = 25,
    temperature: float = 0.2,
    max_tokens: int = 400,
) -> str:
    base_url = cfg["base_url"].rstrip("/")
    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"

    model_name = cfg["model"]
    eff_max_tokens = max_tokens
    eff_timeout = timeout
    # Gemini 2.5 / 3 / 4 思考模型会把思维链计入 max_tokens，预留足够额度避免 JSON 被截断
    if any(tag in model_name.lower() for tag in ("gemini-2.5", "gemini-3", "gemini-4")):
        eff_max_tokens = max(max_tokens, 2048)
        eff_timeout = max(timeout, 45)

    body = {
        "model": model_name,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": eff_max_tokens,
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "Babel-Translation-Workspace/1.0",
    }
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"

    req = urllib.request.Request(endpoint, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=eff_timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        if exc.code == 401:
            raise RuntimeError("API Key 无效或未授权（HTTP 401），请检查 AI 接口配置") from exc
        if exc.code == 429:
            raise RuntimeError("接口触发限流或余额不足（HTTP 429），请稍后重试") from exc
        raise RuntimeError(f"大模型接口返回 HTTP {exc.code}：{err_body or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接大模型接口（{endpoint}）：{exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError("大模型接口请求超时，请检查网络或模型响应速度") from exc

    try:
        payload = json.loads(raw)
        choices = payload.get("choices") or []
        if not choices:
            raise RuntimeError("大模型未返回有效 choices 内容")
        msg = choices[0].get("message") or {}
        content = msg.get("content")
        if isinstance(content, list):
            content = "".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
        return str(content or "").strip()
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise RuntimeError(f"大模型返回格式无法解析：{exc}") from exc


def translate_selection(
    workspace: Path,
    selection: str,
    side: str = "src",
    source_context: str = "",
    target_context: str = "",
    book_title: str = "",
    glossary_hits: list[dict] | None = None,
) -> dict[str, Any]:
    selection = re.sub(r"\s+", " ", (selection or "").strip())
    if not selection:
        raise ValueError("划选内容不能为空")
    if len(selection) > 200:
        selection = selection[:200]

    cfg = load_llm_config(workspace)
    if not cfg["base_url"] or not cfg["model"]:
        raise ValueError("尚未配置大模型接口，请先点击右上角「AI 接口」完成配置")
    if not cfg["api_key"] and not is_local_url(cfg["base_url"]):
        raise ValueError("尚未填写 API Key，请点击右上角「AI 接口」填入密钥（本地 Ollama 无需密钥）")

    glossary_lines = []
    for item in (glossary_hits or [])[:5]:
        note = f"（{item['notes']}）" if item.get("notes") else ""
        glossary_lines.append(f"- {item.get('source', '')} → {item.get('target', '')}{note}")

    user_parts = [
        f"书名：{book_title or '未命名译稿'}",
        f"划选方向：{'英文/源文 → 中文' if side == 'src' else '中文译文回查/润色'}",
        f"划选词句：{selection}",
    ]
    if glossary_lines:
        user_parts.append("项目术语表相关词条：\n" + "\n".join(glossary_lines))
    if source_context:
        user_parts.append("所在段原文：\n" + source_context[:700])
    if target_context:
        user_parts.append("所在段当前译文：\n" + target_context[:700])

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]

    raw_reply = call_chat_completion(cfg, messages)
    parsed = parse_llm_json(raw_reply)
    return {
        "ok": True,
        "model": cfg["model"],
        "selection": selection,
        **parsed,
    }


POLISH_STYLES = {
    "natural": "自然地道：消除翻译腔，让中文表达流畅有呼吸感；粗话、感叹词、俚语与英语成语按人物身份译出地道口语，严禁字面硬译或老式译制腔；信息零遗漏、不擅自增删观点。",
    "colloquial": "更口语鲜活：增强人物对白与内心独白的口语节奏与现场感，彻底去掉书面腔和译制腔，同时严格忠实原意。",
    "concise": "更紧凑凝练：收紧冗长定语和“的的不休”，把臃肿名词化结构改为利落动词，保留所有限定语与逻辑层级。",
    "preserve_rhythm": "保留长句节奏：尊重原文的长并列、清单、反复与反讽延迟，不机械切碎长句，仅打磨拗口与不自然的措辞。",
}

POLISH_SYSTEM_PROMPT = """你是一位精通文学与学术英译中的资深中文润色编辑。
用户正在双栏对照编辑器中审校译稿，对某一段或某一句不满意，希望你对照英文原文重新生成更出色的中文译文。

硬性要求：
1. 严禁漏译、增写或篡改原文逻辑、限定语、数字、反讽与说话人；
2. 若提供了项目术语表词条，必须严格使用已定名的中文译名；
3. 必须完整保留原译文中已有的所有 LaTeX 宏与注释（如 \\zhu{...}、\\footnote{...}、\\emph{...}、\\textit{...}、\\term{...}{...}），不要删掉或破坏花括号配平；
4. 禁止在润色结果中插入空行（保持单段）；
5. 粗话、感叹词、俚语与英语成语禁用字面硬译或译制腔（如 holy shit → 我操，for God's sake → 拜托/求你了）；
6. 只输出一个合法 JSON 对象，字段如下：
{
  "polished": "润色/重新生成后的中文译文（保留原有 \\zhu{} / \\footnote{} / \\emph{} 等宏）",
  "reason": "简明说明改了哪里、为什么这样更好（1-2句，不超过60字）"
}"""


def parse_polish_json(content: str) -> dict[str, str]:
    text = (content or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S | re.I)
    if fenced:
        text = fenced.group(1).strip()
    else:
        brace_start = text.find("{")
        brace_end = text.rfind("}")
        if brace_start >= 0 and brace_end > brace_start:
            text = text[brace_start:brace_end + 1]

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and parsed.get("polished"):
            polished = re.sub(r"\n[ \t\r]*\n+", "\n", str(parsed["polished"]).strip())
            return {
                "polished": polished,
                "reason": str(parsed.get("reason") or "").strip(),
            }
    except json.JSONDecodeError:
        pass

    fallback = re.sub(r"\n[ \t\r]*\n+", "\n", (content or "").strip())
    return {"polished": fallback, "reason": ""}


def polish_text(
    workspace: Path,
    source_text: str,
    target_text: str,
    scope: str = "paragraph",
    style: str = "natural",
    instruction: str = "",
    book_title: str = "",
    glossary_hits: list[dict] | None = None,
    previous_draft: str = "",
) -> dict[str, Any]:
    """对整段或单句进行 AI 润色/重新生成。"""
    target_text = (target_text or "").strip()
    if not target_text:
        raise ValueError("待润色的译文不能为空")

    cfg = load_llm_config(workspace)
    if not cfg["base_url"] or not cfg["model"]:
        raise ValueError("尚未配置大模型接口，请先点击右上角「✦ 配置 AI 划词」完成配置")
    if not cfg["api_key"] and not is_local_url(cfg["base_url"]):
        raise ValueError("尚未填写 API Key，请先点击右上角「✦ 配置 AI 划词」填入密钥")

    style_desc = POLISH_STYLES.get(style, POLISH_STYLES["natural"])
    glossary_lines = []
    for item in (glossary_hits or [])[:8]:
        if item.get("source") and item.get("target"):
            glossary_lines.append(f"- {item['source']} → {item['target']}")

    user_parts = [
        f"书名：{book_title or '未命名译稿'}",
        f"润色范围：{'单句重译（只输出这一句的润色结果，不要扩写成多句背景）' if scope == 'sentence' else '整段润色'}",
        f"风格要求：{style_desc}",
    ]
    if instruction.strip():
        user_parts.append(f"用户附加要求：{instruction.strip()[:200]}")
    if glossary_lines:
        user_parts.append("必须遵守的术语表定名：\n" + "\n".join(glossary_lines))
    if source_text.strip():
        user_parts.append("对应原文：\n" + source_text.strip()[:2000])
    user_parts.append("当前译文（请在此基础上打磨或重译，保留其中的 \\zhu{}/\\footnote{}/\\emph{} 宏）：\n" + target_text[:2000])
    if previous_draft.strip():
        user_parts.append("上一版候选（用户不满意，请换一种更自然贴切的表达，不要重复这版）：\n" + previous_draft.strip()[:1200])

    messages = [
        {"role": "system", "content": POLISH_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]

    # 重新生成时略微提高温度，避免两次输出完全一样
    temp = 0.55 if previous_draft.strip() else 0.35
    raw_reply = call_chat_completion(cfg, messages, timeout=45, temperature=temp, max_tokens=1400)

    parsed = parse_polish_json(raw_reply)
    if not parsed["polished"]:
        raise RuntimeError("大模型未返回有效的润色文本")
    return {
        "ok": True,
        "model": cfg["model"],
        "scope": scope,
        "style": style,
        "polished": parsed["polished"],
        "reason": parsed["reason"],
    }
