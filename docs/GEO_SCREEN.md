# 地理大屏

入口为「地理大屏」(`/dashboard/geo`)。基于 Three.js r176 绘制主题色点阵地球、起点、目标 IP 标记及从起点飞向目标的动态弧线。支持拖动旋转、滚轮缩放、全屏，以及近 24 小时 / 12 小时 / 6 小时 / 1 小时 / 30 分钟切换，每分钟同步一次。

大屏复用平台 `--sp-*` 主题变量，背景、卡片、文字、地球、陆地点阵及飞线随明暗模式实时切换；不再固定浅色青绿风格。起点和飞行粒子使用平台的待处理状态色。

## 用户起点

在「平台设置 → 地理大屏 · 起点设置」或大屏右上角「起点设置」填写名称及十进制度经纬度。默认北京 **39°54′15″N，116°24′27″E**（39.9041666667，116.4075）。北纬/东经为正，南纬/西经为负。设置按账号保存，不影响其他用户。

起点只是展示位置，**不会改变实际网络出口、代理或服务器 IP**。IP 地理位置是近似值，不代表服务器精确物理位置。

## 本地 IP 定位（GeoIP City 数据库配置）

服务端定位完全在本地完成：只使用本机 `.mmdb` 文件查询经纬度，不把目标 IP 发送到第三方 API，也不做二次 DNS。定位依赖已列入 `backend/requirements.txt`（`geoip2`），正常情况下 `pip install -r backend/requirements.txt` 或镜像构建会自动安装。

未配置或数据库不可用时，地理大屏只显示请求总数，并提示「尚未配置本地 GeoIP City 数据库」，不影响采集、调度和统计。

### 1. 获取数据库文件

仓库不分发 GeoIP 数据库，需要自行获取，并遵守提供方的许可与署名要求：

- **MaxMind GeoLite2 City**：在 MaxMind 官网注册免费账号，进入 Download Databases 下载 `GeoLite2-City.mmdb`（需用账号的 License Key 下载；许可要求在使用处注明 "This product includes GeoLite2 data created by MaxMind"）。
- **兼容的 MaxMind City 格式 `.mmdb`**：例如 DB-IP Lite City（遵守其 CC BY 4.0 署名要求）。

只支持 `.mmdb` 格式，且数据库元数据 `database_type` 必须包含 `City`（如 `GeoLite2-City`、`DBIP-City-Lite`）；旧版 `.dat`、CSV 或国家库不适用于本功能。

### 2. 放置文件并配置路径

**Docker Compose 部署（推荐）**

把文件放到仓库根目录的 `geoip/` 下：

```bash
mkdir -p geoip
cp /path/to/GeoLite2-City.mmdb geoip/GeoLite2-City.mmdb
docker compose up -d
```

`compose.yaml` 已把 `./geoip` 只读挂载到 `api` / `worker` / `scheduler` 容器的 `/data/geoip`，并默认 `SPIDER_GEOIP_DB=/data/geoip/GeoLite2-City.mmdb`，因此放到仓库 `geoip/` 目录后即可生效。如果文件放在其他位置，在 `.env` 中设置容器内对应路径（并自行挂载）：

```dotenv
SPIDER_GEOIP_DB=/data/geoip/GeoLite2-City.mmdb
```

**原生 / systemd 部署**

将 `.mmdb` 放到本机任意可读目录，在服务使用的环境文件（如 `app.env` 或 systemd `EnvironmentFile`）里设置绝对路径，然后重启服务：

```bash
export SPIDER_GEOIP_DB=/data/geoip/GeoLite2-City.mmdb
```

例如本机部署可放在 `/data/geoip/GeoLite2-City.mmdb`，在 `app.env` 写入 `SPIDER_GEOIP_DB` 指向该文件。修改环境变量后需要重启 `zhuzhuxia-api`（worker/scheduler 一并重启无妨）。

### 3. 验证

