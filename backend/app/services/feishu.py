"""飞书机器人推送：文本 / 富文本卡片 / 签名校验。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
from typing import Any

import httpx

STATUS_COLOR = {
    "completed": "green",
    "partial": "orange",
    "failed": "red",
    "canceled": "grey",
    "running": "blue",
    "queued": "blue",
}

STATUS_TEXT = {
    "completed": "✅ 采集完成",
    "partial": "⚠️ 部分失败",
    "failed": "❌ 采集失败",
    "canceled": "⏹ 已取消",
    "running": "🔄 运行中",
    "queued": "⏳ 排队中",
}


def _gen_sign(secret: str, timestamp: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}"
    digest = hmac.new(string_to_sign.encode("utf-8"), b"", digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def build_run_card(
    *,
    project_name: str,
    run_id: str,
    status: str,
    stats: dict[str, Any] | None = None,
    error: str = "",
    detail_url: str = "",
) -> dict[str, Any]:
    stats = stats or {}
    fields = [
        ("项目", project_name),
        ("任务", run_id[:12]),
        ("新增", str(stats.get("created", 0))),
        ("更新", str(stats.get("updated", 0))),
        ("未变", str(stats.get("unchanged", 0))),
        ("失败", str(stats.get("errors", 0))),
        ("耗时", f"{round(stats.get('duration_ms', 0) / 1000, 1)}s"),
        ("页数", str(stats.get("pages", 0))),
    ]
    elements: list[dict[str, Any]] = [
        {
            "tag": "div",
            "fields": [
                {"is_short": True, "text": {"tag": "lark_md", "content": f"**{k}**\n{v}"}}
                for k, v in fields
            ],
        }
    ]
    if error:
        elements.append(
            {"tag": "div", "text": {"tag": "lark_md", "content": f"**错误**\n{error[:800]}"}}
        )
    if detail_url:
        elements.append(
            {
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": "查看任务详情"},
                        "url": detail_url,
                        "type": "primary",
                    }
                ],
            }
        )
    return {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": f"{STATUS_TEXT.get(status, status)} · {project_name}"},
                "template": STATUS_COLOR.get(status, "blue"),
            },
            "elements": elements,
        },
    }


def send_webhook(
    webhook: str,
    payload: dict[str, Any],
    *,
    secret: str = "",
    timeout: float = 10.0,
) -> dict[str, Any]:
    body = dict(payload)
    if secret:
        ts = str(int(time.time()))
        body["timestamp"] = ts
        body["sign"] = _gen_sign(secret, ts)
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(webhook, json=body)
    try:
        data = resp.json()
    except Exception:
        data = {"raw": resp.text[:1000]}
    data["_status_code"] = resp.status_code
    return data


def send_text(webhook: str, text: str, *, secret: str = "") -> dict[str, Any]:
    return send_webhook(webhook, {"msg_type": "text", "content": {"text": text}}, secret=secret)
