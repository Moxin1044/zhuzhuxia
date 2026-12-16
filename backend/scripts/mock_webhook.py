"""本地飞书 Webhook 模拟器：接收 POST 并返回 {"code":0}，记录到文件便于验证。"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

LOG = "webhook_calls.jsonl"


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": datetime.utcnow().isoformat(), "body": raw}, ensure_ascii=False) + "\n")
        body = json.dumps({"code": 0, "msg": "success", "data": {}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # 静默
        return


if __name__ == "__main__":
    port = int(sys.argv[1] if len(sys.argv) > 1 else 8899)
    print(f"mock webhook on http://127.0.0.1:{port}/hook", flush=True)
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
