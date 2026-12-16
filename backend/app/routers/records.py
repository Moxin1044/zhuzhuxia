"""数据记录路由：查询、搜索、手工修订、软删除、批量清理、导出。"""
from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..data.pipeline import purge_records
from ..db import get_db
from ..db_compat import json_as_text
from ..engine.pagination import content_hash
from ..models import ExportJob, Project, Record, RecordRevision, utcnow
from ..services.audit import write_audit
from .system import CurrentUserDep, client_meta


router = APIRouter(prefix="/records", tags=["records"])

EXPORT_FORMATS = ("csv", "jsonl")
MAX_EXPORT_ROWS = 50000


# --------------------------------------------------------------------------- #
# 载荷
# --------------------------------------------------------------------------- #
class RecordPatch(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)
    source_url: str | None = None
    comment: str = ""


class BulkDeleteIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=1000)


class PurgeIn(BaseModel):
    project_id: str
    older_than_days: int | None = Field(default=None, ge=1, le=3650)
    archive: bool = True


class ExportIn(BaseModel):
    project_id: str
    fmt: str = "csv"
    filters: dict[str, Any] = Field(default_factory=dict)
    limit: int = Field(default=10000, ge=1, le=MAX_EXPORT_ROWS)


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #
def record_out(rec: Record) -> dict[str, Any]:
    return {
        "id": rec.id,
        "projectId": rec.project_id,
        "runId": rec.run_id,
        "taskId": rec.task_id,
        "sourceUrl": rec.source_url,
        "uniqueKey": rec.unique_key,
        "changeType": rec.change_type,
        "version": rec.version,
        "isCurrent": rec.is_current,
        "isDeleted": rec.is_deleted,
        "contentHash": rec.content_hash,
        "collectedAt": rec.collected_at,
        "data": rec.data or {},
    }


def get_record(db: Session, tenant_id: str, record_id: str) -> Record:
    rec = db.get(Record, record_id)
    if rec is None or rec.tenant_id != tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "记录不存在")
    return rec


def _filter_conditions(
    user_id: str,
    *,
    project_id: str | None,
    run_id: str | None,
    q: str | None,
    change_type: str | None,
    unique_key: str | None,
    start: datetime | None,
    end: datetime | None,
    include_deleted: bool,
) -> list[Any]:
    tenant_id = user_id
    cond: list[Any] = [Record.tenant_id == tenant_id]
    if project_id:
        cond.append(Record.project_id == project_id)
    if run_id:
        cond.append(Record.run_id == run_id)
    if change_type:
        cond.append(Record.change_type == change_type)
    if unique_key:
        cond.append(Record.unique_key == unique_key)
    if start:
        cond.append(Record.collected_at >= start)
    if end:
        cond.append(Record.collected_at <= end)
    if not include_deleted:
        cond.append(Record.is_deleted.is_(False))
    if q:
        like = f"%{q.strip()}%"
        cond.append(
            or_(
                json_as_text(Record.data).ilike(like),
                Record.unique_key.ilike(like),
                Record.source_url.ilike(like),
            )
        )
    return cond


# --------------------------------------------------------------------------- #
# 查询
# --------------------------------------------------------------------------- #
@router.get("", summary="记录列表 / 搜索")
def list_records(
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    project_id: str | None = Query(default=None),
    run_id: str | None = Query(default=None),
    q: str | None = Query(default=None, description="全文关键字（data/unique_key/source_url）"),
    change_type: str | None = Query(default=None),
    unique_key: str | None = Query(default=None),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    include_deleted: bool = Query(default=False),
    only_current: bool = Query(default=True),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=500),
    order: str = Query(default="-collected_at"),
) -> dict[str, Any]:
    cond = _filter_conditions(
        user.tenant_id,
        project_id=project_id,
        run_id=run_id,
        q=q,
        change_type=change_type,
        unique_key=unique_key,
        start=start,
        end=end,
        include_deleted=include_deleted,
    )
    if only_current:
        cond.append(Record.is_current.is_(True))

    total = int(db.execute(select(func.count(Record.id)).where(*cond)).scalar() or 0)
    sort_map = {
        "collected_at": Record.collected_at,
        "version": Record.version,
        "unique_key": Record.unique_key,
    }
    col = sort_map.get(order.lstrip("-"), Record.collected_at)
    rows = db.execute(
        select(Record)
        .where(*cond)
        .order_by(col.desc() if order.startswith("-") else col.asc())
        .offset((page - 1) * size)
        .limit(size)
    ).scalars().all()
    return {"total": total, "page": page, "size": size, "items": [record_out(r) for r in rows]}


