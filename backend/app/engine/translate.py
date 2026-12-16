# @Moxin1044 2026-12-15
"""免费翻译：有道公开 JSON 接口（无需 key），Google 备选。"""
from __future__ import annotations

import time

import httpx


def _youdao(text: str, timeout: float = 20.0) -> str:
    url = "https://dict.youdao.com/jsonapi_s"
    r = httpx.get(
        url,
        params={"doctype": "json", "jsonversion": "4", "q": text[:4800]},
        timeout=timeout,
        headers={"User-Agent": "Mozilla/5.0 Chrome/120", "Referer": "https://dict.youdao.com/"},
    )
    r.raise_for_status()
    data = r.json()
    fanyi = data.get("fanyi") or {}
    tran = fanyi.get("tran")
    if isinstance(tran, str) and tran.strip():
        return tran.strip()
    # 有些词条在 paragraphs 里
    for para in (data.get("paragraphs") or []):
        for s in (para.get("sents") or []):
            if s.get("s") and s.get("t"):
                return str(s["t"]).strip()
    return ""


def _google(text: str, timeout: float = 20.0) -> str:
    r = httpx.get(
        "https://translate.googleapis.com/translate_a/single",
        params={"client": "gtx", "sl": "auto", "tl": "zh-CN", "dt": "t", "q": text[:4800]},
        timeout=timeout,
        headers={"User-Agent": "Mozilla/5.0 Chrome/120"},
    )
    r.raise_for_status()
    j = r.json()
    return "".join(part[0] for part in (j[0] or []) if part and part[0]).strip()


def translate(text: str, engine: str = "youdao", retries: int = 2) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    engines = ["youdao", "google"] if engine == "youdao" else ["google", "youdao"]
    last_err: Exception | None = None
    for name in engines:
        for attempt in range(retries + 1):
            try:
                out = _youdao(text) if name == "youdao" else _google(text)
                if out:
                    return out
            except Exception as exc:  # noqa: BLE001
                last_err = exc
            time.sleep(0.5 * (attempt + 1))
    if last_err:
        raise last_err
    return ""
