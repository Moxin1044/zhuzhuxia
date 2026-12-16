# 仓库维护约定

## API 与工具同步

- 新增或修改系统业务能力时，同时检查 `/api/v1`、在线 OpenAPI、`docs/API.md` 及系统内 API 文档，不能仅更新前端。
- 所有工作流工具通过 `backend/app/engine/nodes.py` 的 `@node` / `REGISTRY` 注册。维护稳定的 type、描述、参数 config_schema、输出分支与错误语义；不要为 API 维护独立工具白名单或执行逻辑。
- `/api/v1/tools` 从注册表发现工具；同步调用与持久化工作流复用执行器。涉及有状态浏览器的操作通过单个工作流执行，不承诺独立 API 调用间保留上下文。
- 修改业务路径时检查 `api_contract.py` 的 scope 分类。读写 scope、用户角色、租户和项目归属必须同时满足；旧版 URL 不能成为权限绕过入口。
- 新增工具需要同步前端节点元数据、参数说明和回归测试；新增 API 需要验证 OpenAPI 可发现且受认证保护。
- 修改 AI 使用方式时同步 `Skill/zhuzhuxia-api/SKILL.md` 与 `Skill/README.md`；不将用户令牌写入仓库，安装工具不覆盖用户现有 Skill。

## 数量与通知

- 不增加租户、项目、任务和运行总数量配额。分页、执行并发、安全限速及用户自行设置的定时执行次数属于独立策略。
- 运行开始、完成、部分完成和失败通过统一的 `services/run_inbox.py` 发送站内信；发送给运行发起人和项目创建人，避免泄露给同租户其他普通用户。保留运行/项目关联信息与重复通知抑制。

## 验证

- 后端：在 `backend` 执行 `python -m unittest discover -s tests`。
- 前端：在 `vben` 执行 `pnpm --filter @vben/web-antd typecheck` 和 `pnpm --filter @vben/web-antd build`。
- 权限变更覆盖无认证、过期 Token、角色、scope、跨租户和跨用户；工具扩展覆盖动态发现及执行。
- 不提交真实密钥、运行数据、个人配置或本地规划文件。
