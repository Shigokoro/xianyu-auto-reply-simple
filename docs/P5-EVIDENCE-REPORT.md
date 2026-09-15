# P5 取证报告（第四版 · 干净取证）—— 2026-09-16

> 结论一句话：**216 条活基线里只有 2 条同时满足「运行日志 0 命中 + 前端 0 命中」**，
> 已在本 commit 删除 → **基线 216 → 214**。旧盘点文档里的 31 条候选**一条都不成立**。
> P5 的原始目标「128 → ~40」在本机制下**没有操作空间**：214 条里 212 条有活证据。

---

## 0. 为什么这一版可信（与前三次失败的**分界**）

前三次（`P5-BATCH1-PLAN.md` / `P5-CANDIDATES.md` / `P5-LOG-EVIDENCE.md`）全部作废，根因是
**在 PowerShell 里做计数**：`rsh.ps1` 的输出是「行数组」，与 `Out-String`/`.Split()` 混用后
`.Count` 变成元素数而不是匹配数（`/items/` 在 24 万字符日志里"命中"30992 次）。

这一版换了架构，从根上绕开该坑：

| 措施 | 做法 |
|---|---|
| **计数只在一个进程里做** | 取证脚本 `tools/p5_log_evidence.py` 在容器内用 Python 跑；PowerShell 只负责"推文件 / 跑命令 / 取结果文件"，**一次计数都不做** |
| **结果只以文件回传** | 报告写 `/app/static/uploads/_vis/p5_report.json` → HTTP 取回 → 本机 Python 解析；不解析任何远端 stdout |
| **阳性对照（9 条）** | 不达标 → `valid=false`，**exit 2 且不产出清单**（脚本里硬编码） |
| **阴性对照（前端）** | `/zzz-nonexistent-route-9f3a/` 必须 0 命中，否则判定"匹配器坏了"并中止 |
| **规模断言** | 日志 < 1MB 或 API 请求行 < 500 → 判 `valid=false` |
| **前缀断言** | 本次改用"路径模板正则"（见 §3），不再依赖容易被写错的前缀提取 |

---

## 1. 数据来源与口径

### 1.1 运行日志（最强证据）
| 项 | 值 |
|---|---|
| 目录 | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/logs`（bind 进容器 `/app/logs`） |
| 文件 | `xianyu_2026-09-08.log.zip` … `xianyu_2026-09-14.log.zip` + `xianyu_2026-09-15.log` + `xianyu_2026-09-16.log`（9 个） |
| 体量 | 16,730,485 字节 / 498,825 行 |
| 访问记录 | **25,221 条** `API请求: <METHOD> <path>` |
| 产生机制 | `reply_server.py log_requests()`（HTTP 中间件）**对每条请求写一行** → 全量访问日志，无采样 |
| 轮转策略 | `file_log_collector.py`：`rotation="00:00"`、`retention="7 days"`、`compression="zip"` → 7 天是**可得到的最大窗口** |

**有效取证窗口（逐日文件行数已核对，9 个文件全部读到）**：
- `2026-09-08 00:00` → `2026-09-15 11:43`：**连续 7.4 天**
- `2026-09-16 04:09:57` → `05:47`：1.6 小时（切换后新容器）
- 中间 `09-15 11:43 → 09-16 04:09`（16.4 小时）**生产应用未运行**（P7/L4 切换施工期）：
  `xianyu-auto-reply-fix/realtime.log`（覆盖 09-15 01:56 → 09-16 04:32）在该 16.4 小时里**只有 5 行**，
  且 `xianyu_2026-09-16.log` 首行时间戳正是 `04:09:57`（旧容器被重建）。
  → 结论：**应用在跑的每一分钟都有访问日志**；0 命中＝"窗口内确实没被调用过"，不是"日志没收上"。

**窗口自证**：`GET /health` 命中 **21,004** 次。docker healthcheck 每 30s 一次
（`docker-compose-l4-prod.yml` healthcheck test = `curl -f http://localhost:8090/health`），
21004 × 30s = **7.29 天** ≈ 上述 7.4 天窗口 —— 两个独立数字互证，说明日志没有缺口。

### 1.2 前端
`static/**/*.{html,js,css}`：19 个文件 / 1,906,542 字符（`static/js/app.js` 859,832 字节是主体）。

### 1.3 其他
- 文档：`README.md` / `SECURITY.md` / `docs/{usage,deployment,faq,configuration,release}.md`（**不含** P5 自有文档，避免自证）
- 用例：`tests/*.py`

---

## 2. 判定算法（`tools/p5_log_evidence.py` + 本机二次分析）

对 216 条基线的每条路径 P（形如 `/cookies/{cid}/remark`）：

