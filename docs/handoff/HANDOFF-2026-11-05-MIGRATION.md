# 交接：迁移到独立工作区（2026-11-05）

> 这份文档写给**新工作区的新会话**。读完它 + `EVIDENCE-2026-11-05-INBOUND-CHANNEL.md`，
> 就能直接接手，不需要回看旧会话。旧会话索引仍在
> `C:\Users\Shigokoro\.dsh\agent-context\session-05d6ba56-6854-42fb-bc70-55593f481d62\AGENT_CONTEXT_INDEX.md`
> （§13 P4/P6 收尾、§14 发货延迟回归），可作历史附录。

---

## 1. 迁移目标（建议的新工作区结构）

```
<新工作区>\
  xianyu-auto-reply-simple\        ← 仓库整体（含 .git）；建议作为新工作区根或子目录
  _xianyu-probe\                   ← 探针与取证脚本（从旧工作区平迁，见 §6）
    evidence-2026-11-05\           ← 本次取证原始输出（raw-container.txt / raw-db.txt）
  xianyu-auto-reply-audit\         ← 早期审计仓（144 MB，含上游对照副本；按需迁，可不带）
```

- 仓库自身是自洽的：门禁、用例、部署脚本、文档都在仓内，迁走即可用；
  它**不依赖**旧工作区的任何其他目录（`_xianyu-probe` 只是外部探针）。
- `AGENTS.md`：新工作区需要一份自己的约定；旧工作区那份 19 条里有 4 条与本项目直接相关
  （§2 断言锚定、§7 先跑基线门禁、§11 改前证明生效的是哪一份、§16 rsh 尾巴），建议原样带过去。

---

## 2. 当前三方状态（**务必先核对，别信文档**）

| 位置 | 状态 | 判据 |
|---|---|---|
| 仓库 `master` | 以 `git log --oneline -1` 为准（本文件自己也随提交更新，写死哈希必然立刻过期） | `git log --oneline -1` |
| 门禁 | **1,014 用例全过**（11-05 03:26–03:33 那次，提交 `ac19583` 之后；此前是 999） | `_xianyu-probe/gate-final-raw.txt`：`GATE_PASS=7 / FAIL=0 / SKIP=0 / GATE_RAN_TESTS=1014 / GATE_VERDICT=PASS`；历史数字（385.031s 迁移前 / 376.635s / 380.367s）是更早的 999 用例运行，别混 |
| 部署源 `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple` | 与仓库一致；`XianyuAutoAsync.py` md5 **`660dca68939fe36f5008f8d94ffa7917`**（2026-11-05 03:2x 推 `ac19583` 之后）。历史值：`a8b3512` 时代是 `5307bfc87b639479d9c11541a7f53418` | `tools/push.ps1 -Files …` 回执 + 远端 `md5sum` 逐个比对（4/4 一致） |
| 生产容器 `xianyu-auto-reply-simple` | **最近一次重启 2026-11-05 03:22:57**（`State.StartedAt=2026-11-04T19:22:57.77029809Z`，`Health=healthy`，`RestartCount=0`）；镜像 `sha256:066965fb8f11…` 未变（代码走 bind mount，不重建）。此前一次是 02:48:36 | `docker inspect`；证据 `_xianyu-probe/deploy-2026-11-05.txt` 与 `_xianyu-probe/observe-inbound-fix-stdout.txt` |

> ★ **结论：`a8b3512` 的修复（巡检恢复 900 秒）已提交、已推送，容器已于 2026-11-05 02:48:36 重启。**
> 重启前后对比：重启前运行进程是 10-31 启动的旧模块（应用日志 02:34 仍打「本轮间隔将调整为 3600 秒」），
> 盘上代码三条路径 md5 一致（`5307bfc8…`）。重启后按 `_xianyu-probe/restart-check.ps1` 与
> `/app/logs/xianyu_<日期>.log` 是否再出现 `本轮间隔将调整为` 判定；证据见 `_xianyu-probe/deploy-2026-11-05.txt`。
> 注意：**6 小时 session 过期退避是另一个机制，重启不解决**（见证据档案 §6 与 `_xianyu-probe/a8b3512-assessment.md` §7）。
> 2026-11-05 `ac19583` 给它加了**解除路径**：`_execute_cookie_refresh` 里「刷新链路确认恢复可用」时清零并打
> `解除近期订单巡检退避`。该路径要等一次真实的会话恢复才会触发，本轮观察窗口内未触发，目前只有
> `tests/test_watchdog_backoff_reset.py` 覆盖。

