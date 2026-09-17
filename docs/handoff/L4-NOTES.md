# L4 施工笔记（踩过的坑 + 验证方法）

> 🕓 **历史快照（写于 2026-09-15 ~ 2026-09-16）**：
> 记录的是当时的真实状态，**不构成现状依据**。里面的容器名（xianyu-l4-test /
> xianyu-auto-reply-l4 / xianyu-auto-reply-fix）、旧路径（…\xianyu-l4、docs/ 平铺路径）、
> 已删除的编排文件与计数都已过期。现状请看 HANDOFF-L4-POST-P7.md 与 HANDOFF-PROMPT.md。

> 这份文件是给后续每一轮施工用的。踩过的坑都写在这里，别重复。

---

## 一、⚠️ HTML 块切割必须断言标签平衡

**坑**：用 `s.indexOf('<div', i)` 做深度遍历找块的结束位置，会**越过块边界**——
它是在整篇文档里向前搜索的，块内没有下一个 `<div` 时它会找到后续章节的 div，
把别人的 `</div>` 当成自己的，于是删多/删少，**HTML 嵌套静默损坏**。

**症状**：DOM 里 class 全对（`about-section` 有 `active`、`dashboard-section` 是 `display:none`），
但**渲染区不跟着切换**，看起来像"页面卡住不动"。

**实际后果**：第一次施工时 `<div>`=1426 / `</div>`=1427，多了一个闭合标签。

**规则**：
1. 深度遍历必须**从块自身的开标签**起算（`i = idx`，不是 `idx + 4`）
2. 切割前后**必须断言 `<div>` 与 `</div>` 数量差不变**，不平衡就拒绝写盘
3. 正确工具见 `evidence/branding-scrub/_tool-remove-html-block.js`（带断言，支持 `--dry`）

**自查命令**：
```powershell
# ORIGINAL 与 CURRENT 的 <div>/</div> 数量差必须相同
node _divcheck.js <原文件> <改后文件>
```

---

## 二、headless 截图会拿到旧帧

`Page.captureScreenshot` 在 headless Edge 下可能返回**上一次布局的合成帧**。
核对 DOM 与截图像不一致时，先怀疑截图，别怀疑代码。

**已试无效**：viewport 抖动、rAF 等待、真实鼠标事件、`--run-all-compositor-stages-before-draw`。
**可靠的**：**全新导航后的首帧截图**（`goto` 之后立刻 `shot`）。

**结论**：页面级验证用「goto → shot」；区块级验证**以 DOM 为准**（`innerText`/`querySelectorAll`/`getComputedStyle`）。

---

## 三、测试容器登录：别跟验证码死磕

登录验证码 TTL 短，而"截图 → 我识别 → 提交"至少要两个来回，经常过期。

**正解**：这是**应用已有的正规设置**，不是代码开关——
`system_settings` 表里的 `login_captcha_enabled`（默认 `true`）：

```python
# 在测试容器里执行
import sqlite3
c = sqlite3.connect('/app/data/xianyu_data.db')
c.execute("insert into system_settings(key, value) values('login_captcha_enabled','false') "
          "on conflict(key) do update set value='false'")
c.commit()
```

之后 `GET /api/login-captcha-enabled` 返回 `{"enabled":false}`，登录页不再显示验证码。

> 📌 **顺带发现（记入 S3）**：compose 里的 `CAPTCHA_ENABLED` 环境变量**代码里根本没读**
> （`grep CAPTCHA_ENABLED reply_server.py` → 0 命中），是死配置。
> 真正生效的是上面这个 DB 设置。

---

## 四、测试容器与线上的隔离矩阵

| 项 | 线上 | 测试 |
|---|---|---|
| 容器名 | `xianyu-auto-reply-fix` | `xianyu-l4-test` |
| 网络 | host | **bridge** |
| Web / VNC 端口 | 8090 / 8092 | **8095 / 8097** |
| /app 挂载源 | `Z:\_NAS\_config\xianyu-auto-reply-fix` | `Z:\_NAS\_config\xianyu-l4` |
| 数据 | 生产库 | **全新空库** |
| 账号 cookie | 言情诗心 | **0 个 —— 不可能登录真实账号** |
| 登录凭据 | admin/asd12345610xy | admin/admin123 |
| restart | unless-stopped | **no** |
| 镜像 | aac7abfa1333 | `xianyu-l4-base:prod`（同一个镜像） |