@router.get("/stats", summary="记录统计")
def record_stats(
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    project_id: str | None = Query(default=None),
) -> dict[str, Any]:
    cond: list[Any] = [Record.tenant_id == user.tenant_id, Record.is_current.is_(True)]
    if project_id:
        cond.append(Record.project_id == project_id)
    total = int(db.execute(select(func.count(Record.id)).where(*cond)).scalar() or 0)
    by_change = db.execute(
        select(Record.change_type, func.count(Record.id)).where(*cond).group_by(Record.change_type)
    ).all()
    by_project = db.execute(
        select(Record.project_id, func.count(Record.id))
        .where(Record.tenant_id == user.tenant_id, Record.is_current.is_(True))
        .group_by(Record.project_id)
    ).all()
    deleted = int(
        db.execute(
            select(func.count(Record.id)).where(
                Record.tenant_id == user.tenant_id, Record.is_deleted.is_(True)
            )
        ).scalar()
        or 0
    )
    return {
        "total": total,
        "deleted": deleted,
        "byChangeType": {k: int(v) for k, v in by_change},
        "byProject": {k: int(v) for k, v in by_project},
    }


@router.get("/{record_id}", summary="记录详情")
def read_record(record_id: str, user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    rec = get_record(db, user.tenant_id, record_id)
    data = record_out(rec)
    project = db.get(Project, rec.project_id)
    data["projectName"] = project.name if project else ""
    return data


@router.get("/{record_id}/revisions", summary="记录版本历史")
def record_revisions(
    record_id: str,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    rec = get_record(db, user.tenant_id, record_id)
    rows = db.execute(
        select(RecordRevision)
        .where(RecordRevision.record_id == rec.id, RecordRevision.tenant_id == user.tenant_id)
        .order_by(RecordRevision.collected_at.desc())
        .limit(limit)
    ).scalars().all()
    return {
        "recordId": rec.id,
        "items": [
            {
                "id": r.id,
                "version": r.version,
                "runId": r.run_id,
                "changeType": r.change_type,
                "contentHash": r.content_hash,
                "sourceUrl": r.source_url,
                "collectedAt": r.collected_at,
                "data": r.data or {},
            }
            for r in rows
        ],
    }


# --------------------------------------------------------------------------- #
# 修改 / 删除
# --------------------------------------------------------------------------- #
@router.patch("/{record_id}", summary="手工修订记录（生成新版本）")
def patch_record(
    record_id: str,
    body: RecordPatch,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = get_record(db, user.tenant_id, record_id)
    if rec.is_deleted:
        raise HTTPException(status.HTTP_409_CONFLICT, "记录已删除，不能修订")
    merged = dict(rec.data or {})
    merged.update(body.data or {})
    digest = content_hash(json.dumps(merged, ensure_ascii=False, sort_keys=True))
    if digest == rec.content_hash and (body.source_url or rec.source_url) == rec.source_url:
        return record_out(rec)

    rec.data = merged
    rec.content_hash = digest
    rec.version += 1
    rec.change_type = "updated"
    rec.is_current = True
    if body.source_url:
        rec.source_url = body.source_url
    rec.collected_at = utcnow()
    db.add(
        RecordRevision(
            tenant_id=user.tenant_id,
            record_id=rec.id,
            run_id=rec.run_id,
            version=rec.version,
            data=merged,
            content_hash=digest,
            change_type="manual",
            source_url=rec.source_url,
        )
    )
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="record.update",
        resource_type="record",
        resource_id=rec.id,
        detail={"version": rec.version, "comment": body.comment[:200]},
        **client_meta(request),
    )
    return record_out(rec)


@router.delete("/{record_id}", summary="删除记录（软删除 + 归档版本）")
def delete_record(
    record_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = get_record(db, user.tenant_id, record_id)
    if not rec.is_deleted:
        db.add(
            RecordRevision(
                tenant_id=user.tenant_id,
                record_id=rec.id,
                run_id=rec.run_id,
                version=rec.version,
                data=rec.data or {},
                content_hash=rec.content_hash,
                change_type="deleted",
                source_url=rec.source_url,
            )
        )
        rec.is_deleted = True
        rec.is_current = False
        db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="record.delete",
        resource_type="record",
        resource_id=rec.id,
        **client_meta(request),
    )
    return {"deleted": rec.id}


@router.post("/bulk-delete", summary="批量软删除")
def bulk_delete(
    body: BulkDeleteIn,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not body.ids:
        return {"deleted": 0}
    rows = db.execute(
        select(Record).where(
            Record.tenant_id == user.tenant_id,
            Record.id.in_(body.ids),
            Record.is_deleted.is_(False),
        )
    ).scalars().all()
    for rec in rows:
        rec.is_deleted = True
        rec.is_current = False
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="record.bulk_delete",
        resource_type="record",
        detail={"count": len(rows)},
        **client_meta(request),
    )
    return {"deleted": len(rows)}


@router.post("/purge", summary="按项目清理历史数据")
def purge(
    body: PurgeIn,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = db.get(Project, body.project_id)
    if project is None or project.tenant_id != user.tenant_id or project.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "项目不存在")
    removed = purge_records(
        db,
        tenant_id=user.tenant_id,
        project_id=project.id,
        older_than_days=body.older_than_days,
        archive=body.archive,
    )
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="record.purge",
        resource_type="project",
        resource_id=project.id,
        detail={"removed": removed, "olderThanDays": body.older_than_days, "archive": body.archive},
        **client_meta(request),
    )
    return {"removed": removed, "archive": body.archive}


# --------------------------------------------------------------------------- #
# 导出
# --------------------------------------------------------------------------- #
@router.post("/export", status_code=status.HTTP_201_CREATED, summary="创建导出任务")
def create_export(
    body: ExportIn,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if body.fmt not in EXPORT_FORMATS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "仅支持 csv / jsonl")
    project = db.get(Project, body.project_id)
    if project is None or project.tenant_id != user.tenant_id or project.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "项目不存在")

    job = ExportJob(
        tenant_id=user.tenant_id,
        project_id=project.id,
        fmt=body.fmt,
        status="running",
        filters=body.filters or {},
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    filters = body.filters or {}
    cond = _filter_conditions(
        user.tenant_id,
        project_id=project.id,
        run_id=filters.get("run_id"),
        q=filters.get("q"),
        change_type=filters.get("change_type"),
        unique_key=None,
        start=None,
        end=None,
        include_deleted=bool(filters.get("include_deleted", False)),
    )
    cond.append(Record.is_current.is_(True))
    rows = db.execute(
        select(Record).where(*cond).order_by(Record.collected_at.desc()).limit(body.limit)
    ).scalars().all()

    settings.ensure_dirs()
    target = Path(settings.export_dir) / f"{job.id}.{body.fmt}"
    try:
        if body.fmt == "csv":
            columns: list[str] = []
            for rec in rows:
                for key in (rec.data or {}):
                    if key not in columns:
                        columns.append(key)
            with target.open("w", encoding="utf-8-sig", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow(["id", "unique_key", "source_url", "collected_at", "change_type", *columns])
                for rec in rows:
                    payload = rec.data or {}
                    writer.writerow(
                        [
                            rec.id,
                            rec.unique_key,
                            rec.source_url,
                            rec.collected_at.isoformat(timespec="seconds") if rec.collected_at else "",
                            rec.change_type,
                            *[payload.get(c, "") for c in columns],
                        ]
                    )
        else:
            with target.open("w", encoding="utf-8") as fh:
                for rec in rows:
                    fh.write(
                        json.dumps(
                            {
                                "id": rec.id,
                                "unique_key": rec.unique_key,
                                "source_url": rec.source_url,
                                "collected_at": rec.collected_at.isoformat(timespec="seconds")
                                if rec.collected_at
                                else "",
                                "change_type": rec.change_type,
                                "data": rec.data or {},
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
        job.file_path = str(target)
        job.rows = len(rows)
        job.status = "completed"
        job.finished_at = utcnow()
        db.commit()
    except Exception as exc:
        job.status = "failed"
        job.error = str(exc)[:1000]
        job.finished_at = utcnow()
        db.commit()
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"导出失败: {exc}") from exc

    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="record.export",
        resource_type="export",
        resource_id=job.id,
        detail={"fmt": body.fmt, "rows": job.rows},
        **client_meta(request),
    )
    return {
        "id": job.id,
        "status": job.status,
        "fmt": job.fmt,
        "rows": job.rows,
        "file": target.name,
        "createdAt": job.created_at,
    }


@router.get("/export/jobs", summary="导出任务列表")
def list_exports(
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    project_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    cond = [ExportJob.tenant_id == user.tenant_id]
    if project_id:
        cond.append(ExportJob.project_id == project_id)
    rows = db.execute(
        select(ExportJob).where(*cond).order_by(ExportJob.created_at.desc()).limit(limit)
    ).scalars().all()
    return {
        "items": [
            {
                "id": j.id,
                "projectId": j.project_id,
                "fmt": j.fmt,
                "status": j.status,
                "rows": j.rows,
                "error": j.error,
                "createdAt": j.created_at,
                "finishedAt": j.finished_at,
            }
            for j in rows
        ]
    }


@router.get("/export/{job_id}/download", summary="下载导出文件")
def download_export(job_id: str, user: CurrentUserDep, db: Session = Depends(get_db)):
    job = db.get(ExportJob, job_id)
    if job is None or job.tenant_id != user.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "导出任务不存在")
    if job.status != "completed" or not job.file_path:
        raise HTTPException(status.HTTP_409_CONFLICT, "导出未完成")
    path = Path(job.file_path).resolve()
    export_root = Path(settings.export_dir).resolve()
    if export_root not in path.parents or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "导出文件不存在")
    media = "text/csv" if job.fmt == "csv" else "application/x-ndjson"
    return FileResponse(path, media_type=media, filename=path.name)