---

## 3. 未完成目标（按优先级）

1. ~~**让 900 秒巡检生效**（提交已在，缺一次重启 + 重启后验收）~~ —— **已于 2026-11-05 02:48:36 重启并 healthy**。
   验收：`_xianyu-probe/restart-check.ps1`；并在日志里确认不再出现
   `本轮间隔将调整为 1800/3600 秒`。证据：`_xianyu-probe/deploy-2026-11-05.txt`。
2. **入站消息通道断流**（见证据档案）—— **第一阶段已完成（`ac19583`，2026-11-05 03:23 重启生效）**：
   `/reg` 应答现在会被读出来落盘。实测 `code=200 / 410 字节 /
   body={'unitName': 'PNM', 'cookie': '', 'timestamp': …, 'isFromChina': False}`，
   见证据档案 §9。**结论：注册本身成功，断流不是注册失败造成**；下一步是换 ua 做 A/B（§7 #2）。
   这也是本次迁移最核心的待办——修好它，发货可从「最多 15 分钟」降到秒级，自动回复也能复活。
3. **兜底方案（与 2 独立）**：轮询会话列表 → 拉消息
   （`/r/Conversation/listNewestPagination` 已有实现 `_find_cid_in_conversations`；
   `/r/MessageManager/listUserMessages` 需按 cid 拉）。代价是平台请求量上升，需用户拍板。
4. **cid 修复的真实订单验证**：需一笔真实新单，判据三类日志
   （`从 create_chat 响应直接拿到会话ID` / `会话列表反查命中` / `create_chat 响应里没有 cid`）。
5. 未归一状态文案的持续积累（`捕获订单状态名称但未归一（保守跳过）`）。

---

## 4. 环境与命令（本机实测，2026-11-05）

| 项 | 值 / 命令 |
|---|---|
| 仓库 | `G:\AI\DSH\projectArea_xianyu-auto-reply-simple\xianyu-auto-reply-simple`（git，无 remote，本地即权威） |
| 部署源 | NAS `10.0.0.1` 的 `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple`；`Z:` 盘映射同一目录 |
| 容器 | `xianyu-auto-reply-simple`；`/app` 是部署目录的 **bind mount**（push 后容器用例立即读新码，运行进程需重启） |
| 面板 | `http://10.0.0.1:8090`（口令见 `docs/deployment.md`，勿写入新文档） |
| 业务库 | `Z:\_NAS\_config\xianyu-auto-reply-simple-data\data\xianyu_data.db`（DB 存 UTC，日志存 CST） |
| 本机 Shell | `ops_bash` 实际是 **bash**；本机**只有 Windows PowerShell 5.1**，没有 pwsh 7 |
| 门禁 | `powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools/gate.ps1 -RepoRoot 'G:\...\xianyu-auto-reply-simple'` |
| 推送 | `powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "& './tools/push.ps1' -Files 'a.py','b.py'"` |
| 远端 | `python C:\Users\Shigokoro\dsh-work\ssh_run.py 10.0.0.1 root <口令> "<cmd>" 120`（比 rsh.ps1 少一层引号） |
| 容器内跑脚本 | `powershell.exe -NoProfile -ExecutionPolicy Bypass -File _xianyu-probe/container-run.ps1 -Local '<本机脚本>' -TimeoutSec 180` |

### 已知坑（都是踩过的）

1. **`gate.ps1` 在 PS 5.1 下必须传 `-RepoRoot`**：`param` 默认值里的 `$PSScriptRoot` 在 5.1 是空的，
   否则报 `Split-Path : Cannot bind argument … empty string`，而**退出码仍是 0**（假绿）。
2. **应用 INFO 日志不在 `docker logs`**：那里只有 WARNING 及以上；全量在
   `/app/logs/xianyu_<日期>.log`，DEBUG 在 `/app/logs/xianyu_slider_debug_<日期>.log`（每天 00:00 轮转成 `.zip`）。
