# 证据档案：入站消息通道断流（2026-11-05）

> 用途：本文件是一份**可独立阅读**的取证记录，供新工作区/新会话接手时直接引用，
> 不必回头翻旧会话。所有结论均标注证据类型（日志原文 / SQL 实测 / 代码位置），
> 未证实项单独列在 §7，不与结论混写。
>
> 采集时间：2026-11-05 00:2x（CST）。数据源：
> - 入站帧：容器内 `/app/logs/xianyu_slider_debug_2026-11-04.log.zip`（全量 DEBUG，已按日轮转）与 `…-11-05.log`
> - 业务库：`Z:\_NAS\_config\xianyu-auto-reply-simple-data\data\xianyu_data.db` 的只读副本
> - 原始输出留档：`_xianyu-probe/evidence-2026-11-05/raw-container.txt`、`raw-db.txt`
> - 复现脚本：`_xianyu-probe/collect_evidence.py`（容器内）、`_xianyu-probe/db_evidence_1105.py`（本机）

---

## 1. 结论（先看这三行）

1. **平台从 2026-09-14 09:00 起不再向本账号的 WebSocket 推送业务消息**（买家聊天、订单系统消息），
   连接仍保持心跳、仍能发送——「能发不能收」。
2. 客户端对此**完全无感**：`/reg` 注册帧发出后从不读应答，无论成功失败都打「连接注册完成」。
3. 与之相邻的另一个问题（发货慢 30–60 分钟）是**我 10-13 引入的巡检退避**，已修复并提交（`a8b3512`），
   并已于 2026-11-05 02:48:36 重启容器生效（证据 `_xianyu-probe/restart-2026-11-05.txt`）。两者互相独立，勿混为一谈。

---

## 2. 证据 A：入站帧普查（11-04 全天，DEBUG 全量）

日志：`/app/logs/xianyu_slider_debug_2026-11-04.log.zip`（解压后 32201 行）

| 项 | 实测 |
|---|---|
| 入站帧总数 | **5852** |
| 尺寸分布 top | `86B × 5183`、`85B × 521`、`84B × 56`（心跳应答，每 15 秒一对） |
| `[同步包]` 帧 | **5**（635 / 4084 / 12520 / 24525 / **175196** 字节，全部是同一 sessionArouse「小闲鱼智能提示」） |
| 每次重连后的固定三帧 | **413 + 442 + 175196 字节**（9 组） |
| `handle_message` 实际调用（`开始处理消息`） | **32 次** |
| `消息分类:` | **0** |
| `解密成功，正常消息` | **0** |
| `等待卖家发货` / `检测到自动发货触发消息` | **0 / 0** |
| 连接注册完成 | **10 次** |
| `FAIL_SYS_TOKEN_EXOIRED` / `重型Token恢复成功` | **7 / 24** |

11-05 00:00–00:2x（跨日新日志）：入站帧 **101**，尺寸只有 84/85/86 字节，`[同步包]` **0**。

**推导**：5700+ 帧是心跳；业务帧只有那 5 条系统引导推送。平台当天**没有推过任何买家消息或订单系统消息**。

---

## 3. 证据 B：数据库实测（只读取副本，DB 存 UTC）

### 3.1 入站消息最后两条（`chat_messages`）

```
id=141  chat_id=66102182544  [我已付款，等待你发货]  2026-09-14 08:59:05
id=140  chat_id=66102182544  [我已拍下，待付款]      2026-09-14 08:58:57
```

对应订单 `3316849681105006567`（`platform_paid_at = 2026-09-14 08:58:48`，`sid = 66102182544@goofish`）：
**付款后 17 秒，平台把「我已付款，等待你发货」推进了聊天，机器人收到了。**

### 3.2 每日条数（断点是断崖式的）

```
2026-09-14  2     2026-09-09  29
2026-09-13  6     2026-09-07   3
2026-09-12  4     2026-09-06   3
2026-09-11  3     2026-09-03  14
2026-09-10  5     2026-09-02   3
```

**09-14 之后：0 条**（`ai_conversations` 0 行；`message_notifications` 最后一条 2026-09-17 04:47）。

### 3.3 11-04 当天有 3 笔真实付款，但系统消息 0 条

最近 6 单（`sid` 全为空）：

