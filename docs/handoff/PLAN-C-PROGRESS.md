# 方案 C 执行记录（分阶段重写 reply_server.py）

> 🕓 **历史快照（写于 改造期间）**：
> 记录的是当时的真实状态，**不构成现状依据**。里面的容器名（xianyu-l4-test /
> xianyu-auto-reply-l4 / xianyu-auto-reply-fix）、旧路径（…\xianyu-l4、docs/ 平铺路径）、
> 已删除的编排文件与计数都已过期。现状请看 HANDOFF-L4-POST-P7.md 与 HANDOFF-PROMPT.md。

> 目标不是"减到 45k"（实测不可达，见 `docs/S1-STATUS.md`），
> 而是把 216 条路由收成单一错误出口 + 薄适配层，同时**一条能力都不丢**。

## 硬约束（每批都必须满足）

1. `python tools/api_contract.py check` 必须通过 —— 基线冻结的是 C1 之前的 216 条路由：
   路径 / 方法 / 鉴权要求 / 请求模型 / 响应模型 / 响应键 / 错误码；
2. 测试容器全量用例必须全过（当前 **275**）；
3. WebUI 识图复核受影响页面；
4. 内核 `kernel/` 零改动；P7 之前不碰线上 bind-mount。

## C1（1/n）· 统一错误出口 —— 已完成

### 交付

| 文件 | 作用 |
|---|---|
| `api/errors.py`（75 行） | `ApiError`（业务可直接抛）+ 未捕获异常出口，返回 `{"detail": str(e)}` + 500 |
| `api/__init__.py` | 保留 P2 的目标布局记录 + 标注与计划的实测偏差 |
| `tools/api_contract.py` | 契约门禁：snapshot / check / diff |
| `tools/strip_500_boilerplate.py` | 剥离「try 包全身 + except 抛 500」样板，带三条自校验 |
| `docs/api-contract-baseline.json` | 216 条路由的冻结契约 |

### 为什么这一刀是安全的

旧代码每条路由都手写：

```python
try:
    <body>
except HTTPException:
    raise
except Exception as e:
    raise HTTPException(status_code=500, detail=str(e))
```

注册全局出口后，未捕获异常返回的 JSON 与状态码**逐字节相同**；
而 `except HTTPException: raise` 本来就是原样抛出。**非 500 的 except 一律保留**。

`tests/test_api_error_outlet.py` 用决定性对比证明了这一点：
同一条路由分别用旧写法与新出口抛同一个异常，断言 `new.json() == old.json()`。

### 实测收益

* `reply_server.py` **15,005 → 14,698 行**（−307），剥离 62 个 try 块 / 覆盖 60 条路由；
* 仍剩 17 条路由带"非样板"handler（含 400/403/404 业务分支或自定义日志）—— 属 C1(2/n) 的范围；
* 全仓生产代码 78,770 行。

### ★ 险些造成静默损坏的经过（必须留档）

剥离工具第一版把函数体缩进**打到了第 0 列**：

```python
def delete_card(card_id: int, ...):
    """删除卡券"""          # ← 只剩 docstring，函数"合法"但空了
from db_manager import db_manager      # ← 逻辑变成模块级语句，import 时就会炸
```

`ast.parse` **依然通过**，所以语法检查不会报警 —— 是契约门禁先报了 110 条
「响应键丢失」，才顺着查出来的。两处修正：

1. 剥离时只上移**一层**（`l[4:]`），第一版错写成 `l[body_indent:]`（整段左移）；
2. 写入前必须过三条自校验：
   * 把 Try 外壳"展开"后，**逐路由的语句类型序列必须与变换前完全一致**；
   * 任何路由函数不得只剩 docstring；
   * 全文可解析。

顺带修了自校验自身的一个坑：路由身份原本用 `name@行号` 做 key，
而减行必然让行号漂移 → 全部误判为"路由消失"。改为 `方法 + 路径`。

### 另一个反复踩的坑（第 4 次）