3. **容器内跑 `.py` 必须带 `PYTHONPATH=/app`**，否则 `ModuleNotFoundError: No module named 'db_manager'`。
4. `pwsh -File x.ps1 -Args '-v'` 会被参数解析吃掉（单字母短横线参数换成别的写法）。
5. 日志 grep 中文没问题，但 `状态机` 之类词会命中 `item_info` 巨型行（商品描述含该词）。
6. 门禁第 4 道「残留扫描」在本机会因 gitignored 的 `backups/pre-*` 目录报红，**容器内为绿** ⇒ 以容器为准。

---

## 5. 探针与取证脚本清单（`_xianyu-probe\`）

| 脚本 | 用途 |
|---|---|
| `container-run.ps1` | 本机脚本上传到容器执行（`.py` / `.sh` 都支持） |
| `restart-check.ps1` | 重启后验收：`GET /cookies`、`GET /`、账号状态、`/health`。⚠ ①② 两项在 PS 5.1 下会因 `Invoke-WebRequest`/`$r2.Content` 报空状态码或 `Object reference not set`，**不代表服务异常**；以 ③④ + 服务端日志（`GET /cookies - 200`）+ `-UseBasicParsing` 直连为准 |
| `sync-measure.ps1` | 面板对账计时（`POST /api/orders/history-sync` + 轮询） |
| `collect_evidence.py` | 入站帧/锚点普查（本次证据 A 的产出） |
| `framecensus.py` | 帧尺寸分布（读 zip） |
| `regack.py` / `regafter2.sh` | 看 `/reg` 之后紧邻的帧 |
| `db_evidence_1105.py` | 发货延迟 + 消息断流 SQL 证据 |
| `db_delivery_latency.py` / `db_latency.py` | 发货延迟分布（注意：**不要**用 created_at 兜底，会产生 0 分假值） |
| `msgpath*.sh` / `debugpath.sh` | 消息分类 / handle_message 计数 |
| `wsclose.sh` / `tokenchurn.sh` / `tokenstats.sh` | 连接关闭原因与 token 抖动 |
| `p4-run.ps1` / `p4_status_probe.py` | 详情页状态解析取证（P4） |
| `evidence-2026-11-05\` | 本次取证原始输出 |

---

## 6. 迁移清单

见 `_xianyu-probe/MIGRATION-MANIFEST.md`（逐项路径、体积、是否建议迁、排除项如库副本/日志/PII）。

**不要迁**：`_xianyu-probe\xianyu_data.copy.db*`（含买家昵称/订单，属生产数据副本）、
任何 `backups/pre-*`（gitignored 的历史副本，且会让新工作区的残留扫描报红）。

---

## 7. 禁区（沿用本仓 `docs/DESIGN-REQUIREMENTS.md`）

- 生产变更（重启/重建/改配置/删数据）**先确认**；
- 修改必须先推送到部署目录再跑门禁（否则假绿）；
- 门禁与重启**不要并行**；
- 测试数据一律 `TEST-` 前缀，跑完 `check_residue.py` 必须为 `{}`；
- 未经同意不得给真实买家发消息、不得启用/停用账号；
- 源码里不得出现上游项目名或第三方域名（`tests/test_no_third_party.py`）。

---

## 8. 新会话开场提示词（可直接粘贴）

```
接手 xianyu-auto-reply-simple（闲鱼自动回复/自动发货）。先读：
  docs/handoff/HANDOFF-2026-11-05-MIGRATION.md
  docs/handoff/EVIDENCE-2026-11-05-INBOUND-CHANNEL.md
然后按 docs/DESIGN-REQUIREMENTS.md 的纪律开工：
  第一件事跑门禁确认基线（注意 PS 5.1 要传 -RepoRoot），再动手。
当前最高优先级：入站消息通道断流（平台从 2026-09-14 起不再推送业务帧）。
  `/reg` 应答检查已于 11-05 落地（ac19583，03:22:57 重启生效）：实测 code=200、410/411 字节，
  body 只有 unitName/cookie/timestamp/isFromChina —— 注册本身成功，断流不是注册被拒。
  下一步是换 ua（133 → 146）做 A/B，前后都能从日志 `注册应答: code=…` 看到结果。
其次：a8b3512（巡检恢复 900 秒）已于 2026-11-05 02:48:36 重启生效，不用再等重启窗口。
另外：6 小时 session 退避现在有解除路径（ac19583），要等一次真实的会话恢复才会打
  `解除近期订单巡检退避`；今天日志里该行与 `近期订单巡检处于退避中` 都是 0。
```
