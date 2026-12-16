"""数据导出：CSV / JSON / JSONL / Excel，分批流式。"""
from __future__ import annotations

import csv
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Record


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    return str(obj)


def _flatten(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in (data or {}).items():
        k = f"{prefix}{key}"
        if isinstance(value, dict) and value:
            out.update(_flatten(value, prefix=f"{k}."))
        else:
            out[k] = value
    return out


def iter_records(
    db: Session,
    *,
    tenant_id: str,
    project_id: str | None = None,
    run_id: str | None = None,
    keyword: str = "",
    batch: int = 500,
) -> Iterator[list[Record]]:
    offset = 0
    while True:
        q = select(Record).where(Record.tenant_id == tenant_id, Record.is_current.is_(True))
        if project_id:
            q = q.where(Record.project_id == project_id)
        if run_id:
            q = q.where(Record.run_id == run_id)
        if keyword:
            q = q.where(Record.source_url.icontains(keyword))
        rows = list(
            db.execute(q.order_by(Record.collected_at.desc()).offset(offset).limit(batch)).scalars().all()
        )
        if not rows:
            break
        yield rows
        offset += batch
        if len(rows) < batch:
            break


def export_records(
    db: Session,
    *,
    tenant_id: str,
    project_id: str | None,
    fmt: str = "csv",
    fields: list[str] | None = None,
    output_dir: Path | None = None,
    filename: str | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    output_dir = output_dir or settings.export_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    fmt = fmt.lower()
    filename = filename or f"export_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.{fmt}"
    path = output_dir / filename
    rows_written = 0

    if fmt in ("csv", "xlsx"):
        columns: list[str] = list(fields or [])
        if not columns:
            first = next(iter_records(db, tenant_id=tenant_id, project_id=project_id), [])
            if first:
                columns = [
                    "id",
                    "source_url",
                    "collected_at",
                    "content_hash",
                    "unique_key",
                    "version",
                    *sorted(_flatten(first[0].data).keys()),
                ]
            else:
                columns = ["id", "source_url", "collected_at"]

        def row_of(rec: Record) -> dict[str, Any]:
            row = {c: rec.data.get(c) for c in columns}
            row.update(
                id=rec.id,
                source_url=rec.source_url,
                collected_at=rec.collected_at.isoformat(sep=" "),
                content_hash=rec.content_hash,
                unique_key=rec.unique_key,
                version=rec.version,
            )
            return {k: row.get(k, "") for k in columns}

        if fmt == "csv":
            with path.open("w", encoding="utf-8-sig", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
                writer.writeheader()
                for batch in iter_records(db, tenant_id=tenant_id, project_id=project_id, run_id=run_id):
                    for rec in batch:
                        writer.writerow(row_of(rec))
                        rows_written += 1
        else:
            from openpyxl import Workbook

            wb = Workbook(write_only=True)
            ws = wb.create_sheet("records")
            ws.append(columns)
            for batch in iter_records(db, tenant_id=tenant_id, project_id=project_id, run_id=run_id):
                for rec in batch:
                    row = row_of(rec)
                    ws.append([v if isinstance(v, (str, int, float, type(None))) else _json_default(v) for v in row.values()])
                    rows_written += 1
            wb.save(path)

    elif fmt == "jsonl":
        with path.open("w", encoding="utf-8") as fh:
            for batch in iter_records(db, tenant_id=tenant_id, project_id=project_id, run_id=run_id):
                for rec in batch:
                    fh.write(
                        json.dumps(
                            {
                                "id": rec.id,
                                "tenant_id": rec.tenant_id,
                                "project_id": rec.project_id,
                                "task_id": rec.task_id,
                                "run_id": rec.run_id,
                                "source_url": rec.source_url,
                                "collected_at": rec.collected_at.isoformat(sep=" "),
                                "content_hash": rec.content_hash,
                                "unique_key": rec.unique_key,
                                "version": rec.version,
                                "data": rec.data,
                            },
                            ensure_ascii=False,
                            default=_json_default,
                        )
                        + "\n"
                    )
                    rows_written += 1

    elif fmt in ("sql", "sqlite"):
        # SQL 导出两种形态：sqlite = 可直接打开的文件，sql = 可灌进任意数据库的脚本
        import sqlite3

        columns = list(fields or [])
        if not columns:
            first = next(iter_records(db, tenant_id=tenant_id, project_id=project_id), [])
            if first:
                columns = [
                    "id",
                    "source_url",
                    "collected_at",
                    "content_hash",
                    "unique_key",
                    "version",
                    *sorted(_flatten(first[0].data).keys()),
                ]
            else:
                columns = ["id", "source_url", "collected_at"]

        def sql_row(rec: Record) -> list[Any]:
            row = {c: rec.data.get(c) for c in columns}
            row.update(
                id=rec.id,
                source_url=rec.source_url,
                collected_at=rec.collected_at.isoformat(sep=" "),
                content_hash=rec.content_hash,
                unique_key=rec.unique_key,
                version=rec.version,
            )
            out = []
            for c in columns:
                v = row.get(c, "")
                if isinstance(v, (dict, list)):
                    v = json.dumps(v, ensure_ascii=False, default=_json_default)
                out.append(v)
            return out

        quoted = ", ".join(f'"{c}"' for c in columns)
        placeholders = ", ".join("?" for _ in columns)

        if fmt == "sqlite":
            conn = sqlite3.connect(path)
            try:
                conn.execute(f'DROP TABLE IF EXISTS "records"')
                cols_ddl = ", ".join(f'"{c}" TEXT' for c in columns)
                conn.execute(f'CREATE TABLE "records" ({cols_ddl})')
                batch_rows: list[list[Any]] = []
                for batch in iter_records(db, tenant_id=tenant_id, project_id=project_id, run_id=run_id):
                    for rec in batch:
                        batch_rows.append(sql_row(rec))
                        rows_written += 1
                    if len(batch_rows) >= 1000:
                        conn.executemany(
                            f'INSERT INTO "records" VALUES ({placeholders})', batch_rows
                        )
                        batch_rows.clear()
                if batch_rows:
                    conn.executemany(f'INSERT INTO "records" VALUES ({placeholders})', batch_rows)
                conn.commit()
            finally:
                conn.close()
        else:
            with path.open("w", encoding="utf-8") as fh:
                cols_ddl = ", ".join(f'"{c}" TEXT' for c in columns)
                fh.write(f'CREATE TABLE IF NOT EXISTS "records" ({cols_ddl});\n')
                for batch in iter_records(db, tenant_id=tenant_id, project_id=project_id, run_id=run_id):
                    for rec in batch:
                        values = []
                        for v in sql_row(rec):
                            if v is None:
                                values.append("NULL")
                            elif isinstance(v, (int, float)):
                                values.append(str(v))
                            else:
                                values.append("'" + str(v).replace("'", "''") + "'")
                        fh.write(
                            f'INSERT INTO "records" ({quoted}) VALUES ({", ".join(values)});\n'
                        )
                        rows_written += 1

    elif fmt == "json":
        payload: list[dict[str, Any]] = []
        for batch in iter_records(db, tenant_id=tenant_id, project_id=project_id, run_id=run_id):
            for rec in batch:
                payload.append(
                    {
                        "id": rec.id,
                        "source_url": rec.source_url,
                        "collected_at": rec.collected_at.isoformat(sep=" "),
                        "content_hash": rec.content_hash,
                        "unique_key": rec.unique_key,
                        "version": rec.version,
                        "data": rec.data,
                    }
                )
                rows_written += 1
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=_json_default), encoding="utf-8")
    else:
        raise ValueError(f"不支持的导出格式: {fmt}")

    return {
        "path": str(path),
        "rows": rows_written,
        "format": fmt,
        "size": path.stat().st_size if path.exists() else 0,
    }
