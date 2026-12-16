# @Moxin1044 2026-12-14
"""插件文件管理：列出、读源码、保存、上传、下载、删除。

只操作插件目录下的 .py 文件，路径一律取 basename，防止跳出目录。
"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from ..config import settings
from ..deps import Principal, require_role

router = APIRouter(prefix="/plugins", tags=["plugins"])

admin = require_role("admin")
MAX_SIZE = 2 * 1024 * 1024  # 2 MB，插件不该更大


def _plugin_dir() -> Path:
    # 与 plugin.python 节点共用同一个目录
    path = Path(settings.plugin_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe(name: str, *, must_exist: bool = True) -> Path:
    base = os.path.basename((name or "").strip())
    if not base or base.startswith(".") or base in {"__pycache__"}:
        raise HTTPException(status_code=400, detail="文件名不合法")
    if not base.endswith(".py"):
        raise HTTPException(status_code=400, detail="只支持 .py 插件")
    path = _plugin_dir() / base
    if must_exist and not path.is_file():
        raise HTTPException(status_code=404, detail="插件不存在")
    return path


def _meta(path: Path) -> dict:
    st = path.stat()
    return {
        "name": path.name,
        "size": st.st_size,
        "modified_at": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
    }


@router.get("")
def list_plugins(principal: Principal = Depends(admin)):
    files = sorted(_plugin_dir().glob("*.py"), key=lambda p: p.stat().st_mtime, reverse=True)
    return {"items": [_meta(p) for p in files]}


@router.get("/{name}")
def get_plugin(name: str, principal: Principal = Depends(admin)):
    path = _safe(name)
    return {**_meta(path), "code": path.read_text(encoding="utf-8", errors="replace")}


@router.put("/{name}")
def save_plugin(name: str, payload: dict, principal: Principal = Depends(admin)):
    code = payload.get("code")
    if not isinstance(code, str):
        raise HTTPException(status_code=400, detail="缺少 code 字段")
    if len(code.encode("utf-8")) > MAX_SIZE:
        raise HTTPException(status_code=413, detail="文件超过 2MB")
    path = _safe(name, must_exist=False)
    path.write_text(code, encoding="utf-8")
    return _meta(path)


@router.post("/upload")
async def upload_plugin(
    file: UploadFile = File(...),
    principal: Principal = Depends(admin),
):
    raw = await file.read()
    if len(raw) > MAX_SIZE:
        raise HTTPException(status_code=413, detail="文件超过 2MB")
    path = _safe(file.filename or "", must_exist=False)
    path.write_bytes(raw)
    return _meta(path)


@router.get("/{name}/download")
def download_plugin(name: str, principal: Principal = Depends(admin)):
    path = _safe(name)
    return FileResponse(path, filename=path.name, media_type="text/x-python")


@router.delete("/{name}")
def delete_plugin(name: str, principal: Principal = Depends(admin)):
    path = _safe(name)
    path.unlink()
    return {"ok": True, "name": path.name}
