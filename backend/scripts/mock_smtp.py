"""极简 SMTP 测试服务器：仅用于本地验证邮件通知配置（不发送真实邮件）。"""
from __future__ import annotations

import socket
import sys
import threading


def handle(conn: socket.socket) -> None:
    stream = conn.makefile("rwb", buffering=0)

    def reply(line: str) -> None:
        stream.write((line + "\r\n").encode())

    reply("220 localhost 珠珠侠 mock smtp")
    data_mode = False
    lines: list[str] = []
    while True:
        raw = stream.readline()
        if not raw:
            break
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        if data_mode:
            if line == ".":
                data_mode = False
                print(f"[mock-smtp] message received ({len(lines)} lines)", flush=True)
                for item in lines[:8]:
                    print("  " + item[:120], flush=True)
                lines.clear()
                reply("250 OK queued")
            else:
                lines.append(line)
            continue
        cmd = line.upper()
        if cmd.startswith(("EHLO", "HELO")):
            reply("250-localhost")
            reply("250-8BITMIME")
            reply("250 OK")
        elif cmd.startswith("MAIL FROM"):
            reply("250 OK")
        elif cmd.startswith("RCPT TO"):
            reply("250 OK")
        elif cmd == "DATA":
            data_mode = True
            reply("354 End data with <CR><LF>.<CR><LF>")
        elif cmd == "RSET":
            reply("250 OK")
        elif cmd == "QUIT":
            reply("221 Bye")
            break
        else:
            reply("250 OK")
    conn.close()


def serve(port: int = 2525) -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", port))
    server.listen(8)
    print(f"[mock-smtp] listening on 127.0.0.1:{port}", flush=True)
    while True:
        conn, _ = server.accept()
        threading.Thread(target=handle, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 2525)
