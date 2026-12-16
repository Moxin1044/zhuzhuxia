"""稳定的用户 API：复用系统业务处理器与节点注册表，避免双轨实现。"""
from typing import Any
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ..api_contract import require_business_scope
from ..db import get_db
from ..deps import Principal, ensure_project_access, require_role
from ..engine.nodes import REGISTRY, node_catalog
from . import compat_data, compat_ops

router = APIRouter(prefix='/v1', tags=['用户开放 API'], dependencies=[Depends(require_business_scope)])


@router.get('/guide', summary='读取 API 使用指南')
def api_guide():
    path = Path(__file__).resolve().parents[3] / 'docs' / 'API.md'
    if not path.is_file():
        raise HTTPException(status_code=503, detail='API 使用指南未随部署打包')
    return {'markdown': path.read_text(encoding='utf-8')}

# 从同一处理器导出契约，业务修复及参数变化同步生效。
for source in (compat_ops.router, compat_data.router):
    for route in source.routes:
        if not isinstance(route, APIRoute):
            continue
        if not route.path.startswith(('/projects', '/runs', '/tasks', '/schedules', '/records', '/exports')):
            continue
        router.add_api_route(
            route.path, route.endpoint, methods=sorted(route.methods),
            response_model=route.response_model, status_code=route.status_code,
            summary=route.summary or route.name, description=route.description,
            dependencies=route.dependencies, name=f'v1_{route.name}',
        )


class ToolCall(BaseModel):
    model_config = ConfigDict(extra='forbid')
    project_id: str = Field(min_length=1, description='当前用户有权限访问的项目 ID')
    config: dict[str, Any] = Field(default_factory=dict)
    input: Any = Field(default_factory=dict, description='上一步工具返回的 output')
    vars: dict[str, Any] = Field(default_factory=dict)


@router.get('/tools', summary='发现所有已注册工具及参数、输出分支')
def tools():
    return {'items': node_catalog()}


@router.get('/tools/{tool_type}', summary='读取工具元数据')
def tool_detail(tool_type: str):
    spec = REGISTRY.get(tool_type)
    if spec is None:
        raise HTTPException(status_code=404, detail='工具不存在')
    return spec.to_dict()


@router.post('/tools/{tool_type}/execute', summary='同步调用工具，可传入上一步输出')
def execute_tool(tool_type: str, payload: ToolCall,
                 principal: Principal = Depends(require_role('operator')),
                 db: Session = Depends(get_db)):
    ensure_project_access(db, principal, payload.project_id)
    if tool_type not in REGISTRY:
        raise HTTPException(status_code=404, detail='工具不存在')
    node = {'id': 'api_tool', 'type': tool_type, 'config': payload.config}
    # 显式单节点图，避免隐式执行项目原有工作流的上游。
    result = compat_data.debug_node({
        'project_id': payload.project_id, 'node': node,
        'graph': {'nodes': [node], 'edges': []},
        'input': payload.input, 'vars': payload.vars,
    }, principal, db)
    return {**result, 'output': (result.get('result') or {}).get('output', {})}