> **铁律**：源码唯一真相是 `G:\AI\dsh_projectWorkArea\xianyu-l4`（git 管理）。
> `Z:\_NAS\_config\xianyu-l4` 只是**运行副本**。**P7 之前绝不碰线上 bind-mount。**

---

## 五、部署同步

```powershell
robocopy 'G:\AI\dsh_projectWorkArea\xianyu-l4' 'Z:\_NAS\_config\xianyu-l4' /E `
  /XD .git __pycache__ data logs backups browser_data trajectory_history update_backup static\uploads `
  /XF *.log
# 删除项要单独删（robocopy /E 不删目标端多余文件）
Remove-Item 'Z:\_NAS\_config\xianyu-l4\static\css\about.css' -Force -ErrorAction SilentlyContinue
Remove-Item 'Z:\_NAS\_config\xianyu-l4\static\userscripts' -Recurse -Force -ErrorAction SilentlyContinue
```

重启测试容器：
```bash
cd /mnt/sda1/_NAS/_config/xianyu-l4
docker compose -f docker-compose-test.yml -p xianyu-l4-test restart
```

> ⚠️ `Z:` 盘符会掉。掉了就用 UNC：`\\10.0.0.1\sda1\_NAS\_config\xianyu-l4`
> 或 `cmd /c "net use Z: \\10.0.0.1\sda1 /persistent:yes"`。

---

## 六、行数怎么数（必须用这个口径）

**`\n` 计数**，不是 `Get-Content | Measure-Object -Line`（后者会少算，对不上计划里的数字）。

```js
function lines(p){ const s=fs.readFileSync(p,'latin1'); let n=0;
  for(let i=0;i<s.length;i++) if(s.charCodeAt(i)===10) n++;
  return n + (s.length && s.charCodeAt(s.length-1)!==10 ? 1 : 0); }
```

**基线（S0 冻结，已验证）**：`.py = 85,212 行 / 53 文件`（与 PLAN 里的"现状 85,212"完全一致）

---

## 七、每次改动的收尾清单

- [ ] `git status` 只包含预期文件
- [ ] Python 改动 → `docker exec xianyu-l4-test python3 -m py_compile /app/<file>.py`
- [ ] HTML 改动 → 断言 `<div>`/`</div>` 平衡
- [ ] 同步到 `Z:\_NAS\_config\xianyu-l4`（含删除项）
- [ ] 重启测试容器 → 等 `(healthy)`
- [ ] 截图 + 识图验证：登录页 / 仪表盘 / 本次改动涉及的页面
- [ ] DOM 级断言（数量为 0 之类的硬指标）
- [ ] 阶段提交 + 详细 commit message


---

## 八、阶段进度

