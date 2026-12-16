"""在 TCP 建连时验证并固定 IP，保留原始 HTTP Host 和 TLS SNI。"""
from __future__ import annotations

import httpcore
import httpx

from ..services.ssrf import SSRFError, resolve_host, validate_url


class ValidatedBackend(httpcore.SyncBackend):
    def __init__(self, *, allow_private: bool, allow_hosts: list[str]) -> None:
        self.allow_private = allow_private
        self.allow_hosts = {host.lower() for host in allow_hosts}

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        ips = resolve_host(host, port)
        if not ips:
            raise SSRFError(f"无法解析主机: {host}")
        # 先验证全部解析结果，再尝试连接；不允许公共/私网混合解析绕过检查。
        if host.lower() not in self.allow_hosts:
            for ip in ips:
                literal = f"[{ip}]" if ":" in ip else ip
                validate_url(
                    f"http://{literal}:{port}",
                    allow_private=self.allow_private,
                    allow_ports={port},
                    resolve=False,
                )
        last_error = None
        for ip in ips:
            try:
                return super().connect_tcp(
                    ip, port, timeout=timeout,
                    local_address=local_address, socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_error = exc
        raise last_error


class ValidatedTransport(httpx.HTTPTransport):
    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = super().handle_request(request)
        # 在正文读取/连接关闭之前获取实际对端；复用连接也能正确记录。
        stream = response.extensions.get('network_stream')
        try:
            address = stream.get_extra_info('server_addr') if stream else None
            if address:
                response.extensions['spider_peer_ip'] = address[0]
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        return response

    def __init__(self, *, allow_private: bool, allow_hosts: list[str]) -> None:
        super().__init__()
        # HTTPX 不公开 network_backend 参数；仅替换底层连接池，其余请求适配和
        # 异常映射沿用 HTTPTransport。httpcore 约束在 1.x，回归覆盖建连行为。
        self._pool.close()
        self._pool = httpcore.ConnectionPool(
            max_connections=20,
            max_keepalive_connections=10,
            network_backend=ValidatedBackend(allow_private=allow_private, allow_hosts=allow_hosts),
        )
