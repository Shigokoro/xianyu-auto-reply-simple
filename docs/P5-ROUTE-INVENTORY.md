> ⚠️ **本文件已作废（2026-09-16 第四次取证）**：候选清单/行号/数字均不可采信。
> 唯一有效结论见 `docs/P5-EVIDENCE-REPORT.md` 与 `docs/P5-CLOSING.md`。
> 原因见 `docs/P5-EVIDENCE-REPORT.md` §0（前三次失败都源于在 PowerShell 里做计数）。

# P5 路由清单（证据化）

> 计划里 P5 的验收门写着：**「路由 128 → ~40；删除的路由确认无前端引用」**。
> 本文档就是「确认无前端引用」这件事的产物 —— 每一条删除建议都带证据，
> 每一条「工具说没引用但其实在用」的也记下来，避免下一轮误删。

## 0. 怎么得出的

工具：`tools/route_inventory.js`（本仓库自带，零依赖）

```
node tools/route_inventory.js <项目根目录>
```

做法：从 `reply_server.py` 抽全部路由装饰器 → 在 `static/**/*.{html,js}`（约 179 万字符）
里按路径正则找引用 → 找不到的，再把它的**父前缀**在前端出现的位置打出来供人工确认。

## 1. 总量

| 项 | 数 |
|---|---|
| 路由总数 | **250** |
| 前端有引用 | 219 |
| 前端无引用（候选） | 31 |
| 其中 `GET /`（首页隐式入口） | 1（不算死路由） |

按方法：`GET 111 / POST 82 / PUT 30 / DELETE 25 / PATCH 2`

> 注：计划里写的是「128 路由」，实测 **250**。差异原因未查明（可能原统计只算了某一种装饰器
> 或只算了唯一路径）。**以实测 250 为准**，P5 的收敛目标相应理解为「降到 ~40」。

## 2. 工具的两个盲区（必须人工核对）

工具第一版把下面这几条误判成死路由，原因是前端用**变量拼路径**或**尾随斜杠**：

| 路由 | 前端实际写法 | 判定 |
|---|---|---|
| `GET /qr-login/check/{session_id}` | `checkPrefix: ${apiBase}/qr-login/check/` | **在用** |
| `GET /qr-login-lite/check/{session_id}` | `checkPrefix: ${apiBase}/qr-login-lite/check/` | **在用** |
| `POST /api/chat/connect/{cid}` | `${apiBase}/api/chat/${endpoint}/${cid}`，endpoint 取值为 disconnect / connect | **在用** |
| `POST /api/chat/disconnect/{cid}` | 同上 | **在用** |

已按这两类修正匹配器（动态末段允许为空）。**剩下仍报「无引用」的，都已人工核对过上下文。**

## 3. 确定死路由 —— 父前缀在前端**零出现**（7 条）

| 行号 | 方法 | 路径 |
|---|---|---|
| 1998 | GET | `/admin/security/login-stats` |
| 2051 | POST | `/admin/security/unblock-ip/{ip}` |
| 2075 | POST | `/admin/security/unlock-user/{username}` |
| 2087 | POST | `/admin/security/blacklist-ip/{ip}` |
| 2095 | POST | `/admin/security/update-config` |
| 9544 | GET | `/keywords-with-type/{cid}` |
| 10907 | GET | `/product-publish/batch/{batch_id}` |

## 4. 父前缀有出现、但该具体路径**未被调用**（人工核对后确认，16 组）

| 行号 | 方法 | 路径 | 前端实际调用的是什么 |
|---|---|---|---|
| 2512 | POST | `/xianyu/reply` | `xianyu` 只出现在 placeholder / 备份文件名里 |
| 2830 | GET | `/api/blacklist/platform` | 前端只调 `/api/blacklist/personal/*`（7 处） |
| 9602 | GET | `/debug/keywords-table-info` | — |
| 10806 | DELETE | `/publish-logs/old` | — |
| 10851 | POST | `/product-publish/batch` | — |
| 12179 | GET | `/admin/stats` | — |
| 12526 | GET | `/admin/backup/list` | 前端只调 `admin/backup/download` 与 `/upload` |
| 13578 | GET | `/api/auto-comment/logs` | 前端只调 `api/auto-comment/batch-rate` |
| 13850 | POST | `/api/orders/{order_id}/comment` | — |
| 13885 | POST | `/api/auto-comment/run-once` | 同上 |
| 13936 | GET | `/api/auto-red-flower/logs` | 前端只调 `api/auto-red-flower/run-once` |
| 13961 | POST | `/api/orders/{order_id}/red-flower` | — |
| 14698 | POST | `/api/orders/{order_id}/send-message` | — |
| 14747 | POST | `/api/orders/{order_id}/probe-conversation` | — |
| 15750~15912 | GET/POST | `/api/update/{progress,local-hashes,cleanup-backups,file-changes,save-hashes,saved-hashes}` | 前端只调 `api/update/{restart,check,apply}` |
| 16259 | PUT | `/scheduled-tasks/{task_id}/toggle` | 前端调的是 `PUT /scheduled-tasks/{task_id}` |

## 5. 与计划 C 组（移除清单）的对应

| 计划条目 | 行数 | 本次证据 |
|---|---|---|
| `utils/item_publisher.py` + `/product-publish/*` + `/publish-logs/*`（D2） | 944 + 路由 | `/product-publish/batch*`、`/publish-logs/old` 确认零引用 |
| `auto_updater.py` + 9 个 `/api/update/*` 路由 | 1,056 | 实测只有 3 个被前端调用（restart/check/apply），**其余 6 个是死的**；而这 3 个正是独立化必须摘掉的 |
| 多用户登录入口（注册/验证码/邮件验证/找回密码，D4） | 含在 reply_server 内 | **本次未覆盖** —— 它们混在同名前缀下，需按路径逐条摘（下一步） |

## 6. 下一步

1. 按本文档的确定死路由先做一轮**无损删除**（删路由 + 它独占的辅助函数），每删一批跑一次
   `compileall` 与全量测试，确认无残留引用；
2. 再处理多用户登录入口（D4）—— 这批路由**有**前端引用（登录页在），删它们必须同步改前端，
   属于 P5b 前端改造，不能只删后端；
3. 最后按 `api/` 的域拆分重排剩余路由（目标 ~40）。

> ⚠️ 本文档只做**分类与证据**，尚未删除任何路由。删除动作单独提交，便于回滚。