| 阶段 | 状态 | 提交 | 说明 |
|---|---|---|---|
| **S0 冻结基线** | ✅ | `1a3c2d0` `c923cc3` | git init + tag `pre-L4`；基线 `.py = 85,212 行`（与 PLAN 完全一致） |
| **S1-P1 独立化** | ✅ | `1f430d7` | 去作者品牌（收款码/头像/赞助按钮/死样式/孤儿脚本）+ 切断远端更新（热更新 UI/自动检查/8 条路由 410/公告只读本地） |
| **S1-P2 骨架** | ✅ | `256ec8a` | `kernel/` 17,019 行原样搬迁（逐行核对 verbatim，只有 2 行 import）；`store/ conn/ domain/ services/ modules/ api/` 目录占位 |
| **S1-P3 连接层** | ✅ | `1b04b8a` `e563aa6` | `conn/{session,queue,router,locks}` 建立并接入主循环；看门狗判据反转（C-02）已修 |
| **S1-P4 域层 + 缺陷修复** | ✅ | `2ea3257` 等 | 域层骨架（delivery/orders/reply 判定纯函数化）；**23 项缺陷修复**（P0 3/3、P1 16/17），每项带回归测试；D4 多用户登录移除 |
| **方案 C（API 层）** | ✅ 到 C3 第四刀 | 见 `PLAN-C-PROGRESS.md` | C1 统一错误出口 / C2 CRUD 家族工厂×2 / C3 四刀（preflight·result·reason·unit 纯函数，49 例）。**行数目标实测不可达**，方案 C 行数中性 |
| **S1-P6 / S2 前端清理** | ✅ | `7ac6706` | app.js 热更新残留 −894 行（含 S0 漏网的作者侧权益远端查询 `116.196.116.76/version.php`）；20 页全量巡检 0 JS 错误 |
| **S2 完善功能与 UI** | ✅ | `8d64c98` | 消息过滤页**真实 CRUD 全链路**（新增/编辑/删除）；商品发布/在线客服为渲染级验证（需真实账号与会话） |
| **S3 修复 bug** | 🟡 2/3 | `1fb1e3f` `7efb117` | ①手动 vs 自动刷新互斥（补反方向）②F-3 残留窗口收口；**③C-03 另一半待用户定处置**（落点在 kernel/） |
| **B-1 Server酱³ 通知渠道** | ✅（真机推送待验） | `13a455c` | 渠道前后端 + db_version **1.8** 迁移（幂等守卫）+ 测试链路委派；真机推送需真实 `sctp` SendKey + 外网 |
| **P7 上线** | ⏸ 等用户确认 | `69213ae` `02026c1` | 清单 + 一键门禁脚本就绪：`docs/P7-ROLLOUT-CHECKLIST.md`｜`tools/gate.ps1`；生产全程未触碰 |

### 行数追踪（口径：`\n` 计数，排除 static/lib）

| 时点 | .py 文件 | .py 行数 | 备注 |
|---|---|---|---|
| S0 基线 | 53 | **85,212** | 与 PLAN 的"现状"一致 |
| S1-P1 后 | 53 | 85,212 | 只动前端静态资源 + 公告，未删 .py |
| S1-P2 后 | **61** | **85,362** | +8 文件 = `kernel/__init__.py` + 6 个骨架 `__init__.py` + 1 个烟测；+150 行全是新增文件 |
| S1-P3 后 | **68** | **87,210** | 基线 85,212 + 新增基础设施 1,964（`conn/` 972 + 4 个测试 830 + 看门狗改造 ~40 + 骨架 __init__ 122） |

> **口径说明**：L4 的目标 85,212 → 40,000~45,000 指的是**净行数**。
> P1~P4 会先**加**新基础设施（kernel 搬迁不加不减，conn/store/domain/api 是新增），
> 真正的净减少集中在 **P5（reply_server 16,363 → ~4,500，-11,800）** 与
> **P6（auto_updater 1,056 + item_publisher 944 + 死代码 3,008，-5,008）**。
> 所以中途行数上升是预期行为，不是失控。 |

> **关键**：P1/P2 没有减少 .py 行数——这是**预期**的。
> 内核是"原样保留"（不减），C 组删除和 API 层重写分别在 **P5 / P6** 才发生。
> 真正的大头是 P5（`reply_server.py` 16,363 → ~4,500）和 P6（`auto_updater` 1,056 + `item_publisher` 944 + 死代码 3,008）。

### 当前关键文件行数

| 文件 | 行数 | 计划归类 |
|---|---|---|
| `XianyuAutoAsync.py` | 19,000 | B 重写（P3/P4） |
| `reply_server.py` | 16,363 | B 重写（P5） |
| `kernel/slider_stealth.py` | 13,889 | **A 保留**（已就位） |
| `db_manager.py` | 11,462 | B 重写（P4→store/） |
| `kernel/slider_fallback.py` | 2,162 | **A 保留**（已就位） |
| `order_status_handler.py` | 1,759 | B 重写（P4→domain/orders.py） |
| `auto_updater.py` | 1,056 | **C 删除**（P6） |
| `utils/item_publisher.py` | 944 | **C 删除**（P6） |


---

## 九、S1-P3 状态与 C-01 实施计划

### 已完成

