# 项目结构规范（xianyu-auto-reply-simple）

> 正式项目名称：**`xianyu-auto-reply-simple`**
> 本项目是 [GuDong2003/xianyu-auto-reply-fix](https://github.com/GuDong2003/xianyu-auto-reply-fix)
> 的下游自维护分支（上游又源自 zhinianboke/xianyu-auto-reply）。AGPL-3.0 要求的上游归属与
> 许可声明原样保留 —— 见 `README.md` 与 `LICENSE`，**不要**在整理时删掉。

## 一、目录职责

| 目录 | 放什么 | 不放什么 |
|---|---|---|
| 仓库根 | **只有入口与编排**：`entrypoint.sh`、`Dockerfile*`、`docker-compose*.yml`、`Start.py`、`reply_server.py` 与各顶层业务模块、`README.md`/`LICENSE`/`SECURITY.md` | 脚本、文档、一次性工具 |
| `services/` | C3 抽出的**纯函数**模块（18 个，另有 `__init__.py`）。约定：不反向依赖 `reply_server` / `db_manager`，不碰 IO；形状与文案是契约 | 编排、网络、DB 访问 |
| `tools/` | `gate.ps1`（门禁）、`api_contract.py`（契约快照/校验）、`deploy_reconcile.py`（部署源全量对账）、`c3_*_link_check.py`（真实链路核查）、`sc3_push_check.py` | 运行时被 import 的代码 |
| `tests/` | 回归用例（`test_*.py` 70 个文件）。**每个缺陷都要有回归测试**，新测试一律 `test_*.py` | 手工脚本 |
| `scripts/` | 部署与运维脚本：`docker-deploy.{sh,bat}`、`start.sh`/`stop.sh`、`build-multi-arch.sh`、`启用/退出恢复模式.bat` | 被 Dockerfile COPY 的入口脚本 |
| `docs/` | 见下 | 运行时代码 |
| `_vis/` | **本地暂存区，已 gitignore**：视觉核查截图 + 用完即弃的脚本。结论写进 `docs/`，不依赖这里 | 任何需要长期保存的东西 |
| （构建） | 根目录的 `Dockerfile` + `docker-compose.yml` —— **各只有一份**，见第四节 | 第二份 Dockerfile / 第二份生产 compose |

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
- **容器 / 镜像 / compose 项目名已统一为 `xianyu-auto-reply-simple`**（2026-09-16 归置时改名）。
- 中文名「闲鱼管理系统」是**面向用户的产品展示名**，保留在页面标题与文档正文里。

## 三、刻意**不**移动的文件（有硬耦合，别顺手整理）

| 文件 | 原因 |
|---|---|
| 所有顶层 `.py` 业务模块 | 全仓用**裸名** import（`from db_manager import db_manager`），移动等于改整个 import 图 |
| `entrypoint.sh` | `Dockerfile` 与唯一一份 `docker-compose.yml` 共 8 处引用它（Dockerfile 6 + docker-compose.yml 2）；移动要同步改镜像构建 |
| `debug-xvfb.sh` | `Dockerfile:136` 直接 COPY |
| `captcha_control.html` | `api_captcha_remote.py` 用**相对路径** `"captcha_control.html"` 读它 —— 依赖进程 CWD，移动即坏 |
| `announcement.json` | `reply_server.py` 用相对路径读（可用 `DASHBOARD_ANNOUNCEMENT_FILE` 覆盖） |
| `Dockerfile` / `docker-compose.yml` | build context 与 `dockerfile:` 相对路径耦合；且改动会动生产部署流程。**但现在只剩这一对**（见第六节） |

## 四、构建与部署配置（2026-09-16 归置后：只有一份）

| 文件 | 作用 |
|---|---|
| `Dockerfile` | **唯一**构建入口。基底取自上游那份完整版（含 `xvfb` / `x11vnc` / `fluxbox` / `novnc`，以及把 Playwright 的 chrome 软链成 `/usr/bin/chromium`、`chromium-browser`、`google-chrome` —— `kernel/slider_fallback.py` 正是按这几个路径找浏览器）。源换成**中科大镜像 + 5 次重试**（本机实测可用）。 |
| `docker-compose.yml` | **唯一**生产编排：项目/容器/镜像 = `xianyu-auto-reply-simple`，host 网络 8090/8092，数据挂载**保持不变**。 |

**已删除的三份历史编排 + 一个退化 Dockerfile**（它们只会让人分不清哪份是真的）：
`docker-compose.yml`（旧，上游 ghcr 镜像 + `xianyu-auto-reply-fix` 容器）、
`docker-compose-cn.yml`（旧，同一个 -fix 容器）、
`docker-compose-test.yml`（隔离测试容器，用户指示取消）、
`docker-compose-l4-prod.yml`（改名前的生产编排）、
`Dockerfile-cn`（**退化版**：丢了 x11vnc/fluxbox，也丢了 chrome 软链 —— VNC 连不上的根因就是它）。

★ 教训：**别把「另一个环境写的配置」当成基线照抄**。这四份 compose 里有两份指向早已不用的
`xianyu-auto-reply-fix` 容器，一份指向上游 ghcr 镜像；而真正在跑的 `Dockerfile-cn`
比同时存在的 `Dockerfile` 少了四样东西，其中 `x11vnc` 缺失表现为「VNC 连不上」这种
与构建毫无关系的症状。判断依据应该是**实际在跑什么**，不是仓库里有几个文件。

## 五、新增文件放哪里

- 新的纯函数 → `services/`（命名别以 `_test.py` 结尾，会被 .gitignore 静默吃掉）
- 新的回归测试 → `tests/test_*.py`（.gitignore 已显式放行 `tests/`）
- 新的运维脚本 → `scripts/`；新的门禁/核查工具 → `tools/`
- 新的报告/交接 → `docs/handoff/`；结案归档 → `docs/archive/<专案>/`
- 临时实验 → `_vis/`（已忽略，随时可删）
## 六、部署路径（2026-09-16 迁移后）

NAS 上现在是**两个平级目录**，名字自解释：

| 目录 | 内容 |
|---|---|
| `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple/` | **代码**（bind 到容器 `/app`）。含唯一一份 `Dockerfile` + `docker-compose.yml` |
| `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple-data/` | **数据**：`data`(库) / `logs` / `browser_data` / `trajectory_history` / `uploads`(→ `/app/static/uploads`) / `backups` / `global_config.yml` |

本地仓库：`G:\AI\DSH\projectArea_xianyu-auto-reply-simple\xianyu-auto-reply-simple`（纯本地仓库，**无 git remote**）。
Windows 侧 `Z:\_NAS\_config\xianyu-auto-reply-simple` 映射到上面的代码目录，供 `tools/gate.ps1` 做部署源对账。

**迁移前做了什么**（别省这一步）：
先用 `tools/path_recon.py` 扫「数据里有没有写死的绝对路径」——
全库文本列 + 15,852 个文件，**0 命中**，所以 `mv` 目录是安全的。
若当初扫出命中，就必须么在库里改路径、要么留符号链接兜底。

**旧目录 `xianyu-auto-reply-fix/`**：它当年是「旧版代码 + 数据混在一起」的一整个部署目录，
不是纯数据目录。本次只把**在用的 7 项数据**迁走，剩下的旧代码/旧日志（含 6 个 `realtime.*.log`、`update_backup/`、旧的 `reply_server.py` 等）已按用户指示清理。
