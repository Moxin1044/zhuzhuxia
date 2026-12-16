"""选择器：CSS / XPath / JSONPath 提取 + 可视化选择器辅助。"""
from __future__ import annotations

import json
import re
import ast
from typing import Any

from bs4 import BeautifulSoup
from lxml import etree, html as lxml_html


# --------------------------------------------------------------------------- #
# 提取
# --------------------------------------------------------------------------- #
def _as_texts(values: list[Any]) -> list[str]:
    return [v.strip() if isinstance(v, str) else v for v in values]


def extract_css(html: str, selector: str, *, attr: str = "text", all_matches: bool = False) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    nodes = soup.select(selector)
    if not nodes:
        return []
    if not all_matches:
        nodes = nodes[:1]
    out: list[str] = []
    for node in nodes:
        if attr == "text":
            out.append(node.get_text(" ", strip=True))
        elif attr == "html":
            out.append(str(node))
        elif attr == "href" and node.has_attr("href"):
            out.append(str(node.get("href", "")))
        elif attr == "src" and node.has_attr("src"):
            out.append(str(node.get("src", "")))
        else:
            val = node.get(attr, "")
            out.append(" ".join(val) if isinstance(val, list) else str(val))
    return _as_texts(out)


def extract_xpath(html: str, selector: str, *, attr: str = "text", all_matches: bool = False) -> list[str]:
    try:
        doc = lxml_html.fromstring(html)
    except Exception:
        return []
    try:
        nodes = doc.xpath(selector)
    except etree.XPathError:
        return []
    if not isinstance(nodes, list):
        nodes = [nodes]
    out: list[str] = []
    for node in nodes:
        if isinstance(node, str):
            out.append(node.strip())
        elif isinstance(node, etree._Element):
            if attr == "text":
                out.append("".join(node.itertext()).strip())
            elif attr == "html":
                out.append(etree.tostring(node, encoding="unicode"))
            else:
                out.append((node.get(attr) or "").strip())
    if not all_matches:
        out = out[:1]
    return out


def json_path_tokens(path: str) -> list[str | int | None]:
    expression = path[1:] if path.startswith("$") else path
    tokens: list[str | int | None] = []
    pattern = r'''\[("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|-?\d+|\*)\]|([^.\[\]]+)'''
    for bracket, plain in re.findall(pattern, expression):
        if bracket.startswith(('"', "'")):
            tokens.append(json.loads(bracket) if bracket.startswith('"') else ast.literal_eval(bracket))
        elif bracket:
            tokens.append(None if bracket == "*" else int(bracket))
        else:
            tokens.append(None if plain == "*" else plain)
    return tokens


def json_child_path(path: str, key: str) -> str:
    return f"{path}.{key}" if re.fullmatch(r"[^\W\d][\w-]*", key) else f"{path}[{json.dumps(key, ensure_ascii=False)}]"


def json_get(data: Any, path: str, default: Any = None) -> Any:
    """极简 JSONPath：$ / a.b[0].c / a.*.name"""
    if not path or path in ("$", ""):
        return data
    tokens = json_path_tokens(path)

    def walk(cur: Any, offset: int) -> Any:
        if offset == len(tokens):
            return cur
        token = tokens[offset]
        if token is None:
            values = cur if isinstance(cur, list) else list(cur.values()) if isinstance(cur, dict) else None
            return [walk(item, offset + 1) for item in values] if values is not None else default
        if isinstance(cur, dict):
            key = str(token)
            return walk(cur[key], offset + 1) if key in cur else default
        if isinstance(cur, list):
            try:
                return walk(cur[int(token)], offset + 1)
            except (ValueError, IndexError):
                return default
        return default

    return walk(data, 0)


def json_matches(data: Any, path: str) -> list[tuple[Any, str | int | None]]:
    """JSONPath matches with the dynamic key kept separately from business data."""
    tokens = json_path_tokens(path)

    def walk(current: Any, offset: int, source_key: str | int | None) -> list[tuple[Any, str | int | None]]:
        if offset == len(tokens):
            return [(current, source_key)]
        key = tokens[offset]
        if key is None:
            if isinstance(current, dict):
                return [match for name, value in current.items() for match in walk(value, offset + 1, name)]
            if isinstance(current, list):
                return [match for index, value in enumerate(current) for match in walk(value, offset + 1, source_key if source_key is not None else index)]
            return []
        if isinstance(current, dict) and str(key) in current:
            return walk(current[str(key)], offset + 1, source_key)
        if isinstance(current, list):
            try:
                return walk(current[int(key)], offset + 1, source_key)
            except (ValueError, IndexError):
                pass
        return []

    return walk(data, 0, None)


