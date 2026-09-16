# 项目结构规范（xianyu-auto-reply-simple）

> 正式项目名称：**`xianyu-auto-reply-simple`**
> 本项目是 [GuDong2003/xianyu-auto-reply-fix](https://github.com/GuDong2003/xianyu-auto-reply-fix)
> 的下游自维护分支（上游又源自 zhinianboke/xianyu-auto-reply）。AGPL-3.0 要求的上游归属与
> 许可声明原样保留 —— 见 `README.md` 与 `LICENSE`，**不要**在整理时删掉。

## 一、目录职责

| 目录 | 放什么 | 不放什么 |
|---|---|---|
| 仓库根 | **只有入口与编排**：`entrypoint.sh`、`Dockerfile*`、`docker-compose*.yml`、`Start.py`、`reply_server.py` 与各顶层业务模块、`README.md`/`LICENSE`/`SECURITY.md` | 脚本、文档、一次性工具 |
| `services/` | C3 抽出的**纯函数**模块（19 个）。约定：不反向依赖 `reply_server` / `db_manager`，不碰 IO；形状与文案是契约 | 编排、网络、DB 访问 |
| `tools/` | `l4_gate.ps1`（四道门禁）、`api_contract.py`（契约快照/校验）、`deploy_reconcile.py`（部署源全量对账）、`c3_*_link_check.py`（真实链路核查）、`sc3_push_check.py` | 运行时被 import 的代码 |
| `tests/` | 回归用例（68 个文件）。**每个缺陷都要有回归测试**，新测试一律 `test_*.py` | 手工脚本 |
| `scripts/` | 部署与运维脚本：`docker-deploy.{sh,bat}`、`start.sh`/`stop.sh`、`build-multi-arch.sh`、`启用/退出恢复模式.bat` | 被 Dockerfile COPY 的入口脚本 |
| `docs/` | 见下 | 运行时代码 |
| `_vis/` | **本地暂存区，已 gitignore**：视觉核查截图 + 用完即弃的脚本。结论写进 `docs/`，不依赖这里 | 任何需要长期保存的东西 |

`docs/` 内部：

| 子目录 | 内容 |
|---|---|
| `docs/contract/` | 四份门禁用的契约快照：`api-contract-baseline.json`（AST）、`api-contract-runtime.json`（运行时）、`api-generated-routes.json`（工厂白名单）、`api-delegated-keys.json`（C3 委派键逐键登记） |
| `docs/handoff/` | 交接与状态：`HANDOFF-L4-POST-P7.md`（**唯一入口，先读它**）、`PLAN-C-PROGRESS.md`、`S1-STATUS.md`、`SELF-REVIEW.md`、`P7-ROLLOUT-CHECKLIST.md` 等 |
| `docs/archive/p5/` | 已结案的 P5 专项（8 份报告 + 逐条判定 JSON） |
| `docs/`（顶层） | 用户文档 `usage/deployment/faq/configuration/release.md` + 活跃待办 `BACKLOG.md` |

## 二、命名约定

- **正式名称** `xianyu-auto-reply-simple` 出现在：`README.md` 标题、FastAPI `title`（`/docs` 页）、
  `Dockerfile` 的 `org.opencontainers.image.title` 标签、`index.html`/`login.html` 的 `<title>`。
- **容器/镜像/compose 项目名仍是 `xianyu-auto-reply-l4`**（见第四节：改名会动生产拓扑，未做）。
- 中文名「闲鱼管理系统」是**面向用户的产品展示名**，保留在页面标题与文档正文里。

## 三、刻意**不**移动的文件（有硬耦合，别顺手整理）

| 文件 | 原因 |
|---|---|
| 所有顶层 `.py` 业务模块 | 全仓用**裸名** import（`from db_manager import db_manager`），移动等于改整个 import 图 |
| `entrypoint.sh` | `Dockerfile` 与 3 个 compose 文件共 22 处引用它；移动要同步改镜像构建 |
| `debug-xvfb.sh` | `Dockerfile:130-135` 直接 COPY |
| `captcha_control.html` | `api_captcha_remote.py` 用**相对路径** `"captcha_control.html"` 读它 —— 依赖进程 CWD，移动即坏 |
| `announcement.json` | `reply_server.py` 用相对路径读（可用 `DASHBOARD_ANNOUNCEMENT_FILE` 覆盖） |
| `Dockerfile` / `Dockerfile-cn` / `docker-compose*.yml` | build context 与 `dockerfile:` 相对路径耦合；且改动会动生产部署流程 |

## 四、待办：把容器/镜像/compose 项目名也改成新名称

目前：镜像 `xianyu-auto-reply-l4:latest`、容器 `xianyu-auto-reply-l4`、
compose 项目 `xianyu-auto-reply-l4`、编排文件 `docker-compose-l4-prod.yml`。

改名会同时影响：compose 项目名、容器名、镜像 tag、**回滚路径**
（`docker stop xianyu-auto-reply-l4 && docker start xianyu-auto-reply-fix`）、
门禁脚本 `tools/l4_gate.ps1` 里的 `-Container` 默认值、以及所有文档。
**属生产拓扑变更，需用户确认后再做**；建议连同编排文件名一起改为
`docker-compose-simple-prod.yml` + 项目 `xianyu-auto-reply-simple`。

## 五、新增文件放哪里

- 新的纯函数 → `services/`（命名别以 `_test.py` 结尾，会被 .gitignore 静默吃掉）
- 新的回归测试 → `tests/test_*.py`（.gitignore 已显式放行 `tests/`）
- 新的运维脚本 → `scripts/`；新的门禁/核查工具 → `tools/`
- 新的报告/交接 → `docs/handoff/`；结案归档 → `docs/archive/<专案>/`
- 临时实验 → `_vis/`（已忽略，随时可删）
