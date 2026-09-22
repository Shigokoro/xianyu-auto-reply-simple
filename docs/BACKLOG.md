# 后续改进清单（BACKLOG）

> 这份清单记录**计划外追加**的改进项。每项都必须写清：落点、验收方式、风险、
> 以及"没有真实凭据时怎么验证"。

---

## B-1　添加 Server酱³（SC3）通知渠道

**提出**：用户（第 45 轮追加）　　**状态**：已实现，待真实凭据做端到端（2026-09-16 收口）　　**优先级**：中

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
2. 全量用例通过（新增渠道的配置校验用例 + 归一化别名用例）——
   跑在**生产容器**里的 `/tmp` 库副本上；独立测试容器已按用户指示取消，本条原写「测试容器」，2026-09-17 订正；
3. **真实链路**：用真实 SendKey 发一条测试推送（标题/tag/内容三段齐全），
   并在 Server酱 App 侧确认收到；
4. WebUI 识图：通知渠道页新增卡片、配置弹窗、保存后列表回显。

### 风险 / 前置条件

* **需要用户提供真实 SendKey（sctp 开头）与 uid** —— 没有凭据就无法完成第 3 条端到端验收；
  在拿到之前只能验证：配置校验、URL 拼装、错误分支、以及"未配置时给出明确提示"。
* 不要把 SendKey 写进仓库或日志（本项目日志有脱敏机制，落点时需接入）。
* SC3 与旧版 Turbo 的接口不同，**只实现 SC3**，不要顺带兼容旧版（避免又引入一条需要维护的链路）。

### 实施结果（2026-09-16 收口）

| 项 | 结论 |
|---|---|
| 后端 | `utils/notification_dispatcher.py`：别名归一（`serverchan3`/`serverchan`/`sc3`/`sctp`/`ft07`）· `resolve_serverchan3_uid` / `build_serverchan3_request` / `interpret_serverchan3_response` 三个**纯函数** · `_send_serverchan3_notification` + 分发分支 |
| 前端 | 通知渠道页新增卡片与弹窗（SendKey 必填 / uid / tag / 标题 / 卡片摘要）；列表类型徽章显示「Server酱³」 |
| **阻塞 1（已修）** | 保存返回 400：`notification_channels.type` 的 SQLite CHECK 约束里没有 `serverchan3`。SQLite **不能 ALTER 一个 CHECK**，沿用本项目既有的「重建表」做法 → 新增 **db_version 1.8** 步进调用 `upgrade_notification_channels_types()`；同时给该函数加**幂等守卫**（DDL 已含 serverchan3 就跳过重建），并在类型映射里登记 serverchan3，避免重建时被 `type_mapping.get(old_type,'qq')` 兜底改写成 qq |
| **阻塞 2（已修）** | `POST /notification-templates/test` 是一条独立的内联发送循环，SC3 会落到「不支持的渠道类型」。改为**委派给 dispatcher**（单一实现，避免测试链路与真实链路各写一套 SC3 规则） |
| 顺手修的缺陷 | ① SC3「未发送」日志打的是 `request['ok']`（永远显示 False）→ 改 `request['error']`；② 测试通知的兜底 except 用 `str(e)`，`TimeoutError` 这类空消息异常会渲染成「渠道名 ()」→ 改 `str(e) or type(e).__name__` |
| 门禁 | AST 契约一致 ✓ · 运行时路由表 **216/216** ✓ · 容器全量 **354 用例全过**（新增本批 3 例迁移回归 + 上一会话 17 例 SC3 用例）　**（该轮快照；现为运行时 206/206、用例条数以 `tools/gate.ps1` 实跑输出为准）** |
| WebUI 识图 | 卡片 / 弹窗 / 「通知渠道添加成功」toast / 列表回显（类型徽章 = Server酱³、配置四项齐全）逐张核对 |
| 真实链路 | 建 TEST- SC3 渠道 → 200 落库 → 测试通知**真的走到 SC3 发送**（日志落在 `notification_dispatcher.py` 的真实 POST 行）→ 删除 200 → 列表回到 0；`scan_residue` = `{}` |
| ⚠️ 端到端推送仍未完成 | 测试容器**没有外网**（curl 连 baidu 都超时，DNS 能解析）→ 表现为 10s `TimeoutError`。**必须在有外网的环境 + 用户真实 `sctp` SendKey/uid** 才能完成上面第 3 条验收 |

新增工具：`tools/check_residue.py` —— 免掉 `docker exec ... python3 -c "..."` 的多层引号地狱（踩坑 §7-4），可直接当门禁用（退出码 1 = 有残留）。

