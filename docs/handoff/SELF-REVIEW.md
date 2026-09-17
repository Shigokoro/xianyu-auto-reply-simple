# 自审记录（对抗性复审）

> 🕓 **历史快照（写于 改造期间（末次更新 2026-09-16））**：
> 记录的是当时的真实状态，**不构成现状依据**。里面的容器名（xianyu-l4-test /
> xianyu-auto-reply-l4 / xianyu-auto-reply-fix）、旧路径（…\xianyu-l4、docs/ 平铺路径）、
> 已删除的编排文件与计数都已过期。现状请看 HANDOFF-L4-POST-P7.md 与 HANDOFF-PROMPT.md。

> 目的：每个修复都要能回答两个问题 —— ①「它真的成立吗？」②「它打破了什么？」
> 本文只记**结论与证据**，不记过程。

## 一、复审方法

| 手段 | 用在什么上 | 为什么必须这样 |
|---|---|---|
| 生产库/日志实证 | 状态机、发货链路、连接调度 | "看起来对"不算数；生产数据能直接推翻假设 |
| 决定性实验（假服务端 / 断言脚本） | 跨循环发送、心跳唯一入口 | 让"应该没问题"变成"观测到了" |
| `ast` 去 docstring 后再做源码契约断言 | 所有源码级测试 | 文档字符串里提到旧代码会造成**假通过**（踩过 3 次：C-08 / F10 / F9） |
| 反向提问"如果这个条件不成立会怎样" | 所有兜底分支 | 兜底分支才是事故现场（F6 就是这么找出来的） |

## 二、复审结论（按编号）

| 编号 | 复审方式 | 结论 |
|---|---|---|
| F-16 / F-2 / F-1 / F-3 | 生产日志 + 假服务端端到端 | 成立；F-3 有残留窗口（见第四节） |
| F1（unknown 落库） | 状态表 × 归一化器**全集比对** | 成立：`VALID_TRANSITIONS` 键集与 `_normalize_order_status` 输出集**完全一致**（差集为空） |
| F2（补偿刷新自我续期） | 闸门轨迹 | 成立：go/backoff/go/go/exhausted；`float(os.environ.get(K,"7") or 7)` 对 `"0"` 正确得 0.0 |
| F3 / F4 / F5 | 源码契约 + DB 集成 | 成立 |
| F6（pre_refund_status 全 NULL） | 反向提问 | **发现新问题**（见第三节 1） |
| F7（接口兜底接入自动链路） | 调用点清单比对 | 成立 |
| F8 / F9 / F10 | 生产实例 + 拒绝路径 | 成立 |
| C-01 / C-02 / C-04 / C-05 / C-06 / C-10 / C-11 | 假服务端 + 源码契约 | 成立；C-06 复审判定为**严格改进**（旧 `_reset_background_tasks` 只重置心跳引用） |
| C-03（取消后线程失控） | 反向提问 | **只修了一半**：`_run_sync_method_on_fresh_thread` 仍是裸 daemon 线程（无 timeout/join），见第五节 |
| C-07 / C-08（刷新并发） | 反向提问 + 跨实例构造 | **本轮修复**（见第三节 4） |

## 三、本轮新发现（4 项，全部已修）

### 1. F6 的环境变量能把未映射状态写进库（**自己引入的问题**）

`ORDER_REFUND_CANCEL_FALLBACK_STATUS` 是运维入口，旧写法直接信任它：
该值会经 ①「退款撤销」分支直写 `order_status`（回退路径**绕过**状态表校验），
或经 ②「进入退款中」分支写进 `pre_refund_status`（后续还原进 `order_status`）。
配成 `paid` 这类未映射值时，正是 F9 在外部同步路径上拦下的东西 —— 从这里旁路重新进库。

修复：新增 `_resolve_refund_fallback_status()` 在两处**使用点**收口，
白名单 `REFUND_FALLBACK_ALLOWED_STATUSES` 与 `db_manager.KNOWN_ORDER_STATUSES` 一致，
并有漂移锁定测试；非法值收敛到 `completed`，合法但不在常规转换表内的值只告警不拦（尊重运维意图）。

### 2. 冻结基线里有一条用例与内核行为**互相矛盾**（套件永远是红的）

`tests/test_slider_verification_guards.py::..._skips_foreign_host_lock` 把 `_is_process_alive` mock 成
`False`（PID 已死）却期望"拒绝清理"；而内核 `_try_cleanup_stale_chromium_singleton_lock` 的判定是：
主机名不同 **+ PID 存活** 才拒绝，PID 已不存在则按容器重建遗留的失效锁清理
（同文件的 `..._allows_dead_docker_container_rollover_lock` 正是覆盖这一支）。

内核属 D1 保护范围（不动），因此**按既定语义修正用例**：
原用例改成"跨主机 + PID 存活 → 拒绝"（守卫的真正不变量），并补一条"跨主机 + PID 已死 → 清理"。

> 注：该内核行为在"同一 profile 目录被两个容器同时挂载"时是不安全的（`os.kill` 在本 PID 命名空间判活）。
> 本部署不满足该前提（prod 与 test 各自挂载自己的目录），故维持内核原样，仅记录风险。

### 3. 22 个回归测试游离在 git 之外（`.gitignore` 的 `test_*.py`）