```
3316549659001018077  sid=None  shipped    platform_paid_at=2026-11-04 12:00:25
5127388995676316301  sid=None  completed  platform_paid_at=2026-11-04 07:49:45
5127834204697004205  sid=None  shipped    platform_paid_at=2026-11-04 06:59:22
```

`orders.sid` 最后有值的订单停在 09-14（`3316849681105006567 → 66102182544@goofish`），
之后全空——因为 sid 只能从入站帧头取。

**这条是最硬的判据**：这不是「买家不爱聊天」，而是「每笔付款必然产生的系统消息也没来」。

---

## 4. 证据 C：客户端为什么没发现（代码缺陷）

`XianyuAutoAsync.py:14701-14721`（`init()` 内）：

```python
await ws.send(json.dumps(msg))          # 发 /reg
await asyncio.sleep(1)
current_time = int(time.time() * 1000)
msg = { "lwp": "/r/SyncStatus/ackDiff", ... }
await ws.send(json.dumps(msg))
logger.info(f'【{self.cookie_id}】连接注册完成')   # ← 无条件；从不读 /reg 应答
```

对照上游留档实现 `zhinianboke/backend-web/app/services/chat_new/im_client.py:888-948`：

```python
reg_response = await self._send_and_wait(reg_mid, reg_msg, timeout=5)
reg_code = reg_response.get("code", 0)
logger.info(f"注册响应: code={reg_code}, body={...}")
if reg_code != 200:
    logger.warning(f"注册返回非200: {reg_code}")
```

差异：**我们不等应答、不判 code、不记 body**。重连后那两帧 413 / 442 字节被路由当作
「非同步包消息」丢进 DEBUG（`handle_message` 只打 debug），内容从未落盘。

上游同时把 `ua` 升到 `Chrome/146.0.0.0`；本仓仍是 `Chrome/133.0.0.0`，
其余参数（`wv=im:3,au:3,sy:6`、`sync=0,0;0,0;`、`did`、ackDiff body）与上游逐字一致。
`GuDong2003` 副本的 `/reg` 与本仓逐字相同（说明这个缺陷是上游旧版的通病，不是本仓改写引入的）。

---

## 5. 证据 D：连接层是健康的（排除「伪在线=掉线」）

当日 10 次 `连接注册完成`，全部由 token 过期触发：

```
22:49:04.875 轻量会话保活失败: FAIL_SYS_TOKEN_EXOIRED::令牌过期  (token_age=10216s ≈ 2.8h)
22:49:04.977 Token刷新成功: ret=['SUCCESS::调用成功']
22:49:06.723 连接注册完成
```

- `token_age` 序列呈线性增长（602 → 1203 → 1804 … 10216 秒）后过期，属正常 mtop TTL；
- 心跳正常（`handle_heartbeat_response: 心跳响应正常` 每 15 秒）；
- 发送正常（当日 3 笔发货全部 `自动发货步骤发送成功`）。

即：**连接活着、能发、但收不到业务帧**。

---

## 6. 证据 E：发货延迟（与本档案独立，但同一轮发现）

用户报「发货慢了 30 分钟以上」。根因是 `c75e5de`（2026-10-13）加的 P5 空闲退避：
巡检间隔 900 → 1800 → 3600 秒。而巡检是**唯一**的新订单发现路径：

- 当日 `检测到自动发货触发消息` = 0；3 笔发货的 `delivery_logs.reason` 全是
  `recent_order_watchdog 自动发货步骤发送成功`（全库 157 条里 120 条是这一类）；
- 日志 `17:49:28 近期订单巡检列表无变化（第 4 轮空闲），本轮间隔将调整为 3600 秒`
  （18:49 / 19:49 / 22:35 各一次）；
- DB paid→sent：10-29 48 分、11-01 46/59 分、11-04 49/50 分；10-13 之前（固定 900 秒）最大 14 分。

修复：`a8b3512`（`_RECENT_ORDER_WATCHDOG_INTERVAL = 900.0`，删除退避状态）。
门禁 999 用例全过；部署目录 md5 `5307bfc87b639479d9c11541a7f53418`（**这是 a8b3512 时代的值**；
`ac19583` 之后部署源已是 `660dca68939fe36f5008f8d94ffa7917`，见 §9）。
**2026-11-05 02:48:36 已重启容器生效**：容器内 md5 同为 `5307bfc8…`、常量 `900.0` 在 L6092；
重启后首条巡检来自新行号 `_recover_recent_missing_orders:6129`，`本轮间隔将调整为` 计数停在 5（五条均早于启动时间）。

