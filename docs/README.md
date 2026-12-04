# 文档索引

> 公开仓库只保留面向使用者的文档。内部交接、生产审计和归档记录含真实账号、NAS 路径、内网地址等运行数据，
> 已从公开仓库排除；需要这些资料请向维护者索取。

## 必读

- [DESIGN-REQUIREMENTS.md](DESIGN-REQUIREMENTS.md) —— 设计要求、证据口径、门禁流程与不变量。
- [README.md](../README.md) —— 项目定位、上游关系、优缺点、快速开始。

## 使用与部署

- [deployment.md](deployment.md) —— 部署方式与环境要求（部分内容继承自上游，按本仓库实际编排为准）。
- [configuration.md](configuration.md) —— 环境变量与 `global_config.yml` 配置。
- [usage.md](usage.md) —— 用户注册、账号、自动回复与自动发货。
- [faq.md](faq.md) —— 端口、数据库、WebSocket、Playwright 等常见问题。
- [release.md](release.md) —— 版本号、`main` / `latest` / `vX.Y.Z` 标签与发版步骤。

## API 契约

- [contract/api-contract-baseline.json](contract/api-contract-baseline.json) —— AST 可见路由基线。
- [contract/api-contract-runtime.json](contract/api-contract-runtime.json) —— 运行时路由基线。
- [contract/api-generated-routes.json](contract/api-generated-routes.json) —— 工厂注册路由白名单。
- [contract/api-delegated-keys.json](contract/api-delegated-keys.json) —— 委派键登记。

> 契约文件由 `python tools/api_contract.py snapshot` / `runtime-snapshot` 生成，不要手工编辑。