上游 `.gitignore` 有 `test_*.py` / `*_test.py`（意图是不提交测试）。
后果：S1 各阶段新增的 22 个测试文件（6,362 行里的绝大部分）**从未入库** ——
而"每个缺陷都有回归测试"正是本次交付物的一部分，换机器或误删即彻底丢失。

修复：`.gitignore` 增加取反规则 `!tests/test_*.py`（附理由），并把 22 个文件入库。
上游自带的 7 个测试文件行为不变。

### 4. C-07 / C-08：刷新任务 fire-and-forget + 实例级锁（**本轮修复**）

两处叠加才会出事：

```python
asyncio.create_task(self._execute_cookie_refresh(current_time))   # 引用丢失
elif self.cookie_refresh_lock.locked():                            # 只挡得住同一个实例
```

* `_cancel_background_tasks` 只收 `self.cookie_refresh_task`（那是**调度循环**），
  刷新子任务不在任何清单里 → 实例停止/替换时永远取消不到它；
* 实例被替换后新实例拿到的是**另一个锁对象**，两把锁互不相识 →
  同一账号同时两个浏览器在跑。平台把同账号并发会话当风险行为
  （F-1 已实证：`RGV587_ERROR::被挤爆啦`、踢主连接、Cookie 失效）。

修复（**全在编排层，内核零改动**）：

1. 类级 `_auto_refresh_inflight` + `threading.Lock`，按 `cookie_id` 做**跨实例**互斥；
2. token 用类级自增序号（`id(object())` 会被内存复用、`time.time()` 在 Windows 上只有约 15ms 粒度，
   两者都可能让"释放 + 重新申请"拿到同一个 token，从而被迟到的 `finally` 误清）；
   释放时校验 token，不匹配不释放；
3. TTL 240 秒兜底：持有者异常消失也不会把该账号的自动刷新永久锁死；
4. 刷新子任务存进 `self.cookie_refresh_exec_task` 并挂 done 回调（异常不再静默），
   纳入 `_cancel_background_tasks`；
5. 归还刷新权写在 `finally` 的**最前面**并自带 try：
   下面的 `ensure_heartbeat()` 也可能抛 `CancelledError`，写在后面就会被跳过。

## 四、已知残留（未修，如实记录）

| 项 | 现状 | 为什么不修 |
|---|---|---|
| F-3 残留窗口 | **已修（S3-②，2026-09-16）**：判据从"时间"改成"证据" —— 只有**从未被权威证据确认过**的 cid（升级前旧行、聊天记录兜底值）会在「发送未获落地回执」时被立刻作废（内存 + 持久化行），已确认过的保留（避免回执丢帧时删掉好 cid → 下次 `create_chat` 另建会话）。实测应用库里正好有 1 行这种旧数据（`default/222 → 9988`，写入于 2026-09-15 18:07）。 | 已修，见 `tests/test_domain_cid_trust.py`（新增 7 例） |
| C-03 另一半 | **已修（第 47 轮，用户明确授权改 kernel）**：`_run_sync_method_on_fresh_thread` 现在把每个 worker 登记进 `_SLIDER_WORKERS`（可观测）、支持 `XY_SLIDER_THREAD_TIMEOUT>0` 的**可选**超时（默认关闭，避免误杀人工滑块的正常等待）、取消/超时时标记 `orphaned` 并记 WARNING（含已运行秒数）、并新增 `wait_for_slider_workers()` 供关闭流程**有界等待**（已接进 `_cancel_background_tasks` 开头）。取消时还会显式 `result_future.cancel()`，不再泄漏 pending future。 | 已修，见 `tests/test_slider_worker_lifecycle.py`（9 例：5 源码契约 + 4 运行时） |
| 手动刷新 vs 自动刷新 | **已修（S3-①，2026-09-16）**：手动侧进入保护期前先抢"自动刷新在飞"那同一个名额（`try_acquire_auto_refresh`），抢不到就带 `reason=auto_refresh_inflight` 拒绝；保护期结束时归还名额。原判读「`is_manual_refresh_active` 只覆盖手动侧」只说对了一半 —— 自动侧其实早就在看手动侧，缺的是**反方向**。 | 已修，见 `tests/test_conn_cookie_refresh_mutex.py` 的 3 个新用例 |
| 行数目标 | 生产代码 79,202（基线 83,467，−5.1%） | 安全可删部分已见底（死代码池 ~2,009 行、37 张表全有引用），详见 `S1-STATUS.md` |

## 五、当前验证状态（第 40 轮）

| 项 | 值 |
|---|---|
| 容器用例 | **260 个全过**（0 失败 / 0 跳过），`docker exec -w /app xianyu-l4-test python3 -m unittest <28 模块>` |
| 本地用例 | 契约类可跑（无 `loguru` 的 7 个模块按设计跳过） |
| 语法 | 全仓 `.py` 0 错误 |
| CRLF | 0 |
| WebUI | 重启后登录页 + 仪表盘（v1.0.0）识图复核通过 |

```powershell
# 复现（容器）
& C:\Users\Shigokoro\dsh-work\rsh.ps1 -Cmd "docker exec -w /app xianyu-l4-test python3 -m unittest tests.test_conn_cookie_refresh_mutex tests.test_domain_refund_fallback tests.test_slider_verification_guards"
```
