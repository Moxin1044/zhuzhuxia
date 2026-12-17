"""节点注册表与执行器：HTTP / 浏览器 / API / 提取 / 分页 / 清洗 / 存储 / 逻辑 / 工具。"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .pagination import build_page_url, content_hash, detect_pagination
from .runtime import Runtime, image_bytes, resolve, upstream_url
from .selector import apply_regex, detect_repeating_pattern, extract_css, extract_xpath, json_get


# --------------------------------------------------------------------------- #
# 元数据
# --------------------------------------------------------------------------- #
@dataclass
class NodeSpec:
    type: str
    label: str
    category: str
    description: str
    runner: Callable[[dict, Runtime], dict] | None = None
    outputs: list[str] = field(default_factory=lambda: ["success"])
    config_schema: dict[str, Any] = field(default_factory=dict)
    icon: str = "mdi:cube-outline"
    color: str = "#6366f1"
    max_loops: int = 0  # >0 表示可形成回边循环

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "label": self.label,
            "category": self.category,
            "description": self.description,
            "outputs": self.outputs,
            "configSchema": self.config_schema,
            "icon": self.icon,
            "color": self.color,
            "maxLoops": self.max_loops,
        }


REGISTRY: dict[str, NodeSpec] = {}


def node(
    type_: str,
    label: str,
    category: str,
    description: str = "",
    *,
    outputs: list[str] | None = None,
    icon: str = "mdi:cube-outline",
    color: str = "#6366f1",
    max_loops: int = 0,
    config_schema: dict | None = None,
):
    def deco(fn: Callable[[dict, Runtime], dict]):
        REGISTRY[type_] = NodeSpec(
            type=type_,
            label=label,
            category=category,
            description=description,
            runner=fn,
            outputs=outputs or ["success"],
            icon=icon,
            color=color,
            max_loops=max_loops,
            config_schema=config_schema or {},
        )
        return fn

    return deco


def cfg_of(n: dict[str, Any]) -> dict[str, Any]:
    return n.get("config") or n.get("data") or {}


def _safe_upload_name(name: str, *, max_len: int = 160) -> str:
    """清理文件名/路径段中的非法字符，避免 SMB/FTP 上传失败或路径注入。"""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return (cleaned[:max_len] or "unnamed")


def _extract_fields(html: str, fields: list[dict], *, base_url: str = "", scope: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for f in fields or []:
        name = f.get("name") or f.get("field")
        if not name:
            continue
        selector = f.get("selector", "")
        kind = (f.get("kind") or "css").lower()
        attr = f.get("attr") or "text"
        all_matches = bool(f.get("all"))
        values: list[str] = []
        if selector:
            if kind == "xpath" or selector.startswith("/") or selector.startswith("//"):
                values = extract_xpath(html, selector, attr=attr, all_matches=all_matches)
            elif kind == "jsonpath":
                values = []
            else:
                values = extract_css(html, selector, attr=attr, all_matches=all_matches)
        if not values and f.get("fallback"):
            values = extract_css(html, f["fallback"], attr=attr, all_matches=all_matches)
        val: Any = values if all_matches else (values[0] if values else "")
        if isinstance(val, list):
            joiner = f.get("join")
            if joiner is not None:
                val = joiner.join([str(v) for v in val])
        if isinstance(val, str):
            val = val.strip()
            if f.get("regex"):
                val = apply_regex(val, f["regex"], int(f.get("group", 1)))
            if f.get("absolute_url") and base_url and not val.startswith(("http://", "https://")):
                from urllib.parse import urljoin

                val = urljoin(base_url, val)
        out[name] = val
    return out


def _container_selector(node: dict[str, Any]) -> str:
    cfg = cfg_of(node)
    return cfg.get("container") or cfg.get("item_selector") or cfg.get("selector") or ""


def _select_containers(html: str, selector: str) -> list[str]:
    if not selector:
        return []
    if selector.startswith("/") or selector.startswith("//"):
        from lxml import html as lxml_html

        try:
            doc = lxml_html.fromstring(html)
            nodes = doc.xpath(selector)
            return [lxml.html.tostring(n, encoding="unicode") if hasattr(n, "tag") else str(n) for n in nodes]
        except Exception:
            return []
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    try:
        return [str(n) for n in soup.select(selector)]
    except Exception:
        return []


# --------------------------------------------------------------------------- #
# 流程控制
# --------------------------------------------------------------------------- #
@node("flow.start", "开始", "流程", "工作流入口，可带入初始 URL / 参数", icon="mdi:play-circle", color="#22c55e")
def n_start(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    url = resolve(cfg.get("url", ""), rt)
    if url:
        rt.vars["start_url"] = url
        rt.vars["url"] = url
        rt.current_url = url
        rt.ctx.state["url"] = url
    for item in cfg.get("vars", []) or []:
        rt.vars[item.get("key")] = resolve(item.get("value", ""), rt)
    rt.ctx.emit("工作流开始", node_id=n.get("id"), data={"url": url})
    return {"status": "success", "message": "开始", "output": {"url": url or rt.current_url, "vars": dict(rt.vars)}}


@node("flow.end", "结束", "流程", "工作流出口，回写统计与断点", icon="mdi:stop-circle", color="#22c55e")
def n_end(n: dict, rt: Runtime) -> dict:
    rt.ctx.save_checkpoint(rt.snapshot())
    rt.ctx.emit("工作流结束", node_id=n.get("id"), data=rt.ctx.snapshot_stats())
    return {"status": "success", "message": "结束"}


@node(
    "logic.condition",
    "条件分支",
    "逻辑",
    "按表达式分流：结果为真走 true 分支，否则走 false",
    outputs=["true", "false"],
    icon="mdi:source-branch",
    color="#f59e0b",
    config_schema={
        "expression": {"type": "string", "title": "表达式", "placeholder": "len(items) > 0 && status == 200"},
    },
)
def n_condition(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    expr = str(cfg.get("expression", "")).strip()
    result = _safe_bool(expr, rt)
    rt.vars["condition_result"] = result
    rt.ctx.emit(f"条件 {expr} => {result}", node_id=n.get("id"))
    return {"status": "true" if result else "false", "message": expr, "output": result}


@node(
    "logic.loop",
    "循环 / 翻页",
    "逻辑",
    "回到指定节点继续执行，直到达到最大次数或满足停止条件",
    outputs=["loop", "exit"],
    icon="mdi:sync",
    color="#f59e0b",
    max_loops=100,
    config_schema={
        "max_loops": {"type": "number", "title": "最大循环次数", "default": 10},
        "stop_expression": {"type": "string", "title": "停止条件", "placeholder": "pages >= 5"},
    },
)
def n_loop(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    key = n.get("id", "loop")
    count = rt.loop_stack.get(key, 0) + 1
    rt.loop_stack[key] = count
    max_loops = int(cfg.get("max_loops") or rt.ctx.limits["max_pages"] or 10)
    stop_expr = cfg.get("stop_expression", "")
    if rt.stop_pagination or count > max_loops or not rt.ctx.budget_left():
        return {"status": "exit", "message": f"循环结束（{count - 1} 次）", "output": {"loops": count - 1}}
    if stop_expr and _safe_bool(stop_expr, rt):
        return {"status": "exit", "message": f"满足停止条件 {stop_expr}", "output": {"loops": count - 1}}
    return {"status": "loop", "message": f"第 {count} 次循环", "output": {"loops": count}}


# --------------------------------------------------------------------------- #
# HTTP / API
# --------------------------------------------------------------------------- #
@node(
    "http.request",
    "HTTP 请求",
    "采集",
    "使用 HTTPX 抓取静态页面或接口，支持 Cookie、请求头、重试",
    outputs=["success", "error"],
    icon="mdi:web",
    color="#3b82f6",
    config_schema={
        "url": {"type": "string", "title": "URL"},
        "method": {"type": "string", "title": "方法", "enum": ["GET", "POST", "PUT", "DELETE"], "default": "GET"},
        "headers": {"type": "object", "title": "请求头"},
        "params": {"type": "object", "title": "查询参数"},
        "body": {"type": "string", "title": "请求体"},
        "timeout": {"type": "number", "title": "超时(秒)", "default": 30},
    },
)
def n_http_request(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    rt.login()
    raw_url = str(resolve(cfg.get("url") or "", rt) or "").strip()
    url = raw_url or upstream_url(rt)
    if not url:
        raise ValueError("HTTP 请求没有可用的上游 URL。请在开始节点设置 URL 并连接到当前节点，或在当前节点填写 URL")
    method = str(resolve(cfg.get("method") or "GET", rt)).upper()
    headers = resolve(cfg.get("headers") or {}, rt)
    params = resolve(cfg.get("params") or {}, rt) or None
    body = resolve(cfg.get("body", ""), rt)
    has_body = body is not None and body != ""
    body_type = cfg.get("body_type") or "form"
    res = rt.http.request(
        method,
        url,
        headers=headers,
        params=params,
        data=body if has_body and method in ("POST", "PUT") and body_type != "json" else None,
        json_body=(json.loads(body) if isinstance(body, str) else body) if has_body and body_type == "json" else None,
        timeout=float(resolve(cfg.get("timeout") or 30, rt)),
    )
    rt.vars.pop("next_url", None)
    rt.ctx.state.pop("next_url", None)
    if res.error:
        rt.ctx.emit(f"请求失败 {url}: {res.error}", level="error", node_id=n.get("id"))
        return {"status": "error", "message": res.error}
    rt.set_html(res.text, url=res.final_url or url, status=res.status)
    rt.json_data = res.json_data
    rt.ctx.state["json"] = res.json_data
    rt.ctx.state["response_headers"] = res.headers
    rt.ctx.emit(f"{method} {url} → {res.status} ({res.elapsed_ms}ms)", node_id=n.get("id"))
    if res.status >= 400:
        return {"status": "error", "message": f"HTTP {res.status}"}
    return {"status": "success", "output": {**res.to_dict(), "headers": res.headers, "body": res.json_data if res.json_data is not None else res.text}}


@node(
    "http.detail",
    "详情页补全",
    "采集",
    "对当前记录逐条访问详情页并提取字段合并到记录中（适合列表页只有标题、需要正文的场景）",
    outputs=["success"],
    icon="mdi:page-search",
    color="#3b82f6",
    config_schema={
        "url_template": {"type": "string", "title": "详情 URL 模板", "placeholder": "{{record.url}}"},
        "url_field": {"type": "string", "title": "链接字段", "default": "url"},
        "mode": {"type": "string", "title": "解析模式", "enum": ["html", "json"], "default": "html"},
        "fields": {"type": "array", "title": "详情字段规则", "description": "html 模式用 name/selector/attr；json 模式用 name/path"},
        "headers": {"type": "object", "title": "请求头"},
        "method": {"type": "string", "title": "方法", "enum": ["GET", "POST"], "default": "GET"},
        "timeout": {"type": "number", "title": "单条超时(秒)", "default": 20},
        "limit": {"type": "number", "title": "最多补全条数", "default": 100},
        "delay_ms": {"type": "number", "title": "请求间隔(毫秒)", "default": 100},
        "overwrite": {"type": "boolean", "title": "覆盖已有字段", "default": False},
    },
)
def n_http_detail(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    url_tpl = str(cfg.get("url_template") or "{{record.url}}")
    url_field = str(cfg.get("url_field") or "url")
    method = str(resolve(cfg.get("method") or "GET", rt)).upper()
    mode = str(cfg.get("mode") or "html").strip().lower()
    fields = resolve(cfg.get("fields") or [], rt) or []
    headers = resolve(cfg.get("headers") or {}, rt) or {}
    timeout = float(resolve(cfg.get("timeout") or 20, rt))
    limit = int(resolve(cfg.get("limit") or 100, rt))
    delay_ms = max(0, int(resolve(cfg.get("delay_ms") or 0, rt)))
    overwrite = bool(cfg.get("overwrite"))
    items = [it for it in (rt.ctx.items or []) if isinstance(it, dict)]
    todo = items[:limit] if limit > 0 else items
    ok = failed = skipped = 0
    for item in todo:
        rt.record = item
        url = str(resolve(url_tpl, rt) or item.get(url_field) or "").strip()
        if not url:
            skipped += 1
            continue
        try:
            res = rt.http.request(method, url, headers=headers, timeout=timeout)
        except Exception as exc:
            failed += 1
            rt.ctx.emit(f"详情抓取异常 {url}: {exc}", level="warn", node_id=n.get("id"))
            continue
        if res.error or res.status >= 400:
            failed += 1
            rt.ctx.emit(f"详情抓取失败 {url}: {res.error or ('HTTP ' + str(res.status))}", level="warn", node_id=n.get("id"))
            continue
        extracted: dict[str, Any] = {}
        try:
            if mode == "json":
                payload = res.json_data if res.json_data is not None else json.loads(res.text or "null")
                if fields:
                    for f in fields:
                        name = f.get("name") or f.get("field")
                        if not name:
                            continue
                        path = f.get("path") or f.get("selector") or name
                        val = json_get(payload, str(path), None)
                        if (val is None or val == "") and "default" in f:
                            val = f.get("default")
                        if isinstance(val, list) and f.get("join") is not None:
                            val = str(f.get("join")).join(str(x) for x in val if x is not None)
                        extracted[name] = val if val is not None else ""
                elif isinstance(payload, dict):
                    extracted = payload
            else:
                extracted = _extract_fields(res.text or "", fields, base_url=res.final_url or url)
        except Exception as exc:
            failed += 1
            rt.ctx.emit(f"详情解析失败 {url}: {exc}", level="warn", node_id=n.get("id"))
            continue
        if not extracted or all(v in ("", None, []) for v in extracted.values()):
            failed += 1
            continue
        for key, value in extracted.items():
            if overwrite or key not in item or item.get(key) in ("", None):
                item[key] = value
        ok += 1
        if delay_ms:
            time.sleep(delay_ms / 1000.0)
    rt.ctx.emit(
        f"详情补全：成功 {ok}，失败 {failed}，跳过 {skipped}",
        node_id=n.get("id"),
        data={"fetched": ok, "failed": failed, "skipped": skipped, "total": len(items)},
    )
    return {
        "status": "success",
        "message": f"补全 {ok}/{len(items)} 条",
        "output": {"fetched": ok, "failed": failed, "skipped": skipped, "total": len(items)},
    }


@node(
    "api.request",
    "API 采集",
    "采集",
    "配置方法/参数/请求头/JSON 路径，适合公开或已授权接口",
    outputs=["success", "error"],
    icon="mdi:api",
    color="#0ea5e9",
    config_schema={
        "url": {"type": "string", "title": "接口 URL"},
        "method": {"type": "string", "title": "方法", "default": "GET"},
        "json_path": {"type": "string", "title": "结果 JSON 路径", "placeholder": "$.data.list"},
        "page_param": {"type": "string", "title": "页码参数", "default": "page"},
        "cursor_path": {"type": "string", "title": "游标路径", "placeholder": "$.data.next_cursor"},
    },
)
def n_api_request(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    rt.login()
    url = str(resolve(cfg.get("url") or "", rt) or "").strip() or upstream_url(rt)
    if not url:
        raise ValueError("API 采集没有可用的上游 URL。请配置并连接上游节点，或在当前节点填写接口 URL")
    res = rt.http.request(
        str(resolve(cfg.get("method") or "GET", rt)).upper(),
        url,
        headers=resolve(cfg.get("headers") or {}, rt),
        params=resolve(cfg.get("params") or {}, rt) or None,
        json_body=resolve(cfg.get("json"), rt) if cfg.get("json") else None,
        timeout=float(resolve(cfg.get("timeout") or 30, rt)),
    )
    if res.error or res.status >= 400:
        return {"status": "error", "message": res.error or f"HTTP {res.status}"}
    data = res.json_data if res.json_data is not None else res.text
    path = cfg.get("json_path")
    extracted = json_get(data, path) if path else data
    if isinstance(extracted, dict) and cfg.get("list_path"):
        extracted = json_get(extracted, cfg["list_path"])
    rt.json_data = data
    rt.current_url = res.final_url or url
    rt.status = res.status
    rt.vars["url"] = rt.current_url
    rt.vars["json"] = data
    rt.vars["items"] = extracted if isinstance(extracted, list) else rt.vars.get("items", [])
    rt.ctx.state["json"] = data
    rt.ctx.emit(f"API {url} → {res.status}，提取 {len(extracted) if isinstance(extracted, list) else 1} 条", node_id=n.get("id"))
    return {"status": "success", "output": {"count": len(extracted) if isinstance(extracted, list) else 1, "url": rt.current_url, "json": data, "data": extracted, "headers": res.headers, "status": res.status}}


@node(
    "api.paginate",
    "API 游标分页",
    "采集",
    "按 page/offset/cursor 生成下一页请求，自动终止",
    outputs=["has_next", "done"],
    icon="mdi:page-next-outline",
    color="#0ea5e9",
    max_loops=500,
)
def n_api_paginate(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    data = rt.vars.get("json") or {}
    max_pages = int(cfg.get("max_pages") or rt.ctx.limits["max_pages"])
    rt.page_index = int(rt.vars.get("page", rt.page_index)) + 1
    cursor_path = cfg.get("cursor_path")
    cursor = json_get(data, cursor_path) if cursor_path else None
    if cursor:
        rt.vars["cursor"] = cursor
    if rt.page_index > max_pages or rt.stop_pagination:
        return {"status": "done", "message": f"分页结束，共 {rt.page_index - 1} 页"}
    base = resolve(cfg.get("url", ""), rt)
    page_param = cfg.get("page_param") or "page"
    next_url = build_page_url(base, page_param, rt.page_index)
    rt.vars["next_url"] = next_url
    rt.vars["page"] = rt.page_index
    rt.ctx.emit(f"下一页：{next_url}", node_id=n.get("id"))
    return {"status": "has_next", "output": {"next_url": next_url, "page": rt.page_index}}


# --------------------------------------------------------------------------- #
# 浏览器
# --------------------------------------------------------------------------- #
@node(
    "browser.goto",
    "浏览器访问",
    "浏览器",
    "Playwright 打开页面，支持等待策略与登录态注入",
    outputs=["success", "error"],
    icon="mdi:monitor",
    color="#8b5cf6",
    config_schema={
        "url": {"type": "string", "title": "URL"},
        "wait_until": {"type": "string", "title": "等待策略", "enum": ["load", "domcontentloaded", "networkidle"], "default": "domcontentloaded"},
        "timeout": {"type": "number", "title": "超时(ms)", "default": 30000},
    },
)
def n_browser_goto(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    raw_url = str(resolve(cfg.get("url") or "", rt) or "").strip()
    url = raw_url or upstream_url(rt)
    if not url:
        raise ValueError("浏览器访问没有可用的上游 URL。请在开始节点设置 URL 并连接到当前节点，或在当前节点填写 URL")
    try:
        browser = rt.ensure_browser()
    except Exception as exc:
        rt.ctx.emit(f"浏览器不可用，降级 HTTP：{exc}", level="warn", node_id=n.get("id"))
        res = rt.http.get(url)
        if res.error:
            return {"status": "error", "message": res.error}
        rt.set_html(res.text, url=res.final_url, status=res.status)
        return {"status": "success", "output": {"degraded": True, "url": url}}

    info = browser.goto(
        url,
        wait_until=cfg.get("wait_until") or "domcontentloaded",
        timeout=int(cfg.get("timeout") or 30000),
    )
    wait_selector = cfg.get("wait_for")
    if wait_selector:
        browser.wait_for(resolve(wait_selector, rt), timeout=int(cfg.get("wait_timeout") or 20000))
    rt.vars.pop("next_url", None)
    rt.set_html(browser.content(), url=info.get("final_url") or url, status=int(info.get("status") or 200))
    rt.ctx.emit(f"浏览器打开 {url} → {info.get('title', '')}", node_id=n.get("id"))
    return {"status": "success", "output": info}


@node("browser.wait", "等待元素", "浏览器", "等待元素出现/可见/消失，或等待网络空闲", outputs=["success", "timeout"],
      icon="mdi:timer-sand", color="#8b5cf6")
def n_browser_wait(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    browser = rt.ensure_browser()
    if cfg.get("network_idle"):
        ok = browser.wait_network_idle(int(cfg.get("timeout") or 15000))
        return {"status": "success" if ok else "timeout", "message": "networkidle" if ok else "networkidle 超时"}
    selector = resolve(cfg.get("selector", ""), rt)
    ok = browser.wait_for(
        selector,
        state=cfg.get("state") or "visible",
        timeout=int(cfg.get("timeout") or 20000),
        frame=cfg.get("frame"),
    )
    rt.ctx.emit(f"等待元素 {selector}: {'成功' if ok else '超时'}", level="info" if ok else "warn", node_id=n.get("id"))
    return {"status": "success" if ok else "timeout", "message": selector}


@node("browser.click", "点击", "浏览器", "点击元素，支持序号与 iframe", outputs=["success", "error"],
      icon="mdi:gesture-tap", color="#8b5cf6")
def n_browser_click(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    browser = rt.ensure_browser()
    selector = resolve(cfg.get("selector", ""), rt)
    ok = browser.click(selector, nth=int(cfg.get("nth") or 0), frame=cfg.get("frame"))
    if cfg.get("wait_after"):
        time.sleep(float(cfg["wait_after"]))
    rt.set_html(browser.content(), url=browser.page.url, status=200)
    return {"status": "success" if ok else "error", "message": selector}


@node("browser.input", "输入", "浏览器", "向输入框填写内容，可触发回车", outputs=["success", "error"],
      icon="mdi:form-textbox", color="#8b5cf6")
def n_browser_input(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    browser = rt.ensure_browser()
    selector = resolve(cfg.get("selector", ""), rt)
    value = resolve(str(cfg.get("value", "")), rt)
    ok = browser.fill(selector, value, nth=int(cfg.get("nth") or 0), frame=cfg.get("frame"))
    if ok and cfg.get("press_enter"):
        browser.press(selector, "Enter", frame=cfg.get("frame"))
    rt.set_html(browser.content(), url=browser.page.url, status=200)
    return {"status": "success" if ok else "error", "message": f"填入 {selector}"}


@node("browser.scroll", "滚动", "浏览器", "滚动到底部或指定像素，用于无限滚动页面", outputs=["success"],
      icon="mdi:mouse-scroll", color="#8b5cf6")
def n_browser_scroll(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    browser = rt.ensure_browser()
    times = int(cfg.get("times") or 1)
    done = browser.scroll(mode=cfg.get("mode") or "bottom", times=times, pixels=int(cfg.get("pixels") or 2000), delay=float(cfg.get("delay") or 0.8))
    rt.set_html(browser.content(), url=browser.page.url, status=200)
    rt.ctx.emit(f"滚动 {done} 次", node_id=n.get("id"))
    return {"status": "success", "output": {"scrolls": done}}


@node("browser.screenshot", "截图", "浏览器", "保存页面或元素截图（归档/审计）", outputs=["success"],
      icon="mdi:camera", color="#8b5cf6")
def n_browser_screenshot(n: dict, rt: Runtime) -> dict:
    from .browser_engine import artifact_path

    cfg = cfg_of(n)
    browser = rt.ensure_browser()
    name = cfg.get("filename") or f"shot_{datetime.utcnow().strftime('%H%M%S')}.png"
    path = artifact_path(rt.ctx.run.id, name)
    if cfg.get("selector"):
        browser.page.locator(resolve(cfg["selector"], rt)).first.screenshot(path=str(path))
    else:
        browser.screenshot(path, full_page=bool(cfg.get("full_page")))
    rt.vars["screenshot"] = str(path)
    rt.ctx.emit(f"截图已保存 {path}", node_id=n.get("id"))
    return {"status": "success", "output": {"path": str(path)}}


@node("browser.evaluate", "执行脚本", "浏览器", "在页面上下文执行 JS 并保存结果", outputs=["success", "error"],
      icon="mdi:language-javascript", color="#8b5cf6")
def n_browser_evaluate(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    browser = rt.ensure_browser()
    script = cfg.get("script") or "document.title"
    try:
        result = browser.evaluate(script)
    except Exception as exc:
        return {"status": "error", "message": str(exc)}
    rt.vars["js_result"] = result
    rt.ctx.state["js_result"] = result
    return {"status": "success", "output": {"result": result}}


# --------------------------------------------------------------------------- #
# 提取
# --------------------------------------------------------------------------- #
@node(
    "extract.list",
    "列表提取",
    "提取",
    "选择列表容器，配置字段后逐项提取为记录",
    outputs=["success", "empty"],
    icon="mdi:format-list-bulleted",
    color="#10b981",
    config_schema={
        "container": {"type": "string", "title": "列表项选择器", "placeholder": ".article-item"},
        "fields": {"type": "array", "title": "字段"},
    },
)
def n_extract_list(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    selector = resolve(_container_selector(n), rt)
    html = rt.html or ""
    blocks = _select_containers(html, selector)
    fields = resolve(cfg.get("fields") or [], rt)
    if not fields:
        # 自动推断字段
        auto = detect_repeating_pattern(html, selector)
        fields = [{"name": f["name"], "selector": f["selector"].split(">")[-1].strip(), "all": False} for f in auto.get("fields", [])]
    items: list[dict[str, Any]] = []
    base_url = rt.current_url or rt.vars.get("url", "")
    for block in blocks:
        item = _extract_fields(block, fields, base_url=base_url)
        if not item or all(v in ("", None, []) for v in item.values()):
            continue
        item["_page"] = rt.page_index
        item["_url"] = base_url
        items.append(item)
    # 兜底：无容器时按字段直接在全页提取一条
    if not blocks and fields:
        single = _extract_fields(html, fields, base_url=base_url)
        if any(v not in ("", None, []) for v in single.values()):
            single["_page"] = rt.page_index
            single["_url"] = base_url
            items = [single]
    if not items:
        rt.ctx.emit(f"列表提取为空：{selector}", level="warn", node_id=n.get("id"))
        return {"status": "empty", "message": "未匹配到列表项", "output": {"count": 0}}
    rt.ctx.items.extend(items)
    rt.ctx.state["items"] = rt.ctx.items
    rt.vars["last_items"] = items
    rt.ctx.emit(f"提取 {len(items)} 条记录（{selector}）", node_id=n.get("id"), data={"count": len(items)})
    return {"status": "success", "output": {"count": len(items), "items": items}}


@node("extract.fields", "字段提取", "提取", "提取单个页面/单条记录的字段", outputs=["success", "empty"],
      icon="mdi:form-select", color="#10b981")
def n_extract_fields(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    base_url = rt.current_url or rt.vars.get("url", "")
    item = _extract_fields(rt.html or "", resolve(cfg.get("fields") or [], rt), base_url=base_url)
    if not item:
        return {"status": "empty", "message": "无字段配置"}
    item["_url"] = base_url
    rt.vars["record"] = item
    rt.ctx.state["record"] = item
    rt.ctx.items.append(item)
    rt.ctx.emit(f"字段提取：{', '.join(item.keys())}", node_id=n.get("id"))
    return {"status": "success", "output": item}


@node("extract.links", "链接提取", "提取", "提取详情页链接，供后续循环访问", outputs=["success", "empty"],
      icon="mdi:link-variant", color="#10b981")
def n_extract_links(n: dict, rt: Runtime) -> dict:
    from urllib.parse import urljoin

    cfg = cfg_of(n)
    selector = resolve(cfg.get("selector") or "a", rt)
    links = extract_css(rt.html or "", selector, attr=cfg.get("attr") or "href", all_matches=True)
    base = rt.current_url or ""
    links = [urljoin(base, l) for l in links if l]
    pattern = cfg.get("pattern")
    if pattern:
        links = [l for l in links if re.search(pattern, l)]
    links = list(dict.fromkeys(links))
    limit = int(cfg.get("limit") or 0)
    if limit:
        links = links[:limit]
    rt.vars["links"] = links
    rt.ctx.state["links"] = links
    rt.ctx.emit(f"提取 {len(links)} 个链接", node_id=n.get("id"))
    return {"status": "success" if links else "empty", "output": {"count": len(links), "links": links[:50]}}


@node("extract.json", "JSON 提取", "提取", "识别上游 JSON 内容，按路径提取对象、列表或值", outputs=["success", "empty"],
      icon="mdi:code-json", color="#10b981", config_schema={
          "source": {"type": "string", "title": "数据来源", "placeholder": "留空自动识别上游 JSON"},
          "path": {"type": "string", "title": "提取路径", "placeholder": "$.data.items"},
          "fields": {"type": "array", "title": "输出字段"},
          "lists": {"type": "array", "title": "多个列表的独立提取规则"},
          "filter": {"type": "object", "title": "所选记录"},
      })
def n_extract_json(n: dict, rt: Runtime) -> dict:
    from .data_shape import discover_json_lists, map_record, read_json_source, record_selected
    from .selector import json_matches

    cfg = cfg_of(n)
    data = read_json_source(rt, cfg)
    candidates = discover_json_lists(data)
    path = resolve(cfg.get("path") or (candidates[0]["path"] if candidates else "$"), rt)
    mapping = resolve(cfg.get("fields") or [], rt)
    rules = cfg.get("lists") or [{"id": "default", "path": path}]
    if not isinstance(rules, list):
        raise ValueError("多列表提取规则必须是数组")
    items: list[dict[str, Any]] = []
    list_outputs: dict[str, Any] = {}
    values: dict[str, Any] = {}
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError("每个列表规则必须是对象")
        list_id = str(rule.get("id") or "").strip()
        if not list_id or list_id in list_outputs:
            raise ValueError("每个列表必须有不重复的标识 ID")
        rule_path = str(resolve(rule.get("path") or "$", rt))
        matches = json_matches(data, rule_path)
        if not matches:
            raise ValueError(f"JSON 提取路径不存在: {rule_path}")
        fields = resolve(rule.get("fields", mapping), rt)
        if not isinstance(fields, list):
            raise ValueError(f"列表 {list_id} 的字段映射必须是数组")
        selected = []
        row_index = 0
        for value, source_key in matches:
            rows = value if isinstance(value, list) else [value]
            for index, row in enumerate(rows):
                current_index = row_index
                row_index += 1
                if not record_selected(row, current_index, rule.get("filter", cfg.get("filter"))):
                    continue
                if ("fields" in rule or "fields" in cfg) and not fields:
                    continue
                key = source_key if source_key is not None else index
                selected.append(map_record(row, fields, key) if fields else (dict(row) if isinstance(row, dict) else {"value": row}))
        list_outputs[list_id] = {"path": rule_path, "count": len(selected), "items": selected}
        constrained = "fields" in rule or "fields" in cfg or rule.get("filter", cfg.get("filter")) is not None
        values[list_id] = selected if constrained else matches[0][0] if len(matches) == 1 else [value for value, _ in matches]
        items.extend(selected)
    if isinstance(rt.input, dict) and isinstance(rt.input.get("items"), list) and rt.ctx.items == rt.input["items"]:
        rt.ctx.items = list(items)
    else:
        rt.ctx.items.extend(items)
    rt.ctx.state["items"] = rt.ctx.items
    rt.vars["last_items"] = items
    rt.ctx.emit(f"JSON 提取 {len(items)} 条，{len(list_outputs)} 个列表（{'自动识别' if not cfg.get('path') and not cfg.get('lists') else '指定规则'}）", node_id=n.get("id"))
    detected = [{key: candidate[key] for key in ("id", "path", "kind", "count", "fields")} for candidate in candidates]
    return {"status": "success" if items else "empty", "output": {"count": len(items), "items": items, "value": values.get("default", values), "lists": list_outputs, "detected_lists": detected}}


# --------------------------------------------------------------------------- #
# 分页
# --------------------------------------------------------------------------- #
@node(
    "paginate",
    "自动翻页",
    "分页",
    "自动识别下一页/页码/无限滚动，支持最大页数与重复页检测",
    outputs=["has_next", "done"],
    icon="mdi:page-next",
    color="#ec4899",
    max_loops=500,
    config_schema={
        "mode": {"type": "string", "title": "模式", "enum": ["auto", "link", "click", "url_param", "scroll"], "default": "auto"},
        "max_pages": {"type": "number", "title": "最大页数", "default": 20},
        "selector": {"type": "string", "title": "下一页选择器（可选）"},
        "param": {"type": "string", "title": "页码参数（可选）"},
    },
)
def n_paginate(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    max_pages = int(cfg.get("max_pages") or rt.ctx.limits["max_pages"])
    html = rt.html or ""
    digest = content_hash(html)
    if digest in rt.visited_hashes:
        rt.ctx.emit("检测到重复页面，停止翻页", level="warn", node_id=n.get("id"))
        return {"status": "done", "message": "重复页面"}
    rt.visited_hashes.add(digest)
    rt.ctx.pages = max(rt.ctx.pages, rt.page_index)

    if rt.page_index >= max_pages or not rt.ctx.budget_left():
        return {"status": "done", "message": f"达到最大页数 {max_pages}"}
    if cfg.get("stop_expression") and _safe_bool(str(cfg["stop_expression"]), rt):
        return {"status": "done", "message": "满足停止条件"}

    mode = (cfg.get("mode") or "auto").lower()
    rules = detect_pagination(html, rt.current_url) if mode == "auto" else []
    picked = rules[0] if rules else None
    if mode in ("link", "click", "url_param", "scroll"):
        picked = next((r for r in rules if r.mode == mode), None)
    if picked:
        rt.vars["pagination_rule"] = picked.to_dict()

    next_url = ""
    if mode == "url_param" or (picked and picked.mode == "url_param"):
        param = cfg.get("param") or (picked.param if picked else "") or "page"
        next_url = build_page_url(rt.current_url, param, rt.page_index + 1)
    elif picked and picked.mode == "link":
        next_url = picked.next_url
    elif picked and picked.mode == "click":
        selector = cfg.get("selector") or picked.selector
        try:
            browser = rt.ensure_browser()
            ok = browser.click(selector, timeout=10000)
            if ok:
                browser.wait_network_idle(8000)
                rt.set_html(browser.content(), url=browser.page.url, status=200)
                rt.page_index += 1
                rt.ctx.emit(f"点击下一页（{selector}）", node_id=n.get("id"))
                return {"status": "has_next", "output": {"mode": "click", "page": rt.page_index}}
        except Exception as exc:
            rt.ctx.emit(f"翻页点击失败：{exc}", level="warn", node_id=n.get("id"))
        return {"status": "done", "message": "点击翻页失败"}
    elif picked and picked.mode == "scroll" or mode == "scroll":
        selector = cfg.get("selector") or (picked.selector if picked else "")
        try:
            browser = rt.ensure_browser()
            if selector and browser.click(selector, timeout=5000):
                pass
            browser.scroll(mode="bottom", times=int(cfg.get("scroll_times") or 2))
            browser.wait_network_idle(6000)
            rt.set_html(browser.content(), url=browser.page.url, status=200)
            rt.page_index += 1
            return {"status": "has_next", "output": {"mode": "scroll", "page": rt.page_index}}
        except Exception as exc:
            rt.ctx.emit(f"滚动加载失败：{exc}", level="warn", node_id=n.get("id"))
        return {"status": "done", "message": "滚动翻页结束"}

    if next_url:
        rt.vars["next_url"] = next_url
        rt.ctx.state["next_url"] = next_url
        rt.page_index += 1
        resolved = resolve(cfg.get("url", ""), rt) or rt.vars.get("start_url") or rt.current_url
        if cfg.get("url"):
            rt.vars["next_url"] = build_page_url(str(resolved), (picked.param if picked else "page") or "page", rt.page_index)
        rt.ctx.emit(f"下一页 → {rt.vars['next_url']}", node_id=n.get("id"))
        return {"status": "has_next", "output": {"next_url": rt.vars["next_url"], "page": rt.page_index}}

    rt.ctx.emit("未识别到下一页", level="warn", node_id=n.get("id"))
    return {"status": "done", "message": "未识别到下一页"}


# --------------------------------------------------------------------------- #
# 数据处理
# --------------------------------------------------------------------------- #
@node(
    "data.split",
    "拆分文本条目",
    "数据",
    "从参数或文本中按正则提取多个值（如批量 URL），生成记录列表",
    outputs=["success", "empty"],
    icon="mdi:format-list-checks",
    color="#14b8a6",
    config_schema={
        "source": {"type": "string", "title": "文本模板", "placeholder": "{{params.urls}}"},
        "field": {"type": "string", "title": "写入字段", "default": "url"},
        "pattern": {"type": "string", "title": "匹配正则", "default": r"https?://[^\s,，;；]+"},
        "copy_to": {"type": "array", "title": "复制到其它字段", "description": "可选，如 [\"id\"]，便于后续用 clean 正则派生"},
        "limit": {"type": "number", "title": "最多条数", "default": 500},
    },
)
def n_data_split(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    raw = resolve(str(cfg.get("source") or "{{params.urls}}"), rt)
    if isinstance(raw, (dict, list)):
        raw = json.dumps(raw, ensure_ascii=False)
    raw = str(raw or "")
    field = str(cfg.get("field") or "url")
    pattern = str(cfg.get("pattern") or r"https?://[^\s,，;；]+")
    copy_to = resolve(cfg.get("copy_to") or [], rt) or []
    limit = int(resolve(cfg.get("limit") or 500, rt))
    try:
        matched = [m.group(0) for m in re.finditer(pattern, raw)]
    except re.error as exc:
        raise ValueError(f"拆分正则不合法: {exc}") from exc
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for value in matched:
        value = value.strip().strip("\"'<>")
        if not value or value in seen:
            continue
        seen.add(value)
        item: dict[str, Any] = {field: value}
        for key in copy_to if isinstance(copy_to, list) else []:
            if isinstance(key, str) and key and key != field:
                item[key] = value
        items.append(item)
        if limit > 0 and len(items) >= limit:
            break
    if not items:
        return {"status": "empty", "message": "没有匹配到条目", "output": {"count": 0}}
    rt.ctx.items = items
    rt.ctx.state["items"] = items
    rt.vars["last_items"] = items
    rt.ctx.emit(f"拆分出 {len(items)} 条", node_id=n.get("id"))
    return {"status": "success", "output": {"count": len(items), "sample": items[:3]}}


@node(
    "data.regex_list",
    "正则提取列表",
    "数据",
    "从记录的文本字段中提取所有匹配（例如正文中的图片/视频 URL）写入列表字段",
    outputs=["success"],
    icon="mdi:format-list-group",
    color="#14b8a6",
    config_schema={
        "source_field": {"type": "string", "title": "源字段", "default": "content_html"},
        "pattern": {"type": "string", "title": "提取正则", "default": r"https?://[^\s\"'<>]+\.(?:jpe?g|png|gif|webp|bmp|mp4|mov|webm|m3u8)(?:\?[^\s\"'<>]*)?"},
        "target_field": {"type": "string", "title": "写入字段", "default": "media_urls"},
        "limit": {"type": "number", "title": "单条最多匹配数", "default": 500},
    },
)
def n_data_regex_list(n: dict, rt: Runtime) -> dict:
    from html import unescape

    cfg = cfg_of(n)
    source_field = str(cfg.get("source_field") or "content_html")
    pattern = str(cfg.get("pattern") or r"https?://[^\s\"'<>]+\.(?:jpe?g|png|gif|webp|bmp|mp4|mov|webm|m3u8)")
    target_field = str(cfg.get("target_field") or "media_urls")
    limit = int(resolve(cfg.get("limit") or 500, rt))
    try:
        regex = re.compile(pattern, re.I)
    except re.error as exc:
        raise ValueError(f"提取正则不合法: {exc}") from exc
    total = 0
    for item in rt.ctx.items or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get(source_field) or "")
        values: list[str] = []
        seen: set[str] = set()
        for match in regex.finditer(text):
            value = unescape(match.group(0)).strip().rstrip(".,);")
            if not value or value in seen:
                continue
            seen.add(value)
            values.append(value)
            if limit > 0 and len(values) >= limit:
                break
        item[target_field] = values
        total += len(values)
    rt.ctx.emit(f"提取到 {total} 个列表项（{source_field} → {target_field}）", node_id=n.get("id"))
    return {"status": "success", "output": {"count": total}}


@node(
    "data.expand",
    "展开列表",
    "数据",
    "把记录中的列表/多值字段展开成多条记录，复制其余字段（如把每篇文章的多张图片拆成媒体记录）",
    outputs=["success", "empty"],
    icon="mdi:unfold-more-horizontal",
    color="#14b8a6",
    config_schema={
        "fields": {"type": "array", "title": "展开字段", "default": ["media_urls"]},
        "target_field": {"type": "string", "title": "写入字段", "default": "url"},
        "keep_fields": {"type": "array", "title": "保留字段（可选）", "description": "只保留这些字段到展开后的记录，减少内存；留空则复制全部字段"},
        "split_pattern": {"type": "string", "title": "字符串拆分正则（可选）"},
        "filter_pattern": {"type": "string", "title": "值过滤正则（可选）"},
        "limit": {"type": "number", "title": "最多展开条数", "default": 2000},
    },
)
def n_data_expand(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    raw_fields = cfg.get("fields") or cfg.get("field") or ["media_urls"]
    fields = [raw_fields] if isinstance(raw_fields, str) else [str(f) for f in raw_fields if f]
    target_field = str(cfg.get("target_field") or "url")
    split_pattern = str(cfg.get("split_pattern") or "")
    filter_pattern = str(cfg.get("filter_pattern") or "")
    limit = int(resolve(cfg.get("limit") or 2000, rt))
    filt = re.compile(filter_pattern, re.I) if filter_pattern else None
    expanded: list[dict[str, Any]] = []
    for item in rt.ctx.items or []:
        if not isinstance(item, dict):
            continue
        for field in fields:
            raw = item.get(field)
            values: list[Any]
            if isinstance(raw, list):
                values = raw
            elif isinstance(raw, str) and raw.strip():
                values = [v for v in re.split(split_pattern, raw) if v.strip()] if split_pattern else [raw]
            else:
                continue
            for value in values:
                if not isinstance(value, str):
                    continue
                value = value.strip()
                if not value or (filt and not filt.search(value)):
                    continue
                new_item = {k: item.get(k) for k in (cfg.get("keep_fields") or []) if k in item} if cfg.get("keep_fields") else dict(item)
                if not cfg.get("keep_fields"):
                    for f in fields:
                        new_item.pop(f, None)
                new_item[target_field] = value
                expanded.append(new_item)
                if limit > 0 and len(expanded) >= limit:
                    break
            if limit > 0 and len(expanded) >= limit:
                break
        if limit > 0 and len(expanded) >= limit:
            break
    rt.ctx.items = expanded
    rt.ctx.state["items"] = expanded
    rt.vars["last_items"] = expanded
    if not expanded:
        rt.ctx.emit("展开后没有条目", level="warn", node_id=n.get("id"))
        return {"status": "empty", "message": "没有可展开的值", "output": {"count": 0}}
    rt.ctx.emit(f"展开为 {len(expanded)} 条", node_id=n.get("id"))
    return {"status": "success", "output": {"count": len(expanded), "sample": expanded[:3]}}


@node("data.clean", "清洗规则", "数据", "去空格、正则替换、日期格式化、类型转换", outputs=["success"],
      icon="mdi:broom", color="#14b8a6")
def n_data_clean(n: dict, rt: Runtime) -> dict:
    from ..data.pipeline import clean_value

    cfg = cfg_of(n)
    target = cfg.get("scope") or "items"
    rules = cfg.get("rules") or {}
    count = 0
    if target == "items":
        for item in rt.ctx.items:
            for key, rule in rules.items():
                if key in item:
                    item[key] = clean_value(item[key], rule)
                    count += 1
    elif target == "last_items":
        # 只清洗最近一次 extract 得到的那批对象（引用与 ctx.items 相同）
        for item in rt.vars.get("last_items") or []:
            if not isinstance(item, dict):
                continue
            for key, rule in rules.items():
                if key in item:
                    item[key] = clean_value(item[key], rule)
                    count += 1
    elif target == "record" and isinstance(rt.vars.get("record"), dict):
        rec = rt.vars["record"]
        for key, rule in rules.items():
            if key in rec:
                rec[key] = clean_value(rec[key], rule)
                count += 1
    rt.ctx.emit(f"清洗 {count} 个字段", node_id=n.get("id"))
    return {"status": "success", "output": {"cleaned": count}}


@node("data.map", "字段映射", "数据", "原始字段映射为业务标准字段", outputs=["success"],
      icon="mdi:swap-horizontal", color="#14b8a6")
def n_data_map(n: dict, rt: Runtime) -> dict:
    from ..data.pipeline import apply_mapping

    cfg = cfg_of(n)
    mapping = cfg.get("mapping") or []
    rt.ctx.items = [apply_mapping(item, mapping) for item in rt.ctx.items]
    rt.ctx.state["items"] = rt.ctx.items
    rt.ctx.emit(f"映射 {len(rt.ctx.items)} 条", node_id=n.get("id"))
    return {"status": "success", "output": {"count": len(rt.ctx.items)}}


@node("data.filter", "过滤", "数据", "按条件过滤记录", outputs=["success"],
      icon="mdi:filter-variant", color="#14b8a6")
def n_data_filter(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    field = cfg.get("field")
    op = cfg.get("op", "contains")
    value = str(cfg.get("value", ""))
    before = len(rt.ctx.items)
    if not field:
        return {"status": "success", "output": {"kept": before}}

    def keep(item: dict) -> bool:
        v = str(item.get(field, ""))
        if op == "contains":
            return value in v
        if op == "equals":
            return v == value
        if op == "regex":
            return bool(re.search(value, v))
        if op == "not_empty":
            return bool(v.strip())
        if op == "gt":
            try:
                return float(v) > float(value)
            except ValueError:
                return False
        if op == "lt":
            try:
                return float(v) < float(value)
            except ValueError:
                return False
        return True

    rt.ctx.items = [it for it in rt.ctx.items if keep(it)]
    rt.ctx.emit(f"过滤：{before} → {len(rt.ctx.items)}", node_id=n.get("id"))
    return {"status": "success", "output": {"kept": len(rt.ctx.items)}}


@node("data.dedupe", "去重", "数据", "按主键/唯一字段组合/内容哈希去重", outputs=["success"],
      icon="mdi:content-duplicate", color="#14b8a6")
def n_data_dedupe(n: dict, rt: Runtime) -> dict:
    from ..data.pipeline import dedupe_items

    cfg = cfg_of(n)
    before = len(rt.ctx.items)
    rt.ctx.items = dedupe_items(rt.ctx.items, cfg.get("fields") or [])
    rt.ctx.emit(f"去重：{before} → {len(rt.ctx.items)}", node_id=n.get("id"))
    return {"status": "success", "output": {"removed": before - len(rt.ctx.items)}}


@node("data.validate", "数据校验", "数据", "必填、类型、长度、正则与自定义规则", outputs=["success", "invalid"],
      icon="mdi:check-decagram", color="#14b8a6")
def n_data_validate(n: dict, rt: Runtime) -> dict:
    from ..data.pipeline import validate_item

    cfg = cfg_of(n)
    schema = cfg.get("schema") or []
    valid, invalid = [], []
    for item in rt.ctx.items:
        ok, errors = validate_item(item, schema)
        if ok:
            valid.append(item)
        else:
            item["_validation_errors"] = errors
            invalid.append(item)
    if cfg.get("drop_invalid", True):
        rt.ctx.items = valid
    rt.ctx.emit(f"校验：有效 {len(valid)}，无效 {len(invalid)}", node_id=n.get("id"))
    return {"status": "success", "output": {"valid": len(valid), "invalid": len(invalid)}}


@node("data.diff", "查新增", "数据", "按唯一字段和已入库记录比对，只保留这次新出现的条目", outputs=["success", "empty"],
      icon="mdi:database-search", color="#0f766e", config_schema={
          "fields": {"type": "array", "title": "比对字段", "default": ["url"]},
      })
def n_data_diff(n: dict, rt: Runtime) -> dict:
    from sqlalchemy import select as _select

    from ..data.pipeline import compute_unique_key
    from ..models import Record

    cfg = cfg_of(n)
    fields = cfg.get("fields") or cfg.get("unique_fields") or ["url"]
    before = len(rt.ctx.items)
    if before == 0:
        rt.ctx.emit("没有待比对记录", level="warn", node_id=n.get("id"))
        return {"status": "empty", "message": "没有待比对记录", "output": {"count": 0}}

    keyed = [(compute_unique_key(it, fields), it) for it in rt.ctx.items]
    keys = [k for k, _ in keyed]
    existing = set(
        rt.ctx.db.execute(
            _select(Record.unique_key).where(
                Record.tenant_id == rt.ctx.run.tenant_id,
                Record.project_id == rt.ctx.run.project_id,
                Record.unique_key.in_(keys),
                Record.is_current.is_(True),
            )
        ).scalars().all()
    )
    fresh = [it for k, it in keyed if k not in existing]
    rt.ctx.items = fresh
    rt.ctx.state["items"] = fresh
    rt.ctx.emit(
        f"查新增：{before} 条中 {len(fresh)} 条是新的",
        node_id=n.get("id"),
        data={"fresh": len(fresh), "existing": before - len(fresh)},
    )
    if not fresh:
        return {"status": "empty", "message": "没有新增", "output": {"count": 0, "existing": before}}
    return {"status": "success", "output": {"count": len(fresh), "existing": before - len(fresh)}}




@node("data.store", "保存数据", "数据", "写入统一数据记录模型，支持增量与版本", outputs=["success"],
      icon="mdi:database-plus", color="#0d9488", config_schema={
          "source": {"type": "string", "title": "保存来源", "placeholder": "留空沿用已提取记录"},
          "fields": {"type": "array", "title": "保存字段格式"},
          "format": {"type": "object", "title": "记录 JSON 模板"},
          "filter": {"type": "object", "title": "所选记录"},
          "policy": {"type": "object", "title": "数据策略"},
          "clear": {"type": "boolean", "title": "入库后清空内存", "default": True},
      })
def n_data_store(n: dict, rt: Runtime) -> dict:
    from ..data.pipeline import store_items
    from .data_shape import storage_records

    cfg = cfg_of(n)
    policy = dict((rt.ctx.project.config or {}).get("data_policy") or {})
    policy.update(cfg.get("policy") or {})
    items = storage_records(rt, cfg)
    if cfg.get("limit"):
        items = items[: int(resolve(cfg["limit"], rt))]
    stats = store_items(
        rt.ctx.db,
        tenant_id=rt.ctx.run.tenant_id,
        project_id=rt.ctx.run.project_id,
        task_id=rt.ctx.run.task_id,
        run_id=rt.ctx.run.id,
        items=items,
        source_url=rt.current_url or rt.vars.get("url", ""),
        policy=policy,
        task_version=rt.ctx.run.workflow_version or 1,
    )
    for k in ("created", "updated", "unchanged", "skipped", "errors"):
        rt.ctx.stats[k] = rt.ctx.stats.get(k, 0) + stats.get(k, 0)
    rt.ctx.emit(
        f"入库：新增 {stats['created']}，更新 {stats['updated']}，未变 {stats['unchanged']}",
        node_id=n.get("id"),
        data=stats,
    )
    if cfg.get("clear", True):
        rt.ctx.items = []
        rt.ctx.state["items"] = []
    return {"status": "success", "output": {**stats, "sample": items[:3]}}


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #
@node(
    "storage.upload",
    "上传到存储",
    "工具",
    "把爬到的图片/视频及其他本地文件上传到 FTP/SFTP/SMB/NFS，自动创建远端目录，可上传后删本地",
    outputs=["success", "empty", "error"],
    icon="mdi:cloud-upload",
    color="#0ea5e9",
    config_schema={
        "protocol": {"type": "string", "title": "协议", "enum": ["ftp", "sftp", "smb", "nfs"], "default": "sftp"},
        "host": {"type": "string", "title": "主机"},
        "port": {"type": "number", "title": "端口（FTP 21 / SFTP 22）"},
        "username": {"type": "string", "title": "用户名"},
        "password": {"type": "string", "title": "密码"},
        "share": {"type": "string", "title": "SMB 共享名"},
        "export": {"type": "string", "title": "NFS 导出路径", "placeholder": "/export/data"},
        "remote_dir": {"type": "string", "title": "远端目录模板", "default": "/upload/{{date}}", "placeholder": "可写 {{record.title}} 按记录分目录"},
        "filename": {"type": "string", "title": "远端文件名模板（可选）", "placeholder": "{{record.title}}.mp4"},
        "path_field": {"type": "string", "title": "本地路径字段（留空自动识别）", "placeholder": "local_path"},
        "limit": {"type": "number", "title": "最多上传文件数", "default": 50},
        "delete_after": {"type": "boolean", "title": "上传后删除本地文件", "default": True},
    },
)
def n_storage_upload(n: dict, rt: Runtime) -> dict:
    import os
    import shutil
    import subprocess
    import tempfile
    from datetime import datetime
    from pathlib import Path

    cfg = cfg_of(n)
    protocol = str(cfg.get("protocol") or "sftp").lower()
    host = str(cfg.get("host") or "").strip()
    port = int(cfg.get("port") or (21 if protocol == "ftp" else 22))
    username = str(cfg.get("username") or "")
    password = str(cfg.get("password") or "")
    remote_tpl = str(cfg.get("remote_dir") or "/upload")
    name_tpl = str(cfg.get("filename") or "")
    path_field = str(cfg.get("path_field") or "").strip()
    limit = int(cfg.get("limit") or 50)
    delete_after = bool(cfg.get("delete_after", True))
    share = str(cfg.get("share") or "").strip()
    export = str(cfg.get("export") or "").strip()

    def resolve_remote_dir(item: dict) -> str:
        rt.record = item
        value = str(resolve(remote_tpl, rt) or "/upload")
        value = value.replace("{{date}}", datetime.now().strftime("%Y-%m-%d"))
        parts = [_safe_upload_name(part) for part in value.replace("\\", "/").strip("/").split("/") if part]
        # SMB 服务对路径字节长度有限制（长中文标题会报 STATUS_OBJECT_NAME_INVALID），
        # 对 SMB 远端目录整体按 UTF-8 字节数截断最后一段，保留可上传性。
        max_bytes = int(cfg.get("max_path_bytes") or (190 if protocol == "smb" else 0))
        if max_bytes > 0:
            def _join_len(ps: list[str]) -> int:
                return len("/".join(ps).encode("utf-8"))

            while parts and _join_len(parts) > max_bytes:
                last = parts[-1]
                while last and _join_len(parts[:-1] + [last]) > max_bytes:
                    last = last[:-1]
                last = last.strip(" .")
                if last:
                    parts[-1] = last
                else:
                    parts.pop()
        return "/" + "/".join(parts) if parts else "/"

    if not host:
        return {"status": "error", "message": "未配置存储主机 host"}

    # ---- 收集待上传文件 ----
    jobs: list[tuple[dict, str, str]] = []
    seen: set[str] = set()

    def _pick(item: dict) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        if path_field:
            v = item.get(path_field)
            if isinstance(v, str) and os.path.isfile(v):
                found.append((path_field, v))
            return found
        for k, v in item.items():
            if isinstance(v, str) and v and len(v) < 1024 and os.path.isfile(v):
                found.append((k, v))
        return found

    for item in (rt.ctx.items or []):
        if not isinstance(item, dict):
            continue
        for field, local in _pick(item):
            if local in seen:
                continue
            seen.add(local)
            jobs.append((item, field, local))
            if len(jobs) >= limit:
                break
        if len(jobs) >= limit:
            break
    if not jobs and isinstance(rt.record, dict):
        for field, local in _pick(rt.record):
            jobs.append((rt.record, field, local))

    if not jobs:
        rt.ctx.emit("没有找到可上传的本地文件", level="warn", node_id=n.get("id"))
        return {"status": "empty", "message": "没有本地文件可上传"}

    # ---- 协议实现 ----
    def _dirs(p: str) -> list[str]:
        return [x for x in p.strip("/").split("/") if x]

    def ftp_put(local: str, name: str, remote_dir: str) -> str:
        from ftplib import FTP, FTP_TLS, error_perm

        c = FTP_TLS() if cfg.get("tls") else FTP()
        c.connect(host, port, timeout=30)
        c.login(username or "anonymous", password or "")
        if cfg.get("tls"):
            c.prot_p()
        c.cwd("/")
        for part in _dirs(remote_dir):
            try:
                c.cwd(part)
            except error_perm:
                c.mkd(part)
                c.cwd(part)
        with open(local, "rb") as fh:
            c.storbinary(f"STOR {name}", fh)
        try:
            c.quit()
        except Exception:
            c.close()
        return f"{remote_dir.rstrip('/')}/{name}"

    def sftp_put(local: str, name: str, remote_dir: str) -> str:
        import paramiko

        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh.connect(host, port=port, username=username, password=password, timeout=30,
                    look_for_keys=False, allow_agent=False)
        try:
            sftp = ssh.open_sftp()
            cur = ""
            for part in _dirs(remote_dir):
                cur = f"{cur}/{part}"
                try:
                    sftp.stat(cur)
                except IOError:
                    sftp.mkdir(cur)
            dest = f"{remote_dir.rstrip('/')}/{name}"
            sftp.put(local, dest)
            sftp.close()
            return dest
        finally:
            ssh.close()

    smb_cache: dict[tuple[str, str, str], tuple[Any, Any, Any]] = {}

    def _get_smb_tree():
        import uuid

        from smbprotocol.connection import Connection
        from smbprotocol.session import Session
        from smbprotocol.tree import TreeConnect

        key = (host, share, username)
        if key not in smb_cache:
            conn = Connection(uuid.uuid4(), host, 445)
            conn.connect()
            sess = Session(conn, username=username or None, password=password or None)
            sess.connect()
            tree = TreeConnect(sess, f"\\\\{host}\\{share}")
            tree.connect()
            smb_cache[key] = (conn, sess, tree)
        return smb_cache[key][2]

    def _close_smb() -> None:
        for conn, sess, tree in list(smb_cache.values()):
            for obj, meth in ((tree, "disconnect"), (sess, "disconnect"), (conn, "disconnect")):
                try:
                    getattr(obj, meth)()
                except Exception:
                    pass
        smb_cache.clear()

    def smb_put(local: str, name: str, remote_dir: str) -> str:
        from smbprotocol.open import (
            CreateDisposition, CreateOptions, DirectoryAccessMask, FileAttributes,
            FilePipePrinterAccessMask, ImpersonationLevel, Open, ShareAccess,
        )

        tree = _get_smb_tree()
        rel = ""
        for part in _dirs(remote_dir):
            rel = f"{rel}\\{part}" if rel else part
            try:
                h = Open(tree, rel)
                h.create(
                    ImpersonationLevel.Impersonation,
                    DirectoryAccessMask.FILE_LIST_DIRECTORY,
                    FileAttributes.FILE_ATTRIBUTE_DIRECTORY,
                    ShareAccess.FILE_SHARE_READ | ShareAccess.FILE_SHARE_WRITE | ShareAccess.FILE_SHARE_DELETE,
                    CreateDisposition.FILE_OPEN,
                    CreateOptions.FILE_DIRECTORY_FILE,
                )
                h.close()
            except Exception:
                h = Open(tree, rel)
                h.create(
                    ImpersonationLevel.Impersonation,
                    DirectoryAccessMask.FILE_LIST_DIRECTORY | DirectoryAccessMask.FILE_ADD_FILE,
                    FileAttributes.FILE_ATTRIBUTE_DIRECTORY,
                    ShareAccess.FILE_SHARE_READ | ShareAccess.FILE_SHARE_WRITE | ShareAccess.FILE_SHARE_DELETE,
                    CreateDisposition.FILE_OPEN_IF,
                    CreateOptions.FILE_DIRECTORY_FILE,
                )
                h.close()
        rel_file = f"{rel}\\{name}" if rel else name
        with open(local, "rb") as fh:
            data = fh.read()
        h = Open(tree, rel_file)
        h.create(
            ImpersonationLevel.Impersonation,
            FilePipePrinterAccessMask.FILE_WRITE_DATA | FilePipePrinterAccessMask.FILE_READ_ATTRIBUTES,
            FileAttributes.FILE_ATTRIBUTE_NORMAL,
            ShareAccess.FILE_SHARE_READ,
            CreateDisposition.FILE_OVERWRITE_IF,
            CreateOptions.FILE_NON_DIRECTORY_FILE,
        )
        offset = 0
        while offset < len(data):
            chunk = data[offset:offset + 65536]
            h.write(chunk, offset=offset)
            offset += len(chunk)
        h.close()
        return f"\\\\{host}\\{share}" + ("\\" + rel if rel else "") + "\\" + name

    nfs_mnt_holder: dict[str, str] = {}

    def nfs_put(local: str, name: str, remote_dir: str) -> str:
        if not nfs_mnt_holder:
            mnt = tempfile.mkdtemp(prefix="nfs-")
            src = f"{host}:{export}"
            opts = str(cfg.get("nfs_options") or "vers=3,nolock,proto=tcp")
            subprocess.run(["mount", "-t", "nfs", "-o", opts, src, mnt], check=True, timeout=60)
            nfs_mnt_holder["mnt"] = mnt
        mnt = nfs_mnt_holder["mnt"]
        dest = Path(mnt) / remote_dir.strip("/") / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(local, dest)
        return str(Path(remote_dir.rstrip("/")) / name)

    put = {"ftp": ftp_put, "sftp": sftp_put, "smb": smb_put, "nfs": nfs_put}.get(protocol)
    if put is None:
        return {"status": "error", "message": f"不支持的协议 {protocol}"}

    ok, failed = 0, 0
    last_dir = ""
    try:
        for item, field, local in jobs:
            rt.record = item
            item_dir = resolve_remote_dir(item)
            last_dir = item_dir
            if name_tpl:
                name = str(resolve(name_tpl, rt) or os.path.basename(local))
            else:
                name = os.path.basename(local)
            name = _safe_upload_name(name)
            try:
                remote = put(local, name, item_dir)
                ok += 1
                item["uploaded"] = True
                item[f"{field}_remote"] = remote
                if delete_after:
                    try:
                        os.remove(local)
                        item[f"{field}_deleted"] = True
                    except OSError:
                        pass
                rt.ctx.emit(f"上传 {name} → {remote}", node_id=n.get("id"))
            except Exception as exc:  # noqa: BLE001
                failed += 1
                item["upload_error"] = str(exc)[:200]
                rt.ctx.emit(f"上传失败 {name}: {exc}", level="warn", node_id=n.get("id"))
    finally:
        if nfs_mnt_holder:
            try:
                subprocess.run(["umount", nfs_mnt_holder["mnt"]], timeout=60, check=False)
                os.rmdir(nfs_mnt_holder["mnt"])
            except Exception:
                pass
        _close_smb()

    return {
        "status": "success" if ok else "error",
        "output": {"uploaded": ok, "failed": failed, "protocol": protocol, "remote_dir": last_dir},
        "message": f"上传 {ok} 个，失败 {failed} 个",
    }


@node(
    "media.hls",
    "视频下载(HLS)",
    "工具",
    "解析视频页/m3u8 地址，并发下载分片并用 ffmpeg 合并成 mp4，写回 video_path",
    outputs=["success", "empty", "error"],
    icon="mdi:movie-open",
    color="#8b5cf6",
    config_schema={
        "url_field": {"type": "string", "title": "URL 字段", "default": "url"},
        "urls": {"type": "string", "title": "直接给地址（逗号/换行分隔）"},
        "subdir": {"type": "string", "title": "保存子目录", "default": "videos"},
        "limit": {"type": "number", "title": "最多下载多少个", "default": 1},
        "jobs": {"type": "number", "title": "分片并发数", "default": 6},
        "filename": {"type": "string", "title": "文件名模板（留空用标题）"},
        "force_ffmpeg": {"type": "boolean", "title": "强制 ffmpeg 直抓", "default": False},
        "keep_ts": {"type": "boolean", "title": "保留分片目录", "default": False},
    },
)
def n_media_hls(n: dict, rt: Runtime) -> dict:
    from pathlib import Path

    from ..config import settings
    from .hls_dl import download

    cfg = cfg_of(n)
    url_field = str(cfg.get("url_field") or "url")
    subdir = str(cfg.get("subdir") or "videos")
    limit = int(cfg.get("limit") or 1)
    jobs = int(cfg.get("jobs") or 6)
    force_ffmpeg = bool(cfg.get("force_ffmpeg", False))
    keep_ts = bool(cfg.get("keep_ts", False))
    name_tpl = cfg.get("filename")

    target_dir = settings.artifact_dir / subdir
    target_dir.mkdir(parents=True, exist_ok=True)

    targets: list[tuple[dict, str]] = []
    for item in rt.ctx.items or []:
        if not isinstance(item, dict):
            continue
        raw = item.get(url_field) or item.get("url")
        if isinstance(raw, str) and raw.startswith(("http://", "https://")):
            targets.append((item, raw))
    if not targets and isinstance(rt.record, dict):
        raw = rt.record.get(url_field) or rt.record.get("url")
        if isinstance(raw, str) and raw.startswith(("http://", "https://")):
            targets.append((rt.record, raw))
    if not targets:
        # 直接给地址（逗号/换行分隔），独立运行用
        import re as _re

        raw_urls = str(resolve(cfg.get("urls") or "", rt) or "")
        inline = [u.strip() for u in _re.split(r"[\s,，;；]+", raw_urls) if u.strip()]
        for u in inline:
            if u.startswith(("http://", "https://")):
                item = {url_field: u}
                rt.ctx.items.append(item)
                targets.append((item, u))
    if not targets:
        return {"status": "empty", "message": "没有可下载的视频链接"}

    ok, failed = 0, 0
    for item, url in targets[:limit]:
        try:
            name = None
            if name_tpl:
                rt.record = item
                name = resolve(str(name_tpl), rt) or None
            path, title = download(url, str(target_dir), name=name, jobs=jobs,
                                   keep_ts=keep_ts, force_ffmpeg=force_ffmpeg)
            item["video_path"] = path
            item["video_title"] = title
            item["video_size"] = Path(path).stat().st_size if Path(path).exists() else 0
            ok += 1
            rt.ctx.emit(f"视频已下载 {Path(path).name}（{item['video_size']} 字节）", node_id=n.get("id"))
        except Exception as exc:  # noqa: BLE001
            failed += 1
            item["video_error"] = str(exc)[:200]
            rt.ctx.emit(f"视频下载失败 {url[:80]}: {exc}", level="warn", node_id=n.get("id"))

    return {
        "status": "success" if ok else "error",
        "output": {"downloaded": ok, "failed": failed, "dir": str(target_dir)},
        "message": f"下载成功 {ok}，失败 {failed}",
    }



@node(
    "flow.call_project",
    "调用任务",
    "流程",
    "在当前流程里调用另一个项目的流程，可对其产出逐条调用一次，并把子流程产出合并回来",
    outputs=["success", "empty", "error"],
    icon="mdi:call-split",
    color="#22c55e",
    config_schema={
        "project_id": {"type": "string", "title": "目标项目 ID（或名称）"},
        "params": {"type": "object", "title": "传给子任务的参数"},
        "foreach": {"type": "boolean", "title": "对每条 items 调一次", "default": False},
        "merge": {"type": "boolean", "title": "合并子流程产出", "default": True},
        "limit": {"type": "number", "title": "foreach 最多调用次数", "default": 50},
    },
)
def n_call_project(n: dict, rt: Runtime) -> dict:
    import uuid
    from datetime import datetime as _dt

    from ..models import Project as _Project
    from ..models import Run as _Run
    from ..models import Tenant as _Tenant
    from ..models import Workflow as _Workflow
    from .context import RunContext
    from .runtime import Runtime as _Runtime
    from .workflow import run_graph as _run_graph

    cfg = cfg_of(n)
    key = str(resolve(cfg.get("project_id") or "", rt) or "").strip()
    if not key:
        return {"status": "error", "message": "未指定目标项目"}
    db = rt.ctx.db
    proj = db.get(_Project, key)
    if proj is None:
        proj = (
            db.query(_Project)
            .filter(_Project.tenant_id == rt.ctx.run.tenant_id, _Project.name == key)
            .first()
        )
    if proj is None:
        return {"status": "error", "message": f"目标项目不存在: {key}"}
    wf = db.get(_Workflow, proj.workflow_id) if proj.workflow_id else None
    graph = (wf.graph if wf else None) or {}
    if not graph.get("nodes"):
        return {"status": "error", "message": f"目标项目工作流为空: {proj.name}"}
    tenant = db.get(_Tenant, rt.ctx.run.tenant_id)

    foreach = bool(cfg.get("foreach", False))
    merge = bool(cfg.get("merge", True))
    limit = int(cfg.get("limit") or 50)
    base_params = cfg.get("params") or {}
    if not isinstance(base_params, dict):
        base_params = {}

    calls: list[dict] = []
    if foreach:
        for item in list(rt.ctx.items or [])[:limit]:
            if isinstance(item, dict):
                rt.record = item
                calls.append(resolve(base_params, rt) or {})
    else:
        calls.append(resolve(base_params, rt) or {})

    total_items = 0
    ok, failed = 0, 0
    for params in calls:
        sub = _Run(
            id=uuid.uuid4().hex,
            tenant_id=rt.ctx.run.tenant_id,
            project_id=proj.id,
            status="running",
            trigger="subtask",
            workflow_id=proj.workflow_id,
            workflow_version=(wf.version if wf else 1),
            graph_snapshot=graph,
            params=params,
            created_by=rt.ctx.run.created_by,
            started_at=_dt.utcnow(),
            heartbeat_at=_dt.utcnow(),
        )
        db.add(sub)
        db.commit()
        try:
            sub_ctx = RunContext(db, sub, proj, tenant, params=params)
            sub_rt = _Runtime(sub_ctx)
            _run_graph(sub_rt, graph)
            sub.status = "completed"
            sub.finished_at = _dt.utcnow()
            sub.stats = sub_ctx.snapshot_stats()
            db.commit()
            ok += 1
            got = list(sub_ctx.items or [])
            total_items += len(got)
            if merge:
                rt.ctx.items.extend(got)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            sub.status = "failed"
            sub.error = str(exc)[:300]
            sub.finished_at = _dt.utcnow()
            db.commit()
            rt.ctx.emit(f"子任务 {proj.name} 失败: {exc}", level="error", node_id=n.get("id"))

    rt.ctx.state["items"] = rt.ctx.items
    rt.ctx.emit(f"调用任务「{proj.name}」{len(calls)} 次：成功 {ok} 失败 {failed}，带回 {total_items} 条", node_id=n.get("id"))
    return {"status": "success" if ok else "error", "output": {"calls": len(calls), "ok": ok, "failed": failed, "items": total_items}}


@node(
    "translate.text",
    "翻译为中文",
    "工具",
    "把条目中的英文字段翻译成中文（免费：有道，失败自动切 Google）",
    outputs=["success", "empty"],
    icon="mdi:translate",
    color="#14b8a6",
    config_schema={
        "fields": {"type": "string", "title": "要翻译的字段（逗号分隔）", "default": "title,summary"},
        "suffix": {"type": "string", "title": "译文写到哪个后缀字段", "default": "_zh"},
        "engine": {"type": "string", "title": "引擎", "enum": ["youdao", "google"], "default": "youdao"},
        "limit": {"type": "number", "title": "最多处理条数", "default": 30},
    },
)
def n_translate(n: dict, rt: Runtime) -> dict:
    from .translate import translate

    cfg = cfg_of(n)
    raw = str(cfg.get("fields") or "title,summary")
    fields = [f.strip() for f in raw.replace("，", ",").split(",") if f.strip()]
    suffix = str(cfg.get("suffix") or "_zh")
    engine = str(cfg.get("engine") or "youdao")
    limit = int(cfg.get("limit") or 30)

    done, failed = 0, 0
    for item in list(rt.ctx.items or [])[:limit]:
        if not isinstance(item, dict):
            continue
        for field in fields:
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                continue
            try:
                item[field + suffix] = translate(value, engine)
                done += 1
            except Exception as exc:  # noqa: BLE001
                failed += 1
                rt.ctx.emit(f"翻译失败 {field}: {exc}", level="warn", node_id=n.get("id"))

    rt.ctx.emit(f"翻译完成 {done} 段，失败 {failed}", node_id=n.get("id"))
    return {"status": "success" if done else "empty", "output": {"translated": done, "failed": failed}}


@node("util.delay", "延时", "工具", "随机/固定延时，降低目标站点压力", outputs=["success"],
      icon="mdi:timer-outline", color="#64748b")
def n_delay(n: dict, rt: Runtime) -> dict:
    import random

    cfg = cfg_of(n)
    ms = int(cfg.get("ms") or 1000)
    jitter = int(cfg.get("jitter") or 0)
    wait = ms + (random.randint(0, jitter) if jitter else 0)
    time.sleep(wait / 1000.0)
    return {"status": "success", "output": {"waited_ms": wait}}


@node("util.log", "日志", "工具", "输出调试信息到任务日志", outputs=["success"],
      icon="mdi:text-box-outline", color="#64748b")
def n_log(n: dict, rt: Runtime) -> dict:
    cfg = cfg_of(n)
    msg = resolve(str(cfg.get("message", "")), rt)
    rt.ctx.emit(msg or "(空日志)", level=cfg.get("level", "info"), node_id=n.get("id"))
    return {"status": "success"}


@node(
    "util.save_text",
    "保存文本文件",
    "工具",
    "把模板渲染后的文本写入本地 artifact 文件并记录路径，后续可上传到存储",
    outputs=["success", "error"],
    icon="mdi:file-document-edit-outline",
    color="#64748b",
    config_schema={
        "content": {"type": "string", "title": "文本模板", "placeholder": "{{record.title}}\n{{record.content}}"},
        "filename": {"type": "string", "title": "文件名模板", "default": "{{record.title}}.txt"},
        "subdir": {"type": "string", "title": "保存子目录", "default": "text"},
        "path_field": {"type": "string", "title": "写入路径字段", "default": "text_path"},
        "max_chars": {"type": "number", "title": "最大字符数", "default": 1000000},
    },
)
def n_save_text(n: dict, rt: Runtime) -> dict:
    from ..config import settings

    cfg = cfg_of(n)
    max_chars = int(resolve(cfg.get("max_chars") or 1000000, rt))
    filename_tpl = str(cfg.get("filename") or "{{record.title}}.txt")
    content_tpl = str(cfg.get("content") or "{{record.content}}")
    subdir = _safe_upload_name(str(cfg.get("subdir") or "text")).replace(" ", "_")
    target_dir = settings.artifact_dir / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    field = str(cfg.get("path_field") or "text_path")

    items = [it for it in (rt.ctx.items or []) if isinstance(it, dict)]
    if not items:
        items = [rt.record if isinstance(rt.record, dict) else {}]
        rt.record = items[0]
    saved, skipped = 0, 0
    last_path = ""
    for item in items:
        rt.record = item
        content = resolve(content_tpl, rt)
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False, indent=2)
        if max_chars > 0:
            content = content[:max_chars]
        if not content.strip():
            skipped += 1
            continue
        raw_name = resolve(filename_tpl, rt)
        filename = _safe_upload_name(str(raw_name or "text.txt"))
        if not Path(filename).suffix:
            filename += ".txt"
        dest = target_dir / filename
        base, suffix = dest.stem, dest.suffix or ".txt"
        idx = 1
        while dest.exists():
            dest = target_dir / f"{base}_{idx}{suffix}"
            idx += 1
        dest.write_text(content, encoding="utf-8")
        item[field] = str(dest)
        item[f"{field}_size"] = len(content.encode("utf-8"))
        last_path = str(dest)
        saved += 1
    if items:
        rt.record = items[0]
    if not saved:
        return {"status": "error", "message": "文本内容为空"}
    if saved == 1:
        rt.ctx.emit(f"已保存文本 {Path(last_path).name}（{items[0].get(f'{field}_size', 0)} 字）", node_id=n.get("id"))
    else:
        rt.ctx.emit(f"已保存文本 {saved} 个（跳过 {skipped}）", node_id=n.get("id"))
    return {"status": "success", "output": {"saved": saved, "skipped": skipped, "path": last_path}}


def _decrypt_media_bytes(data: bytes, cfg: dict) -> bytes:
    """可选媒体解密：AES-CBC（key/iv 支持明文、hex:、base64: 前缀），默认 PKCS7 去填充。"""
    import base64

    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    def _mat(value) -> bytes:
        s = str(value or "")
        if s.startswith("hex:"):
            return bytes.fromhex(s[4:])
        if s.startswith("base64:"):
            return base64.b64decode(s[7:])
        return s.encode("utf-8")

    key = _mat(cfg.get("key"))
    iv = _mat(cfg.get("iv"))
    mode = str(cfg.get("mode") or "aes-cbc").lower()
    if not key:
        return data
    if mode in ("aes-cbc", "aes-128-cbc", "aes-192-cbc", "aes-256-cbc"):
        if not iv:
            raise ValueError("AES 解密缺少 iv")
        dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        out = dec.update(data) + dec.finalize()
        if cfg.get("unpad", True) and out:
            pad = out[-1]
            if 1 <= pad <= 16 and out[-pad:] == bytes([pad]) * pad:
                out = out[:-pad]
        return out
    raise ValueError(f"不支持的媒体解密模式: {mode}")


@node(
    "media.download",
    "下载媒体",
    "工具",
    "把图片/视频/音频下载到本地 artifacts，路径回写到当前记录；自动识别 m3u8 用 ffmpeg 合并",
    outputs=["success", "error"],
    icon="mdi:download-network",
    color="#0ea5e9",
    config_schema={
        "url_field": {"type": "string", "title": "URL 字段", "default": "media_url"},
        "subdir": {"type": "string", "title": "保存子目录", "default": "media"},
        "filename": {"type": "string", "title": "文件名模板（可选）"},
        "headers": {"type": "object", "title": "请求头"},
        "limit": {"type": "number", "title": "最多下载数", "default": 20},
        "hls_jobs": {"type": "number", "title": "HLS 分片并发数", "default": 4},
        "concurrency": {"type": "number", "title": "普通文件并发下载数", "default": 1},
        "decrypt": {"type": "object", "title": "AES 解密配置（key/iv/mode）"},
    },
)
def n_media_download(n: dict, rt: Runtime) -> dict:
    """从当前记录里取 URL 下载，支持批量（对整个 items 生效）。

    配置：
        url_field   记录里存 URL 的字段名，默认 media_url
        subdir      存到 artifacts 下的子目录，默认 media
        filename    文件名模板，默认用 URL 末段 + 唯一键
        limit       单次最多下载多少个，默认 20
    """
    from pathlib import Path
    from urllib.parse import unquote, urlparse

    from ..config import settings

    cfg = cfg_of(n)
    url_field = str(cfg.get("url_field") or "media_url")
    subdir = str(cfg.get("subdir") or "media")
    limit = int(cfg.get("limit") or 20)
    name_tpl = cfg.get("filename")
    headers = resolve(cfg.get("headers") or {}, rt) or {}
    hls_jobs = int(cfg.get("hls_jobs") or 4)

    target_dir = settings.artifact_dir / subdir
    target_dir.mkdir(parents=True, exist_ok=True)

    targets: list[tuple[dict, str]] = []
    for item in rt.ctx.items or []:
        if not isinstance(item, dict):
            continue
        raw = item.get(url_field) or item.get("url") or item.get("video_url") or item.get("image_url")
        if isinstance(raw, str) and raw.startswith(("http://", "https://")):
            targets.append((item, raw))
    if not targets and rt.record:
        raw = rt.record.get(url_field) if isinstance(rt.record, dict) else ""
        if isinstance(raw, str) and raw.startswith(("http://", "https://")):
            targets.append((rt.record, raw))

    if not targets:
        return {"status": "error", "message": f"没有可下载的 URL（字段 {url_field}）"}

    concurrency = max(1, min(int(cfg.get("concurrency") or 1), 16))
    saved, failed = 0, 0
    plain: list[tuple[int, dict, str]] = []
    hls_targets: list[tuple[int, dict, str]] = []
    for idx, (item, url) in enumerate(targets[:limit]):
        if ".m3u8" in url.lower():
            hls_targets.append((idx, item, url))
        else:
            plain.append((idx, item, url))

    def _download_plain(idx: int, item: dict, url: str) -> tuple[bool, str, str]:
        path_part = unquote(urlparse(url).path)
        suffix = Path(path_part).suffix or ".bin"
        base = Path(path_part).stem[:60] or f"file_{idx}"
        try:
            if name_tpl:
                rt.record = item
                name = resolve(str(name_tpl), rt) or base
            else:
                name = f"{base}_{idx}{suffix}"
            dest = target_dir / name
            res = rt.http.get(url, headers=headers)
            if getattr(res, "error", ""):
                raise ValueError(res.error)
            content = getattr(res, "content", b"")
            if not content:
                raise ValueError("响应为空")
            decrypt_cfg = cfg.get("decrypt") or {}
            if isinstance(decrypt_cfg, dict) and decrypt_cfg.get("key"):
                content = _decrypt_media_bytes(content, decrypt_cfg)
            dest.write_bytes(content)
            item["local_path"] = str(dest)
            item["local_size"] = len(content)
            return True, name, f"下载 {name}（{len(content)} 字节）"
        except Exception as exc:
            item["local_error"] = str(exc)[:200]
            return False, base, f"下载失败 {url}: {exc}"

    if concurrency > 1 and len(plain) > 1:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            results = list(pool.map(lambda t: _download_plain(*t), plain))
    else:
        results = [_download_plain(*t) for t in plain]
    for ok, _name, msg in results:
        if ok:
            saved += 1
        else:
            failed += 1
            rt.ctx.emit(msg, level="warn", node_id=n.get("id"))
    if saved:
        rt.ctx.emit(f"普通文件下载完成：成功 {saved}，失败 {failed}", node_id=n.get("id"))
    for idx, item, url in hls_targets:
        path_part = unquote(urlparse(url).path)
        base = Path(path_part).stem[:60] or f"file_{idx}"
        try:
            from .hls_dl import download as hls_download

            rt.record = item
            stem = str(resolve(str(name_tpl), rt) or base) if name_tpl else base
            out_path, _title = hls_download(url, str(target_dir), name=stem, jobs=hls_jobs)
            dest = Path(out_path)
            item["local_path"] = str(dest)
            item["local_size"] = dest.stat().st_size if dest.exists() else 0
            saved += 1
            rt.ctx.emit(f"下载视频 {dest.name}（{item['local_size']} 字节）", node_id=n.get("id"))
        except Exception as exc:
            failed += 1
            item["local_error"] = str(exc)[:200]
            rt.ctx.emit(f"下载失败 {url}: {exc}", level="warn", node_id=n.get("id"))

    return {
        "status": "success" if saved else "error",
        "output": {"saved": saved, "failed": failed, "dir": str(target_dir)},
    }


@node(
    "media.ffmpeg",
    "FFmpeg 处理",
    "工具",
    "用 ffmpeg 探测时长/分辨率、抽封面帧、转码压缩",
    outputs=["success", "error"],
    icon="mdi:filmstrip",
    color="#8b5cf6",
)
def n_media_ffmpeg(n: dict, rt: Runtime) -> dict:
    """配置：
        path    输入文件路径，默认 {{record.local_path}}
        op      probe / thumbnail / transcode，默认 probe
        at      抽帧时间点（秒），默认第 1 秒
        out     输出路径（thumbnail/transcode 必填或用默认）
        crf     转码质量，默认 28
    """
    import json as _json
    import shutil
    import subprocess
    from pathlib import Path

    cfg = cfg_of(n)
    src = resolve(str(cfg.get("path") or "{{record.local_path}}"), rt)
    if not src:
        return {"status": "error", "message": "缺少输入路径"}
    is_url = str(src).startswith(("http://", "https://"))
    if not is_url and not Path(str(src)).exists():
        return {"status": "error", "message": f"文件不存在：{src}"}
    if not shutil.which("ffmpeg"):
        return {"status": "error", "message": "容器内没有 ffmpeg，可用 apt 安装或换用镜像内置版本"}

    op = str(cfg.get("op") or "probe")
    src_path = Path(str(src)) if not is_url else Path("remote")

    if op == "probe":
        cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(src_path)]
        try:
            out = subprocess.run(cmd, capture_output=True, timeout=60, check=False)
            info = _json.loads(out.stdout.decode("utf-8", "replace") or "{}")
        except Exception as exc:
            return {"status": "error", "message": f"ffprobe 失败：{exc}"}
        fmt = info.get("format") or {}
        video = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
        result = {
            "duration": float(fmt.get("duration") or 0),
            "size": int(fmt.get("size") or 0),
            "bit_rate": int(fmt.get("bit_rate") or 0),
            "width": int(video.get("width") or 0),
            "height": int(video.get("height") or 0),
            "codec": video.get("codec_name") or "",
        }
        if isinstance(rt.record, dict):
            rt.record.update({f"media_{k}": v for k, v in result.items()})
        return {"status": "success", "output": result}

    if op == "thumbnail":
        at = str(cfg.get("at") or 1)
        dest = Path(str(cfg.get("out") or src_path.with_suffix(".jpg")))
        cmd = ["ffmpeg", "-y", "-ss", at, "-i", str(src_path), "-frames:v", "1", "-q:v", "3", str(dest)]
        try:
            subprocess.run(cmd, capture_output=True, timeout=120, check=True)
        except Exception as exc:
            return {"status": "error", "message": f"抽帧失败：{exc}"}
        if isinstance(rt.record, dict):
            rt.record["cover_path"] = str(dest)
        return {"status": "success", "output": {"cover": str(dest)}}

    if op == "hls":
        # m3u8 拉流存 mp4：不重编码，速度取决于切片大小
        dest = Path(str(cfg.get("out") or (Path(str(cfg.get("name") or "video")).with_suffix(".mp4"))))
        cmd = ["ffmpeg", "-y", "-i", str(src), "-c", "copy", "-bsf:a", "aac_adtstoasc", str(dest)]
        try:
            subprocess.run(cmd, capture_output=True, timeout=1800, check=True)
        except Exception as exc:
            return {"status": "error", "message": f"拉流失败：{exc}"}
        if isinstance(rt.record, dict):
            rt.record["video_path"] = str(dest)
        return {"status": "success", "output": {"output": str(dest), "size": dest.stat().st_size if dest.exists() else 0}}

    if op == "transcode":
        crf = str(cfg.get("crf") or 28)
        dest = Path(str(cfg.get("out") or src_path.with_suffix(".mp4")))
        cmd = ["ffmpeg", "-y", "-i", str(src_path), "-c:v", "libx264", "-crf", crf, "-preset", "veryfast", "-c:a", "aac", str(dest)]
        try:
            subprocess.run(cmd, capture_output=True, timeout=1800, check=True)
        except Exception as exc:
            return {"status": "error", "message": f"转码失败：{exc}"}
        if isinstance(rt.record, dict):
            rt.record["transcoded_path"] = str(dest)
        return {"status": "success", "output": {"output": str(dest), "size": dest.stat().st_size if dest.exists() else 0}}

    return {"status": "error", "message": f"未知操作：{op}"}


def _clean_text(text: str) -> str:
    import html as _html

    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", "", str(text or "")))).strip()


@node(
    "search.keyword",
    "关键字搜索",
    "工具",
    "把关键字套进搜索 URL 模板，抓取搜索结果并翻页",
    outputs=["success", "empty", "error"],
    icon="mdi:magnify",
    color="#f59e0b",
)
def n_search_keyword(n: dict, rt: Runtime) -> dict:
    """配置：
        url_template  搜索地址模板，用 {kw} 占位，如 https://site.com/search?q={kw}&page={page}
        keyword       关键字，支持 {{vars.keyword}} / {{params.keyword}}
        pages         抓多少页，默认 1，0 = 一直翻到没有新链接
        container     结果容器选择器（CSS）
        link_selector 每条结果里的链接选择器
        title_selector 标题选择器
    """
    from urllib.parse import quote, urljoin, urlsplit

    from bs4 import BeautifulSoup

    cfg = cfg_of(n)
    tpl = str(cfg.get("url_template") or "")
    keyword = resolve(str(cfg.get("keyword") or "{{params.keyword}}"), rt)
    if not tpl:
        return {"status": "error", "message": "缺少 url_template"}
    if not keyword:
        return {"status": "error", "message": "缺少 keyword"}

    pages = int(cfg.get("pages") if cfg.get("pages") is not None else 1)
    container = str(cfg.get("container") or "")
    link_sel = str(cfg.get("link_selector") or "a[href]")
    href_contains = str(cfg.get("href_contains") or "")

    total, page = 0, 1
    seen: set[str] = set()
    origin = ""
    while True:
        url = tpl.replace("{kw}", quote(str(keyword))).replace("{page}", str(page))
        if not origin:
            parts = urlsplit(url)
            origin = f"{parts.scheme}://{parts.netloc}"
        res = rt.http.get(url)
        if getattr(res, "error", ""):
            return {"status": "error", "message": f"搜索页抓取失败：{res.error}"}
        soup = BeautifulSoup(res.text or "", "lxml")
        scope = soup.select(container) if container else soup.select(link_sel)

        # 同一个链接在结果卡片里可能出现多次（封面、时长、标题各一个 a），
        # 按 href 聚合后取最长文本当标题，短的那个通常只是时长标签
        grouped: dict[str, dict[str, Any]] = {}
        for node in scope:
            a = node if node.name == "a" else node.select_one(link_sel)
            if a is None or not a.get("href"):
                continue
            href = urljoin(origin, a["href"])
            if href_contains and href_contains not in href:
                continue
            if href.startswith(("javascript:", "#", "mailto:")):
                continue
            text = _clean_text(a.get_text() or "")
            card = node if node.name != "a" else node.parent
            entry = grouped.setdefault(href, {"title": "", "cover": ""})
            if len(text) > len(entry["title"]):
                entry["title"] = text
            if not entry["cover"] and card is not None:
                img = card.select_one("img[data-src], img[src], img[data-original]")
                if img is not None:
                    src = img.get("data-src") or img.get("data-original") or img.get("src")
                    if src and not str(src).startswith("data:"):
                        entry["cover"] = urljoin(origin, src)
                if not entry["cover"]:
                    # 很多站点封面放在 style 的 background-image 里
                    bg = card.select_one('[style*="background-image"]')
                    if bg is not None:
                        m2 = re.search(r"url\(['\"]?([^'\")]+)", bg.get("style") or "")
                        if m2:
                            entry["cover"] = urljoin(origin, m2.group(1).strip())

        for href, entry in grouped.items():
            if href in seen:
                continue
            title = entry["title"] or href.rsplit("/", 1)[-1]
            seen.add(href)
            item: dict[str, Any] = {"title": title[:120], "url": href, "page": page}
            if entry["cover"]:
                item["cover"] = entry["cover"]
            rt.ctx.items.append(item)
            total += 1
        rt.ctx.emit(f"搜索第 {page} 页，累计 {total} 条", node_id=n.get("id"))
        if pages and page >= pages:
            break
        page += 1
        if page > 200:
            break

    if total == 0:
        return {"status": "empty", "output": {"count": 0, "keyword": keyword}}
    return {"status": "success", "output": {"count": total, "keyword": keyword, "pages": page}}


@node("util.notify", "飞书通知", "工具", "推送任务结果/自定义消息到飞书机器人", outputs=["success"],
      icon="mdi:bell-ring", color="#0ea5e9")
def n_notify(n: dict, rt: Runtime) -> dict:
    from ..models import Notification
    from ..services.feishu import build_run_card, send_webhook

    cfg = cfg_of(n)
    notify_cfg = (rt.ctx.project.config or {}).get("notify") or {}
    webhook = resolve(cfg.get("webhook") or notify_cfg.get("webhook", ""), rt)
    secret = notify_cfg.get("secret", "")
    if not webhook:
        rt.ctx.emit("未配置飞书 Webhook，跳过通知", level="warn", node_id=n.get("id"))
        return {"status": "success", "output": {"skipped": True}}
    payload = build_run_card(
        project_name=rt.ctx.project.name,
        run_id=rt.ctx.run.id,
        status=cfg.get("status") or "completed",
        stats=rt.ctx.snapshot_stats(),
        error=cfg.get("error", ""),
    )
    try:
        data = send_webhook(webhook, payload, secret=secret)
        status = "sent" if data.get("code", 0) == 0 else "failed"
        rt.ctx.db.add(
            Notification(
                tenant_id=rt.ctx.run.tenant_id,
                channel="feishu",
                event="run.node",
                target=webhook[:200],
                status=status,
                payload=payload,
                response=json.dumps(data, ensure_ascii=False)[:2000],
                run_id=rt.ctx.run.id,
            )
        )
        rt.ctx.db.commit()
        return {"status": "success", "output": data}
    except Exception as exc:
        rt.ctx.emit(f"飞书推送失败：{exc}", level="error", node_id=n.get("id"))
        return {"status": "error", "message": str(exc)}


@node("util.feishu_digest", "飞书汇总", "工具", "把新增条目格式化为一张飞书卡片，推送到机器人", outputs=["success", "empty"],
      icon="mdi:send", color="#0ea5e9", config_schema={
          "webhook": {"type": "string", "title": "飞书 Webhook"},
          "secret": {"type": "string", "title": "签名 Secret（可选）"},
          "title": {"type": "string", "title": "卡片标题", "default": "新增通知"},
          "item_format": {"type": "string", "title": "每条格式（用 {{record.xxx}}）", "default": "- {{record.title}}"},
          "limit": {"type": "number", "title": "最多展示条数", "default": 20},
      })
def n_feishu_digest(n: dict, rt: Runtime) -> dict:
    from ..models import Notification
    from ..services.feishu import send_webhook

    cfg = cfg_of(n)
    webhook = resolve(str(cfg.get("webhook") or ""), rt)
    if not webhook:
        rt.ctx.emit("未配置飞书 Webhook，跳过汇总", level="warn", node_id=n.get("id"))
        return {"status": "success", "output": {"skipped": True}}
    items = list(rt.ctx.items or [])
    if not items:
        rt.ctx.emit("没有新增，跳过飞书汇总", node_id=n.get("id"))
        return {"status": "empty", "message": "没有新增", "output": {"count": 0}}

    title = resolve(str(cfg.get("title") or "新增通知"), rt)
    tpl = str(cfg.get("item_format") or "- {{record.title}}")
    limit = int(cfg.get("limit") or 20)
    lines: list[str] = []
    for it in items[:limit]:
        if not isinstance(it, dict):
            continue
        rt.record = it
        lines.append(resolve(tpl, rt))
    if len(items) > limit:
        lines.append(f"…另有 {len(items) - limit} 条未展示")

    payload = {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": f"{title}（{len(items)} 条）"},
                "template": "blue",
            },
            "elements": [
                {"tag": "div", "text": {"tag": "lark_md", "content": "\n".join(lines)[:28000]}}
            ],
        },
    }
    try:
        data = send_webhook(webhook, payload, secret=str(cfg.get("secret") or ""))
        ok = data.get("code", 0) == 0
        rt.ctx.db.add(
            Notification(
                tenant_id=rt.ctx.run.tenant_id,
                channel="feishu",
                event="run.node",
                target=webhook[:200],
                status="sent" if ok else "failed",
                payload=payload,
                response=json.dumps(data, ensure_ascii=False)[:2000],
                run_id=rt.ctx.run.id,
            )
        )
        rt.ctx.db.commit()
        rt.ctx.emit(f"飞书汇总已发送（{len(items)} 条）" if ok else f"飞书返回失败：{data}", node_id=n.get("id"))
        return {"status": "success" if ok else "error", "output": data, "message": "" if ok else str(data)}
    except Exception as exc:
        rt.ctx.db.rollback()
        rt.ctx.emit(f"飞书汇总发送失败：{exc}", level="error", node_id=n.get("id"))
        return {"status": "error", "message": str(exc)}


@node("util.inbox", "站内信", "工具", "把结果写成平台站内信，登录后在收件箱查看（标题/正文支持 {{vars.x}} 与 {{stats.y}}）",
      outputs=["success"], icon="mdi:inbox-arrow-down", color="#f59e0b")
def n_inbox(n: dict, rt: Runtime) -> dict:
    from ..services import inbox as inbox_service

    cfg = cfg_of(n)
    title = resolve(str(cfg.get("title") or "采集任务通知"), rt)
    body_tpl = str(cfg.get("body") or "")
    if body_tpl:
        body_default = resolve(body_tpl, rt)
    else:
        stats = rt.ctx.snapshot_stats()
        body_default = "\n".join(f"{k}: {v}" for k, v in stats.items() if not isinstance(v, (dict, list)))
    link = resolve(str(cfg.get("link") or ""), rt)
    level = str(cfg.get("level") or "info")
    source = str(cfg.get("source") or "workflow")
    per_item = bool(cfg.get("per_item"))
    items = list(rt.ctx.items or [])

    project_name = str(getattr(rt.ctx.project, "name", "") or "").strip()
    # 只投递给项目所有者，避免同租户其他人看到别人的任务通知
    owner_id = str(getattr(rt.ctx.project, "created_by", "") or "")

    pushed: list[str] = []
    if per_item and not items and bool(cfg.get("skip_empty", True)):
        rt.ctx.emit("没有新内容，跳过站内信", node_id=n.get("id"))
        return {"status": "success", "output": {"ids": [], "count": 0, "skipped": True}}
    if per_item and items:
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            rt.record = item
            it_title = resolve(str(cfg.get("item_title") or "{{record.title}}"), rt)
            it_link = resolve(str(cfg.get("item_link") or "{{record.url}}"), rt)
            item_body = resolve(body_tpl, rt) if body_tpl else body_default
            # 标题带上项目名，收件箱里才看得出是哪个任务推的
            if project_name and project_name not in it_title:
                it_title = f"{project_name} · {it_title}"
            msg = inbox_service.push(
                rt.ctx.db,
                tenant_id=rt.ctx.run.tenant_id,
                title=it_title or f"{title} #{idx + 1}",
                body=item_body,
                link=it_link,
                level=level,
                source=source,
                user_id=owner_id,
                payload={"item": item, "run_id": rt.ctx.run.id},
            )
            pushed.append(msg.id)
    else:
        if project_name and project_name not in title:
            title = f"{project_name} · {title}"
        msg = inbox_service.push(
            rt.ctx.db,
            tenant_id=rt.ctx.run.tenant_id,
            title=title,
            body=body_default,
            link=link,
            level=level,
            source=source,
            user_id=owner_id,
            payload={"count": len(items), "run_id": rt.ctx.run.id, "project": project_name},
        )
        pushed.append(msg.id)

    rt.ctx.emit(f"站内信已发送 {len(pushed)} 条", node_id=n.get("id"))
    return {"status": "success", "output": {"ids": pushed, "count": len(pushed)}}


@node("util.ocr", "OCR 识别", "工具", "识别验证码/图片文字，支持 ddddocr 与 pyocrcaptcha", outputs=["success", "error"],
      icon="mdi:eye-outline", color="#a855f7")
def n_ocr(n: dict, rt: Runtime) -> dict:
    from ..services.ocr import recognize

    cfg = cfg_of(n)
    try:
        raw = image_bytes(rt, cfg)
    except Exception as exc:
        return {"status": "error", "message": f"获取图片失败：{exc}"}
    if not raw:
        return {"status": "error", "message": "没有可识别的图片"}
    result = recognize(raw, engine=cfg.get("engine") or "auto")
    rt.vars["ocr_text"] = result.text
    rt.ctx.state["ocr_text"] = result.text
    rt.ctx.emit(f"OCR({result.engine}) → {result.text}", node_id=n.get("id"))
    target = cfg.get("fill_selector")
    if target and result.text and rt.browser is not None:
        rt.browser.fill(resolve(target, rt), result.text)
    return {"status": "success" if result.text else "error", "output": result.to_dict()}


@node("util.login_check", "登录态检查", "工具", "校验目标站点会话是否有效，失效则中断并告警", outputs=["valid", "invalid"],
      icon="mdi:account-check", color="#a855f7")
def n_login_check(n: dict, rt: Runtime) -> dict:
    from ..services.login_state import check_profile

    cfg = cfg_of(n)
    profile_id = cfg.get("profile_id") or (rt.ctx.project.config or {}).get("login_profile_id")
    if not profile_id:
        return {"status": "valid", "message": "未配置登录态"}
    result = check_profile(rt.ctx.db, profile_id, http=rt.http)
    rt.ctx.emit(f"登录态检查：{result['status']}", level="info" if result["valid"] else "warn", node_id=n.get("id"))
    if not result["valid"]:
        rt.ctx.state["login_invalid"] = True
        from ..services.notifier import notify_event

        notify_event(
            rt.ctx.db,
            tenant_id=rt.ctx.run.tenant_id,
            project=rt.ctx.project,
            event="login.invalid",
            text=f"项目「{rt.ctx.project.name}」登录态失效，采集已暂停",
        )
    return {"status": "valid" if result["valid"] else "invalid", "output": result}


@node("util.takeover", "人工接管", "工具", "遇到验证码/MFA 时暂停，等待授权用户处理后继续", outputs=["resumed", "timeout"],
      icon="mdi:account-supervisor", color="#f97316")
def n_takeover(n: dict, rt: Runtime) -> dict:
    from ..services.takeover import wait_for_takeover

    cfg = cfg_of(n)
    result = wait_for_takeover(
        rt.ctx,
        reason=cfg.get("reason") or "captcha",
        url=rt.current_url,
        timeout=int(cfg.get("timeout") or 300),
        screenshot=rt.vars.get("screenshot", ""),
    )
    return {"status": "resumed" if result.get("resumed") else "timeout", "output": result}


@node("plugin.python", "Python 插件", "扩展", "加载本地插件模块，实现特殊协议/业务解析", outputs=["success", "error"],
      icon="mdi:puzzle", color="#f43f5e")
def n_plugin(n: dict, rt: Runtime) -> dict:
    import importlib.util
    import sys

    from ..config import settings

    cfg = cfg_of(n)
    name = cfg.get("module") or cfg.get("file")
    if not name:
        return {"status": "error", "message": "未指定插件"}
    path = settings.plugin_dir / (name if str(name).endswith(".py") else f"{name}.py")
    if not path.exists():
        return {"status": "error", "message": f"插件不存在: {path}"}
    mod_name = f"spider_plugin_{path.stem}"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    entry = getattr(mod, "run", None) or getattr(mod, "parse", None)
    if entry is None:
        return {"status": "error", "message": "插件缺少 run(ctx, config) 入口"}
    output = entry(rt.ctx, cfg.get("args") or {})
    if isinstance(output, list):
        rt.ctx.items.extend(output)
    rt.ctx.emit(f"插件 {path.name} 执行完成", node_id=n.get("id"))
    return {"status": "success", "output": {"result": output if not isinstance(output, list) else len(output)}}


# --------------------------------------------------------------------------- #
# 安全求值
# --------------------------------------------------------------------------- #
_ALLOWED_NODES = (
    "Expression", "BoolOp", "UnaryOp", "BinOp", "Compare", "Call", "Name", "Load",
    "Constant", "Attribute", "Subscript", "List", "Tuple", "Dict", "And", "Or", "Not",
    "Eq", "NotEq", "Lt", "LtE", "Gt", "GtE", "In", "NotIn", "Add", "Sub", "Mult",
    "Div", "Mod", "IfExp", "USub",
)


def _safe_bool(expr: str, rt: Runtime) -> bool:
    """受限表达式求值：仅允许比较/布尔/len/contains/startswith 等。"""
    import ast

    expr = (expr or "").strip()
    if not expr:
        return False
    expr = expr.replace("&&", " and ").replace("||", " or ")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if type(node).__name__ not in _ALLOWED_NODES:
            return False
        if isinstance(node, ast.Name) and node.id not in {"len", "str", "int", "float", "items", "pages", "status", "url", "page", "title"}:
            return False
    env = {
        "len": len,
        "str": str,
        "int": int,
        "float": float,
        "items": rt.ctx.items,
        "pages": rt.page_index,
        "page": rt.page_index,
        "status": rt.status,
        "url": rt.current_url,
        "title": rt.vars.get("title", ""),
        "contains": lambda a, b: b in str(a),
        "startswith": lambda a, b: str(a).startswith(str(b)),
        "endswith": lambda a, b: str(a).endswith(str(b)),
    }
    try:
        return bool(eval(compile(tree, "<expr>", "eval"), {"__builtins__": {}}, env))  # noqa: S307
    except Exception:
        return False


def execute_node(n: dict[str, Any], rt: Runtime) -> dict[str, Any]:
    type_ = n.get("type") or n.get("nodeType") or ""
    spec = REGISTRY.get(type_)
    if spec is None or spec.runner is None:
        raise ValueError(f"未知节点类型: {type_}")
    return spec.runner(n, rt)


def node_catalog() -> list[dict[str, Any]]:
    return [spec.to_dict() for spec in REGISTRY.values()]