def apply_regex(value: str, pattern: str, group: int = 1) -> str:
    if not pattern:
        return value
    m = re.search(pattern, value or "")
    if not m:
        return ""
    try:
        return m.group(group)
    except IndexError:
        return m.group(0)


# --------------------------------------------------------------------------- #
# 可视化选择器：给定 HTML + 目标元素特征，生成稳定选择器
# --------------------------------------------------------------------------- #
def make_css_selector(
    html: str,
    *,
    tag: str,
    text: str = "",
    classes: list[str] | None = None,
    attrs: dict[str, str] | None = None,
) -> dict[str, Any]:
    """根据元素特征生成候选 CSS 选择器，并返回匹配数量与样本。"""
    soup = BeautifulSoup(html, "lxml")
    classes = [c for c in (classes or []) if c and not re.match(r"^(ng|css|jsx|sc)-", c)]
    candidates: list[str] = []

    stable_attrs = {"data-testid", "data-id", "id", "name", "itemprop", "aria-label", "title"}
    for key, val in (attrs or {}).items():
        if key in stable_attrs and val:
            candidates.append(f'{tag}[{key}="{val}"]')

    if classes:
        candidates.append(tag + "".join(f".{c}" for c in classes[:2]))
        candidates.append(f".{classes[0]}")

    if text and len(text) < 40:
        candidates.append(f'{tag}:contains("{text[:30]}")')

    candidates.append(tag)

    best = None
    for cand in candidates:
        css = cand.replace(":contains", ":contains")
        try:
            if ":contains" in css:
                # BeautifulSoup 不支持 :contains，用自定义过滤
                raw_text = css.split(':contains("')[1].rstrip('")')
                nodes = [n for n in soup.select(tag) if raw_text in n.get_text()]
            else:
                nodes = soup.select(css)
        except Exception:
            nodes = []
        if not nodes:
            continue
        record = {
            "selector": css,
            "count": len(nodes),
            "sample": [n.get_text(" ", strip=True)[:80] for n in nodes[:5]],
            "unique": len(nodes) == 1,
            "tag": tag,
        }
        if best is None or record["unique"] and not best["unique"]:
            best = record
        if record["unique"]:
            break
    return best or {"selector": tag, "count": 0, "sample": [], "unique": False, "tag": tag}


def make_xpath(
    html: str,
    *,
    tag: str,
    text: str = "",
    index: int = 0,
) -> dict[str, Any]:
    try:
        doc = lxml_html.fromstring(html)
    except Exception:
        return {"selector": f"//{tag}", "count": 0, "sample": [], "unique": False}
    expr = f"//{tag}"
    if text:
        short = text.strip()[:40]
        expr = f"//{tag}[contains(normalize-space(.), '{short}')]"
    nodes = doc.xpath(expr)
    return {
        "selector": expr,
        "count": len(nodes) if isinstance(nodes, list) else 0,
        "sample": [
            ("".join(n.itertext()).strip()[:80] if hasattr(n, "itertext") else str(n)[:80])
            for n in (nodes if isinstance(nodes, list) else [])
        ][:5],
        "unique": isinstance(nodes, list) and len(nodes) == 1,
    }


def detect_repeating_pattern(html: str, selector: str) -> dict[str, Any]:
    """识别列表容器：对选择器结果做相似结构聚类，找出重复项。"""
    soup = BeautifulSoup(html, "lxml")
    try:
        nodes = soup.select(selector)
    except Exception:
        nodes = []
    if not nodes:
        return {"selector": selector, "count": 0, "item_selector": "", "fields": []}

    # 以第一个节点的直接子元素作为字段候选
    first = nodes[0]
    children = [c for c in first.find_all(recursive=False)]
    fields = []
    for child in children[:12]:
        cls = " ".join(child.get("class", []) or [])
        fields.append(
            {
                "name": child.name,
                "selector": f"{selector} > {child.name}" + (f".{cls.split()[0]}" if cls else ""),
                "sample": child.get_text(" ", strip=True)[:80],
            }
        )
    return {
        "selector": selector,
        "count": len(nodes),
        "item_selector": selector,
        "fields": fields,
    }


def first_match_text(html: str, selector: str) -> str:
    for fn in (extract_css, extract_xpath):
        try:
            out = fn(html, selector)
        except Exception:
            out = []
        if out:
            return out[0]
    return ""


def to_json(data: Any) -> str:
    try:
        return json.dumps(data, ensure_ascii=False)[:2000]
    except Exception:
        return str(data)[:2000]
