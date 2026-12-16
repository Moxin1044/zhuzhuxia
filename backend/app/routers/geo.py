"""地理大屏：按项目权限过滤真实出站请求，用户独立设置起点。"""
from datetime import timedelta
from enum import IntEnum

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..api_contract import require_business_scope
from ..db import get_db
from ..deps import Principal, get_principal, visible_project_ids
from ..models import GeoRequest, Setting, utcnow
from ..services.geo import DEFAULT_ORIGIN, database_ready, locate

router = APIRouter(prefix='/geo', tags=['地理大屏'], dependencies=[Depends(require_business_scope)])


class Window(IntEnum):
    half_hour = 30
    hour = 60
    six_hours = 360
    twelve_hours = 720
    day = 1440


class Origin(BaseModel):
    name: str = Field(default='北京', min_length=1, max_length=80)
    latitude: float = Field(default=39.9041666667, ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(default=116.4075, ge=-180, le=180, allow_inf_nan=False)


def origin_value(db, principal):
    row = db.scalar(select(Setting).where(Setting.tenant_id == principal.tenant_id,
                                        Setting.key == f'geo.origin.{principal.user_id}'))
    return row.value if row else dict(DEFAULT_ORIGIN)


@router.get('/origin', summary='读取当前用户的地理大屏起点')
def get_origin(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return origin_value(db, principal)


@router.put('/origin', summary='设置当前用户的地理大屏起点')
def put_origin(payload: Origin, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    key = f'geo.origin.{principal.user_id}'
    row = db.scalar(select(Setting).where(Setting.tenant_id == principal.tenant_id, Setting.key == key))
    if row is None:
        row = Setting(tenant_id=principal.tenant_id, key=key)
        db.add(row)
    row.value = payload.model_dump()
    db.commit()
    return row.value


@router.get('/traffic', summary='按时间窗口汇总当前用户可见的出站 IP 请求')
def traffic(minutes: Window = Query(Window.day),
            principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    now = utcnow()
    filters = [GeoRequest.tenant_id == principal.tenant_id,
               GeoRequest.created_at >= now - timedelta(minutes=minutes), GeoRequest.created_at <= now]
    visible = visible_project_ids(principal)
    if visible is not None:
        filters.append(GeoRequest.project_id.in_(visible))
    grouped = select(GeoRequest.ip, func.count().label('count'), func.sum(case(
        ((GeoRequest.status == 0) | (GeoRequest.status >= 400), 1), else_=0
    )).label('failed')).where(*filters).group_by(GeoRequest.ip).subquery()
    # 窗口函数在 LIMIT 之前计算完整总数；一次快照避免并发写入造成总数不一致。
    groups = db.execute(select(grouped.c.ip, grouped.c.count,
                               func.sum(grouped.c.count).over().label('total'),
                               func.sum(grouped.c.failed).over().label('failed'))
                        .order_by(grouped.c.count.desc(), grouped.c.ip).limit(1001)).all()
    total = groups[0].total if groups else 0
    failed = groups[0].failed if groups else 0
    points, mapped = [], 0
    for ip, count, _, _ in groups[:1000]:
        location = locate(ip)
        if location:
            mapped += count
            points.append({'ip': ip, 'count': count, **location})
    return {'origin': origin_value(db, principal), 'minutes': minutes,
            'from': (now - timedelta(minutes=minutes)).isoformat() + 'Z', 'to': now.isoformat() + 'Z',
            'total': total, 'failed': failed or 0, 'mapped': mapped, 'unmapped': total - mapped,
            'truncated': len(groups) > 1000, 'geoip_ready': database_ready(), 'points': points,
            'coverage': 'HTTP 引擎出站请求（含重定向）；不含浏览器、插件自建网络及启用前历史请求'}
