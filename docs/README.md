# 文档索引

> ⚠️ **动手前先读 [DESIGN-REQUIREMENTS.md](DESIGN-REQUIREMENTS.md)（设计要求·强制）** ——
> 唯一真源：证据要求、生产变更确认、门禁流程、契约记账、测试残留、命名与放置。
>
> 先读 **[handoff/HANDOFF-L4-POST-P7.md](handoff/HANDOFF-L4-POST-P7.md)** —— 它是唯一入口，
> 含生产拓扑、推送与门禁命令、已完成清单、待办与铁律。
> 目录约定见 **[PROJECT-STRUCTURE.md](PROJECT-STRUCTURE.md)**。

## 用户文档（顶层 · 继承自上游，仅作参考，部分内容与本分支不符）

> ⚠️ 下表中的 `usage.md` / `deployment.md` / `configuration.md` / `faq.md` / `release.md` 五份
> **整包继承自上游项目**，写的是上游的 clone 地址、端口与已删除的编排文件，
> **仅作参考，部分内容与本分支不符**，照抄其中命令会失败。
> 本项目的部署与运维请看 [handoff/HANDOFF-PROMPT.md](handoff/HANDOFF-PROMPT.md) 与 [DESIGN-REQUIREMENTS.md](DESIGN-REQUIREMENTS.md)。
> （`BACKLOG.md` 是本项目自己的活跃待办，不属于上游继承文档。）

| 文件 | 内容 |
|---|---|
| [usage.md](usage.md) | 使用说明 |
| [deployment.md](deployment.md) | 部署（含 `scripts/docker-deploy.sh` 用法） |
| [configuration.md](configuration.md) | 配置项 |
| [faq.md](faq.md) | 常见问题 |
| [release.md](release.md) | 发布说明 |
| [BACKLOG.md](BACKLOG.md) | 活跃待办（含待用户拍板项） |

## handoff/ —— 交接与状态

| 文件 | 内容 |
|---|---|
| [handoff/HANDOFF-PROMPT.md](handoff/HANDOFF-PROMPT.md) | **交接提示词** —— 整段复制粘贴给新会话即可（含环境坐标、两条命令、8 条铁律、当前状态、待办、陷阱） |
| [handoff/HANDOFF-L4-POST-P7.md](handoff/HANDOFF-L4-POST-P7.md) | **唯一入口**：生产拓扑 / 命令 / 已完成 / 待办 / 铁律 / 结案验证 |
| [handoff/HANDOFF-NEXT-SESSION.md](handoff/HANDOFF-NEXT-SESSION.md) · [handoff/HANDOFF.md](handoff/HANDOFF.md) | 更早的交接（历史） |
| [handoff/PLAN-C-PROGRESS.md](handoff/PLAN-C-PROGRESS.md) | 方案 C 进度 |
| [handoff/S1-STATUS.md](handoff/S1-STATUS.md) · [handoff/SELF-REVIEW.md](handoff/SELF-REVIEW.md) | 阶段状态与自评 |
| [handoff/P7-ROLLOUT-CHECKLIST.md](handoff/P7-ROLLOUT-CHECKLIST.md) | 上线检查单 |
| [handoff/L4-NOTES.md](handoff/L4-NOTES.md) · [handoff/CUTOVER-L4-PROD.md](handoff/CUTOVER-L4-PROD.md) · [handoff/REMOTE-CLEANUP.md](handoff/REMOTE-CLEANUP.md) | 笔记 / 切换记录 / 远端清理 |
| [handoff/C13-C15-WIRING-SURVEY.md](handoff/C13-C15-WIRING-SURVEY.md) · [handoff/C3-SLICE5-SURVEY.md](handoff/C3-SLICE5-SURVEY.md) | C-13/C-15 与 C3 的现场勘察 |
| [handoff/WEBUI-VERIFICATION.md](handoff/WEBUI-VERIFICATION.md) | 面板逐页验证记录 |

## contract/ —— 门禁用的契约快照

**不要手工编辑**：由 `python tools/api_contract.py snapshot` / `runtime-snapshot` 生成，
或按交接文档的「外科手术式删键」流程修改。

| 文件 | 作用 |
|---|---|
| [contract/api-contract-baseline.json](contract/api-contract-baseline.json) | AST 可见路由的契约基线（206 条） |
| [contract/api-contract-runtime.json](contract/api-contract-runtime.json) | 运行时路由表基线 |
| [contract/api-generated-routes.json](contract/api-generated-routes.json) | 工厂（C2 CRUD）在运行时注册的路由白名单 |
| [contract/api-delegated-keys.json](contract/api-delegated-keys.json) | C3 委派键逐键登记（`provided_by` / `pinned_by_test`） |

## archive/ —— 已结案专案

- [archive/p5/](archive/p5/) —— P5 死路由收敛：8 份报告 + 216 条逐条判定 JSON
- [恢复指引.md](恢复指引.md) —— 恢复模式操作指引
