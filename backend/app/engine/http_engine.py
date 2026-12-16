"""HTTP 引擎：httpx + BeautifulSoup/lxml，带 SSRF、限速、重试、登录态注入。"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..config import settings
from ..services.ssrf import SSRFError, validate_url
from .context import RunContext
from .safe_transport import ValidatedTransport

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 Zhuzhuxia/1.0"
)


@dataclass
class FetchResult:
    url: str
    status: int
    text: str = ""
    content: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)
    elapsed_ms: int = 0
    final_url: str = ""
    json_data: Any = None
    error: str = ""
    history: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 400 and not self.error

    def to_dict(self, *, max_text: int = 4000) -> dict[str, Any]:
        return {
            "url": self.url,
            "status": self.status,
            "elapsed_ms": self.elapsed_ms,
            "final_url": self.final_url,
            "error": self.error,
            "text_preview": self.text[:max_text],
            "json": self.json_data,
        }


class HttpClient:
    """线程安全的 httpx 客户端封装（复用连接池）。"""

    def __init__(self, ctx: RunContext | None = None) -> None:
        self.ctx = ctx
        self._client: httpx.Client | None = None
        self._client_policy: tuple | None = None
        self.cookies: dict[str, str] = {}
        self.headers: dict[str, str] = {}
        self.verify = True

    def _get_client(self, timeout: float, *, allow_private: bool = False) -> httpx.Client:
        policy = (allow_private, tuple(settings.ssrf_allow_hosts))
        if self._client is not None and self._client_policy != policy:
            self.close()
        if self._client is None:
            self._client = httpx.Client(
                timeout=timeout,
                follow_redirects=False,
                headers={"User-Agent": DEFAULT_UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"},
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
                transport=ValidatedTransport(allow_private=allow_private, allow_hosts=settings.ssrf_allow_hosts),
                trust_env=False,
            )
            self._client_policy = policy
        return self._client

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> HttpClient:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _record_destination(self, resp: httpx.Response | None = None) -> None:
        if self.ctx is None:
            return
        from ..models import GeoRequest
        ip = ''
        if resp is not None:
            try:
                from ipaddress import ip_address
                ip = str(ip_address(resp.extensions.get('spider_peer_ip', '')))
            except (ValueError, TypeError):
                pass
        # 跟随运行会话提交，不另建连接、不二次解析目标地址。
        self.ctx.db.add(GeoRequest(tenant_id=self.ctx.run.tenant_id, project_id=self.ctx.project.id,
                                  run_id=self.ctx.run.id, ip=ip,
                                  status=resp.status_code if resp is not None else 0))

    def _fetch_via_curl_cffi(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        params: dict[str, Any] | None,
        data: Any,
        json_body: Any,
        cookies: dict[str, str],
        timeout: float,
    ):
        """用 curl_cffi 的 Chrome TLS 指纹重试，返回与 httpx.Response 同形的对象。"""
        try:
            from curl_cffi import requests as cf_requests
        except ImportError:
            return None

        class _Resp:
            def __init__(self, raw):
                self.status_code = raw.status_code
                # 记下 curl_cffi 看到的对端 IP，地理大屏才不算成"未定位"
                self.extensions = {}
                peer = getattr(raw, "primary_ip", None)
                if peer:
                    self.extensions["spider_peer_ip"] = peer
                self.headers = {k.lower(): v for k, v in raw.headers.items()}
                self.content = raw.content
                self.text = raw.text

            def json(self):
                import json as _json

                return _json.loads(self.text)

        try:
            raw = cf_requests.request(
                method,
                url,
                headers=headers,
                params=params,
                data=data if json_body is None else None,
                json=json_body,
                cookies=cookies or None,
                timeout=timeout,
                impersonate="chrome",
                allow_redirects=False,
            )
            return _Resp(raw)
        except Exception:
            return None

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        data: Any = None,
        json_body: Any = None,
        timeout: float | None = None,
        max_redirects: int = 5,
        cookies: dict[str, str] | None = None,
        allow_private: bool | None = None,
    ) -> FetchResult:
        started = time.monotonic()
        merged_headers = {"User-Agent": DEFAULT_UA, **self.headers, **(headers or {})}
        merged_cookies = {**self.cookies, **(cookies or {})}
        current_url = url
        history: list[str] = []
        timeout = timeout or settings.request_timeout
        private_allowed = (
            bool(self.ctx.data_policy.get("allow_private_ip", False))
            if allow_private is None and self.ctx
            else bool(allow_private)
        )

        if self.ctx:
            self.ctx.requests += 1

        for hop in range(max_redirects + 1):
            try:
                validate_url(
                    current_url,
                    allow_private=private_allowed,
                    allow_hosts=settings.ssrf_allow_hosts,
                )
            except SSRFError as exc:
                return FetchResult(
                    url=url,
                    status=0,
                    error=f"SSRF 拦截: {exc}",
                    elapsed_ms=int((time.monotonic() - started) * 1000),
                )

            if self.ctx:
                self.ctx.throttle(current_url)
                gate = self.ctx.domain_gate(current_url)
            else:
                gate = None

            try:
                client = self._get_client(timeout, allow_private=private_allowed)
                resp = client.request(
                    method.upper(),
                    current_url,
                    headers=merged_headers,
                    params=params if hop == 0 else None,
                    data=data,
                    json=json_body,
                    cookies=merged_cookies,
                    timeout=timeout,
                    follow_redirects=False,
                )
            except (httpx.HTTPError, SSRFError) as exc:
                self._record_destination()
                return FetchResult(
                    url=url,
                    status=0,
                    error=f"{type(exc).__name__}: {exc}",
                    elapsed_ms=int((time.monotonic() - started) * 1000),
                )
            finally:
                if gate is not None:
                    gate.release()

            # 少数站点按 TLS 指纹封 httpx（同一 UA 用 curl 能过、httpx 403）。
            # 只对 403 换 curl_cffi 的 Chrome 指纹重试一次；SSRF 校验已在上面做过。
            if resp.status_code == 403:
                cf = self._fetch_via_curl_cffi(
                    method.upper(), current_url, merged_headers, params if hop == 0 else None,
                    data, json_body, merged_cookies, timeout,
                )
                if cf is not None:
                    resp = cf

            self._record_destination(resp)
            location = resp.headers.get("location", "")
            if resp.status_code in (301, 302, 303, 307, 308) and location:
                nxt = str(httpx.URL(current_url).join(location))
                old_url, new_url = httpx.URL(current_url), httpx.URL(nxt)
                if (old_url.scheme, old_url.host, old_url.port) != (new_url.scheme, new_url.host, new_url.port):
                    merged_headers = {
                        key: value for key, value in merged_headers.items()
                        if key.lower() not in {"authorization", "cookie", "proxy-authorization", "host"}
                    }
                    merged_cookies = {}
                history.append(nxt)
                current_url = nxt
                if (
                    resp.status_code in (302, 303) and method.upper() != "HEAD"
                    or resp.status_code == 301 and method.upper() == "POST"
                ):
                    method = "GET"
                    data = None
                    json_body = None
                    merged_headers = {
                        key: value for key, value in merged_headers.items()
                        if key.lower() not in {"content-length", "content-type", "transfer-encoding"}
                    }
                continue

            text = ""
            json_data = None
            content_type = resp.headers.get("content-type", "")
            if "json" in content_type or (resp.content[:1] in (b"{", b"[")):
                try:
                    json_data = resp.json()
                    text = resp.text
                except Exception:
                    text = resp.text
            else:
                try:
                    text = resp.text
                except Exception:
                    text = resp.content.decode("utf-8", errors="replace")

            return FetchResult(
                url=url,
                status=resp.status_code,
                text=text,
                content=resp.content,
                headers=dict(resp.headers),
                elapsed_ms=int((time.monotonic() - started) * 1000),
                final_url=current_url,
                json_data=json_data,
                history=history,
            )

        return FetchResult(
            url=url,
            status=0,
            error=f"重定向次数超过 {max_redirects}",
            history=history,
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )

    def get(self, url: str, **kw: Any) -> FetchResult:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw: Any) -> FetchResult:
        return self.request("POST", url, **kw)


def load_login_state(ctx: RunContext) -> dict[str, Any]:
    """从项目的 login_profile 读取凭据（已解密），返回 cookies/headers/storage。"""
    from ..models import LoginProfile
    from ..services.secrets import decrypt_text
    import json

    cfg = (ctx.project.config or {}).get("login_profile_id")
    if not cfg:
        return {}
    profile = ctx.db.get(LoginProfile, cfg)
    if not profile or profile.tenant_id != ctx.project.tenant_id:
        return {}
    raw = decrypt_text(profile.payload_enc)
    try:
        payload = json.loads(raw) if raw else {}
    except Exception:
        payload = {}
    payload.setdefault("mode", profile.mode)
    payload["_profile_id"] = profile.id
    payload["_site"] = profile.site
    return payload


def apply_login_state(client: HttpClient, state: dict[str, Any], site: str = "") -> None:
    mode = state.get("mode", "cookie")
    if mode in ("cookie", "credentials", "storage"):
        cookies = state.get("cookies") or {}
        if isinstance(cookies, str):
            for part in cookies.split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    client.cookies[k.strip()] = v.strip()
        else:
            client.cookies.update({str(k): str(v) for k, v in cookies.items()})
        headers = state.get("headers") or {}
        client.headers.update({str(k): str(v) for k, v in headers.items()})
    if mode == "token":
        token = state.get("token", "")
        header = state.get("token_header", "Authorization")
        prefix = state.get("token_prefix", "Bearer ")
        if token:
            client.headers[header] = f"{prefix}{token}" if prefix else token