---

## B-2　上线容器的图标仍是原作者头像　【用户第 46 轮追加】

**状态**：**已完成**（commit 764be73：盘点结论是全仓只有 1 个品牌资源、被 4 处引用，换同一个文件即可；新图由 tools/make_icons.py 纯绘制生成，不用外部素材、不复制闲鱼商标；备选方案 cand_b_xy / cand_c_l4 / cand_d_reply_check 随时可换）　　**优先级**：中　　**登记**：2026-09-16

* **现象**：面板/容器使用的图标（favicon、侧栏品牌图等）仍是上游作者的图。
* **落点**：`static/` 下的图标资源（`favicon.png` 及同类品牌资源）、`static/index.html` 的
  `sidebar-brand` 引用、以及任何 PWA/manifest 图标；需先**逐处盘点**再替换（避免只换 favicon 漏掉侧栏大图）。
* **验收**：① 逐张识图确认是自有图标；② 资源哈希与上游不同；③ 页面无 404（图标路径全部可达）。
* **风险**：低（纯静态资源）。注意 `static/uploads` 是生产挂载点，别把新图标放进去。
* **无凭据可验证**：本地生成/替换图标即可，不依赖闲鱼账号。

---

## B-3　浅色/深色切换按钮的图标与当前状态对应不上　【用户第 46 轮追加】

**状态**：**已完成**（commit 0e6de8b：① 图标改为反映**当前状态**（此前是「下一个动作」，深色下画太阳）；② 页面内联首屏脚本原来只认 'dark'、不认 'auto'，auto + 系统深色会闪一下浅色 —— 两个都修了，并留了决定性实验 tools/vis_check_theme.py）　　**优先级**：中　　**登记**：2026-09-16

* **现象**：主题切换按钮的图标与「当前处于哪个主题」对不上。
* **落点**：`static/index.html` 的 `.dark-mode-toggle` / `#darkModeIcon`；`static/js/app.js` 的
  `toggleDarkMode()` 与启动时的主题初始化（`localStorage.darkMode` 三态：浅色 / 深色 / 跟随系统）。
* **验收**：三种状态下按钮图标与 `title` 都与实际生效主题一致（识图 + `data-theme` 属性断言）。
* **风险**：低，但**必须覆盖"跟随系统"这一态** —— 现实现只有两个图标，容易把三态做成两态。
* **无凭据可验证**：纯前端。

---

## B-4　自动发货规则里的商品 ID 应显示商品名　【用户第 46 轮追加】

**状态**：**已完成**（commit 609e15b：纯前端映射（用已有的 GET /items 建 item_id→商品名），后端响应结构零改动；真实链路验证用 TEST- 规则跑完并删净）　　**优先级**：中　　**登记**：2026-09-16

* **现象**：自动发货规则列表里，如果商品 ID 是通过「选择商品」填进来的，显示 ID 不如显示商品名直观。
* **落点**：自动发货页（`#auto-delivery-section`）的规则列表渲染；数据来源 `GET /delivery-rules`。
* **★ 约束（重要）**：方案 C 的契约基线冻结了响应键，**不要为了这个改后端响应结构**。
  优先做法：前端用已有的商品列表（`GET /items` 等）做 `item_id → 商品名` 映射，
  列表里显示「商品名（ID）」，映射缺失时回退只显示 ID。
* **验收**：识图确认规则列表显示商品名；门禁全绿（尤其 AST 契约不许出现响应键变化）。
* **风险**：低（纯前端展示）；注意商品名可能为空/超长，需要截断与回退。

---

## 记法约定

* 编号 `B-<n>` 递增；进入实施时在 `docs/handoff/PLAN-C-PROGRESS.md` 或对应阶段文档里登记进度；
* 每项完成后必须补：契约门禁结果、全量用例数、真实链路证据、识图结论。
---

## B-5　「假在线」：token 恢复被保活成功永久挡住（2026-09-17 发现并修复，commit `e7c7e87`）

**提出**：用户报「依旧频繁掉线」　　**状态**：**已修复并真机验证**　　**优先级**：高

### 修复结果（2026-09-17 实测）

改动：判定收口为纯函数 `conn.session.decide_keepalive_action`（可单测），
`token_refresh_loop` 按它分支；重型恢复走既有 `_compute_token_retry_wait_seconds` 指数退避。
新增 14 条回归用例（含「旧逻辑原样复刻」的阳性对照）。

修复前后同一账号的运行时对照：