断言"某写法已消失"时**不能用文本匹配** —— 我在 `reply_server.py` 里写的解释性注释
正好包含了那行旧代码，于是断言假失败。改为调用剥离工具自己的检测器：
「可安全剥离的样板数必须为 0」，既准确又与实现同步。

## 后续批次

| 批次 | 内容 | 预估 |
|---|---|---|
| C1(2/n) | 剩下 17 条带业务分支的 handler 收敛到 `ApiError` | −150 ~ −250 |
| C2 | 127 条 ≤30 行路由改通用 CRUD 工厂（需逐家族核对响应形状） | **实测修正：净 −700 ~ −900**（第一个家族 +147，从第 4 个家族起转正） |
| C3 | 34 条中大型路由（含 627 行人工发货）拆 `services/` + `domain/` | 减行有限，主要收益是可测性 |

> 每批都要跑契约门禁（AST + 运行时两路）+ 全部用例 + WebUI 识图。**任何一批不达标就不进入下一批。**

## C2（1/n）· 第一个 CRUD 家族 —— 已完成（通知渠道）

### 交付

| 文件 | 作用 |
|---|---|
| `api/crud.py`（161 行） | 标准 CRUD 家族工厂：一份 spec 生成 5 条路由，响应形状逐字面还原 |
| `api/routes_notifications.py`（47 行） | 通知渠道家族 spec（模型/db/鉴权由 reply_server 注入，避免循环导入） |
| `tools/api_contract.py runtime-*` | **运行时路由表门禁**：直接读 FastAPI 实际注册的路由 |
| `docs/api-contract-runtime.json` | 216 条路由的运行时基线（C2 之前冻结） |
| `tests/test_api_crud_factory.py` | 工厂行为回归（假 db + 真 TestClient，5 操作 + 404 + 错误码） |

### 实测收益（关键数字）

| 项 | 行数 |
|---|---|
| reply_server.py 里那 5 条路由 | 73 行 → 12 行注册调用 = **−61** |
| `api/crud.py`（一次性基础设施） | **+161** |
| `api/routes_notifications.py`（本家族 spec） | **+47** |
| **第一个家族净变化** | **+147（亏的）** |

工厂是「从第二个家族开始才回本」：每个后续家族约 −60 行，一次性成本 208 行
⇒ 从第 4 个家族起净转正。

### 本轮抓出来的两个 bug（都不是靠"看代码"发现的）

**1. 工厂生成的路由全部 NameError → 500（WebUI 识图抓到）**

原代码每条路由第一行都是 user_id = current_user[user_id]，工厂第一版只生成业务体，
忘了这一行。后果：AST 契约门禁绿、运行时路由表 216/216 绿、280 个用例全过 ——
**只有 WebUI 打开通知渠道页时右下角红字「加载通知渠道失败」抓到了它**。

修复：user_id 提取统一由工厂生成；并补 `tests/test_api_crud_factory.py`
（假 db + 真 TestClient 把 5 个操作与错误码全跑一遍，这类 bug 以后跑用例就能抓到）。

**2. 工厂依赖统一错误出口，测试里没装（新用例自己抓到的）**

工厂用 `ApiError` 表达 404/400，必须由 `api/errors.py` 的出口转成响应；测试 app
第一版没装 → 4 个错误路径用例全部拿到 500 而不是 400/404。

### 验证

* 运行时门禁：**基线 216 / 当前 216，一条不缺**
* 容器全量 **280 个用例全过**
* 真实应用链路（浏览器内带 token 调接口）：create 200 / list 命中 / update 200 /
  missing 404「通知渠道不存在」/ delete 200 / 删除后再取 404 —— 与迁移前逐字面一致，
  测试数据已删净
* WebUI 识图：通知渠道页正常渲染，**无报错提示**

## C2（2/n）· 第二个家族（发货规则）+ 两处只有真实链路才抓得到的缺陷

### 交付

