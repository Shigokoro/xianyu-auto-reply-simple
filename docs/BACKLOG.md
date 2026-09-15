# 后续改进清单（BACKLOG）

> 这份清单记录**计划外追加**的改进项。每项都必须写清：落点、验收方式、风险、
> 以及"没有真实凭据时怎么验证"。

---

## B-1　添加 Server酱³（SC3）通知渠道

**提出**：用户（第 45 轮追加）　　**状态**：待排期　　**优先级**：中

### 需求

在「通知渠道」里新增 Server酱³ 渠道。推送由三部分组成：

| 需求字段 | SC3 参数 | 说明 |
|---|---|---|
| 标题 | `title` | 必填；未提供时用 `text` 的内容 |
| tag | `tags` | 标签列表，**多个标签用竖线 `|` 分隔** |
| 内容 | `desp`（或 `text`） | 正文，支持 markdown（在 App 中渲染）；另有 `short` 作为消息卡片摘要 |

### 接口事实（来自官方文档，2026-09-16 核对）

* 地址：`https://<uid>.push.ft07.com/send/<sendkey>.send`
* 方法：`POST` 与 `GET`；编码：`JSON` 与 `FORM` 都支持
* 参数：`title`（必填）、`desp` / `text`（正文）、`tags`（竖线分隔）、`short`（卡片摘要）
* 凭据：SendKey 由官网 SendKey 页给出，SC3 的 SendKey **以 `sctp` 开头**（旧版 Turbo 是 `SCT` + `sctapi.ftqq.com`，两者不要混用）
* 官方文档：https://sc3.ft07.com/doc ，多语言示例：https://github.com/easychen/serverchan-demo ，SDK：https://github.com/easychen/serverchan-sdk
* ⚠️ 官方文档**没有给出响应体结构**（只有成功/失败的语义），落点时必须：
  ① 记录原始响应文本用于排查；② 不把"HTTP 200"直接当成功（HTTP 层与业务层要分开判断）。

### 落点（按现有架构）

| 层 | 位置 | 改动 |
|---|---|---|
| 类型归一化 | `utils/notification_dispatcher.py: normalize_channel_type` | 增加 `serverchan3` / `serverchan` / `sc3` / `sctp` 别名 |
| 发送实现 | `utils/notification_dispatcher.py` | 新增 `_send_serverchan3_notification(config_data, message, *, title, account_id)`，与 `_send_bark_notification` 同形 |
| 分发分支 | 同文件 `send_channel_notification` | 增加分支 |
| 配置存储 | `notification_channels.config`（JSON） | 存 `uid`、`sendkey`、`tags`、可选 `short` |
| 前端卡片 | `static/index.html` 通知渠道页 + `static/js/app.js` | 新增渠道卡片与配置弹窗（标题/tag/内容三项映射） |

### 验收（按本项目的既有标准）

1. `python tools/api_contract.py check` 与 `runtime-check` 必须保持绿；
2. 测试容器全量用例通过（新增渠道的配置校验用例 + 归一化别名用例）；
3. **真实链路**：用真实 SendKey 发一条测试推送（标题/tag/内容三段齐全），
   并在 Server酱 App 侧确认收到；
4. WebUI 识图：通知渠道页新增卡片、配置弹窗、保存后列表回显。

### 风险 / 前置条件

* **需要用户提供真实 SendKey（sctp 开头）与 uid** —— 没有凭据就无法完成第 3 条端到端验收；
  在拿到之前只能验证：配置校验、URL 拼装、错误分支、以及"未配置时给出明确提示"。
* 不要把 SendKey 写进仓库或日志（本项目日志有脱敏机制，落点时需接入）。
* SC3 与旧版 Turbo 的接口不同，**只实现 SC3**，不要顺带兼容旧版（避免又引入一条需要维护的链路）。

---

## 记法约定

* 编号 `B-<n>` 递增；进入实施时在 `docs/PLAN-C-PROGRESS.md` 或对应阶段文档里登记进度；
* 每项完成后必须补：契约门禁结果、全量用例数、真实链路证据、识图结论。
