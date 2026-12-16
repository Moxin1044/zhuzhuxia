"""运行时：HTTP/浏览器会话、页面状态、循环与分页游标。"""
from __future__ import annotations

import base64
import json
import re
from copy import deepcopy
from typing import Any

from .context import EngineUnavailable, RunContext
from .http_engine import HttpClient, apply_login_state, load_login_state


class Runtime:
    def __init__(self, ctx: RunContext) -> None:
        self.ctx = ctx
        self.http = HttpClient(ctx)
        self.browser = None
        self.html: str = ctx.state.get("html", "") or ""
        self.json_data: Any = None
        self.status: int = 0
        self.current_url: str = ""
        self.page_index: int = int(ctx.checkpoint.get("page_index", 1))
        self.visited_hashes: set[str] = set(ctx.checkpoint.get("page_hashes", []))
        self.stop_pagination = False
        self.loop_stack: dict[str, int] = {}
        self.login_state: dict[str, Any] = {}
        self.vars: dict[str, Any] = dict(ctx.state)
        self._browser_started = False
        self.takeover_waiting = False
        self.input: Any = {}
        self.previous: dict[str, Any] = {}
        self.node_outputs: dict[str, dict[str, Any]] = {}
        self.record: Any = {}

    # ------------------------------------------------------------------ #
    def accept_input(self, value: Any) -> None:
        """独立工具调用恢复可序列化上游数据，不恢复浏览器或网络会话。"""
        self.input = deepcopy(value)
        if not isinstance(value, dict):
            return
        body = value.get('body')
        html = value.get('html')
        if not isinstance(html, str) and isinstance(body, str):
            html = body
        url = value.get('final_url') or value.get('url') or ''
        if isinstance(url, str) and url:
            self.current_url = url
            self.vars['url'] = url
            self.ctx.state['url'] = url
        if isinstance(html, str):
            status = value.get('status', 200)
            self.set_html(html, url=url if isinstance(url, str) else '',
                          status=status if isinstance(status, int) else 200)
        if 'json' in value or isinstance(body, (dict, list)):
            self.json_data = value.get('json', body)
            self.ctx.state['json'] = self.json_data
        items = value.get('items')
        if isinstance(items, list):
            self.ctx.items = deepcopy(items)
            self.ctx.state['items'] = self.ctx.items
            self.vars['last_items'] = self.ctx.items

    def login(self) -> dict[str, Any]:
        if not self.login_state:
            self.login_state = load_login_state(self.ctx)
            if self.login_state:
                apply_login_state(self.http, self.login_state, self.login_state.get("_site", ""))
                self.ctx.emit(
                    f"已加载登录态（{self.login_state.get('mode')}）",
                    node_id="login",
                    data={"site": self.login_state.get("_site", "")},
                )
        return self.login_state

    def ensure_browser(self):
        if self.browser is not None:
            return self.browser
        from .browser_engine import BrowserSession

        state = self.login()
        cookies = state.get("cookies") if isinstance(state.get("cookies"), list) else None
        storage = state.get("storage_state") if isinstance(state.get("storage_state"), dict) else None
        self.browser = BrowserSession(self.ctx)
        self.browser.start(cookies=cookies, storage_state=storage)
        self._browser_started = True
        return self.browser

    def close(self) -> None:
        try:
            if self.browser is not None:
                self.browser.close()
        finally:
            self.browser = None
        self.http.close()

    # ------------------------------------------------------------------ #
    def set_html(self, html: str, *, url: str = "", status: int = 200) -> None:
        self.html = html
        self.current_url = url or self.current_url
        self.status = status
        self.vars["html"] = html
        self.vars["status"] = status
        self.vars["url"] = self.current_url
        self.ctx.state["html"] = html
        self.ctx.state["status"] = status
        self.ctx.state["url"] = self.current_url

    def snapshot(self) -> dict[str, Any]:
        return {
            "page_index": self.page_index,
            "page_hashes": list(self.visited_hashes)[-200:],
            "vars": {k: v for k, v in self.vars.items() if isinstance(v, (str, int, float, bool, list, dict))},
        }


TEMPLATE_RE = re.compile(r"\{\{\s*([\w.\[\]-]+)\s*\}\}")


def resolve(value: Any, rt: Runtime) -> Any:
    """节点数据引用。完整引用保留对象、数组、数字等类型；嵌入文本则进行字符串插值。"""
    if isinstance(value, str):
        def lookup(path: str) -> Any:
            cur: Any = {
                "vars": rt.vars, "state": rt.ctx.state, "params": rt.ctx.params,
                "ctx": {"url": rt.current_url}, "input": rt.input,
                "previous": rt.previous, "nodes": rt.node_outputs,
                "record": rt.record,
            }
            for part in path.replace("[", ".").replace("]", "").split("."):
                if part.isdigit() and isinstance(cur, list):
                    cur = cur[int(part)] if int(part) < len(cur) else ""
                elif isinstance(cur, dict):
                    cur = cur.get(part, "")
                else:
                    cur = ""
                    break
            return cur

        match = TEMPLATE_RE.fullmatch(value.strip())
        if match:
            return deepcopy(lookup(match.group(1)))

        def repl(m: re.Match) -> str:
            cur = lookup(m.group(1))
            if isinstance(cur, (dict, list, bool)) or cur is None:
                return json.dumps(cur, ensure_ascii=False)
            return str(cur)
        return TEMPLATE_RE.sub(repl, value)
    if isinstance(value, list):
        return [resolve(v, rt) for v in value]
    if isinstance(value, dict):
        return {k: resolve(v, rt) for k, v in value.items()}
    return value


def upstream_url(rt: Runtime) -> str:
    """URL 节点沿用实际连线来源；分页 next_url 优先，不猜测响应中的任意字段。"""
    if rt.vars.get("next_url"):
        return str(rt.vars["next_url"])
    if isinstance(rt.input, str) and rt.input.startswith(("http://", "https://")):
        return rt.input
    if isinstance(rt.input, dict):
        for key in ("next_url", "url", "final_url"):
            if isinstance(rt.input.get(key), str) and rt.input[key]:
                return rt.input[key]
    return str(rt.current_url or rt.vars.get("url") or rt.vars.get("start_url") or "")


def image_bytes(rt: Runtime, cfg: dict[str, Any]) -> bytes:
    url = resolve(cfg.get("image_url", ""), rt)
    if url:
        res = rt.http.get(url)
        return res.content
    selector = cfg.get("selector")
    if selector and rt.browser is not None:
        b64 = rt.browser.page.locator(selector).first.screenshot()
        return b64
    if cfg.get("base64"):
        return base64.b64decode(cfg["base64"])
    return b""