| 维度 | 定义 |
|---|---|
| **A 日志精确命中** | 把 P 转成正则（`{param}` → `[^/?\s]+`），在 25,221 条 `API请求: METHOD PATH` 记录里计数 |
| **B 日志前缀命中** | P 的静态前缀出现在任一条被记录的请求路径里（容忍前端动态拼接） |
| **C 前端模板命中** | 同一正则（`{param}` → `[^\n]{0,120}?`，可匹配 `\${cid}` / `' + cid + '`）在 static/ 文本里计数；无参路由额外要求右边界（`(?![-\w/])`），否则 `/items` 会被 `/items/search` 误命中 |
| **D 文档命中** | 静态前缀在 §1.3 文档里计数 |
| **E 用例命中** | 静态前缀在 `tests/*.py` 里计数 |

**删除判据**：`A == 0 且 B == 0 且 C == 0`（D/E 只作为"保留"的附加证据）。

### ★ 关键修正：v1 的"静态前缀"会把 42 条误判成候选
第一版按 `P5-CANDIDATES.md` 的"前缀法"（取最后一个参数之前的静态前缀）判定，
结果把 `PUT /cookies/{cid}/remark`、`POST /api/chat/connect/{cid}` 等 **42 条在用路由**列成候选 ——
因为参数**不在末尾**时（`/cookies/{cid}/remark`）前缀里仍含 `{cid}` 字面量，永远匹配不上前端。
改成"整条路径模板正则"后候选降到 4 条，再人工核对出 2 条误判，最终 2 条真死。

---

## 3. 对照表（脚本打印的原始数值）

### 3.1 阳性对照 · 运行日志（必须 > 0，否则中止）
| 路由 | 精确命中 |
|---|---|
| `GET /health`（healthcheck 每 30s） | **21,004** |
| `GET /system-settings` | 238 |
| `GET /api/orders` | 171 |
| `GET /items` | 156 |
| `POST /login` | 57 |
| `GET /api/chat/accounts` | 10 |
| `GET /cookies` | 8 |
| `GET /product-materials` | 3 |
| `GET /api/message-filters` | 3 |
| `GET /api/blacklist/personal` | 3 |
| `GET /cookies/{cid}/runtime-status`（**参数路由**对照） | 120 |
| `PUT /cookies/{cid}/status`（**参数路由**对照） | 4 |

> 后两条是专门为"参数正则是否真的能匹配"加的对照：能命中 120 次，
> 说明 A 维度对参数路由有效，`/ai-reply-settings` 的 0 命中不是匹配器失灵。

### 3.2 阳性对照 · 前端
| needle | 命中 |
|---|---|
| `/api/chat/accounts` | 1 |
| `/api/message-filters` | 5 |
| `/system-settings` | 9 |

### 3.3 阴性对照 · 前端
`/zzz-nonexistent-route-9f3a/` → **0**（命中即判匹配器损坏并中止）

---

## 4. 结果

216 条基线中，**150 条**在日志里 0 精确命中；分类：

| 分类 | 条数 | 说明 |
|---|---|---|
| A>0（日志有真实调用） | 66 | 直接判在用 |
| A=0 但前端有模板引用 | 146 | 判在用（面板功能入口） |
| A=0、前端无模板，但**人工核对为动态拼接** | 2 | `POST /api/chat/connect/{cid}`、`POST /api/chat/disconnect/{cid}` |
| A=0、B=0、C=0、D=0、E=0 | **2** | **可删** |

### 4.1 人工核对的那 2 条（差点误删）
`static/js/app.js:22051-22054`：

```js
async function toggleChatAccountConnection(cookieId, disconnect = false) {
    const endpoint = disconnect ? 'disconnect' : 'connect';
    const result = await fetchJSON(`${apiBase}/api/chat/${endpoint}/${encodeURIComponent(cookieId)}`, { method: 'POST' });
```

路径由**变量**拼成，任何静态模板匹配都命中不了 → 判定为**在用**（与 `P5-ROUTE-INVENTORY.md` §2 的结论一致）。
另两条类似情形（`GET /ai-reply-settings` 的前端命中其实是参数版 `/ai-reply-settings/{cookie_id}`、
`POST /items/search` 的命中其实是 `/items/search_multiple`）经查**是真死**，见下。

### 4.2 实际删除的 2 条

| 路由 | 定义 | handler | 日志 | 前端 | 后端其它引用 |
|---|---|---|---|---|---|
| `POST /items/search` | reply_server.py:9861 | `search_items` | 0 / 8 天 | 0（前端只用 `/items/search_multiple`） | 仅自身（`utils.item_search.search_xianyu_items` 也只被它调用） |
| `GET /ai-reply-settings` | reply_server.py:10248 | `get_all_ai_reply_settings` | 0 / 8 天 | 0（前端只用带 `cookie_id` 的单账号版） | 无 |

全仓检索（`.py` / `.js` / `.html` / `.md`）显示：除定义处与基线 JSON 外，两个字面量**零出现**。

逐条判定明细（216 行，机器可读）→ `docs/p5-route-evidence.json`。

---

## 5. 本 commit 的动作