| 项 | 说明 |
|---|---|
| `conn/queue.py` | 有界优先级队列：base64 解码后再分类（C-10）、老化防饥饿（C-11）、溢出落库不静默丢（C-04）、clear 排空（C-05） |
| `conn/session.py` | `LivenessPolicy`（C-02 判据反转）、`liveness_watchdog_loop`（执行体，依赖注入可测）、`TaskRegistry`（C-06/C-07/C-13/C-15）、`ConnectionGuard`（F-1 单连接）、`ManualVerificationGate`（C-01 的闸门，已就位但**尚未接线**）、`SessionMetrics`（验收门可断言） |
| `conn/router.py` | 入站消息分类与分发（纯函数 inspect/decide） |
| 应用接线 | `XianyuAutoAsync.message_stream_watchdog_loop` 改为薄适配器，只提供 `_liveness_probe` / `_watchdog_reconnect` / `_watchdog_should_stop` |

测试：**82 个**，Python 3.9 与 3.11 双环境全绿。

### 未完成 —— 下一轮按此执行

#### 1) C-01 接线（人工 VNC 等待移出连接主循环）

**现状**（`XianyuAutoAsync.py` 的 `_handle_captcha_verification` 内）：

```python
_vnc_wait_seconds = max(300, int(os.environ.get('XY_SLIDER_VNC_WAIT_SECONDS', '3600') or 3600))
_wait_deadline = _fail_ts + _vnc_wait_seconds
while time.time() < _wait_deadline:
    if is_vnc_client_connected() and (time.time() - _fail_ts) >= _min_quiet:
        _start_verification = True
        break
    await asyncio.sleep(5)
```

调用链：`main()` → `init()` → `refresh_token()`（**持 token_refresh_lock**）→ `_refresh_token_impl` → 本处。
而 `/reg` 在 `init()` 里**本处之后**才发送 —— 所以这最长 3600 秒里：
WS 已「建立成功」、但未注册、无心跳、不消费消息，账号实际离线，日志却只显示「重连中」。

**约束**：D6 明确「人工滑块必须保留」，所以**不能取消等待**，只能不阻塞。

**改法（三步，逐步可回退）**：

1. **第一步 · 只加可观测性与上限**（零语义变化，最安全）
   - 用 `self._manual_gate.open(reason, timeout=_vnc_wait_seconds)` 记录闸门状态
   - 把 `while` 的每轮 `await asyncio.sleep(5)` 换成 `await asyncio.sleep(min(5, gate.remaining()))`
   - 增加每 60 秒一次的 INFO 心跳日志（含剩余秒数与 VNC 是否接入），
     让运维一眼看出「账号在等人，不是在重连」
   - 验收：日志里能看到倒计时；行为与改前一致

2. **第二步 · 把等待与「保持连接可用」解耦**
   - `main()` 里给 `init()` 包一层 `asyncio.wait_for(self.init(ws), timeout=INIT_HARD_TIMEOUT)`
     （默认 120 秒，可由 `XY_INIT_HARD_TIMEOUT_SECONDS` 覆盖）
   - 超时后按既有 `InitAuthError` 路径走退避重试 —— 主循环回到可控节拍，
     不再被单次人机等待按住一小时
   - 人工等待本身移入独立任务（用 `self._manual_gate.wait()`），
     人在 VNC 里完成操作后由该任务推进验证
   - 验收：模拟「VNC 不接入」时，重连节拍应为 ~120 秒一轮而不是 3600 秒一轮

3. **第三步 · 收敛 `_min_quiet` 与重复触发**
   - 确认 `last_verification_feedback == 'manual_required_vnc_wait'` 期间不会重复发起验证请求

**验证手段**：搭假 WebSocket 服务端（见下），把 `refresh_token` 打桩成
「第一次返回 manual_required_vnc_wait」，观察重连节拍与日志。

#### 2) 假 WebSocket 服务端（连接层端到端验证）

目的：测试容器没有真实账号，`main()` / `init()` / `heartbeat_loop` 改完无法验证。

已探明的协议最小集：
- 客户端连上后发 `{"lwp": "/reg", "headers": {...}}`，`init()` **不等待响应**
- 紧接着发 `{"lwp": "/r/SyncStatus/ackDiff", ...}`，同样不等响应
- 之后客户端按 `HEARTBEAT_INTERVAL` 发心跳，服务端回 `{"code": 200}` 即可被
  `handle_heartbeat_response` 认作应答
