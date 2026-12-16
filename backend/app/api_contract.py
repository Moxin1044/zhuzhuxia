"""业务 API 的共享作用域规则；界面与版本化 API 使用相同授权边界。"""
from fastapi import Depends, HTTPException, Request

from .deps import Principal, get_principal


def business_scope(path: str, method: str) -> str:
    path = path.removeprefix('/api').removeprefix('/v1')
    parts = path.strip('/').split('/')
    if parts[0] == 'geo':
        resource = 'data' if parts[-1] == 'traffic' else 'system'
    elif 'records' in parts or 'exports' in parts:
        resource = 'data'
    elif 'runs' in parts or 'tasks' in parts or 'queue' in parts:
        resource = 'runs'
    elif 'schedules' in parts:
        resource = 'schedules'
    elif 'tools' in parts or path.startswith('/system/nodes') or path.startswith('/system/debug'):
        resource = 'tools'
    elif parts[0] == 'projects':
        resource = 'projects'
    else:
        resource = 'system'
    action = 'read' if method in {'GET', 'HEAD', 'OPTIONS'} else 'write'
    return f'{resource}:{action}'


def require_business_scope(request: Request, principal: Principal = Depends(get_principal)):
    # 使用指南不包含业务数据，任何已认证用户都可读取。
    if request.url.path.rstrip('/') == '/api/v1/guide':
        return principal
    scope = business_scope(request.url.path, request.method)
    # 空 scope 保持旧版个人全权限 Token 兼容；非空列表严格匹配。
    if principal.via == 'api_token' and principal.scopes and '*' not in principal.scopes and scope not in principal.scopes:
        raise HTTPException(status_code=403, detail=f'API Token 缺少 scope: {scope}')
    return principal
