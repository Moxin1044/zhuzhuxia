"""WebSocket 冒烟测试：/ws/monitor 与 /ws/runs/{id}。"""
from __future__ import annotations

import asyncio
import json
import sys

import httpx
import websockets

BASE = "http://127.0.0.1:8000"
WS = "ws://127.0.0.1:8000"


async def main() -> None:
    async with httpx.AsyncClient(base_url=BASE, timeout=20) as client:
        res = await client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        res.raise_for_status()
        token = res.json()["access_token"]

        async with websockets.connect(f"{WS}/ws/monitor?token={token}") as ws:
            msg = await asyncio.wait_for(ws.recv(), timeout=15)
            data = json.loads(msg)
            print("monitor type:", data.get("type"))
            print("runs:", len(data.get("runs", [])), "queue:", data.get("queue"))
            print("workers:", [f"{w['name']}:{w['status']}" for w in data.get("workers", [])])

        runs = (await client.get("/api/runs?limit=1", headers={"Authorization": f"Bearer {token}"})).json()
        if runs:
            run_id = runs[0]["id"]
            async with websockets.connect(f"{WS}/ws/runs/{run_id}?token={token}") as ws:
                first = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
                print("run ws first frame:", first.get("type"), first.get("runId", "")[:8])
        else:
            print("no runs to test /ws/runs")


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