登录后打开「地理大屏」，未配置提示应消失，已收录的公网出站 IP 会显示飞线与排行；也可直接调用接口确认：

```bash
curl -s -H "Authorization: Bearer <登录令牌>" \
  "http://<站点地址>/api/v1/geo/traffic?minutes=1440"
```

响应中 `geoip_ready` 为 `true` 表示数据库就绪；`mapped` 为成功定位的请求数，`unmapped` 包含内网/保留地址（如 fake-ip 的 198.18.0.0/15）、数据库中无记录或超出展示范围的 IP。

### 4. 更新与排查

- 定期用提供方的新版本文件**覆盖同一路径**即可；查询缓存按文件修改时间自动失效，无需改动配置。
- 提示仍未就绪时依次检查：`SPIDER_GEOIP_DB` 指向的路径在进程/容器内是否存在且可读（Docker 下容易把宿主机路径直接写进容器变量）；文件是否为 `.mmdb` 且 `database_type` 含 `City`；是否重启了 `api`。
- 只有 `is_global` 公网 IP 才会查询；内网、回环和 198.18.0.0/15 等特殊地址按未知处理，不伪造位置。

## 数据与统计口径

- 新版本 **HTTP 引擎**实际请求按每一跳记录；重定向会产生多个事件，失败连接以未知 IP、状态 0 记录。SSRF 在连接前拦截的 URL 不记为出站请求。
- 在网络传输读取正文前获取实际 socket 对端 IP，支持连接复用，不通过二次 DNS 解析猜测请求落到哪台服务器。
- **不覆盖浏览器引擎、插件自行建立的网络连接或启用前的历史请求**，界面明确显示覆盖范围。不会用演示数据充当真实流量。
- 只保存租户、项目、运行、目标 IP、HTTP 状态和 UTC 时间，不保存请求 URL、查询参数、令牌或响应正文。事件随运行会话提交后可见。
- 普通用户只看自己创建的项目，管理员可看本租户项目，不能跨租户。
- 「失败请求」为连接失败（状态 0）或 HTTP 状态 ≥ 400。「未定位请求」包含内网、无对端 IP、数据库未知及位置查询展示范围外的请求。
- 每次查询先按完整时间窗口聚合，再取请求最多的前 1000 个目标 IP 查询位置；超出时提示截断，总请求数不截断。地球最多绘制其中前 150 条飞线，排行榜为前 7 个已定位 IP，不是前 7 个国家。
- 历史事件存在 `geo_requests` 表，随时间持续增长。备份和数据保留策略由部署方按需制定；本功能不删除历史采集数据或施加任务数量配额。
- 没有数据时显示空态，没有可定位 IP 时不绘制虚假轨迹；WebGL 不可用时保留统计与排行榜。

## API

旧入口 `/api/geo` 与稳定入口 `/api/v1/geo` 使用同一处理器和权限规则：

| 接口 | Scope | 说明 |
| --- | --- | --- |
| `GET /geo/origin` | `system:read` | 当前用户起点 |
| `PUT /geo/origin` | `system:write` | 更新自己的起点，`{name,latitude,longitude}` |
| `GET /geo/traffic?minutes=1440` | `data:read` | 仅接受 30、60、360、720、1440 |

JWT 登录遵循用户项目权限，API Token 还需满足上述 scope。起点是个人展示偏好，登录用户包括 viewer 可以修改自己的起点，不代表有权限修改项目或执行工具。

响应包含 `origin`、`from`、`to`、`minutes`、`total`、`failed`、`mapped`、`unmapped`、`geoip_ready`、`truncated`、`coverage`、`points`；每个 point 包含 `ip,name,country,latitude,longitude,count`。时间范围为 UTC，前端使用本地时间显示更新时刻。

地球陆地轮廓采用公共领域 Natural Earth 数据，随应用本地打包，不加载远程地图服务；不绘制行政边界。