| 文件 | 说明 |
|---|---|
| `api/routes_delivery_rules.py` | 发货规则 spec（差异化项见文件头注释） |
| `tools/migrate_family.py` + `tools/plans/*.json` | **可复用迁移器**：AST 定位函数、核对方法+路径、插入注册块、自动登记白名单 |
| `docs/api-generated-routes.json` | 工厂生成路由白名单（AST 门禁据此放行，存在性由 runtime-check 证明） |
| `tests/test_api_family_specs.py` | 按契约基线**反查**家族 spec（错误码 / 消息键 / 404 文案） |
| 契约基线增强 | 新增 error_details：404/400 的 detail 是用户可见文本，逐字面纳入门禁 |

### ★ 真实链路抓到的两个缺陷（三道路由级门禁全绿）

**1. 异常路径错误码被工厂默认值改掉（500 → 400）**

发货规则的 create/update 原代码没有 try 包装，未捕获异常由全局出口变成 **500**；
我用了工厂默认的 400。契约门禁只查「基线的错误码是否丢失」，看不见「500 被换成 400」。

修复：spec 显式 create/update_error_status=500；并新增 tests/test_api_family_specs.py，
从基线 raises 反推每个家族应有的错误码（含 400 ⇒ 显式 400；否则 ⇒ 500），断言 spec 一致。

**2. 路由注册顺序回归：/delivery-rules/stats 被 /{rule_id} 抢先匹配 → 422**

工厂把 5 条路由一次性注册在「第一条被删路由」的位置，而 /delivery-rules/stats 是保留的
自定义路由、原本排在 /{rule_id} **之前**。FastAPI 按注册顺序匹配，于是 /stats 被当成
rule_id="stats" → 422 int_parsing。

修复：迁移器改为把注册块插在**最后一条**被删路由的位置，保留的兄弟路由因此仍排在工厂之前。

### 测试方式改进（顺手根治两个老问题）

db_manager 支持 DB_PATH 环境变量，测试改用**独立 DB 副本**：

```bash
docker exec xianyu-l4-test sh -c "cp -f /app/data/xianyu_data.db /tmp/l4-test.db"
docker exec -w /app -e DB_PATH=/tmp/l4-test.db xianyu-l4-test python3 -m unittest <模块...>
```

好处：① 不再与运行中的服务抢 SQLite 锁（本次就撞上 database is locked）；
② 测试数据不再写进应用库（此前靠 TEST- 前缀 + 清理钩子兜着）。

### 验证

* 运行时门禁 216/216；容器全量 **285 个用例全过**（独立库）
* 真实链路（浏览器带 token）：建卡券 200 → 建规则 200 → GET /delivery-rules/stats **200**
  （顺序修复的证据）→ 取单条 200 → 更新 200 → card_id=99999999 **404「卡券不存在」** →
  card_id=null **500**「NOT NULL constraint failed」（错误码保真的证据）→ 删除 200 →
  删除后再取 404 → 卡券清理 200（测试数据已删净）
* WebUI 识图：自动发货页正常，发货统计读到 0（说明 stats 路由通了），无报错提示

## C3（1/n）· 手动发货前置判定抽成纯函数（最大路由的第一刀）

### 为什么切这里

POST /api/orders/{order_id}/deliver 是 reply_server 里最大的路由（627 行），
而它的**前 100 行全是"这单能不能发"的判定**：订单是否存在 / 是否缺账号字段 /
是否属于当前用户 / 实例是否在跑 / 是否缺商品或买家 / 是否命中黑名单 /
数量解析 / 状态归一化 / 补发与重置模式。

这些判定原本埋在 async 路由 + 数据库 + 实例调用之间，**一个分支都测不了** ——
而这一带正是历史上出错最多的地方（黑名单误拦、已发货订单又去调平台确认发货…）。

### 交付

| 文件 | 说明 |
|---|---|
| services/delivery_preflight.py | 8 个**纯函数**（不碰 db/网络/日志/状态）+ 与路由逐字面一致的文案常量 |
| tests/test_services_delivery_preflight.py | 11 个用例：6 条拒绝分支 + 数量/状态/模式决策 + 黑名单响应形状；**不依赖 fastapi/loguru，本地即可跑** |
| docs/api-delegated-keys.json | 委派键清单：声明哪些响应键由 services/ 提供、由哪个测试钉死 |

