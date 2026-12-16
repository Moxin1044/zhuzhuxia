# 用户 API 使用指南

## 认证与入口

- 稳定业务入口：`https://你的部署地址/api/v1`。
- 在线交互文档：`/docs`；OpenAPI：`/api/openapi.json`。
- 完整使用指南：认证后读取 `/api/v1/guide`，响应 `markdown`，无需拥有项目仓库访问权限。
- 系统菜单「API 文档」提供入口、接口索引与 Skill 安装说明。
- 每个用户在「个人中心 → API Token」创建令牌，明文只显示一次。
- 创建弹窗可选择 scope，默认只读。创建项目需 projects:write，触发运行需 runs:write，执行工具需 tools:write。
- 请求使用 `X-API-Token: wsp_...`；也支持登录获取的 `Authorization: Bearer ...`。
- Token 继承所属用户的租户与角色，不接受调用者指定租户或冒用其他用户。
- operator 及以上可创建项目、触发运行、调用工具和变更定时任务；viewer 只读。非管理员仅访问本人项目，管理员可访问本租户项目。
- `scopes` 为 `[]`（兼容历史）或 `['*']` 时表示用户权限内全量访问；建议机器调用显式使用最小 scope。

| Scope | 用途 |
| --- | --- |
| `projects:read` / `projects:write` | 项目、工作流与版本 |
| `runs:read` / `runs:write` | 运行与队列任务；触发项目运行也需要 runs:write |
| `schedules:read` / `schedules:write` | 定时任务 |
| `data:read` / `data:write` | 数据记录、导出读取 / 导出创建及删除 |
| `tools:read` / `tools:write` | 工具发现 / 工具执行 |
| `system:read` / `system:write` | 旧版系统接口，仅按需授予 |

同一作用域规则也应用于旧 `/api` 业务入口，不能通过切换 URL 绕过限制。Scope 不提升用户角色。令牌不要放在 URL、仓库、截图或日志中，生产使用 HTTPS。

API Token 的创建与撤销需要网页登录凭证，不能拿现有 API Token 再签发一个更宽权限的令牌。

## 调用示例

以下为 Bash / curl 示例。`ZZX_URL` 是站点根地址，不含 `/api`。

```bash
export ZZX_URL='https://你的部署地址'
export ZZX_API_TOKEN='从个人中心获取的令牌'
curl -fsS "$ZZX_URL/api/v1/projects" -H "X-API-Token: $ZZX_API_TOKEN"
```

### 创建采集项目

```bash
curl -fsS "$ZZX_URL/api/v1/projects" \
  -H "X-API-Token: $ZZX_API_TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"商品采集","engine":"http","config":{"start_url":"https://example.com"}}'
```

返回项目对象及 `id`。项目名在租户内唯一。创建时附带默认工作流；真实采集前请读取并按业务修改，默认示例提取规则不一定适用于目标页面。

### 发现工具与保存工作流

```bash
curl -fsS "$ZZX_URL/api/v1/tools" -H "X-API-Token: $ZZX_API_TOKEN"
curl -fsS "$ZZX_URL/api/v1/tools/http.request" -H "X-API-Token: $ZZX_API_TOKEN"
curl -fsS "$ZZX_URL/api/v1/projects/PROJECT_ID/workflow" -H "X-API-Token: $ZZX_API_TOKEN"
```

工具目录返回 `items`，每项包含 `type`、`description`、`outputs`、`configSchema` 等。工具名与 UI 节点类型一致，不维护第二套白名单；新增注册工具自动出现。部分历史工具的 `configSchema` 可能为空，使用前结合节点说明与配置示例，不要猜测参数。

`PUT /projects/{id}/workflow` 请求体包含 `graph: {nodes, edges}`。节点使用 `{id,type,config}`，边使用 `{source,target,sourceHandle}`。通过 `POST /projects/{id}/workflow/validate` 校验后再触发运行；具体请求及结果以在线 OpenAPI 和实际校验响应为准。

仓库提供可校验的 [完整工作流示例](examples/workflow.json)，在仓库根目录执行：

```bash
curl -fsS "$ZZX_URL/api/v1/projects/PROJECT_ID/workflow/validate" \
  -H "X-API-Token: $ZZX_API_TOKEN" -H 'Content-Type: application/json' \
  --data-binary @docs/examples/workflow.json
# 确认 valid=true 后保存
curl -fsS -X PUT "$ZZX_URL/api/v1/projects/PROJECT_ID/workflow" \
  -H "X-API-Token: $ZZX_API_TOKEN" -H 'Content-Type: application/json' \
  --data-binary @docs/examples/workflow.json
```

该示例通过运行参数 `params.url` 取得目标地址，提取 h1 并保存。实际运行需设置 `{"params":{"url":"https://已授权目标地址"}}`；没有 h1 的页面需修改提取规则。

### 触发任务、读取状态

```bash
curl -fsS "$ZZX_URL/api/v1/projects/PROJECT_ID/runs" \
  -H "X-API-Token: $ZZX_API_TOKEN" -H 'Content-Type: application/json' \
  -d '{"params":{},"priority":5}'
curl -fsS "$ZZX_URL/api/v1/runs?limit=50&offset=0" -H "X-API-Token: $ZZX_API_TOKEN"
curl -fsS "$ZZX_URL/api/v1/runs/RUN_ID" -H "X-API-Token: $ZZX_API_TOKEN"
curl -fsS "$ZZX_URL/api/v1/tasks?limit=100&offset=0" -H "X-API-Token: $ZZX_API_TOKEN"
```

