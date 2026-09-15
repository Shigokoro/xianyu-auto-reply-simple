# C3 第五刀（`manual_deliver_order`）静态勘察 —— 动手前的证据

生成：2026-09-16 · 只读 AST 脚本产出（未改任何代码）

## 事实
- 函数：`reply_server.py` 的 `manual_deliver_order`
- **行范围 13389–13976，共 588 行**（此前文档写"约 627 行"，以本表为准）
- 结构：docstring（13390–13396）+ **一个 `try:` 块独占 580 行**（13397–13976）
  → 也就是说"抽纯函数"没有天然分层，必须先把 try 内的**顺序段落**切出来
- 它调用的内部/服务函数（抽取与对拍的天然接缝，共 16 个）：
  `_auto_delivery` · `_build_delivery_send_groups` · `_build_delivery_steps` ·
  `_finalize_delivery_after_send` · `_format_blacklist_block_message` ·
  `_get_pending_delivery_finalization_meta` · `_is_platform_confirm_failure_error` ·
  `_mark_card_send_confirmed` · `_mark_data_reservation_sent_if_needed` ·
  `_mark_delivery_pending_platform_confirm` · `_persist_delivery_finalization_state` ·
  `_release_data_reservation_if_needed` · `_send_delivery_steps` ·
  `_summarize_delivery_progress` · `_sync_order_delivery_progress` ·
  `format_delivery_reason`

## 建议的推进顺序（每步都要过四道门禁 + 双跑对拍）
1. **先定格行为**：给 `manual_deliver_order` 建"输入 → 关键副作用序列"的快照（用现有 382 例里的发货相关用例 + 一条真实链路 replay），作为后续"老新双跑对拍"的对照基准。
2. **按 try 内的顺序段落切**：候选段落 = 前置校验/黑名单 → 规则与卡券解析 → 发货单元构建（`_build_delivery_send_groups`/`_build_delivery_steps`）→ 发送（`_send_delivery_steps`）→ 打标记与结算（`_mark_card_send_confirmed`/`_finalize_delivery_after_send`）→ 失败分支与日志（`format_delivery_reason`）。
3. **只在"纯函数"边界抽**：不碰 db / 网络 / 全局状态 的判定与文案组装优先（这也正是 `services/delivery_*` 已有的四块）。
4. 每次抽完：老函数保留原路径，新函数以"同输入同输出"断言双跑；确认一致后再切换调用。
5. 全程单独 commit，便于 revert。

## 风险提示（不变）
这是**发货主链路**：任何行为漂移都会导致"订单卡死/重复发卡"。所以宁可慢：先对拍，再切换。

## 附：对拍基准的现成资产（既有用例盘点，2026-09-16 补）
以下 tests 文件已直接断言发货主链路的关键函数/副作用，是第 1 步"定格行为"的现成标尺
（按命中处数排序）：
- 	ests/test_domain_delivery.py：8 处命中（发货链路函数/标记/结算）
- 	ests/test_domain_single_connection.py：1 处命中（发货链路函数/标记/结算）
- 	ests/test_domain_cid_trust.py：1 处命中（发货链路函数/标记/结算）

用法建议：第 1 步先**只跑这些文件**（在隔离容器 `xianyu-l4-test` 里，`DB_PATH=/tmp/...` 副本），
把结果作为"行为基准"存档；之后每抽一段纯函数，都拿同一批用例 + 一条真实链路 replay 做双跑对拍。
## 行为基准存档（第 1 步，2026-09-16 05:29 · 隔离容器 xianyu-l4-test · DB=/tmp/l4-baseline.db）
命令：
```
docker exec -w /app -e DB_PATH=/tmp/l4-baseline.db xianyu-l4-test python3 -m unittest \
  tests.test_domain_delivery tests.test_domain_single_connection tests.test_domain_cid_trust
```
输出（尾部）：
```
2026-09-16 05:29:11.480 | INFO     | db_manager:_log_sql:2244 - 🗄️ SQL EXECUTE: DELETE FROM conversation_cid_cache WHERE cookie_id = ? AND peer_uid = ? | 参数: ['TEST-F3-COOKIE', 'TEST-F3-PEER']
..........
----------------------------------------------------------------------
Ran 25 tests in 5.426s

OK

---EXIT:0---
```
用途：这是 C3 第五刀"老新双跑对拍"的**基准线**。此后每抽出一段纯函数，都必须用同一批用例 + 同一条真实链路 replay 复跑，
结果与该基准逐项一致才允许切换调用；任何差异一律视为行为漂移，先停下查清。