- 业务消息用 `{"headers": {"mid": ...}, "body": {"syncPushPackage": {"data": [{"data": base64(JSON)}]}}}`

`refresh_token()` 会去 `passport.goofish.com` 取 token —— 假服务端方案里
需要把 `refresh_token` 打桩成直接给一个假 token，否则 `init()` 会走 `InitAuthError`。

**可验证的场景**：
- 正常连接 → 收到 `/reg` → 心跳应答 → 连接保持（`SessionMetrics.reconnects_self_inflicted == 0`）
- 服务端转入「只保留 TCP、不回心跳」→ 看门狗应在 `heartbeat_stale_timeout`（45 秒）后重连
- 服务端持续正常但无业务包 30 分钟 → **不应**发生任何重连（C-02 验收门）

#### 3) 其余 P3 项

- `main()` 主循环替换为 `conn/`（当前只换了看门狗）
- `heartbeat_loop` 迁入 `conn/` 并把 `heartbeat_task` 裸引用换成 `TaskRegistry`
- 消息路径接上 `conn/queue.py` 与 `conn/router.py`（替换内联的 `_enqueue_message`）
- C-05：重连时调用 `queue.clear()`，并让 worker 校验 `item.websocket` 是否仍是当前连接

### 当前关键数字

| 项 | 值 |
|---|---|
| .py 行数 | 87,210（基线 85,212 + 新增基础设施） |
| 测试 | 82 个，双环境全绿 |
| 提交 | `1b04b8a` → `22f2006` |


---

## 十、S1-P3 完成（2026-09-15）

### 交付

| 模块 | 内容 |
|---|---|
| `conn/queue.py` | `Priority` / `classify`（先 base64 解码）/ `decode_sync_payload` / `QueueItem.effective_priority`（老化）/ `BoundedMessageQueue`（溢出落库 + 排空） |
| `conn/session.py` | `LivenessPolicy` / `liveness_watchdog_loop` / `LivenessProbe` / `TaskRegistry` / `ConnectionGuard` / `ManualVerificationGate` / `SessionMetrics` |
| `conn/router.py` | `InboundKind` / `InboundMessage` / `inspect()` / `decide()` / `extract_*()` |
| `tests/fake_ws_server.py` | 可控假 goofish 服务端（responsive / silent / drop，统计连接数与心跳） |
| `tests/test_conn_*.py` | 95 个用例，其中 9 条是真实 XianyuLive × 假服务端的端到端 |

### 修掉的审计发现

| 编号 | 修复 | 端到端证据 |
|---|---|---|
| **C-01** | 鉴权前置到建连之前，消除"已建连但未 /reg、无心跳"的半开状态 | 等待期间 `server.connections == 0` |
| **C-02** | 看门狗判据反转：业务空闲不重连、心跳失联必重连 | 服务端转静默 → 判定 `HEARTBEAT_STALE` → 真的建立新连接 |
| **C-04** | 满队列落盘 `logs/queue_spill.jsonl`，入队失败退回传统模式 | — |
| **C-05** | 重连排空队列 + worker 校验 `item.websocket` 归属 | 塞入旧连接消息 → 重连后队列为空 |
| **C-06** | 心跳任务收敛到唯一入口 `ensure_heartbeat` | 暂停-恢复 3 轮后存活心跳任务数恒为 1，频率不翻倍 |
| **C-10** | 优先级分类先 base64 解码 | 订单→P1 / 聊天→P2 / 心跳→P0（旧实现全落 P3） |
| **C-11** | 老化机制 + 业务消息永不过期 | 冷清但健康时不重连；持续负载下最老的 P3 仍被服务 |

外加 **F-1**（`ConnectionGuard`：拿不到连接就抛异常，绝不悄悄新建）与
**C-13/C-15**（`TaskRegistry`：异常上报、整组替换不丢引用）的基础设施已就位但**尚未接线到应用**，
接线属于 P5/P6。

### 尚未接线（明确留给后续）

