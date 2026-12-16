"""SSRF 防护：协议/端口/私网地址/DNS 重绑定/重定向逐跳校验。"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

ALLOWED_SCHEMES = {"http", "https"}
DEFAULT_PORTS = {"http": 80, "https": 443}
BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata",
    "metadata.google.internal",
    "instance-data",
}


class SSRFError(ValueError):
    """SSRF 校验失败。"""


def _is_blocked_ip(ip: ipaddress._BaseAddress) -> bool:
    # 演示模式：部分环境使用 DNS 代理（fake-ip 198.18.0.0/15），仅此网段放行
    from ..config import settings

    # 本地/内网部署可整体关闭私网拦截（SPIDER_SSRF_BLOCK_PRIVATE=0）
    if not settings.ssrf_block_private:
        return False
    if settings.demo_mode and ip in ipaddress.ip_network("198.18.0.0/15"):
        return False
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or (isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None)
        or str(ip) in {"100.100.100.200", "169.254.169.254", "fd00:ec2::254"}
    )


def resolve_host(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise SSRFError(f"域名解析失败: {host} ({exc})") from exc
    return sorted({info[4][0] for info in infos})


def validate_url(
    url: str,
    *,
    allow_private: bool = False,
    allow_hosts: list[str] | None = None,
    allow_ports: set[int] | None = None,
    resolve: bool = True,
) -> dict:
    """校验 URL 是否允许抓取，返回解析信息（含 IP 列表）。"""
    if not url or not isinstance(url, str):
        raise SSRFError("URL 为空")
    parts = urlsplit(url.strip())
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        raise SSRFError(f"协议不允许: {parts.scheme or '(none)'}")
    host = (parts.hostname or "").strip().lower()
    if not host:
        raise SSRFError("缺少主机名")

    allow_hosts = [h.lower() for h in (allow_hosts or [])]
    if host in BLOCKED_HOSTNAMES and host not in allow_hosts:
        raise SSRFError(f"主机名被禁止: {host}")

    port = parts.port or DEFAULT_PORTS[parts.scheme.lower()]
    allowed_ports = allow_ports or {80, 443, 8000, 8080, 8081, 8443, 3000, 5000, 9000}
    if port not in allowed_ports and host not in allow_hosts:
        raise SSRFError(f"端口不允许: {port}")

    ips: list[str] = []
    if host in allow_hosts:
        return {"url": url, "host": host, "port": port, "ips": ips, "allowed_by": "host-allowlist"}

    # 直接写 IP 的情况
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if _is_blocked_ip(ip) and not allow_private:
            raise SSRFError(f"禁止访问内网地址: {host}")
        ips = [str(ip)]
    else:
        if resolve:
            ips = resolve_host(host, port)
            if not allow_private:
                for raw in ips:
                    try:
                        ip = ipaddress.ip_address(raw)
                    except ValueError:
                        continue
                    if _is_blocked_ip(ip):
                        raise SSRFError(f"禁止访问内网地址: {host} -> {raw}")
            if not ips:
                raise SSRFError(f"无法解析主机: {host}")
    return {"url": url, "host": host, "port": port, "ips": ips, "allowed_by": "public"}


def assert_public_host(host: str, *, allow_private: bool = False, allow_hosts: list[str] | None = None) -> None:
    """DNS 重绑定二次校验：请求前后各校验一次解析结果。"""
    host = host.strip().lower()
    if host in (allow_hosts or []):
        return
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if _is_blocked_ip(ip) and not allow_private:
            raise SSRFError(f"禁止访问内网地址: {host}")
        return
    for raw in resolve_host(host, 443):
        ip = ipaddress.ip_address(raw)
        if _is_blocked_ip(ip) and not allow_private:
            raise SSRFError(f"DNS 重绑定拦截: {host} -> {raw}")


def strip_userinfo(url: str) -> str:
    """移除 URL 内嵌凭据，防止日志/审计泄露。"""
    parts = urlsplit(url)
    if parts.username or parts.password:
        netloc = parts.hostname or ""
        if parts.port:
            netloc += f":{parts.port}"
        return parts._replace(netloc=netloc).geturl()
    return url