| 字段 | 修复前 12:53 | 修复后 |
|---|---|---|
| `has_current_token` / `token_cached` | false / false | **true / true** |
| `token_refresh_status` | token_refresh_failed | **success** |
| `token_refresh_error_message` | `FAIL_SYS_ILLEGAL_ACCESS::非法请求` | **null** |
| `token_age_seconds` | 15841 | **96** |
| `message_stream_status` | suspended_stale | **healthy** |
| `message_stream_ready` | false | **true** |

**★ 证实的与尚未证实的（不夸大）**：
- **已证实**：判定函数行为正确（14 条用例，含阳性对照）；修复已上线；账号已恢复健康。
- **尚未证实**：新分支（`保活正常但无可用令牌` 那条告警）**在真机上自然触发过一次** ——
  因为重启后 `_ensure_token_before_connect()` 的刷新先成功了（12:59:56），
  循环根本没走到需要兜底的状态。也就是说本次恢复**也可能只是重启带来的**。
  要真正观测到该分支触发，需要再次进入「保活成功 + 无令牌」状态；
  届时判据是日志里出现 `⚠️ 保活正常但**无可用令牌**`。
- **仍未证实**：10:49 那次 sign 为何不匹配（根因未查清）。本次修的是**恢复机制**，
  **不是** sign 失效本身 —— 若再发生，现在会自愈并告警，而不是静默假在线 4 小时。

### 现象（用户描述）
账号频繁「掉线」；并追问「计划中的 bug 修复是否真的执行」。

### 先回答「修复是否执行」——**执行了，且有运行时证据**

- **C-02 的修复在代码里**：`conn/session.py:93-122` `LivenessPolicy.evaluate`
  （业务空闲 → `HEALTHY` 不再掐连接；心跳应答缺失 → `HEARTBEAT_STALE`）。
  文件内注释明确写了旧逻辑「两条都反了」。
- **运行时数据证明它生效**：`GET /cookies/言情诗心/runtime-status` 实测
  `last_successful_connection_at = 2026-09-17 08:28:26`，**至 12:53 已稳定 4.4 小时无重连**；
  `last_stream_watchdog_reconnect_at = null`。
- 结论：**「频繁掉线」不是看门狗自掐**（C-02 那个 87% 已经不再发生）。

### 真正的故障：「假在线」——连接在、心跳正常、但拿不到业务令牌

同一接口实测（12:53）：

| 字段 | 值 |
|---|---|
| `connection_state` / `ws_ready` | `connected` / `true` |
| `last_heartbeat_age_seconds` | 9（心跳新鲜） |
| `session_keepalive_status` | `success` |
| `has_current_token` / `token_cached` | **false / false** |
| `token_refresh_status` | `token_refresh_failed` |
| `token_refresh_error_message` | `FAIL_SYS_ILLEGAL_ACCESS::非法请求` |
| `message_stream_status` / `message_stream_ready` | `suspended_stale` / **false** |
| `token_age_seconds` | 15841（4.4 小时，上次成功 08:28） |

### 机制（代码 + 日志双证据）

★ 下面是**修复前的旧代码**（原行号段 `13442-13480` 已失效，引文仅作对照）；现行实现见 `XianyuAutoAsync.py:13438` 起的 `async def token_refresh_loop` —— `:13442` 是计数器初始化、`:13476-13482` 调 `conn/session.py` 的 `decide_keepalive_action`：

```python
keepalive_ok = await self.keep_session_alive()
if keepalive_ok:
    await self._interruptible_sleep(60)
    continue                       # ← 保活成功 → 永不进入 refresh_token()
...
if keepalive_status == "auth_failed":   # ← 只有「鉴权失败」才走恢复
    new_token = await self.refresh_token()
else:                                    # ← api_failed 落到这里，只重试保活
    await self._interruptible_sleep(self.session_keepalive_retry_interval)
```

日志实测：

```
10:49:32  重型Token恢复失败(status=token_refresh_failed)，600 秒后重试
10:59:33  轻量保活失败(status=api_failed)，180 秒后重试     ← 不是 auth_failed，走 else
11:02:33  开始执行轻量会话保活...                          ← 此后每次都成功
（11:02 起每 10 分钟一次保活，全部 success；3 小时内 0 次 token 刷新尝试）
```

**后果**：一旦保活开始成功，`refresh_token()` 就再也不会被调用 ——
即使 `has_current_token` 已经是 false。账号永久停在「连接正常但无令牌」的假在线状态。

### 关于 `FAIL_SYS_ILLEGAL_ACCESS` 的权威含义（已查证，非推测）

