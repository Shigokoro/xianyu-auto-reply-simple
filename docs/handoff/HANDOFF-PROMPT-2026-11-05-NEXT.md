# 交接提示词 · 2026-11-05 · 闲鱼自动回复（入站断流 + 已上线改动）

> 用途：交给新会话接续。上半部分是**可直接粘贴的开场词**，下半部分是给它读的正文。
> 生成时间 2026-11-05 05:10（本机时间）。上一次会话因**上游网络延迟异常**被用户叫停，不是代码出问题。

---

## 一、可直接粘贴的开场词

```
接手 xianyu-auto-reply-simple（闲鱼自动回复/自动发货），工作区 G:\AI\DSH\projectArea_xianyu-auto-reply-simple。

先读这三份，再动手：
  xianyu-auto-reply-simple/docs/handoff/HANDOFF-PROMPT-2026-11-05-NEXT.md   ← 本文（含全部现状与坑）
  xianyu-auto-reply-simple/docs/handoff/HANDOFF-2026-11-05-MIGRATION.md
  xianyu-auto-reply-simple/docs/handoff/EVIDENCE-2026-11-05-INBOUND-CHANNEL.md

当前状态：生产容器跑的是 ac19583（2026-11-05 03:22:57 重启，healthy，未再变更）。
工作树里有一处**未提交**的改动：XianyuAutoAsync.py 的 /reg ua 从 Chrome/133 改成 146 —— 这是没做完的 A/B，
先决定「继续做」还是「丢弃」，不要默认提交。

第一件事跑门禁取基线（PowerShell 5.1 必须显式传 -RepoRoot，否则第一行就崩）：
  powershell -NoProfile -ExecutionPolicy Bypass -File _xianyu-probe\run-gate-final.ps1
（这个脚本会把输出与判定写进同一个文件 _xianyu-probe\gate-final-raw.txt，约 6.5 分钟。）

最高优先级：入站消息通道断流。**但前提已被推翻过一次**，见正文 §3，先读再改。
```

---

## 二、正文

### 1. 环境与路径

| 项 | 值 |
|---|---|
| 工作区 | `G:\AI\DSH\projectArea_xianyu-auto-reply-simple` |
| 仓库 | `xianyu-auto-reply-simple\`（git，master） |
| 远端 | NAS `10.0.0.1`，容器名 `xianyu-auto-reply-simple`，`/app` 是部署目录 bind mount |
| 部署目录 | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple` |
| 日志 | 容器内 `/app/logs/xianyu_<日期>.log`（每日 00:00 归档成 `.zip`） |
| 远端执行 | `& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd '...'`（内层双引号会被剥，docker `--format` 用**单引号**；远端 shell 是 BusyBox ash） |
| 本机 Python | 3.9.13，**缺 29 个依赖**（loguru/websockets/aiohttp…），导入级用例**只能去容器里跑** |

### 2. 生产状态（2026-11-05 05:00 实测）

- 容器 `running / healthy`，`StartedAt=2026-11-04T19:22:57.77029809Z`（本地 03:22:57），`RestartCount=0`；
- CPU 0.18%，内存 449 MiB / 2 GiB，系统 load 0.21/0.29/0.26 —— 无异常负载；
- 容器内只有 5 个进程（python / x11vnc / Xvfb / fluxbox / init），无测试残留；
- 部署目录 4 个运行时文件与仓库 md5 逐个一致。

### 3. 最重要的一条认知：`收到消息` 不是业务消息

排查入站断流时**不要拿 `收到消息` 当基线**：今天它有 1100+ 条，但每 15 秒一条、每条 85–86 字节，
是心跳应答被记成了「收到消息」。真实业务通道的线索是 `[同步包]`（今天 35 条）。
`业务帧` / `syncPushPackage` / `心跳响应正常` / `假在线` 这些字符串今天都是 0（grep 无匹配退 1）。

**因此「平台从 09-14 起完全不推业务帧」这个前提需要重新核**，先把这个日志噪声分清，否则任何 A/B 都会拿错基线。

### 4. 上一次会话已完成并上线的东西

| 提交 | 内容 |
|---|---|
| `ac19583` | 4 文件 +408/−2：`/reg` 带显式 mid 并留记号（`init()` 内）、收帧循环首行 `_observe_reg_ack()` 认领、非 200 告警、无 mid 记「疑似」、无 code 留「注册后首帧」；`_execute_cookie_refresh` 的 `if clear_message_received_flag:` 分支里清零 `_recent_order_watchdog_disabled_until` 并留痕；`tests/fake_ws_server.py` 增加 `/reg` 应答；新增 `tests/test_reg_ack_observability.py`（12 条）与 `tests/test_watchdog_backoff_reset.py`（3 条） |
| `887a4a7` / `ca871b7` | 交接文档更新（§9 记录 `/reg` 应答可读、门禁 999→1014、部署 md5、重启时间、开场提示词） |

**为什么不在 `init()` 里等应答**：`main()` 里 `await self.init(websocket)` 在 `async for message in websocket:` **之前**，
收帧循环还没起，等 future 会死等。所以改成「发送侧留记号、收帧侧认领」。

**生产实测**（机器直写 `_xianyu-probe/observe-inbound-fix-stdout.txt`）：