| 文件 | 动作 |
|---|---|
| `reply_server.py` | 删 2 条路由 + 2 个 handler + 孤儿模型 `ItemSearchRequest`（-77 行） |
| `utils/item_search.py` | 删孤儿 `search_xianyu_items`（-60 行；`/items/search_multiple` 用的是 `search_multiple_pages_xianyu`，未动） |
| `docs/api-contract-baseline.json` | 216 → **214**（外科手术式删键，见 §6.1） |
| `docs/api-contract-runtime.json` | 216 → **214**（同上） |
| `tools/l4_gate.ps1` | 两道门禁的硬编码断言 216 → 214 |
| `tools/p5_log_evidence.py` | 新增：可复现的取证脚本 |
| `docs/p5-route-evidence.json` | 新增：216 条逐条证据 |
| `docs/P5-EVIDENCE-REPORT.md` | 新增：本文件 |

---

## 6. 顺带发现（**未**在本 commit 处理，避免混淆）

### 6.1 `tools/api_contract.py snapshot` 不能直接用来重生成基线
实测 `snapshot` 只产出 **AST 可见的 204 条**，而基线是 **216 条 = 206 条 AST + 10 条工厂运行时注册**
（`docs/api-generated-routes.json` 里那 10 条 delivery-rules / notification-channels）。
直接用 `snapshot` 覆盖 → 那 10 条会**从基线里静默消失**，`diff()` 只遍历基线键 → **门禁被削弱**。
另有 3 条（`GET /delivery-logs/recent`、`POST /api/orders/{order_id}/deliver`、
`POST /notification-templates/test`）的 `body_lines`/`response_keys` 因 C3 委派重构与旧基线不同
（靠 `api-delegated-keys.json` 放行），重生成会把这种"漂移"洗白。
→ 所以本次改为**外科手术式删键**：只删 2 个键，其余逐字段比对确认零漂移。

### 6.2 `docs/api-contract-runtime.json` 已长期未重生成
容器内 `runtime-snapshot` 重生成后发现：10 条工厂路由的 `name` 与仓库里的旧值不同
（旧：`get_delivery_rules`/`delete_notification_channel`；当前 `api/crud.py` 生成：
`delivery_rule_list`/`notification_channel_delete`）。`runtime-check` 只比较**键集合**、不看 `name`，
所以该漂移一直没暴露。本次保持旧 `name`，**只摘 2 个键**，漂移另行处理。

### 6.3 残留死代码（未删）
`utils/item_search.py` 的 `XianyuSearcher.search_items`（类方法）在 `search_xianyu_items` 删除后
已无调用者。属类方法、且不在本刀授权范围 → 保留并记录。

---

## 7. 复现命令

```powershell
# 1) 推送取证脚本到部署目录（容器可见）
python C:\Users\Shigokoro\dsh-work\ssh_put.py 10.0.0.1 root <pw> `
  tools\p5_log_evidence.py /mnt/sda1/_NAS/_config/xianyu-l4/_p5/p5_log_evidence.py

# 2) 容器内跑取证（计数全部发生在这里）
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd `
  "docker exec -w /app xianyu-auto-reply-l4 python3 /app/_p5/p5_log_evidence.py" -TimeoutSec 600

# 3) HTTP 取回报告（不走 SFTP：NAS 的 SFTP 子系统是关的）
Invoke-WebRequest -Uri 'http://10.0.0.1:8090/static/uploads/_vis/p5_report.json' -OutFile _vis\p5_report.json
```

---

## 8. 与旧文档的关系（一律以此文档为准）

| 旧文档 | 状态 |
|---|---|
| `docs/P5-ROUTE-INVENTORY.md` | 候选清单**作废**（31 条里 0 条成立；行号与清单均已过期） |
| `docs/P5-BATCH1-PLAN.md` | **作废**（7 条"未找到定义"，实为清单过期） |
| `docs/P5-CANDIDATES.md` | 数字**作废**（脚本 bug），"正确做法"已被本报告取代 |
| `docs/P5-ROUTE-ALIGNMENT.md` | **作废**（提取失败）；其"先搞清基线机制"的提醒已由 §6.1 落实 |
| `docs/P5-LOG-EVIDENCE.md` | 方法**已按三条教训重做**（本报告 §0） |
| `docs/P5-FINAL-LIST.md` | 仅当基线快照参考；结论不采信 |
| `docs/P5-CLOSING.md` | 已更新为本次终局 |

---

## 9. 结论与后续

- **P5 收敛为**：删 2 条、基线 216 → 214；**"128 → ~40" 在当前机制下不可达**——
  214 条中 212 条有活证据（日志命中或前端模板引用）。
- 若将来仍要压缩 API 面，正确路径不是"删死路由"（已无死路由），而是**按功能下线**
  （例如整块拿掉 `/product-publish` + `/publish-logs` 前端页面），那属于产品决策，需要先确认。
- **本结论的边界**：0 命中 = "在上述窗口内没被调用过"，不等于"历史上从未被调用过"。
  窗口受 `retention=7 days` 限制，本轮已是可得最大值；两条被删路由均为无前端入口的
  只读/搜索类管理接口，删除已获用户确认（选项 A）。
