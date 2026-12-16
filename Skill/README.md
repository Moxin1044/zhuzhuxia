# AI Skill 与一行安装

`zhuzhuxia-api/` 是标准 Skill 目录，帮助 AI 通过个人 API Token 操作采集平台、发现工具、构建工作流并获取数据。

## 一句话交给 AI 安装

> 请从 https://github.com/Moxin1044/zhuzhuxia 安装 Skill/zhuzhuxia-api 到当前 AI 客户端的用户 Skill 目录；使用我已有的仓库授权，不覆盖已有文件，不读取或上传我的 API Token。

AI 需具备读取仓库和写入本地 Skill 目录的权限。私有仓库需要先完成 Git / GitHub CLI 授权，不能绕过仓库权限。

## 一行命令安装

先克隆仓库，在仓库根目录执行（Python 3，无需安装依赖）：

```bash
python Skill/install.py
```

默认安装到 `~/.agents/skills/zhuzhuxia-api`。其他客户端：

```bash
python Skill/install.py --agent claude
python Skill/install.py --agent codex
python Skill/install.py --target /你的客户端/skills
```

脚本仅复制 Skill，不执行远程脚本、不修改令牌、不覆盖已有目录。更新时先比较已安装版本，保留本地修改后自行替换。不同客户端的 Skill 扫描目录不同，必要时使用 `--target`，安装后重启客户端或刷新 Skill 列表。

## 连接部署实例

在启动 AI 客户端前设置：

```bash
export ZZX_URL='https://你的部署地址'
export ZZX_API_TOKEN='在平台个人中心创建的令牌'
```

PowerShell 使用 `$env:ZZX_URL='...'` 和 `$env:ZZX_API_TOKEN='...'`。不要将真实令牌写进 Skill、仓库或聊天。建议为 AI 单独创建最小权限 Token，不用时撤销。

示例请求：“列出我的采集任务和定时任务”“查看这个项目最近采集的 100 条记录”“先列出工具，再为已授权的数据源配置一个采集项目”。写操作仍需在用户授权范围内执行。

也支持“查看近30分钟采集请求的地理分布”“将我的大屏起点设置为北京”。读取地理流量需要 data:read，读取/修改个人起点分别需要 system:read / system:write；起点只影响展示，不改变网络出口。未定位请求和浏览器/插件覆盖限制需如实报告。

详细接口说明见 [API 使用指南](../docs/API.md)。Skill 在调用时读取部署实例的 OpenAPI 与工具注册目录，后续新增工具可直接发现。
