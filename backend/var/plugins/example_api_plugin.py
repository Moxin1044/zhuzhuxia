"""示例插件：把任意 API 响应转换为平台记录。

在工作流 `plugin.python` 节点中配置：
    module: example_api_plugin.py
    args: {"url": "https://api.example.com/items", "path": "$.data", "headers": {}}

插件入口签名：run(ctx, args) -> list[dict] | dict
- ctx 是 RunContext（可用 ctx.emit / ctx.items / ctx.stats / ctx.db）
- 返回 list 会追加到 ctx.items，后续节点可继续清洗/入库
"""
from __future__ import annotations

from typing import Any


def run(ctx, args: dict[str, Any] | None = None):
    args = args or {}
    url = args.get("url")
    if not url:
        raise ValueError("缺少 args.url")

    client = ctx.http if hasattr(ctx, "http") else None
    from app.engine.http_engine import HttpClient

    own = client is None
    client = client or HttpClient(ctx)
    try:
        res = client.get(url, headers=args.get("headers") or {})
        if res.error:
            ctx.emit(f"插件请求失败：{res.error}", level="error")
            return []
        data = res.json_data if res.json_data is not None else {}
    finally:
        if own:
            client.close()

    from app.engine.selector import json_get

    rows = json_get(data, args.get("path") or "$")
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        return []

    fields = args.get("fields") or []
    items = []
    for row in rows:
        if fields:
            items.append({f["name"]: json_get(row, f.get("path") or f["name"]) for f in fields})
        elif isinstance(row, dict):
            items.append(row)
        else:
            items.append({"value": row})
    ctx.emit(f"插件采集 {len(items)} 条（{url}）")
    return items