---

## 7. 未证实项（不得当成结论）

| # | 问题 | 缺什么证据 |
|---|---|---|
| 1 | `/reg` 到底返回 200 还是错误码 | **已解（2026-11-05 03:23）**：`code=200`，410 字节，body 见 §9 |
| 2 | 平台是否因 `ua` 版本（133 vs 146）降级推送 | 换 ua 做 A/B，且要能看到 `/reg` 应答（应答现在能看到了，A/B 还没做） |
| 3 | 是否账号侧限制（风控降级为「仅发送」） | 平台侧无可读接口；只能靠 `/reg` 应答与对比实验 |
| 4 | 09-14 当天具体发生了什么 | 当天的运行日志已被日志保留策略清掉（仅留 7 天 + 每日 zip） |

---

## 8. 复现方式

```powershell
# 容器内帧/锚点普查（只读）
powershell.exe -NoProfile -ExecutionPolicy Bypass -File _xianyu-probe/container-run.ps1 `
  -Local 'G:\AI\DSH\projectArea_xianyu-auto-reply-simple\_xianyu-probe\collect_evidence.py' -TimeoutSec 240

# 数据库证据（只读副本，需先把生产库 + -wal/-shm 复制到 _xianyu-probe/xianyu_data.copy.db）
python _xianyu-probe/db_evidence_1105.py
```

注意：`xianyu_slider_debug_<日期>.log` 每天 00:00 轮转成 `.zip`，
跨日后要读前一天的必须走 zip（`regack.py` / `framecensus.py` 已封装）。

---

## 9. `/reg` 应答：现在读得到了（`ac19583`，2026-11-05）

### 改了什么

§4 说的缺陷（发完 `/reg` 无条件打「连接注册完成」、从不读应答）已修：

- `init()` 给 `/reg` 带一个显式 `mid`，发完留 `_reg_ack_state` 记号；
- 收帧循环第一件事调 `_observe_reg_ack()` 认领：mid 命中记 `code` + body 摘要 + 帧字节数，
  非 200 打 `⚠️`；平台不回带 mid 时记「疑似」；连 `code` 都没有的帧把「注册后首帧」原样留一次；
- 心跳 mid 显式排除（否则心跳的 200 会被误记成注册成功）。

**为什么不在 `init()` 里等**：`main()` 里 `await self.init(websocket)` 在
`async for message in websocket:` 之前，收帧循环还没起，等 future 会死等。

### 生效证据（重启 03:22:57 之后，机器直写：`_xianyu-probe/observe-inbound-fix-raw.txt`）

```
6321: 03:23:09.887 INFO XianyuAutoAsync:init:14725 - 【言情诗心】连接注册已完成（已发 /reg，mid=931793820188885 0），等待注册应答
6337: 03:23:09.889 INFO XianyuAutoAsync:_observe_reg_ack:14836 - 【言情诗心】注册应答: code=200 mid=931793820188885 0 帧=410字节 body={'unitName': 'PNM', 'cookie': '', 'timestamp': 1793820188976, 'isFromChina': False}
```

### 这条应答说明了什么

- **注册本身是成功的**：`code=200`，不是被拒。所以「入站断流」不是注册失败造成的。
- 应答体只有 `unitName/cookie/timestamp/isFromChina` 四个字段，**没有**任何"订阅/推送通道"信息，
  也没有错误原因 —— 平台没告诉客户端"你没订阅"，客户端也无从判断。
- `cookie: ''` 是空的。这一点值得后续单列：如果这个字段本该回填会话 cookie，
  空值可能正是"能发不能收"的分界。**目前只是观察，未证明因果。**

### 仍然没解释的

`code=200` 只证明"注册被接受"，**不证明"业务帧会来"**。§7 的 #2/#3 仍然开着：
ua 版本差异、账号侧降级。下一步最便宜的实验是换 `ua` 到 `Chrome/146` 做 A/B，
现在有了应答行，A/B 前后都能看到注册结果。

### 退避解除（同一次提交）

`_recover_recent_missing_orders` 的 6 小时退避原来没有解除路径；现在在
`_execute_cookie_refresh` 的「刷新链路确认恢复可用」分支里清零并打
`解除近期订单巡检退避`。本轮观察窗口内**未触发**（该路径要等一次真实的恢复），
只有单测 `tests/test_watchdog_backoff_reset.py` 覆盖。

