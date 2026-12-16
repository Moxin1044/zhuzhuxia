"""不设租户/项目/任务数量配额；保留其他资源与并发策略。"""
COUNT_LIMIT_KEYS = {
    'tenants', 'max_tenants', 'projects', 'max_projects',
    'tasks', 'max_tasks', 'runs', 'max_runs', 'runs_per_day', 'max_runs_per_day',
}


def effective_quota(quota: dict | None) -> dict:
    return {key: value for key, value in (quota or {}).items() if key not in COUNT_LIMIT_KEYS}
