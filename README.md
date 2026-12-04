# 🐟 闲鱼管理系统（xianyu-auto-reply-simple）

> **正式项目名称：`xianyu-auto-reply-simple`**
> 本仓库：[Shigokoro/xianyu-auto-reply-simple](https://github.com/Shigokoro/xianyu-auto-reply-simple)
> 本项目是 [GuDong2003/xianyu-auto-reply-fix](https://github.com/GuDong2003/xianyu-auto-reply-fix) 的下游自维护分支
> （上游又源自 [zhinianboke/xianyu-auto-reply](https://github.com/zhinianboke/xianyu-auto-reply)）。
> 依据 AGPL-3.0，上游归属与许可声明**原样保留**；差异、优缺点与适用场景见下文。

[![GitHub](https://img.shields.io/badge/GitHub-Shigokoro%2Fxianyu--auto--reply--simple-blue?logo=github)](https://github.com/Shigokoro/xianyu-auto-reply-simple)
[![Upstream](https://img.shields.io/badge/Upstream-GuDong2003%2Fxianyu--auto--reply--fix-lightgrey?logo=github)](https://github.com/GuDong2003/xianyu-auto-reply-fix)
[![Docker Compose](https://img.shields.io/badge/Docker%20Compose-源码构建-blue?logo=docker)](#-快速开始)
[![Python](https://img.shields.io/badge/Python-3.11+-green?logo=python)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-AGPL--3.0-blue.svg)](LICENSE)
[![Usage](https://img.shields.io/badge/Usage-仅供学习-red.svg)](#️-版权声明与使用条款)

## 📋 项目概述

一个基于 **FastAPI + SQLite + Playwright** 的闲鱼管理系统，支持多用户、多账号管理、关键词回复、AI 自动回复、自动发货、商品管理、日志监控和 Docker 一键部署。

> **⚠️ 重要提示：本项目采用 AGPL-3.0 开源协议，仅供学习研究使用，请勿用于违法违规场景。使用前请仔细阅读[版权声明](#️-版权声明与使用条款)。**

## ✨ 核心特性

- **多用户系统**：支持注册登录、邮箱验证、图形验证码、权限控制和用户数据隔离。
- **多账号管理**：每个用户可管理多个闲鱼账号，支持独立启停、状态查看和 Cookie 维护。
- **智能回复**：支持关键词回复、默认回复、指定商品回复、图片关键词和 AI 自动回复。
- **自动发货**：支持文本、批量数据、API、图片等发货方式，并提供防重复处理能力。
- **商品管理**：支持从账号同步商品列表与详情、关键词搜索、商品编辑/删除，以及多规格、多数量发货开关。
- **运营协同**：提供订单管理、通知渠道、消息通知、在线客服等后台运营能力。
- **监控维护**：支持实时日志、健康检查和日志文件按日期分割。
- **容器化部署**：支持本地运行、Docker Compose 和多架构构建。

## 🔀 与上游的关系、优缺点

本项目是 [GuDong2003/xianyu-auto-reply-fix](https://github.com/GuDong2003/xianyu-auto-reply-fix) 的下游分支，
上游又源自 [zhinianboke/xianyu-auto-reply](https://github.com/zhinianboke/xianyu-auto-reply)。
本分支保留 AGPL-3.0 的上游归属与许可声明，并在此明确鸣谢；下面的比较只针对本仓库实际做过的改动，不替代上游文档。

### 本分支相对上游的主要改动

- **发货结果语义**：区分「卡券已发、平台确认失败」与真正发货失败；确认类失败只落库、不推送失败通知，其它失败按 `order_id` 默认 1800 秒去重，避免已发货却持续推送失败。
- **无效订单处理**：新增 `dismissed_orders` 表，删除订单会登记为忽略，巡检与补录会跳过；详情页状态未知时不再按列表的 `pending_ship` 自动发货；平台明确返回「物流订单不存在」时停止无限补确认。
- **订单识别**：`pending_ship` 归一补充「买家拍下了宝贝」「买家已付款」；详情已知状态优先于列表，详情 unknown 才回退列表；合并/发货只认 `latest_status='pending_ship'`，撤销过严的详情校验，避免正常订单被拒收。
- **商品发布下线与商品管理收敛**：`item-publish` 前后端整块删除（8 条路由、前端区块与 `utils/item_publisher.py`，约 3,757 行），`product_materials` / `publish_logs` 历史表保留但不再写入；商品管理保留列表同步、详情、编辑/删除、多规格/多数量开关。
- **token 与会话**：建会话、列表与手动发货路径统一按需惰性刷新 token（单飞 + 60 秒冷却）；列表 token 不可用时返回 `token_unavailable` 并回退本地缓存，不再伪装空列表；无会话 ID 时进入 `waiting_session`，不写失败、不消耗重试预算。
- **出站回执**：`XY_OUTBOUND_ACK_MODE=shadow` 通过 `lwp_response_waiters` 观测平台回执并记录 code/ack/耗时，不改变发送顺序、不重放；为后续同 uuid 重放保留验证空间。
- **工程化**：仓库自带 AST 契约、运行时路由、容器全量用例与残留扫描门禁；用例规模约 1000+，具体以 `tools/gate.ps1` 的实际结果为准。

### 上游的优点

- 社区更大、更新更集中，适合希望跟随主线、减少 fork 维护成本的用户。
- 部署方式、文档与镜像面向更广泛的默认环境，通用性更好。
- 上游持续接收社区反馈，新功能和兼容性更新通常先到上游。

### 本分支的取舍与缺点

- **面向本地单实例部署**：容器名、端口、NAS/挂载路径与编排文件都和上游不同，不能直接照抄上游命令。
- **维护成本高**：本分支的修复是在真实运行问题上逐项验证出来的，不保证与上游实时同步；合并上游新版本需要重新跑门禁并人工核对冲突。
- **行为更复杂**：为了区分等待、确认失败、无效订单等状态，增加了较多守卫和状态字段，升级或迁移前需要读发版说明并跑测试。
- **公开仓库有取舍**：内部交接、生产审计和归档记录含真实账号、NAS 路径、内网地址等运行数据，**不随公开仓库发布**；需要这些资料请向维护者索取。
- **不提供可用性保证**：平台规则、风控和接口随时可能变化，使用前请自行评估合规与运行风险。

### 如何选择

- 想要社区支持、通用部署、跟随上游主线：优先使用上游项目。
- 需要上述发货、订单识别、token/会话恢复等具体修复，并且能自行维护 fork：使用本分支，并按 [发版说明](docs/release.md) 归档版本。

## 🚀 快速开始

### Docker Compose（推荐）

```bash
git clone https://github.com/Shigokoro/xianyu-auto-reply-simple.git
cd xianyu-auto-reply-simple
docker compose up -d
```

默认访问：

- Web 管理界面：`http://localhost:8090`
- API 文档：`http://localhost:8090/docs`
- 健康检查：`http://localhost:8090/health`

### 本地运行

```bash
git clone https://github.com/Shigokoro/xianyu-auto-reply-simple.git
cd xianyu-auto-reply-simple

python -m venv venv
source venv/bin/activate  # Windows 使用 venv\Scripts\activate

pip install --upgrade pip
pip install -r requirements.txt
playwright install chromium

python Start.py
```

默认访问：`http://localhost:8090`

> 更多部署方式、环境要求、访问地址见 [部署与运行指南](docs/deployment.md)；该文档部分内容继承自上游，若与本仓库的 `docker-compose.yml` 冲突，以本仓库实际编排为准。

## 🤖 AI 回复配置

AI 回复使用统一的 `model_name` / `api_key` / `base_url` / `api_type` 配置模式，支持 OpenAI-compatible、OpenAI Responses、DashScope、Gemini、Anthropic、Azure OpenAI 等接口。

第三方 OpenAI-compatible 服务可通过自定义 `base_url` 接入；详细配置和新增 Provider 说明见 [配置说明](docs/configuration.md)。

## 📖 文档导航

| 文档 | 内容 |
| --- | --- |
| [部署与运行指南](docs/deployment.md) | Docker、本地运行、环境要求、多架构、访问地址 |
| [配置说明](docs/configuration.md) | 环境变量、`global_config.yml`、AI 回复配置、运行期目录 |
| [使用指南](docs/usage.md) | 用户注册、添加账号、自动回复、自动发货 |
| [常见问题](docs/faq.md) | 端口、数据库、WebSocket、Playwright、Docker、Windows 问题 |
| [发版与标签归档](docs/release.md) | 版本号、`main` / `latest` / `vX.Y.Z` 标签、发版步骤 |
| [安全政策](SECURITY.md) | 安全问题反馈和处理方式 |

## 🏗️ 技术架构

### 核心技术栈

- **后端框架**：FastAPI + Uvicorn + Python 3.11+ 异步编程
- **数据库**：SQLite 3 + 多用户数据隔离 + 自动迁移
- **前端**：Bootstrap 5 + Vanilla JavaScript + Chart.js
- **通信协议**：REST API + WebSocket + SSE
- **自动化能力**：Playwright + DrissionPage
- **部署方式**：Docker + Docker Compose（单入口 `docker-compose.yml`）
- **日志系统**：Loguru + 文件轮转 + 实时收集

```text
┌─────────────────────────────────────────┐
│       Web 界面 (FastAPI + Static)        │
│          用户管理 + 功能界面               │
└───────────────────┬─────────────────────┘
                    │
┌───────────────────▼─────────────────────┐
│             CookieManager               │
│           多账号任务与状态管理             │
└───────────────────┬─────────────────────┘
                    │
┌───────────────────▼─────────────────────┐
│          XianyuLive (多实例)             │
│        WebSocket 连接 + 消息处理          │
└──────────────┬──────────────┬───────────┘
               │              │
┌──────────────▼───────┐ ┌────▼──────────────┐
│    AIReplyEngine     │ │ FileLogCollector  │
│     AI 回复与上下文    │ │   实时日志与统计    │
└──────────────┬───────┘ └────┬──────────────┘
               │              │
┌──────────────▼──────────────▼───────────┐
│              SQLite 数据库               │
│      用户数据 + 商品信息 + 配置数据         │
└─────────────────────────────────────────┘
```

## 📊 监控和维护

- **实时日志**：Web 界面查看实时系统日志。
- **日志文件**：`logs/` 目录下按日期分割。
- **日志级别**：支持 DEBUG、INFO、WARNING、ERROR。
- **健康检查**：访问 `/health` 检查服务状态。

## 🤝 贡献指南

欢迎提交 Issue 和 Pull Request：

1. Fork 项目到自己的 GitHub 账号。
2. 创建功能分支：`git checkout -b feature/your-feature`。
3. 提交更改：`git commit -am 'add some feature'`。
4. 推送分支：`git push origin feature/your-feature`。
5. 提交 Pull Request。

贡献前建议先查看 [Issues](https://github.com/Shigokoro/xianyu-auto-reply-simple/issues)，并确保变更不引入真实 Cookie、Token、数据库文件或其他敏感信息。

## ❓ 常见问题

### 端口被占用怎么办？

Docker Compose 修改 `docker-compose.yml` 的端口映射（当前编排使用 host 网络，应用监听 8090）；本地运行可修改 `API_PORT` 或 `global_config.yml`。

### Playwright 浏览器缺失怎么办？

```bash
source venv/bin/activate
playwright install chromium
```

### Docker 容器启动失败怎么办？

```bash
docker compose logs -f
docker compose down
docker compose build --no-cache
docker compose up -d
```

更多问题见 [常见问题](docs/faq.md)。

## 🧸 特别鸣谢

### 开源项目参考（排名不分先后）

- **[myfish](https://github.com/Kaguya233qwq/myfish)** - 提供了扫码登录的实现思路
- **[XianYuApis](https://github.com/cv-cat/XianYuApis)** - 提供了闲鱼 API 接口的技术参考
- **[XianyuAutoAgent](https://github.com/shaxiu/XianyuAutoAgent)** - 提供了自动化处理的实现思路
- **[xianyu-auto-reply](https://github.com/zhinianboke/xianyu-auto-reply)** - 提供了基础框架与初始实现参考

### 开发者支持（贡献不分先后）

- **[syunnrai123](https://github.com/syunnrai123)**、**[1205747671](https://github.com/1205747671)** - 为当前项目的滑块处理方案提供思路与参考
- **[Mangor2021](https://github.com/Mangor2021)**、**[3281341052](https://github.com/3281341052)**、**[GDWhisper](https://github.com/GDWhisper)**、**[82762294](https://github.com/82762294)**、**[iidamie](https://github.com/iidamie)**、**[Roverlo](https://github.com/Roverlo)** - 为项目开发与改进提供实际贡献

## ⚖️ 版权声明与使用条款

本项目基于原项目整理和修复，采用 **GNU Affero General Public License v3.0（AGPL-3.0）** 开源协议。项目定位为学习与研究使用，请勿用于任何违法违规场景。

使用、修改、分发或通过网络提供服务时，应遵守 AGPL-3.0 的源码提供、版权声明保留等要求。使用者需自行承担部署、配置和运行风险，并确保实际用途符合当地法律法规和平台规则。

本项目按“现状”提供，不提供任何明示或暗示的保证；因使用本项目产生的风险、损失或责任，由使用者自行承担。