```
03:23:09.889 _observe_reg_ack:14836  注册应答: code=200 mid=931793820188885 0 帧=410字节
  body={'unitName': 'PNM', 'cookie': '', 'timestamp': 1793820188976, 'isFromChina': False}
03:36:49.748 _observe_reg_ack:14836  注册应答: code=200 mid=5301793821008745 0 帧=411字节
```

⇒ **注册本身成功**，「注册被拒」这个怀疑位可以划掉。注意 body 里 `cookie` 是空串，且没有任何订阅/推送字段。

### 5. 门禁与用例（口径固定）

- 提交后完整门禁：**7 PASS / 0 SKIP / 0 FAIL / 1,014 用例 / EXIT 0 / HEAD=ac19583 / dirty=0**，约 6.5 分钟；
- 判据在 `_xianyu-probe/gate-final-raw.txt` 末尾的 `GATE_*` 九行（脚本 `_xianyu-probe/run-gate-final.ps1` 自动追加）；
- **两次完整门禁不能并行**：它们共用容器内 `/tmp/l4-test.db` 与 `/tmp/l4-test-logs`；
- `tools/gate.ps1` 头部自称的 `pwsh -File tools\gate.ps1` 在这台机器上**跑不起来**：带 `[CmdletBinding()]` 的脚本以 `-File` 启动时 `$PSScriptRoot` 为空，`Split-Path -Parent ''` 直接报
  `Cannot bind argument to parameter 'Path' because it is an empty string`。必须显式传 `-RepoRoot`。
- 推送用 `& .\tools\push.ps1 -Files @('a.py','tests/b.py')`（数组写法；用 `-File` 传参会退化成单个字符串）。

### 6. 未完成 / 待决定

1. **`XianyuAutoAsync.py` 里有一处未提交改动**：`/reg` 的 ua `Chrome/133.0.0.0` → `Chrome/146.0.0.0`（同一行两处）。
   - 目的：验证平台是否因 ua 版本把连接降级成「只能发不能收」；146 是上游留档实现的版本。
   - **必须保持单行**：`tests/test_cookie_chain_fixes.py:70-75` 断言全仓只有 1 行命中 `Chrome/1xx.0.0.0` 字面量（`/reg` 的 ua 是唯一豁免），拆成多行会数出两处、把守卫弄红。
   - 回滚：把两个 `146.0.0.0` 改回 `133.0.0.0`，push + `docker restart`。
   - 实验设计见 `_xianyu-probe/ua-ab-plan.md`；**未推送、未重启、生产里没有它**。
2. **入站断流本身没修**。下一步建议顺序：先把「心跳被记成收到消息」这个日志噪声厘清（否则读数不可信）→ 再看 `[同步包]` 到底是不是业务通道 → 最后才谈 ua A/B。
3. **`cookie: ''`** 是否与「能发不能收」有关：未验证。
4. **退避解除那一行**从未在真实故障恢复中出现过（今天 `近期订单巡检处于退避中`=0，说明标记没被置上）；证据靠「分支在生产执行过（`已清空消息接收标志` 4 条，最近 03:23:30.992）+ 单测 3 条」。

### 7. 证据文件索引（都在 `_xianyu-probe/`）

| 文件 | 是什么 |
|---|---|
| `gate-final-raw.txt` | 完整门禁原文 + `GATE_*` 判定（机器直写） |
| `newtests-container-stdout.txt` | 容器内两个新用例模块 `Ran 15 tests … OK`（机器直写） |
| `observe-inbound-fix-stdout.txt` | `/reg` 应答两对原文 + 计数（机器直写，权威） |
| `observe-inbound-fix-raw.txt` | 同内容的**转录件**（手工整理，以 stdout 那份为准） |
| `inbound-baseline-stdout.txt` | 入站基线计数（04:37，含 `收到消息`=1107 等） |
| `backoff-trigger-analysis.md` | 为什么「解除退避」那行进不了日志（含全部赋值点清单，22 处） |
| `ua-ab-plan.md` | ua A/B 的设计、判据与回滚 |
| `inbound-fix-observed.txt` / `inbound-fix-design.md` | 前一轮的结论页与设计 |

### 8. 操作坑（都是实测踩出来的）

- **计数必须带时点**：日志一直在长，同一份日志 03:51 是 11 条、04:08 已是 13 条。写死一个数字过几分钟就对不上。
- **转录件 ≠ 原始证据**：需要「原始输出」时用 `cmd.exe /c "... > 文件 2>&1"` 让程序直接写盘，自己整理的 CMD/OUT/EXIT 只能叫转录件。
- **判定「新代码有没有跑起来」看日志里的函数名/行号**：`_observe_reg_ack:14836` 这类旧代码里不存在的打印点最可靠；
  重启前后 md5 相同**不代表没生效**（bind mount 场景盘上文件早就变了，重启只是让进程重新加载）。
- **不要按进程名批量杀**：上一轮误判「卡死」杀掉过一次门禁（把 `python3.9.exe` 当成了不存在），白跑 6 分钟。
- 文档里 `clear/goals/`、`clear/knowledge/` 是系统目录，里面的旧文本快照不要手改。

### 9. 用户当前的态度

- 2026-11-05 05:00 左右因**上游网络延迟异常**叫停，说明「看样子是上游网络问题」。
- 恢复工作前先确认网络状况；不要在平台不稳的时候做 A/B（噪声会污染判据）。
