"""FastAPI 应用入口：初始化数据库、装载路由、健康检查。"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .db import init_db
from .routers import auth as auth_router
from .routers import compat_data, compat_ops
from .routers import inbox as inbox_router
from .routers import tenants as tenants_router
from .routers import users as users_router
from .routers import ws as ws_router

logger = logging.getLogger("spider.main")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
    init_db()
    from .seed import ensure_seed

    summary = ensure_seed()
    app.state.seed_summary = summary
    try:
        from .demo import ensure_demo_data

        demo = ensure_demo_data()
        app.state.demo = demo
        logger.info("demo data: %s", demo)
    except Exception as exc:  # 示例数据失败不影响启动
        logger.warning("demo data skipped: %s", exc)
    logger.info("珠珠侠 已启动，数据目录 %s", settings.data_dir)
    yield
    logger.info("珠珠侠 已停止")


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="多租户可视化 Web 数据采集平台 · 工作流编排 · 分布式 Worker · 增量数据资产",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url=f"{settings.api_prefix}/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins + ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-Id"],
)

api = APIRouter(prefix=settings.api_prefix)
from .api_contract import require_business_scope
from .routers import public_api
from .routers import geo
from .routers import plugins as plugins_router
# 先注册主链路（compat_*），避免 /tenants/quota 被 /tenants/{tenant_id} 抢先匹配
api.include_router(compat_ops.router, dependencies=[Depends(require_business_scope)])
api.include_router(compat_data.router, dependencies=[Depends(require_business_scope)])
api.include_router(public_api.router)
api.include_router(geo.router)
api.include_router(geo.router, prefix='/v1')
api.include_router(plugins_router.router, dependencies=[Depends(require_business_scope)])
api.include_router(auth_router.router)
api.include_router(users_router.router, dependencies=[Depends(require_business_scope)])
api.include_router(tenants_router.router, dependencies=[Depends(require_business_scope)])
api.include_router(inbox_router.router, dependencies=[Depends(require_business_scope)])
app.include_router(api)

# WebSocket 不走 /api 前缀，前端直连 /ws/...
app.include_router(ws_router.router)


@app.get("/health", tags=["system"])
def health() -> dict:
    return {
        "status": "ok",
        "app": settings.app_name,
        "env": settings.env,
        "demo": settings.demo_mode,
        "database": settings.db_kind,
    }


# --------------------------------------------------------------------------- #
# 生产环境：托管前端构建产物（存在 dist 时根路径直接返回页面，否则返回服务信息）
# --------------------------------------------------------------------------- #
DIST = Path(__file__).resolve().parents[2] / "vben" / "apps" / "web-antd" / "dist"


@app.get("/", include_in_schema=False)
def root():
    index = DIST / "index.html"
    if index.is_file():
        return FileResponse(index)
    return {"name": settings.app_name, "docs": "/docs", "api": settings.api_prefix}


if (DIST / "index.html").exists():
    if (DIST / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        candidate = DIST / full_path
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html")


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=settings.env == "dev")
