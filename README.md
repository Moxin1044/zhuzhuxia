# 珠珠侠 · 可视化数据采集平台

**当前版本：v1.0**（后端 API `1.0.0`）　|　适用部署：Docker Compose（SQLite / MySQL 8 / PostgreSQL 16）

面向团队的数据采集与流程自动化平台，覆盖工作流编排、任务调度、网页与 API 采集、数据处理、导出及运行监控。

基于 Vue 3、Vben Admin 和 FastAPI 构建，采用 API、Worker、Scheduler 独立进程架构，支持 Docker Compose 部署。

[部署指南](启动说明.md) · [API 使用指南](docs/API.md) · [功能与检查报告](PROJECT_REVIEW.md) · [持续集成](.github/workflows/checks.yml) · [项目仓库](https://github.com/Moxin1044/zhuzhuxia)

## 界面预览

**蛛网总览（首页）**：采集项目、数据记录、运行任务与成功率一屏总览，中间是实时采集拓扑，右侧为最近运行记录。

![蛛网总览首页](docs/images/overview.png)

**工作流编排**：左侧组件面板、中间可视化画布、右侧属性面板；支持节点连线、批量对齐分布、导入导出、网格对齐与全屏编排。

![工作流编排](docs/images/workflow.png)

## 用户 API 与 AI 集成

新增 [地理大屏](docs/GEO_SCREEN.md)：Three.js 点阵地球、真实 HTTP 出站 IP 飞线、24h/12h/6h/1h/30min 时间窗口；用户可在设置中填写起点（默认北京）。定位使用本地 GeoIP City 数据库，不上传目标 IP。

每个用户可在个人中心创建 API Token，通过 `/api/v1` 读取项目、任务、定时任务和采集记录，创建项目、触发运行并调用工具。所有接口继承用户角色和项目权限；新注册工具自动出现在工具目录。

- [API 使用指南与工具扩展规范](docs/API.md)：认证、scope、调用示例、数据分页及后续维护约定。
- 系统菜单「API 文档」：在线接口目录、`/docs`、OpenAPI 及一键复制 Skill 安装指令。
- [AI Skill 与一行安装](Skill/README.md)：在仓库根目录执行 `python Skill/install.py`；默认不覆盖已有安装。
- 项目运行开始、完成、部分完成及失败向运行发起人与项目创建人发送站内信，包含项目及运行标识。
- 不设置租户、项目、任务及运行总数量配额；仍保留分页、执行并发与安全限速。用户配置的定时执行次数仍有效。

## 版本说明

| 版本 | 状态 | 主要变更 |
| --- | --- | --- |
| v1.0 | 当前 | 多数据库后端（SQLite 默认 / MySQL 8 / PostgreSQL 16，可用 Compose profile 切换）；可视化工作流编排与版本；HTTP / API / Playwright / 插件多引擎采集；任务队列、定时调度、增量去重与导出版本；多租户 RBAC、API Token、审计与站内信；地理大屏与飞书通知；原生部署时根路径直接托管前端页面 |

后续版本变更会在此处补充条目。

## 项目定位

珠珠侠将采集逻辑组织为可视化工作流，让业务人员配置数据来源与处理规则，让工程师能够调试节点、维护接口参数和扩展处理逻辑。

适用于公开或已获授权的数据采集、定期数据同步、页面变化跟踪和内部数据整理。项目提供多租户、角色权限、审计和安全配置能力；实际生产容量与隔离要求应结合部署环境验证。

## 核心能力

| 能力域 | 功能 |
| --- | --- |
| 可视化编排 | 节点拖动、分支与循环、骨架编辑、框选与多选、批量对齐、等距分布、撤销重做、流程版本 |
| 多引擎采集 | HTTP 请求、API 与游标分页、Playwright 浏览器交互、Python 插件扩展 |
| 开发与调试 | 表单 / JSON 配置、上游变量引用、单节点试运行、运行至指定节点、选择器探针与结果预览 |
| 任务执行 | 异步队列、优先级、租户公平调度、Worker 心跳与租约、失败重试、取消运行 |
| 定时调度 | Cron 表达式、时区、执行次数限制、手动触发 |
| 数据处理 | 字段映射、清洗、校验、去重、增量识别与版本记录 |
| 数据交付 | CSV、JSON、JSONL、XLSX 导出，导出任务管理与认证下载 |
| 登录态管理 | Cookie、Token、浏览器状态、会话检查及人工接管流程 |
| 组织与权限 | 多租户、owner / admin / operator / viewer 角色、API Token、配额与操作审计 |
| 运行可见性 | 实时事件、运行日志、节点状态、监控大屏与飞书通知 |

### 编排工作台

采用组件库、画布、属性面板三栏布局，支持表单与 JSON 两种配置方式。

- **连线**：默认使用平滑弧线，水平或竖直连接保持直线；双击线段添加骨架折点，拖动调整，双击折点删除。
- **选择**：空白处左键框选，Ctrl / ⌘ / Shift 点选增减选择，Ctrl / ⌘ + A 全选，Esc 取消。
- **排版**：支持整组拖动，左、右、顶、底对齐，横向与纵向居中，以及横向与纵向等距分布。
- **导航**：中键或 Alt + 左键平移，Ctrl + 滚轮缩放，支持缩略导航与全屏编排。
- **调试**：查看上游结果、引用字段、试运行节点，并预览提取记录及最终保存结构。

变量引用示例：

```text
{{input.json.token}}                 直接上游输出
{{nodes.节点ID.output.json.token}}    指定已执行节点输出
{{vars.name}}                        流程变量
{{params.name}}                      运行参数
```

完整引用保留原始 JSON 类型。保存数据支持原样 JSON、自定义字段映射及 JSON 模板。

## 技术架构

```mermaid
flowchart LR
    User[浏览器] --> Web[Web / Nginx]
    Web --> API[FastAPI / WebSocket]
    API --> Store[(SQLite / MySQL / PostgreSQL + 共享数据卷)]
    Scheduler[Scheduler / Cron] --> Store
    Worker[Worker / 工作流执行] <--> Store
    Worker --> HTTP[HTTP / API]
    Worker --> Browser[Playwright]
    Worker --> Plugin[Python 插件]
    Worker --> Notify[通知服务]
```

| 层级 | 技术与职责 |
| --- | --- |
| 前端 | Vue 3、TypeScript、Vben Admin 5、ant-design-vue、Vite |
| 接口 | Python、FastAPI、JWT、WebSocket |
| 执行 | HTTPX、BeautifulSoup / lxml、Playwright、可扩展节点与插件 |
| 存储 | SQLite WAL（默认）/ MySQL 8 / PostgreSQL 16，数据文件、导出、截图和插件目录 |
| 部署 | Docker Compose，Web、API、Worker、Scheduler 独立服务 |

默认采用共享 SQLite 与本地文件卷，适合单机部署及同机多 Worker；需要更高写入并发时可在 `.env` 中切换为 MySQL 或 PostgreSQL（Compose 自带对应服务，见 [启动说明](启动说明.md#数据库切换sqlite--mysql--postgresql)）。数据库与本地文件卷仍需共享，跨主机扩展要先规划文件存储。

## 快速部署

需要 Git、Docker Engine 和 Docker Compose v2。

```bash
git clone https://github.com/Moxin1044/zhuzhuxia.git
cd zhuzhuxia
cp .env.example .env
```

编辑 `.env`，设置以下必填项。密钥可通过 `openssl rand -hex 32` 生成，并应长期保存。

```dotenv
SPIDER_SECRET_KEY=<固定随机密钥>
SPIDER_ADMIN_USER=admin
SPIDER_ADMIN_PASSWORD=<管理员初始密码>
```

```bash
docker compose up -d --build
docker compose ps
```

| 入口 | 地址 |
| --- | --- |
| 管理控制台 | <http://localhost:5666> |
| API 文档 | <http://localhost:5666/docs> |

使用 `.env` 中配置的管理员账号登录。Compose 默认关闭演示模式与公开注册，持久化数据保存在 `spider-data` 命名卷中。默认使用 SQLite；`compose.yaml` 中的 `mysql` / `postgres` 服务放在各自的 profile 下，不会默认启动也不会同时启动：需要时设置 `SPIDER_DB_BACKEND=postgres` 并用 `docker compose --profile postgres up -d --build`（或在 `.env` 设置 `COMPOSE_PROFILES=postgres`），详见 [启动说明](启动说明.md#数据库切换sqlite--mysql--postgresql)。

完整部署、备份和迁移步骤见 [启动说明](启动说明.md)。

### 地理大屏与本地 GeoIP 数据库（可选）

「地理大屏」使用本地 MaxMind City 格式 `.mmdb` 数据库把出站 IP 转换为经纬度用于飞线展示，目标 IP 不会发送到第三方。未配置时大屏只显示请求总数并提示「尚未配置本地 GeoIP City 数据库」，采集不受影响。配置步骤：

1. **获取数据库文件**（遵守提供方许可，本仓库不分发）：
   - MaxMind GeoLite2 City：注册免费 MaxMind 账号后下载 `GeoLite2-City.mmdb`；
   - 或兼容的 MaxMind City 格式 `.mmdb`（如 DB-IP Lite City）。
   仅支持 `.mmdb` 文件，且数据库元数据 `database_type` 需包含 `City`（不支持旧版 `.dat` / CSV）。
2. **放置并配置路径**（API 进程使用该路径）：
   - **Docker Compose**：把文件放在仓库根目录 `geoip/GeoLite2-City.mmdb`。`compose.yaml` 已将 `./geoip` 只读挂载到容器 `/data/geoip`，默认 `SPIDER_GEOIP_DB=/data/geoip/GeoLite2-City.mmdb`，无需再改配置；如需其他路径，在 `.env` 设置 `SPIDER_GEOIP_DB` 指向容器内路径。
   - **原生部署**：把 `.mmdb` 放到本机可读目录，在服务环境文件（如 `app.env` / systemd `EnvironmentFile`）中设置 `SPIDER_GEOIP_DB=/绝对路径/GeoLite2-City.mmdb`。
3. **生效**：Docker 执行 `docker compose up -d`；原生部署重启 API 相关服务（如 `systemctl --user restart zhuzhuxia-api`）。
4. **验证**：登录后打开「地理大屏」不再出现未配置提示；或请求 `GET /api/v1/geo/traffic?minutes=1440`，响应中 `geoip_ready` 为 `true` 且 `mapped` 大于 0。
5. **更新**：按数据库提供方机制定期替换 `.mmdb` 文件即可，查询缓存按文件修改时间自动失效。

更完整的口径说明与接口见 [地理大屏说明](docs/GEO_SCREEN.md)。

## 配置与安全

| 配置项 | 用途 |
| --- | --- |
| `SPIDER_ENV` | 运行环境；Compose 设置为 `production` |
| `SPIDER_SECRET_KEY` | 固定签名密钥；生产环境未配置时拒绝启动 |
| `SPIDER_CRED_KEY` | 凭据加密密钥；未设置时由签名密钥派生 |
| `SPIDER_ADMIN_USER` / `SPIDER_ADMIN_PASSWORD` | 初始化管理员账号 |
| `SPIDER_ALLOW_SIGNUP` | 是否允许注册；Compose 默认 `0` |
| `SPIDER_DEMO` | 是否启用演示模式；Compose 默认 `0` |
| `SPIDER_DATA_DIR` | 数据目录；Compose 为 `/data`，本地默认为 `backend/var` |
| `SPIDER_DB_BACKEND` | 数据库后端：`sqlite`（默认）/ `mysql` / `postgres`，切换方式见 [启动说明](启动说明.md) |
| `SPIDER_DB_HOST` / `SPIDER_DB_PORT` / `SPIDER_DB_USER` / `SPIDER_DB_PASSWORD` / `SPIDER_DB_NAME` | MySQL / PostgreSQL 连接信息；Compose 内默认主机名为 `mysql` / `postgres` |
| `SPIDER_DB_URL` | 完整 SQLAlchemy 连接串，设置后优先于分项数据库配置 |
| `SPIDER_WORKER_CONCURRENCY` | 单 Worker 并发数，默认 `2` |
| `SPIDER_PLAYWRIGHT` | 是否启用浏览器引擎 |
| `SPIDER_SSRF_ALLOW_HOSTS` | 允许访问的特殊目标主机，逗号分隔 |
| `SPIDER_GEOIP_DB` | 本地 GeoIP City `.mmdb` 数据库路径；未配置时地理大屏只统计不定位，配置方法见上文 |
| `SPIDER_CORS_ORIGINS` | API 跨域来源，逗号分隔；直连 API 时按需配置 |
| `WEB_PORT` | Compose 对外 Web 端口，默认 `5666` |

本地开发的默认值与 Compose 不完全相同，尤其是注册和演示模式。生产部署应以 [环境变量模板](.env.example) 和 [Compose 配置](compose.yaml) 为准；新增变量需要在对应服务中显式传入。

HTTP 引擎会验证目标地址，在 TCP 建连时固定已验证 IP，保留原域名 Host、TLS SNI 与证书校验，并逐跳检查重定向。跨域重定向移除标准认证信息；HTTP 抓取不读取 `HTTP_PROXY` / `HTTPS_PROXY` 环境代理。

生产环境建议配置 HTTPS、入口访问控制及出站网络策略，限制 API 文档的外部访问，并备份数据库、文件卷及加密密钥。插件和浏览器脚本属于可执行代码，应仅由可信人员管理。浏览器、插件及通知的出站路径需要独立评估；详细边界见 [检查报告](PROJECT_REVIEW.md)。

## 本地开发

建议使用 Python 3.12、Node.js 22.18.0 和 pnpm 11.16.0，与当前 CI 环境保持一致。以下命令从仓库根目录执行；Windows 使用 PowerShell。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
pnpm --dir vben install --frozen-lockfile
```

浏览器采集需要额外安装运行时：

```powershell
.\.venv\Scripts\python.exe -m playwright install chromium
```

在各自终端中配置相同的 `SPIDER_SECRET_KEY`，并按需设置管理员初始密码、关闭演示与注册。仓库根目录的 `.env` 由 Compose 使用，本地 Python 进程需自行传入环境变量。

分别启动以下进程：

| 进程 | 工作目录 | PowerShell 命令 |
| --- | --- | --- |
| API | `backend` | `..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000` |
| Worker | `backend` | `..\.venv\Scripts\python.exe -m app.tasks.worker` |
| Scheduler | `backend` | `..\.venv\Scripts\python.exe -m app.tasks.scheduler` |
| Web | `vben/apps/web-antd` | `node ..\..\node_modules\vite\bin\vite.js --mode development --port 5666` |

辅助脚本：[启动开发环境](scripts/dev.ps1)、[停止开发环境](scripts/stop.ps1)。本地 API 文档位于 <http://127.0.0.1:8000/docs>。

## 质量验证

[GitHub Actions](.github/workflows/checks.yml) 在推送和 Pull Request 时执行后端回归、连线路由测试、请求与认证测试、节点交互与排版测试、前端类型检查及生产构建。

常用验证命令：

```powershell
# 在 backend 目录执行
..\.venv\Scripts\python.exe -m unittest discover -s tests

# 在仓库根目录执行
node scripts/test-edge-router.mjs

# 在 vben 目录执行
pnpm --filter @vben/web-antd typecheck
pnpm --filter @vben/web-antd build
```

自动化检查范围及人工验证限制见 [检查报告](PROJECT_REVIEW.md)。

## 项目结构

```text
zhuzhuxia/
├── backend/
│   ├── app/
│   │   ├── engine/          采集引擎与工作流执行
│   │   ├── data/            数据处理与导出
│   │   ├── tasks/           队列、Worker 与调度器
│   │   ├── services/        安全策略、会话、通知与审计
│   │   └── routers/         API 与 WebSocket
│   └── tests/               后端回归测试
├── vben/
│   ├── apps/web-antd/       管理控制台
│   └── packages/           共享组件与请求基础设施
├── scripts/                开发脚本与路由测试
├── .github/workflows/      持续集成
├── compose.yaml            服务编排
└── 启动说明.md             部署与运维指南
```

API 的实际挂载入口以 `backend/app/main.py` 为准；当前主要业务链路使用 `compat_ops.py` 与 `compat_data.py`，目录内其他同类路由不代表已全部启用。

## 运维与扩展

- **备份与恢复**：数据库与导出、截图等文件需共同备份；SQLite WAL 模式应使用一致性备份方式，或停写后备份，MySQL / PostgreSQL 使用 `mysqldump` / `pg_dump`，并定期演练恢复。
- **容量规划**：关注数据库写入竞争、队列积压、浏览器内存与文件卷增长，按实际负载调整 Worker 并发。
- **可选依赖**：浏览器采集需要 Playwright 浏览器运行时；OCR 与 Scrapy 依赖需单独安装并配置。
- **扩展方向**：数据库已支持 MySQL / PostgreSQL，可配合独立消息队列和对象存储进一步扩展；独立队列与对象存储仍属后续架构改造，不是当前开箱即用的部署模式。
- **变更管理**：提交变更前执行相关检查；涉及权限、出站请求、凭据或数据库结构时，补充回归验证与升级说明。

使用第三方数据源时，请遵守适用法律、服务条款及授权范围。
