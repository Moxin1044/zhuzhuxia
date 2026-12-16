"""分页识别：下一页按钮 / 页码 / 无限滚动 / URL 参数 / 重复页检测。"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

NEXT_TEXTS = ("下一页", "下页", "next", "next page", "›", "»", ">", "next>", "older", "后一页", "下一頁")
PAGE_PARAMS = ("page", "p", "pn", "pageNo", "pageNum", "pageIndex", "offset", "start", "current", "curPage", "pg")


@dataclass
class PageRule:
    mode: str  # link / click / url_param / cursor / scroll
    selector: str = ""
    param: str = ""
    next_url: str = ""
    confidence: float = 0.5
    sample: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "selector": self.selector,
            "param": self.param,
            "next_url": self.next_url,
            "confidence": round(self.confidence, 2),
            "sample": self.sample,
            "meta": self.meta,
        }


def _looks_next(text: str) -> bool:
    t = (text or "").strip().lower()
    return bool(t) and any(t == n or t.startswith(n) or n in t for n in NEXT_TEXTS) and len(t) < 24


def detect_pagination(html: str, base_url: str) -> list[PageRule]:
    soup = BeautifulSoup(html, "lxml")
    rules: list[PageRule] = []

    # 1) rel=next
    for node in soup.find_all(attrs={"rel": "next"}):
        href = node.get("href")
        if href:
            rules.append(
                PageRule(
                    mode="link",
                    selector="a[rel=next]",
                    next_url=urljoin(base_url, href),
                    confidence=0.95,
                    sample=node.get_text(" ", strip=True)[:60],
                )
            )

    # 2) 文本匹配 / aria-label
    for node in soup.find_all(["a", "button", "li", "span", "div"]):
        text = node.get_text(" ", strip=True)
        aria = node.get("aria-label", "") or ""
        cls = " ".join(node.get("class", []) or [])
        if not (_looks_next(text) or _looks_next(aria)):
            continue
        if node.name == "a" and node.get("href"):
            rules.append(
                PageRule(
                    mode="link",
                    selector=_css_for(node),
                    next_url=urljoin(base_url, node["href"]),
                    confidence=0.85,
                    sample=text[:60],
                )
            )
        else:
            if any(k in (cls + aria).lower() for k in ("next", "page", "paging", "pager", "disabled")):
                rules.append(
                    PageRule(
                        mode="click",
                        selector=_css_for(node),
                        confidence=0.6,
                        sample=text[:60],
                        meta={"aria": aria, "class": cls},
                    )
                )

    # 3) 页码容器：找数字序列的最大项并推断 URL 参数
    page_numbers = []
    for node in soup.find_all(["a", "li", "span"]):
        t = node.get_text(" ", strip=True)
        if t.isdigit() and len(t) <= 5:
            page_numbers.append((int(t), node))
    if len(page_numbers) >= 2:
        top = max(page_numbers, key=lambda x: x[0])
        href = top[1].get("href") or ""
        if href:
            param = _guess_page_param(urljoin(base_url, href))
            if param:
                rules.append(
                    PageRule(
                        mode="url_param",
                        param=param,
                        confidence=0.8,
                        sample=f"最大页码 {top[0]}",
                        meta={"max_page": top[0]},
                    )
                )

    # 4) URL 已有页码参数
    if not any(r.mode == "url_param" for r in rules):
        param = _guess_page_param(base_url)
        if param:
            rules.append(PageRule(mode="url_param", param=param, confidence=0.5, sample=base_url))

    # 5) 无限滚动：存在 scroll 监听或 load-more 文案
    html_low = html.lower()
    if "load more" in html_low or "加载更多" in html or "infinite" in html_low:
        sel = "button.load-more, .load-more, [data-load-more], button:has-text('加载更多')"
        rules.append(PageRule(mode="scroll", selector=sel, confidence=0.55, sample="加载更多按钮"))
    elif not rules:
        rules.append(PageRule(mode="scroll", confidence=0.3, sample="无显式分页，可能是无限滚动"))

    rules.sort(key=lambda r: r.confidence, reverse=True)
    return rules


def _css_for(node) -> str:
    tag = node.name or "div"
    node_id = node.get("id")
    if node_id:
        return f"#{node_id}"
    classes = [c for c in (node.get("class") or []) if c and len(c) < 40]
    if classes:
        return tag + "".join(f".{c}" for c in classes[:2])
    return tag


def _guess_page_param(url: str) -> str:
    q = dict(parse_qsl(urlsplit(url).query))
    for key in PAGE_PARAMS:
        if key in q:
            return key
    for key in q:
        if re.search(r"(page|pn|offset|start|cur)", key, re.I):
            return key
    return ""


def build_page_url(url: str, param: str, value: int) -> str:
    parts = urlsplit(url)
    q = dict(parse_qsl(parts.query))
    q[param or "page"] = str(value)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q), parts.fragment))


def looks_like_same_page(prev_hash: str, html: str) -> bool:
    h = hashlib.sha256(_normalize(html).encode("utf-8", errors="ignore")).hexdigest()
    return h == prev_hash


def content_hash(html_or_text: str) -> str:
    return hashlib.sha256(_normalize(html_or_text).encode("utf-8", errors="ignore")).hexdigest()


def _normalize(text: str) -> str:
    text = re.sub(r"<script[^>]*>.*?</script>", "", text or "", flags=re.S | re.I)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.S | re.I)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def detect_infinite_scroll(html: str) -> bool:
    low = (html or "").lower()
    return any(k in low for k in ("infinite-scroll", "infinitescroll", "window.onscroll", "intersectionobserver"))
