"""示例数据：首次启动创建演示项目、工作流、定时任务与登录态（幂等）。"""
from __future__ import annotations

from sqlalchemy import select

from .db import SessionLocal
from .models import LoginProfile, Project, Schedule, Setting, Tenant, Workflow, WorkflowRevision
from .services.secrets import encrypt_text
from .tasks.scheduler import compute_next

BOOKS_GRAPH = {
    "nodes": [
        {"id": "start", "type": "flow.start", "name": "开始", "config": {"url": "https://books.toscrape.com/catalogue/page-1.html"}, "position": {"x": 60, "y": 240}},
        {"id": "fetch", "type": "http.request", "name": "访问列表页", "config": {"url": "{{vars.next_url}}", "method": "GET", "timeout": 30}, "position": {"x": 320, "y": 240}},
        {
            "id": "extract",
            "type": "extract.list",
            "name": "提取书籍",
            "config": {
                "container": "article.product_pod",
                "fields": [
                    {"name": "title", "selector": "h3 a", "attr": "title", "kind": "css"},
                    {"name": "price", "selector": ".price_color", "kind": "css"},
                    {"name": "stock", "selector": ".instock.availability", "kind": "css"},
                    {"name": "link", "selector": "h3 a", "attr": "href", "kind": "css", "absolute_url": True},
                ],
            },
            "position": {"x": 600, "y": 240},
        },
        {
            "id": "clean",
            "type": "data.clean",
            "name": "清洗价格",
            "config": {
                "scope": "items",
                "rules": {
                    "price": {"regex": [{"pattern": "[^0-9.]", "repl": ""}], "cast": "float"},
                    "title": {"collapse_ws": True},
                },
            },
            "position": {"x": 860, "y": 240},
        },
        {"id": "store", "type": "data.store", "name": "保存数据", "config": {"policy": {"unique_fields": ["link"]}}, "position": {"x": 1120, "y": 240}},
        {"id": "page", "type": "paginate", "name": "翻页", "config": {"mode": "auto", "max_pages": 3, "selector": "li.next a"}, "position": {"x": 1120, "y": 470}},
        {"id": "notify", "type": "util.notify", "name": "飞书通知", "config": {"status": "completed"}, "position": {"x": 1380, "y": 470}},
        {"id": "end", "type": "flow.end", "name": "结束", "config": {}, "position": {"x": 1620, "y": 470}},
    ],
    "edges": [
        {"id": "e1", "source": "start", "target": "fetch"},
        {"id": "e2", "source": "fetch", "target": "extract", "sourceHandle": "success"},
        {"id": "e3", "source": "extract", "target": "clean"},
        {"id": "e4", "source": "clean", "target": "store"},
        {"id": "e5", "source": "store", "target": "page"},
        {"id": "e6", "source": "page", "target": "fetch", "sourceHandle": "has_next"},
        {"id": "e7", "source": "page", "target": "notify", "sourceHandle": "done"},
        {"id": "e8", "source": "notify", "target": "end"},
    ],
}

QUOTES_GRAPH = {
    "nodes": [
        {"id": "start", "type": "flow.start", "name": "开始", "config": {"url": "https://quotes.toscrape.com/js/"}, "position": {"x": 40, "y": 200}},
        {"id": "goto", "type": "browser.goto", "name": "浏览器访问", "config": {"url": "{{vars.start_url}}", "wait_until": "networkidle", "wait_for": ".quote"}, "position": {"x": 280, "y": 200}},
        {"id": "extract", "type": "extract.list", "name": "提取名言", "config": {"container": ".quote", "fields": [{"name": "quote", "selector": ".text", "kind": "css"}, {"name": "author", "selector": ".author", "kind": "css"}]}, "position": {"x": 540, "y": 200}},
        {"id": "store", "type": "data.store", "name": "保存", "config": {"policy": {"unique_fields": ["quote"]}}, "position": {"x": 800, "y": 200}},
        {"id": "end", "type": "flow.end", "name": "结束", "config": {}, "position": {"x": 1040, "y": 200}},
    ],
    "edges": [
        {"id": "e1", "source": "start", "target": "goto"},
        {"id": "e2", "source": "goto", "target": "extract"},
        {"id": "e3", "source": "extract", "target": "store"},
        {"id": "e4", "source": "store", "target": "end"},
    ],
}