路由侧只把内联判断换成函数调用，**执行顺序与文案一字未改**。

### 契约门禁的第一次"诚实误报"

抽取后门禁报了一条：POST /api/orders/{order_id}/deliver (少了 [blacklist, blocked])。
这是**静态扫描的盲区**而非行为变化 —— 那两个键的字面量搬进了纯函数，路由源码里自然找不到。
处理方式不是关闭检查，而是加一份**逐键可审计**的豁免（docs/api-delegated-keys.json）：
声明 keys / provided_by / pinned_by_test 三样，门禁每次运行都会把它打印出来，且只豁免列出的键。

### 验证

* 容器全量 **296 个用例全过**（独立库副本）；运行时门禁 216/216；AST 契约门禁一致
* **真实 HTTP 链路**（浏览器带 token，插入 TEST- 订单走各拒绝分支后清理）：
  * POST /api/orders/NOPE-C3/deliver -> {"success":false,"delivered":false,"message":"订单不存在"}
  * TEST-C3-B（item_id 空）-> **「订单缺少商品信息」**
  * TEST-C3-C（buyer_id 空）-> **「订单缺少买家信息，无法发送消息」**
  * 后两条同时证明 cookie 归属校验被正常穿过（否则会返回「无权操作此订单」）
  * 事后 purge_all 清理，残留 0
* 仍缺的两条分支（「缺少账号信息」「无权操作」）由单测覆盖 —— 数据库插入助手不会产生
  "别人的订单"这类状态

### 行数与性价比（如实修正）

本批 reply_server.py 只减 **5 行**（判定搬到了 services/，不是消失）。
**C3 的收益是"可测性"，不是行数** —— 这一点在动手前就写在计划里，现在有了实证：
11 个此前无法验证的分支变成了可单测的纯函数。

累计（C 开始至今）：reply_server.py 14,992 -> 14,509（**−483**）。

## C3（4/n）· 发货单元的数据形状抽出（`rule_meta` 14 键 + 4 种单元结果）

| 文件 | 说明 |
|---|---|
| `services/delivery_unit.py` | `rule_meta()`（14 键、顺序冻结）· `prepared_unit()` · 4 种 `unit_results` 条目（failed / card_sent / pending_finalize / finalized）· 两条失败文案 |
| `tests/test_services_delivery_unit.py` | 11 例：键集与键序逐字面断言 · 默认值 · `error` 键的可选语义（哨兵区分"没传"与"显式 None"）· **跨模块不变量**（这些 status 正好喂给 `delivery_result.unit_message_parts`） |

**为什么这两台结构值得抽**：它们的**键集本身就是契约** —— API 响应的 `response_keys`、
发货日志、进度统计都依赖它们，而原代码在 11 处手工拼装。任何一处漏键或写错键名，
都要等某次真实发货或某次日志展示才暴露。

接手时用**行级改写**（对缩进不敏感）而不是字符串匹配：同一条 `unit_results.append({...})`
在路由里出现在两种缩进层级（20 与 16 格），纯字符串匹配会漏改一半 —— 这也是这一刀
第一次尝试失败的原因，改成行级后一次性改对 8 处。

`reply_server.py` 该段：−7 行（形状搬走，行数中性规律不变）。

### 契约门禁第三次"诚实误报"

`POST /api/orders/{order_id}/deliver` 一次少了 **17 个键**（card_id / rule_meta / delivery_steps …）——
全部搬进了 `services/delivery_unit.py`。委派键条目升级为**支持多提供方**：
该路由现在声明两个来源（preflight 的 blacklist/blocked + delivery_unit 的形状键），
每个来源都带 `provided_by` 与 `pinned_by_test`，门禁每次运行都打印。

### 验证

* 容器全量 **334 个用例全过**（独立库）；运行时门禁 216/216；AST 契约一致
* 纯函数用例累计 **49 个**（preflight 11 + result 15 + reason 12 + unit 11），本地毫秒级
* 真实链路：手动发货拒绝路径 200「订单不存在」· `/delivery-logs/recent` **200 且列表为空**
  （证明上一轮的残留清理生效、且本轮没有新增残留）· `/delivery-rules` 200


