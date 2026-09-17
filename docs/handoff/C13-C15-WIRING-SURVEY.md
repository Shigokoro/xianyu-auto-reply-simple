# C-13/C-15 TaskRegistry 接线勘察（第 1 步：找出所有后台任务创建点）

> 🕓 **历史快照（写于 2026-09-16）**：
> 记录的是当时的真实状态，**不构成现状依据**。里面的容器名（xianyu-l4-test /
> xianyu-auto-reply-l4 / xianyu-auto-reply-fix）、旧路径（…\xianyu-l4、docs/ 平铺路径）、
> 已删除的编排文件与计数都已过期。现状请看 HANDOFF-L4-POST-P7.md 与 HANDOFF-PROMPT.md。

生成：2026-09-16 · 只读 grep（syncio.create_task / ensure_future / loop.create_task）

| 文件 | 创建点 | 行号（前 6） |
|---|---|---|
| XianyuAutoAsync.py | 10 | 2671,3663,14046,14062,14413,15554 |
| reply_server.py | 9 | 1183,1187,1193,5751,5933,6396 |
| cookie_manager.py | 6 | 156,202,214,279,290,374 |
| utils\qr_login.py | 2 | 360,541 |
| conn\session.py | 1 | 165 |
| Start.py | 1 | 545 |
| utils\order_detail_fetcher.py | 1 | 679 |
| api_captcha_remote.py | 1 | 143 |

合计：**8** 个文件 / **31** 个创建点。

## 现状与下一步
- `conn/session.py:129` 已有 `TaskRegistry`（幂等 set/restart/cancel + done-callback 异常计数 + `on_task_error` 回调），`:44` 已导出；
  **全仓其它文件 0 引用** → 上面的创建点就是它的候选接线点。
- 下一步（一次一处、带回归）：
  1. 选**最独立**的一处（建议先选 `conn/` 或 `services/` 内的循环，避免先动 `XianyuAutoAsync` 主循环）；
  2. 用 `TaskRegistry.set(name, coro_factory)` 替换裸 `create_task`，保持"同名字任务幂等重启"；
  3. 回归：该模块相关用例 + 全量 382 例 + 四道门禁（尤其看"任务泄漏/重复任务"类断言）；
  4. 单独 commit，便于 revert。
- 注意：`XianyuAutoAsync` 里那几处涉及连接主循环与心跳，**最后再接**，且必须先确认 `_reset_background_tasks` 的现有语义不被 `TaskRegistry` 覆盖。
