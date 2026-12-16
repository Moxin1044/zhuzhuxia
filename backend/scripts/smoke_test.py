"""后端冒烟测试：覆盖认证、项目、工作流、运行、数据、导出、定时、登录态、选择器、安全。

用法： .venv\\Scripts\\python.exe backend\\scripts\\smoke_test.py
"""
from __future__ import annotations

import sys
import time

import httpx

BASE = "http://127.0.0.1:8000/api"
PASS, FAIL = [], []


def check(name: str, cond: bool, extra: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra and not cond else ""))


def main() -> int:
    with httpx.Client(base_url=BASE, timeout=40) as c:
        r = c.post("/auth/login", json={"username": "admin", "password": "admin123"})
        check("auth.login", r.status_code == 200, r.text[:200])
        token = r.json().get("access_token", "")
        c.headers["Authorization"] = f"Bearer {token}"

        r = c.get("/auth/user-info")
        check("auth.user-info", r.status_code == 200 and r.json().get("realName"), r.text[:200])
        r = c.get("/auth/codes")
        check("auth.codes", r.status_code == 200 and len(r.json()) > 0, r.text[:200])

        r = c.get("/projects")
        projects = r.json() if r.status_code == 200 else []
        check("projects.list", r.status_code == 200 and len(projects) >= 1, r.text[:200])
        project = projects[0] if projects else None
        if not project:
            return 1

        r = c.get(f"/projects/{project['id']}/workflow")
        wf = r.json() if r.status_code == 200 else {}
        check("workflow.get", r.status_code == 200 and wf.get("graph", {}).get("nodes"), r.text[:200])

        graph = wf.get("graph") or {"nodes": [], "edges": []}
        r = c.post(f"/projects/{project['id']}/workflow/validate", json={"graph": graph})
        check("workflow.validate", r.status_code == 200 and r.json().get("valid") is True, r.text[:200])

        r = c.get("/system/nodes")
        check("system.nodes", r.status_code == 200 and len(r.json()) > 10, r.text[:120])

        r = c.get("/system/stats")
        check("system.stats", r.status_code == 200 and "records" in r.json(), r.text[:120])

        r = c.post(f"/projects/{project['id']}/runs", json={"priority": 4})
        run = r.json() if r.status_code == 200 else {}
        check("runs.create", r.status_code == 200 and run.get("status") == "queued", r.text[:200])

        run_id = run.get("id")
        if run_id:
            status = ""
            for _ in range(40):
                time.sleep(1.5)
                d = c.get(f"/runs/{run_id}").json()
                status = d.get("status", "")
                if status in ("completed", "partial", "failed", "canceled"):
                    break
            check("runs.finish", status in ("completed", "partial"), f"status={status}")
            check("runs.stats", isinstance(d.get("stats"), dict) and "pages" in d.get("stats", {}), str(d.get("stats"))[:200])
            check("runs.events", len(d.get("events", [])) > 0, "")
            r = c.post(f"/runs/{run_id}/cancel")
            check("runs.cancel", r.status_code == 200, r.text[:120])

        r = c.get(f"/projects/{project['id']}/records?page=1&page_size=5")
        records = r.json() if r.status_code == 200 else {}
        check("records.list", r.status_code == 200 and "items" in records, r.text[:200])
        if records.get("items"):
            rec_id = records["items"][0]["id"]
            r = c.get(f"/records/{rec_id}")
            check("records.detail", r.status_code == 200 and "record" in r.json(), r.text[:200])

        r = c.post("/records/export", json={"project_id": project["id"], "format": "jsonl"})
        job = r.json() if r.status_code == 200 else {}
        check("records.export", r.status_code == 200 and job.get("id"), r.text[:200])
        if job.get("id"):
            ok = False
            for _ in range(20):
                time.sleep(1)
                jobs = c.get("/exports").json()
                target = next((j for j in jobs if j["id"] == job["id"]), None)
                if target and target["status"] == "completed":
                    ok = True
                    check("exports.file", bool(target.get("file")), str(target)[:200])
                    break
            check("exports.complete", ok, "导出未在 20s 内完成")

        r = c.get("/schedules")
        check("schedules.list", r.status_code == 200, r.text[:120])
        r = c.get("/schedules/validate/cron?cron=0%203%20*%20*%20*")
        check("schedules.cron", r.status_code == 200 and r.json().get("valid"), r.text[:200])

        r = c.get("/sessions")
        check("sessions.list", r.status_code == 200, r.text[:120])
        if r.status_code == 200 and r.json():
            profile = r.json()[0]
            check("sessions.mask", c.get(f"/sessions/{profile['id']}/payload-mask").status_code == 200, "")

        r = c.post("/system/selector/probe", json={"url": "https://books.toscrape.com/", "selector": "article.product_pod", "all_matches": True})
        probe = r.json() if r.status_code == 200 else {}
        check("selector.probe", r.status_code == 200 and probe.get("matchCount", 0) > 0, r.text[:200])

        r = c.post("/system/selector/pagination", json={"url": "https://books.toscrape.com/"})
        check("selector.pagination", r.status_code == 200 and len(r.json().get("rules", [])) > 0, r.text[:200])

        r = c.post(
            "/system/debug/node",
            json={"project_id": project["id"], "node": {"id": "t", "type": "http.request", "config": {"url": "https://books.toscrape.com/"}}},
        )
        check("system.debug-node", r.status_code == 200 and r.json().get("ok"), r.text[:200])

        r = c.get("/system/security/check-url?url=http://169.254.169.254/latest/meta-data/")
        check("security.ssrf", r.status_code == 200 and r.json().get("allowed") is False, r.text[:200])
        r = c.get("/system/security/check-url?url=https://books.toscrape.com/")
        check("security.allow", r.status_code == 200 and r.json().get("allowed") is True, r.text[:200])

        r = c.get("/queue/stats")
        check("queue.stats", r.status_code == 200 and "counts" in r.json(), r.text[:120])

        r = c.get("/system/audit?page=1&page_size=5")
        check("system.audit", r.status_code == 200 and "items" in r.json(), r.text[:120])

        r = c.get("/system/workers")
        check("system.workers", r.status_code == 200 and len(r.json()) >= 1, r.text[:120])

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("failed:", ", ".join(FAIL))
    return 0 if not FAIL else 2


if __name__ == "__main__":
    sys.exit(main())