## C3（3/n）· 发货日志原因的写入/解析成对抽出 + 测试残留全表扫描

### 为什么挑这一对

发货日志的 reason 字段是**一对读写契约**：

| 角色 | 函数 | 位置 |
|---|---|---|
| 写入方 | `format_delivery_reason()`（9 处调用） | 手动发货路由内嵌 |
| 读取方 | `extract_spec_mode_context()` | `/delivery-logs/recent` 内嵌 |

格式是「原因文本 [order_spec_mode=x, rule_spec_mode=y]」。写入方多一个空格、
读取方正则改一个字符，日志页就会开始显示原始括号串 —— 而**这种漂移原本没有任何测试能发现**。

现在两者都在 `services/delivery_reason.py`，由 `tests/test_services_delivery_reason.py`
的**往返测试**（12 例）钉在一起：写入方追加的后缀，读取方必须能原样摘出来。

接线上用"别名替换"把两条路由里的局部函数指向纯模块，**调用点零改动**：

```python
format_delivery_reason = delivery_reason.format_reason          # 写入方路由内
extract_spec_mode_context = delivery_reason.extract_spec_mode_context   # 读取方路由内
```

`reply_server.py`：写入方 16 行 -> 3 行，读取方 29 行 -> 2 行（−40）。

### 测试残留：从"人工约定"变成"可执行检查"

在日志接口回包里发现一条历史残留（`TEST-F5-RESET-…`）→ 查出根因：
`l4_test_cleanup.purge_all()` 只清 `orders` + `cookies`，其余表（`delivery_logs`、
`cards`、`notification_channels`…）的 TEST- 行**一直在**。

现在 `tests/l4_test_cleanup.py` 改成**全表扫描**：

* `TEST_TABLES` 登记"测试会写"的表与承载前缀的文本列；
* `scan_residue()` 按 PRAGMA 取列并逐列查 `TEST-%`，返回 `{表.列: 行数}`；
* `purge_all()` 走同一张清单删除，返回删除明细。

首次运行结果（应用库）：清理前 `{"delivery_logs.order_id": 29}` → 清理后 `{}`。

### 验证

* 容器全量 **323 个用例全过**（独立库）；运行时门禁 216/216；AST 契约一致
* 契约门禁第二次"诚实误报"：`GET /delivery-logs/recent` 少了 3 个模式键 ——
  已在 `docs/api-delegated-keys.json` 逐键豁免（声明 provided_by 与 pinned_by_test）
* 真实链路：`GET /delivery-logs/recent` 200（读取方别名生效）、
  `POST /api/orders/NOPE-C3C/deliver` -> 「订单不存在」（写入方路由正常）、
  订单管理页 1 行数据、无报错 toast
* 清理后**应用库残留为空** `{}`（不再是"靠人工约定零残留"）


## C3（2/n）· 响应信封与进度文案抽成纯函数

| 文件 | 说明 |
|---|---|
| `services/delivery_result.py` | 响应信封（fail / delivery_failed / ok / 两条短路成功）+ 决策（待补完成下标 / 补完成失败文案 / delivered 判定）+ 进度文案（逐单元片段 / 聚合汇总） |
| `tests/test_services_delivery_result.py` | 15 个用例，逐字面钉死每条用户可见文案与判定 |

为什么值得抽：这些文案会**直接显示给操作者**，而 `delivered` 决定前端是否刷新订单列表 ——
都是对外契约，却埋在 627 行 async 路由里没有测试。抽取后 reply_server.py 该块 32 行 -> 17 行。

★ 抽取过程中我自己的一个 bug 被新用例当场抓住：
`MESSAGE_SEPARATOR = "，"` 写成了 `"，",`（多了逗号 -> 元组），`ok()` 直接 AttributeError。
纯函数 + 毫秒级用例的价值就在这里。