- `ConnectionGuard`：三个额外建连函数（`send_msg_once` / `send_delivery_steps_once` /
  `fetch_conversation_last_message`）仍自己 `websockets.connect`，应改为走主连接。**P4/P5**
- `TaskRegistry`：应用仍在用裸 `self.xxx_task` 字段。**P5**
- `ManualVerificationGate`：C-01 只做了"前置"，闸门本身未被使用。
  若要"等待期间仍保持连接可用"，需要 P5 把 `main()` 重构成状态机。

### 当前数字

| 项 | 值 |
|---|---|
| .py 行数 | 约 87,300（基线 85,212 + 连接层基础设施） |
| 测试 | 95 个（容器全绿；本机 86 + 9 skipped） |
| 提交 | `1b04b8a` → `b086e6b` |
| 下一阶段 | **S1-P4 域层**：delivery → orders → reply 逐域切换 |

---

## 十一、NAS 侧踩坑（2026-09-16 实测，P7 准备期）

> 这一段是"判据自己骗自己"的合集：**命令不存在 / 参数没生效**，都会被误读成"检查通过"。
> 规矩：每个新判据都要**反向验证一次**（喂一个"应当失败"的输入，确认它真的失败）。

| # | 坑 | 真相 | 正确姿势 |
|---|---|---|---|
| 1 | `ss -ltn \|\| echo 'ports free'` 报"端口空闲" | NAS 上**没有 `ss`/`netstat`**，命令不存在直接进了 `\|\|` 分支 | 用 `docker ps --format '{{.Ports}}'` 的**映射判据**（0 条 = 空闲） |
| 2 | 主机 `python3` 改库"成功" | NAS 上**没有 `python3`**（也没有 `sqlite3`） | 用镜像自带的 python3：`docker run --rm -i -v <dir>:/data --entrypoint python3 <image> -`（stdin 喂脚本） |
| 3 | `rsync -a --delete` 部署 | NAS 上**没有 `rsync`**；且实测会删掉 **15,655 个**生产文件（含 348MB `browser_data/` 指纹目录 —— 动它就是风控风险） | 改用 BusyBox `tar`：**加量覆盖**（只写不删）+ 白名单删除 |
| 4 | `tar --exclude=…` | BusyBox tar **不支持 `--exclude`**，只有 `-X 排除文件` | `tar -cf - -X /tmp/_ex.txt . \| tar -C <dst> -xf -`（含反向验证：不排除时会带上） |
| 5 | `comm` / `diff` 做集合差 | NAS 上**两者都没有**（`md5sum`/`cmp` 有） | `grep -vxF -f A B` |
| 6 | `rsh.ps1 -TimeoutSec 1800` 形同摆设 | 该参数**从未转发**给 `ssh_run.py`（后者写死 `timeout=120`）→ 超过 120 秒必 `PipeTimeout`（备份必踩） | **已修复**：转发为第 5 参数 + `$Cmd` 加引号；双向验证（3 秒截断 / 25 秒成功） |
| 7 | 远端命令里的 `$(...)`、`<`、双引号 | PowerShell→ssh 传输会**切分参数 / 吃掉双引号**（`argv[5]` 变成命令片段） | 只写单引号；计数用 `wc -l 文件`、`grep -c 模式 文件` 的文件参数形式，本机解析。<br>**heredoc 体里也绝对不能有双引号** —— 实测 `entrypoint: ["/bin/bash", …]` 这种 JSON 风格会让整条命令被切碎（`argv[5]` = `"hi]…`）。YAML 改用单引号 + 块列表；SQL 里的空串改用参数绑定 `?` |
| 8 | 依赖扫描用正则 `import x` | 把**文档字符串里的示例代码**也当成依赖 → 报出 258 个假包名 | 用 `ast` 解析（`tools/p7_deps_check.py`） |

**结论性提醒**：NAS 侧能用的是 `tar`(BusyBox) / `cp` / `find` / `grep` / `sed` / `awk` / `md5sum` / `cmp` /
`sort` / `wc` / `du` / `git` / `docker`（含 `docker compose` v5.3.0）；`rsync`/`python3`/`sqlite3`/`ss`/`comm`/`diff` 都**没有**。