def ensure_demo_data() -> dict:
    db = SessionLocal()
    try:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == "default"))
        if tenant is None:
            return {"skipped": "no tenant"}
        existing = db.scalar(select(Project).where(Project.tenant_id == tenant.id, Project.name == "图书价格监控"))
        if existing is not None:
            return {"skipped": "already seeded"}

        from .models import User

        owner = db.scalar(select(User).where(User.tenant_id == tenant.id, User.role == "owner"))

        project = Project(
            tenant_id=tenant.id,
            name="图书价格监控",
            description="演示：HTTP 采集 + 列表提取 + 清洗 + 自动翻页 + 增量入库",
            engine="http",
            status="active",
            config={
                "limits": {"rpm": 30, "concurrency": 2, "max_pages": 3, "delay_ms": 200},
                "data_policy": {
                    "unique_fields": ["link"],
                    "keep_history": True,
                    "schema": [
                        {"field": "title", "required": True, "type": "str"},
                        {"field": "price", "required": True, "type": "float"},
                    ],
                },
                "notify": {"webhook": "", "secret": ""},
            },
            created_by=owner.id if owner else None,
        )
        db.add(project)
        db.flush()
        workflow = Workflow(
            tenant_id=tenant.id,
            project_id=project.id,
            name="图书价格采集",
            version=1,
            graph=BOOKS_GRAPH,
            created_by=owner.id if owner else None,
        )
        db.add(workflow)
        db.flush()
        project.workflow_id = workflow.id
        db.add(
            WorkflowRevision(
                workflow_id=workflow.id,
                tenant_id=tenant.id,
                version=1,
                graph=BOOKS_GRAPH,
                note="示例工作流",
                created_by=owner.id if owner else None,
            )
        )

        browser_project = Project(
            tenant_id=tenant.id,
            name="动态页面示例（浏览器）",
            description="演示：浏览器渲染 + 等待元素 + 提取（需安装 playwright + chromium）",
            engine="browser",
            status="active",
            config={"limits": {"rpm": 20, "concurrency": 1, "max_pages": 1, "delay_ms": 500}},
            created_by=owner.id if owner else None,
        )
        db.add(browser_project)
        db.flush()
        browser_wf = Workflow(
            tenant_id=tenant.id,
            project_id=browser_project.id,
            name="动态页面采集",
            version=1,
            graph=QUOTES_GRAPH,
            created_by=owner.id if owner else None,
        )
        db.add(browser_wf)
        db.flush()
        browser_project.workflow_id = browser_wf.id

        db.add(
            Schedule(
                tenant_id=tenant.id,
                project_id=project.id,
                name="每天凌晨 3 点采集",
                cron="0 3 * * *",
                timezone="Asia/Shanghai",
                enabled=True,
                params={},
                priority=5,
                next_run_at=compute_next("0 3 * * *", "Asia/Shanghai"),
                created_by=owner.id if owner else None,
            )
        )

        db.add(
            LoginProfile(
                tenant_id=tenant.id,
                name="示例：Cookie 登录态",
                site="quotes.toscrape.com",
                mode="cookie",
                payload_enc=encrypt_text("{}"),
                status="unknown",
                check_url="https://quotes.toscrape.com/",
                check_type="text",
                check_expr="Quotes",
                check_interval=1800,
                visibility="team",
                owner_id=owner.id if owner else None,
            )
        )

        for key, value in {
            "notify.feishu": {"webhook": "", "secret": "", "events": ["run.completed", "run.failed"]},
            "ocr.engine": {"engine": "auto", "fallback": ["ddddocr", "pyocrcaptcha"]},
            "security": {"ssrf_block_private": True, "respect_robots": True, "max_redirects": 5},
            "branding": {"name": "珠珠侠", "theme": "spider"},
        }.items():
            exists = db.scalar(select(Setting).where(Setting.tenant_id == tenant.id, Setting.key == key))
            if exists is None:
                db.add(Setting(tenant_id=tenant.id, key=key, value=value))

        db.commit()
        return {"project": project.id, "workflow": workflow.id, "browser_project": browser_project.id}
    finally:
        db.close()
