"""项目运行状态站内信：面向运行发起者与项目所有者，不广播敏感信息。"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import InboxMessage, Project, Run
from .inbox import push


def publish_run_status(db: Session, run: Run, project: Project | None, status: str) -> None:
    labels = {'running': ('开始执行', 'info'), 'completed': ('执行完成', 'success'),
              'partial': ('部分完成', 'warning'), 'failed': ('执行失败', 'error')}
    if status not in labels:
        return
    label, level = labels[status]
    recipients = {uid for uid in (run.created_by, project.created_by if project else None) if uid}
    event = f'run.{status}'
    # 同一运行同一状态重试时不重复提醒；每位收件人独立已读状态。
    previous = db.scalars(select(InboxMessage).where(
        InboxMessage.tenant_id == run.tenant_id, InboxMessage.source == 'run',
        InboxMessage.payload['run_id'].as_string() == run.id,
        InboxMessage.payload['event'].as_string() == event,
    )).all()
    seen = {msg.user_id for msg in previous if (msg.payload or {}).get('run_id') == run.id
            and (msg.payload or {}).get('event') == event}
    for user_id in sorted(recipients - seen):
        push(db, tenant_id=run.tenant_id, user_id=user_id,
             title=f'{project.name if project else "采集项目"} · {label}',
             body=f'运行 {run.id}：{run.error or label}'[:1000],
             link=f'/spider/projects/{run.project_id}', level=level, source='run',
             payload={'event': event, 'status': status, 'run_id': run.id, 'project_id': run.project_id},
             commit=False)