来源：[淘宝sign加密算法 · 博客园](https://www.cnblogs.com/jhhh/p/16765833.html)（与 [知乎](https://zhuanlan.zhihu.com/p/42053431) 同期文章一致）：

> sign 公式 `md5Hex(token&t&appKey&data)`；mtop 用 cookie 里的 token 算 sign 与请求比对，
> **失败提示「FAIL_SYS_ILLEGAL_ACCESS:: 非法请求」**；cookie 中的 token 有效期约 60 分钟，
> 失效时应答 `FAIL_SYS_TOKEN_EXOIRED` 并下发新 token。

已核对代码：`kernel/xianyu_utils.py:116` 的 `generate_sign` 与之**完全一致**；
所有调用点的 `params['appKey']` 均为 `34839810`，与签名内硬编码一致。
当前 `_m_h5_tk`（32 位明文 token + 未过期时间戳）与 `_m_h5_tk_enc` **都在**（实测）。

**仍未证实（不猜）**：10:49 那次 sign 为何不匹配 —— 可能是「签名用的 token 与请求携带的
cookie 不同步」（例如 `self.cookies_str` 与 aiohttp session 自带 cookie jar 之间的竞态），
但**没有证据**。要证实需要复现或加针对性日志。

### 历史：当时的建议修法（**已按此修复**，见本文件开头 B-5 的「修复结果」）
1. **让「无令牌」本身成为恢复触发条件** —— 不要只看保活返回的 status：
   当 `keepalive_ok` 但 `has_current_token` 为假、且 token 年龄超过阈值时，也应走 `refresh_token()`。
2. `api_failed` 与 `auth_failed` 都值得触发一次重型恢复（或至少进入指数退避的恢复队列）。
3. 给「持续无令牌」加一条**告警**（现在这种情况用户完全无感，只能自己发现账号不工作）。

### 验收方式
- 单测：构造「保活成功 + has_current_token=False」的状态，断言循环仍会调用 `refresh_token()`
- 运行时：修复后复现同类失败，确认 `token_refresh_status` 不会永久停在 failed

---

## B-6　自动评价链路的两条残余（2026-09-23 登记 · F10 修复后）

**提出**：用户报「收货后的自动评价失效、手动可以」→ 定位到 F10（见
`docs/handoff/HANDOFF-L4-POST-P7.md` §7，已修）时一并发现的下游问题
**状态**：待办　　**优先级**：中

### 1. WS「评价提醒 / 确认收货」实时链路 8 天 0 次命中　【根因未证实】

- **现象（实测）**：8 天日志里 `检测到评价提醒消息`、`快给ta一个评价吧`、`确认收货`、
  `交易成功`、`系统消息状态候选` **全部 0 次**；同期收到 39,655 条消息，其中 34,113 条是
  86 字节心跳、57 次 `[同步包]`，真正的大消息（2–10 KB）只有 18 条。
- **两种可能都还没被证实**：① 平台根本没推这类系统消息；② 推了但代码没接住
  （路由 / 文案匹配 / 消息被过滤在前）。
- **取证方向（下次真实收货时做）**：在 `XianyuAutoAsync.handle_message` 的
  `message_route` / `contentType` 分支上加一次性计数日志（或临时打全量系统消息原文），
  收货当天比对。**别凭猜测改匹配表** —— 匹配表（`order_status_handler._match_system_status_from_text`）
  里的文案是从上游继承的，改它需要真实原文作依据。

### 2. 近期订单巡检的窗口（10 → 30 已改，边界仍在）

- **已改（2026-09-23，用户批准）**：窗口 10 → **30 单**
  （`_recover_recent_missing_orders` 的默认值与常驻调用点；守卫在
  `tests/test_domain_recent_watchdog_status.py` 的窗口断言里）。触发实证：
  `3316403354001065352`（09-16 下单 / 09-21 完成）与 `5127403178871316542`
  （09-10 下单 / 09-20 完成）——买家延迟几天收货，10 单窗口把那单挤了出去。
- **边界仍在**：更早的订单（超出 30 单）不会被纠正；自动补评价的回溯窗口是 10 天
  （`AUTO_RATE_TASK_LOOKBACK_DAYS`），正常节奏下两者大致对齐，**积压场景**（停跑几天）会漏。
  兜底手段是手动跑面板的「历史订单同步」（`POST /api/orders/history-sync`，
  它会把平台状态写回已存在的单）。**要不要做成常驻任务，待用户拍板** ——
  代价是周期性起无头浏览器抓订单列表。
