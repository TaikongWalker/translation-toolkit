#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 models.dev 拉取模型价格，生成 dashboard/pricing.json。

用法：
    python scripts/fetch_pricing.py
    python scripts/fetch_pricing.py --input models.dev.json
    python scripts/fetch_pricing.py --output dashboard/pricing.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = "https://models.dev/api.json"
DEFAULT_OUTPUT = ROOT / "dashboard" / "pricing.json"


def read_source(url: str, input_path: str | None) -> dict:
    if input_path:
        return json.loads(Path(input_path).read_text(encoding="utf-8"))
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "babel-dashboard/0.1 (+https://models.dev)"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def is_text_model(model: dict) -> bool:
    output = (model.get("modalities") or {}).get("output") or []
    if "text" not in output:
        return False
    model_type = (model.get("type") or "chat").lower()
    return model_type not in {
        "embedding", "image", "video", "speech", "transcription",
        "reranking", "realtime",
    }


def number(value):
    return value if isinstance(value, (int, float)) else None


def build_pricing(data: dict) -> dict:
    models = []
    for provider_id, provider in data.items():
        provider_name = provider.get("name") or provider_id
        for model_id, model in (provider.get("models") or {}).items():
            if not is_text_model(model):
                continue
            cost = model.get("cost") or {}
            price_in = number(cost.get("input"))
            price_out = number(cost.get("output"))
            if price_in is None or price_out is None:
                continue
            limit = model.get("limit") or {}
            models.append({
                "provider_id": provider_id,
                "provider": provider_name,
                "id": model_id,
                "name": model.get("name") or model_id,
                "input": price_in,
                "output": price_out,
                "cache_read": number(cost.get("cache_read")),
                "context": limit.get("context"),
            })

    models.sort(key=lambda item: (
        item["provider"].casefold(),
        item["name"].casefold(),
        item["id"].casefold(),
    ))
    return {
        "source": "https://models.dev/api.json",
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "count": len(models),
        "models": models,
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="拉取 models.dev 模型价格")
    parser.add_argument("--url", default=DEFAULT_URL, help="models.dev API 地址")
    parser.add_argument("--input", help="从本地 JSON 读取，不联网")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="输出路径")
    args = parser.parse_args()

    try:
        raw = read_source(args.url, args.input)
    except Exception as exc:
        print(f"拉取失败：{exc}")
        return 1

    payload = build_pricing(raw)
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"已写入：{output}")
    print(f"模型数：{payload['count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
