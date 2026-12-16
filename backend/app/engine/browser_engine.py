"""浏览器引擎：Playwright（JS 渲染、交互、登录态、人工接管）。"""
from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path
from typing import Any

from ..config import settings
from ..services.ssrf import validate_url
from .context import EngineUnavailable, RunContext


def playwright_available() -> bool:
    try:
        import playwright  # noqa: F401

        return True
    except Exception:
        return False


class BrowserSession:
    """懒加载 Playwright 同步 API；支持 cookies / storage_state 及多页签、iframe。"""

    def __init__(self, ctx: RunContext, *, headless: bool | None = None, engine: str = "chromium") -> None:
        self.ctx = ctx
        self.headless = settings.playwright_headless if headless is None else headless
        self.engine = engine
        self._pw = None
        self._browser = None
        self._context = None
        self._page = None
        self._extra_pages: list[Any] = []

    # ------------------------------------------------------------------ #
    def start(self, *, cookies: list[dict] | None = None, storage_state: dict | None = None) -> None:
        if not playwright_available():
            raise EngineUnavailable(
                "Playwright 未安装：pip install playwright && python -m playwright install chromium"
            )
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        launcher = getattr(self._pw, self.engine, self._pw.chromium)
        self._browser = launcher.launch(
            headless=self.headless,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        kwargs: dict[str, Any] = {
            "viewport": {"width": 1440, "height": 900},
            "user_agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
            ),
            "locale": "zh-CN",
        }
        if storage_state:
            kwargs["storage_state"] = storage_state
        self._context = self._browser.new_context(**kwargs)
        if cookies:
            self._context.add_cookies(cookies)
        self._context.set_default_timeout(30000)
        self._page = self._context.new_page()
        self._page.on("dialog", lambda d: d.accept())

    @property
    def page(self):
        if self._page is None:
            raise EngineUnavailable("浏览器会话未启动")
        return self._page

    def close(self) -> None:
        for p in [self._page, *self._extra_pages]:
            try:
                if p is not None:
                    p.close()
            except Exception:
                pass
        for obj in (self._context, self._browser):
            try:
                if obj is not None:
                    obj.close()
            except Exception:
                pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass
        self._pw = self._browser = self._context = self._page = None
        self._extra_pages = []

    def __enter__(self) -> BrowserSession:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # ------------------------------------------------------------------ #
    @staticmethod
    def _frame(page, frame_selector: str | None):
        if frame_selector:
            frame = page.frame_locator(frame_selector)
            return frame
        return page

    def goto(self, url: str, *, wait_until: str = "domcontentloaded", timeout: int = 30000) -> dict[str, Any]:
        self.ctx.guard_url(url)
        self.ctx.throttle(url)
        gate = self.ctx.domain_gate(url)
        try:
            resp = self.page.goto(url, wait_until=wait_until, timeout=timeout)
        finally:
            gate.release()
        self.ctx.requests += 1
        return {
            "url": url,
            "final_url": self.page.url,
            "status": resp.status if resp else 0,
            "title": self.page.title(),
        }

    def wait_for(self, selector: str, *, state: str = "visible", timeout: int = 20000, frame: str | None = None) -> bool:
        target = self._frame(self.page, frame)
        try:
            if frame:
                target.locator(selector).first.wait_for(state=state, timeout=timeout)
            else:
                target.wait_for_selector(selector, state=state, timeout=timeout)
            return True
        except Exception:
            return False

    def wait_network_idle(self, timeout: int = 15000) -> bool:
        try:
            self.page.wait_for_load_state("networkidle", timeout=timeout)
            return True
        except Exception:
            return False

    def click(self, selector: str, *, nth: int = 0, frame: str | None = None, timeout: int = 15000) -> bool:
        target = self._frame(self.page, frame)
        try:
            loc = target.locator(selector).nth(nth)
            loc.wait_for(state="visible", timeout=timeout)
            loc.click(timeout=timeout)
            return True
        except Exception as exc:
            self.ctx.emit(f"点击失败 {selector}: {exc}", level="warn")
            return False

    def fill(self, selector: str, value: str, *, nth: int = 0, frame: str | None = None) -> bool:
        target = self._frame(self.page, frame)
        try:
            loc = target.locator(selector).nth(nth)
            loc.wait_for(state="visible", timeout=15000)
            loc.fill(value)
            return True
        except Exception as exc:
            self.ctx.emit(f"输入失败 {selector}: {exc}", level="warn")
            return False

    def press(self, selector: str, key: str = "Enter", *, frame: str | None = None) -> bool:
        target = self._frame(self.page, frame)
        try:
            target.locator(selector).first.press(key)
            return True
        except Exception:
            return False

    def scroll(self, *, mode: str = "bottom", times: int = 1, pixels: int = 2000, delay: float = 0.8) -> int:
        done = 0
        for _ in range(max(1, times)):
            try:
                if mode == "bottom":
                    self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                else:
                    self.page.mouse.wheel(0, pixels)
                time.sleep(delay)
                done += 1
            except Exception:
                break
        return done

    def content(self) -> str:
        return self.page.content()

    def text(self) -> str:
        try:
            return self.page.inner_text("body")
        except Exception:
            return ""

    def screenshot(self, path: str | Path, *, full_page: bool = False) -> str:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.page.screenshot(path=str(path), full_page=full_page)
        return str(path)

    def screenshot_b64(self, *, full_page: bool = False) -> str:
        raw = self.page.screenshot(full_page=full_page)
        return base64.b64encode(raw).decode("ascii")

    def evaluate(self, script: str) -> Any:
        return self.page.evaluate(script)

    def cookies(self) -> list[dict[str, Any]]:
        return self._context.cookies() if self._context else []

    def storage_state(self) -> dict[str, Any]:
        return self._context.storage_state() if self._context else {}

    def new_page(self, url: str | None = None) -> Any:
        page = self._context.new_page() if self._context else None
        if page is None:
            raise EngineUnavailable("浏览器上下文不存在")
        if url:
            page.goto(url)
        self._extra_pages.append(page)
        return page

    def upload(self, selector: str, files: list[str]) -> bool:
        try:
            self.page.set_input_files(selector, files)
            return True
        except Exception:
            return False

    def download(self, selector: str, target_dir: str | Path) -> str:
        target_dir = Path(target_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        try:
            with self.page.expect_download(timeout=60000) as dl:
                self.page.click(selector)
            download = dl.value
            dest = target_dir / (download.suggested_filename or "download.bin")
            download.save_as(str(dest))
            return str(dest)
        except Exception as exc:
            self.ctx.emit(f"下载失败: {exc}", level="warn")
            return ""


def save_storage_state(session: BrowserSession, path: str | Path) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(session.storage_state(), ensure_ascii=False), encoding="utf-8")
    return str(path)


def build_cookie_header(cookies: list[dict[str, Any]]) -> str:
    return "; ".join(f"{c.get('name')}={c.get('value')}" for c in cookies if c.get("name"))


def safe_filename(url: str) -> str:
    raw = url.split("://", 1)[-1]
    return "".join(ch if ch.isalnum() or ch in "-._" else "_" for ch in raw)[:120]


def artifact_path(run_id: str, name: str) -> Path:
    p = settings.artifact_dir / run_id
    p.mkdir(parents=True, exist_ok=True)
    return p / name


def chromium_ready() -> bool:
    """粗略判断 chromium 二进制是否已下载。"""
    if not playwright_available():
        return False
    base = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or str(Path.home() / "AppData" / "Local" / "ms-playwright")
    return Path(base).exists()


def validate_target(url: str, ctx: RunContext | None = None) -> None:
    validate_url(
        url,
        allow_private=bool(ctx.data_policy.get("allow_private_ip", False)) if ctx else False,
        allow_hosts=settings.ssrf_allow_hosts,
    )