`runs` 是业务运行，`tasks` 是队列执行任务。触发返回后任务处于排队状态，需要 Worker 在线；不要把入队成功当作采集完成。通过运行 ID 查询最终状态。开始、完成、部分完成及失败会写入运行发起人和项目创建人的站内信。

运行列表每页最多 200、队列列表每页最多 500，通过 offset 获取后续数据；这只是响应分页，不是任务总量限制。调用端应控制查询频率，避免高频轮询。POST 触发暂不支持幂等键，超时后先查询运行列表确认是否已创建，不要盲目重试。

### 定时任务

```bash
curl -fsS "$ZZX_URL/api/v1/schedules" -H "X-API-Token: $ZZX_API_TOKEN"
curl -fsS -X POST "$ZZX_URL/api/v1/schedules/SCHEDULE_ID/run-now" \
  -H "X-API-Token: $ZZX_API_TOKEN"
```

创建定时任务使用 `POST /schedules`：

```json
{"project_id":"PROJECT_ID","name":"每日采集","cron":"0 3 * * *","timezone":"Asia/Shanghai","enabled":true,"params":{},"max_runs":0}
```

`max_runs: 0` 表示不限制这个定时任务的执行次数。用户主动设置的有限执行次数仍有效，与系统任务总量配额无关。需要 Scheduler 在线才能自动触发。

### 获取采集记录与导出

```bash
curl -fsS "$ZZX_URL/api/v1/projects/PROJECT_ID/records?page=1&page_size=100" \
  -H "X-API-Token: $ZZX_API_TOKEN"
curl -fsS "$ZZX_URL/api/v1/records/RECORD_ID" -H "X-API-Token: $ZZX_API_TOKEN"
curl -fS "$ZZX_URL/api/v1/exports/EXPORT_ID/download" \
  -H "X-API-Token: $ZZX_API_TOKEN" -o records.csv
```

记录列表响应为 `{items,total,page,pageSize}`，每页最多 200；支持 `keyword`、`run_id`、`change_type` 筛选。导出创建接口为 `POST /records/export`，参数见在线文档。下载同样需要认证，不要将无认证地址直接交给浏览器。

### 单工具与后续调用

```bash
curl -fsS "$ZZX_URL/api/v1/tools/http.request/execute" \
  -H "X-API-Token: $ZZX_API_TOKEN" -H 'Content-Type: application/json' \
  -d '{"project_id":"PROJECT_ID","config":{"url":"https://example.com","method":"GET"},"input":{},"vars":{}}'
```

这是同步调用：返回节点执行结果及日志，业务成功需同时检查 HTTP 状态和响应 `ok`。下一次调用将上一次的 `output` 作为 `input`；使用 `vars` 传入流程变量。浏览器上下文不会跨同步调用保留，涉及浏览器登录、分页、分支、循环或长时间操作，应保存多节点工作流，再通过项目运行异步执行。

独立调用会从 input 中恢复可序列化的 body/html、json 和 items，因此 HTTP 返回的正文可以继续交给提取工具；不会恢复 Cookie、浏览器页面或其他会话状态。

工具不是沙箱：脚本、插件、通知、存储工具可能具有实际副作用，只向可信 operator 及以上用户授予 `tools:write`。沿用系统出站网络与权限策略，不能用来绕过目标访问限制。

## 接口维护约定

### 地理大屏 API

`GET /api/v1/geo/traffic?minutes=1440` 使用 `data:read`，可选分钟数为 30、60、360、720、1440，返回权限范围内真实 HTTP 出站请求的 IP 聚合、定位状态及统计。`GET /api/v1/geo/origin` 使用 `system:read`，`PUT /api/v1/geo/origin` 使用 `system:write`，请求体 `{name,latitude,longitude}`，只修改当前用户的展示起点。默认北京 39.9041666667，116.4075。

位置查询需要部署本地 GeoIP City 数据库。浏览器/插件自建网络和旧请求不在统计内，未知坐标不伪造。完整部署与统计规则见 [地理大屏说明](GEO_SCREEN.md)。

1. 工具统一在 `engine/nodes.py` 的 `@node` / `REGISTRY` 注册，声明稳定 type、描述、输出分支和参数 schema，不另写 API 专属执行器。
2. 新工具同步补齐 UI 元数据、参数说明、错误语义及测试。目录与调用接口自动读取注册表；新增类型不能破坏旧类型。
3. `/api/v1` 从系统业务处理器导出项目、运行、队列、定时、记录和导出接口，避免实现漂移。新增业务路径需检查版本化入口、scope 分类与 OpenAPI。
4. 更新接口时同时维护本文件、系统内 API 文档、Skill 引用说明和回归测试。破坏性变更新增版本，不静默改变 v1。
5. 回归需覆盖无认证、scope 不足、角色不足、跨租户与跨用户访问，以及正常工具调用、分页与数据读取。

## 错误与资源策略

- `401`：令牌缺失、失效或被撤销；重新获取合法凭证。
- `403`：角色或 Token scope 不足；不要自动重试写请求。
- `404`：对象不存在或当前用户不可访问。
- `400 / 422`：业务或参数校验失败，按响应 `detail` 修正。
- 系统不设置租户、项目、队列任务与运行总数量配额；仍保留租户隔离、单页大小、执行并发及网络安全限速。记录容量等其他资源策略需单独规划。

AI 集成与一行安装见 [Skill 使用说明](../Skill/README.md)。
