# -*- coding: utf-8 -*-
"""#11 发货失败「有限重试」守卫 + 判据行为用例（2026-10-12，用户批准）。

背景（只读取证，2026-10-12）：
  订单 5127844501045023046 在 10-10 被 `recent_order_watchdog` 每 ~15 分钟重投一次、
  连投 8+ 次（delivery_logs 逐条留痕，21:41→23:30），买家什么都没收到 ⇒ 退货；
  旧行为**没有任何"试过几次就停"的机制**，失败后既无人知晓又无限重试。

本文件钉四件事（每件都对应一种会被"改回去"的失败形态）：
  ① 判据必须在**共用门** `_delivery_allowed_or_skip` 内、且在「需发货」分支里 ——
     放到某条调用方只会覆盖 1/3（上一轮漏掉实时主路的同一种错）；
  ② 读取失败必须**放行**（fail-open），不许因判定失败而漏发；
  ③ 到上限只**播报一次**：痕迹走 delivery_logs.reason 标记（复用 F5 约定），
     通知复用既有 `send_delivery_failure_notification`，不得另造第二套；
  ④ 计数语义 = 「**近 N 小时**内 status='failed' 的尝试次数」，不是全量历史。
"""
import ast
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

HAS_DEPS = importlib.util.find_spec("loguru") is not None


def _read(rel):
    return io.open(os.path.join(ROOT, rel), encoding="utf-8").read()


class RetryBudgetSourceTest(unittest.TestCase):
    """结构守卫（AST，不依赖运行时）。"""

    @classmethod
    def setUpClass(cls):
        cls.src = _read("XianyuAutoAsync.py")
        cls.tree = ast.parse(cls.src)
        cls.db_src = _read("db_manager.py")
        cls.db_tree = ast.parse(cls.db_src)

    def _fn(self, tree, name):
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
                return n
        return None

    # ① ------------------------------------------------------------------
    def test_gate_is_inside_shared_entry_and_send_branch(self):
        fn = self._fn(self.tree, "_delivery_allowed_or_skip")
        self.assertIsNotNone(fn, "缺少共用门 _delivery_allowed_or_skip")
        branch = None
        for n in ast.walk(fn):
            if isinstance(n, ast.If) and getattr(n.test, "id", "") == "_need_send":
                branch = n
                break
        self.assertIsNotNone(branch, "共用门里已找不到 `if _need_send:` 分支（结构变了请同步本用例）")
        calls = [c for c in ast.walk(branch)
                 if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "_delivery_retry_budget_exhausted"]
        self.assertTrue(calls, "重试预算判定不在「需发货」分支里 —— 会拦住本来就不发的单，或根本没生效")
        last_call_line = max(c.lineno for c in calls)
        returns_true = [r for r in ast.walk(branch)
                        if isinstance(r, ast.Return) and isinstance(r.value, ast.Constant)
                        and r.value.value is True]
        self.assertTrue(returns_true, "该分支里没有 return True（放行）—— 结构变了请同步本用例")
        self.assertTrue(min(r.lineno for r in returns_true) > last_call_line,
                        "放行发生在预算判定之前 —— 等于没判")
        # 全模块只允许一处调用（避免有人又在某条发送路径里单独判一遍）
        call_sites = [c.lineno for c in ast.walk(self.tree)
                      if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "_delivery_retry_budget_exhausted"]
        self.assertEqual(len(call_sites), 1,
                         "预算判定应只在共用门里出现一处，实际 %d 处: %s" % (len(call_sites), call_sites))

    # ② ------------------------------------------------------------------
    def test_read_failure_is_fail_open(self):
        fn = self._fn(self.tree, "_delivery_retry_budget_exhausted")
        self.assertIsNotNone(fn, "缺少 _delivery_retry_budget_exhausted")
        checked = 0
        for node in ast.walk(fn):
            if not isinstance(node, ast.Try):
                continue
            calls = [c for c in ast.walk(node)
                     if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "count_recent_delivery_failures"]
            if not calls:
                continue
            checked += 1
            handler_returns_false = any(
                isinstance(r, ast.Return) and isinstance(r.value, ast.Constant) and r.value.value is False
                for h in node.handlers for r in ast.walk(h)
            )
            self.assertTrue(handler_returns_false,
                            "统计失败次数抛异常时没有 return False —— 会因判定失败而漏发")
        self.assertEqual(checked, 1, "未找到（或找到多处）统计失败次数的 try 块")

    # ③ ------------------------------------------------------------------
    def test_notice_is_once_and_reuses_existing_function(self):
        budget = self._fn(self.tree, "_delivery_retry_budget_exhausted")
        seg = ast.get_source_segment(self.src, budget) or ""
        self.assertIn("_notify_manual_delivery_required", seg,
                      "#11 必须走共用的通知收口（与 #5 同一份实现，别各写一遍）")
        self.assertIn("DELIVERY_RETRY_LIMIT_REASON_MARKER", seg,
                      "必须带上 #11 自己的标记（与 #5 的无会话标记区分开）")
        shared = self._fn(self.tree, "_notify_manual_delivery_required")
        self.assertIsNotNone(shared, "缺少共用的通知收口 _notify_manual_delivery_required")
        sseg = ast.get_source_segment(self.src, shared) or ""
        self.assertIn("has_delivery_log_marker", sseg,
                      "必须用持久化标记去重（重启后仍只通知一次）")
        self.assertIn("status='skipped'", sseg,
                      "标记行必须写 status='skipped'（写 failed 会被 #11 的失败计数算进去）")
        self.assertIn("_schedule_delivery_failed_notification", sseg,
                      "必须复用既有通知入口（上一轮的教训：本仓早有该函数，别再另造一个）")
        # 「标记 + 只播报一次」只允许一处实现
        impls = [n.name for n in ast.walk(self.tree)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        self.assertEqual(impls.count("_notify_manual_delivery_required"), 1,
                         "通知收口出现重复实现")
        # 发货失败通知的**实现**只允许一个（防"另造一套"重演）
        dup = [n.name for n in ast.walk(self.tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and n.name.endswith("delivery_failure_notification")]
        self.assertEqual(dup, ["send_delivery_failure_notification"],
                         "发货失败通知出现重复实现: %s" % dup)
        # 标记常量在 db_manager 里只定义一次
        marks = [t.id for n in ast.walk(self.db_tree) if isinstance(n, ast.Assign)
                 for t in n.targets if getattr(t, "id", "") == "DELIVERY_RETRY_LIMIT_REASON_MARKER"]
        self.assertEqual(len(marks), 1, "DELIVERY_RETRY_LIMIT_REASON_MARKER 定义次数应为 1，实际 %d" % len(marks))

    def test_knobs_are_env_tunable(self):
        # ★ 必须锚定**发货那一个** __init__：本文件有多个类，ast.walk 取到的第一个 __init__
        #   不是 XianyuLive 的 —— 第一版就是这么误报失败的（工作区 AGENTS §2「断言必须锚定目标对象」）。
        seg = None
        for n in ast.walk(self.tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "__init__":
                cand = ast.get_source_segment(self.src, n) or ""
                if "self.delivery_cooldown" in cand:
                    seg = cand
                    break
        self.assertIsNotNone(seg, "未找到带发货防重字段的 __init__（结构变了请同步本用例）")
        self.assertIn("XY_DELIVERY_RETRY_MAX_ATTEMPTS", seg, "上限必须可调（env）")
        self.assertIn("XY_DELIVERY_RETRY_WINDOW_HOURS", seg, "窗口必须可调（env）")
        self.assertIn("self.delivery_retry_max_attempts", seg, "缺 self.delivery_retry_max_attempts")
        self.assertIn("self.delivery_retry_window_hours", seg, "缺 self.delivery_retry_window_hours")

    # ④ ------------------------------------------------------------------
    def test_count_semantics_is_failed_within_window(self):
        fn = self._fn(self.db_tree, "count_recent_delivery_failures")
        self.assertIsNotNone(fn, "缺少 count_recent_delivery_failures")
        seg = ast.get_source_segment(self.db_src, fn) or ""
        self.assertIn("status = ?", seg, "计数必须只算失败尝试")
        self.assertIn("datetime(created_at)", seg, "计数必须限定时间窗口，不能用全量历史")
        self.assertIn("'failed'", seg, "status 取值必须是 'failed'")

    def test_marker_row_does_not_inflate_failure_count(self):
        """标记行必须以 status='skipped' 落库 —— 否则它自己会被算成一次失败，越滚越大。"""
        fn = self._fn(self.tree, "_notify_manual_delivery_required")
        self.assertIsNotNone(fn, "缺少共用的通知收口")
        seg = ast.get_source_segment(self.src, fn) or ""
        idx = seg.find("_record_delivery_log(")
        self.assertNotEqual(idx, -1, "到上限时应留一条持久化痕迹")
        tail = seg[idx:idx + 600]
        self.assertIn("status='skipped'", tail,
                      "标记行必须写 status='skipped'（写 failed 会把自己算进失败次数）")


@unittest.skipUnless(HAS_DEPS, "需要容器环境（loguru）")
class RetryBudgetDbTest(unittest.TestCase):
    """判据行为用例（自带临时库，不写应用库，因此不产生 TEST- 残留）。"""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="TEST-11-RETRY-")
        self.db_path = os.path.join(self.tmpdir, "retry.db")
        self._managers = []

    def tearDown(self):
        for mgr in self._managers:
            try:
                mgr.conn.close()
            except Exception:
                pass
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _open(self):
        from db_manager import DBManager
        mgr = DBManager(db_path=self.db_path)
        self._managers.append(mgr)
        return mgr

    def _log(self, mgr, order_id, status, reason=None, hours_ago=None):
        rid = mgr.create_delivery_log(
            user_id=1, cookie_id="TEST-11-CID", order_id=order_id,
            item_id="TEST-11-ITEM", buyer_id="TEST-11-BUYER",
            status=status, reason=reason, channel="auto",
        )
        if hours_ago:
            mgr.conn.execute(
                "UPDATE delivery_logs SET created_at = datetime('now', ?) WHERE id = ?",
                ("-%d hours" % hours_ago, rid),
            )
            mgr.conn.commit()
        return rid

    def test_counts_only_failed_within_window(self):
        mgr = self._open()
        oid = "TEST-11-ORDER-1"
        for _ in range(3):
            self._log(mgr, oid, "failed")
        self._log(mgr, oid, "success")
        self._log(mgr, oid, "skipped")
        self._log(mgr, oid, "failed", hours_ago=30)          # 窗口外
        self._log(mgr, "TEST-11-ORDER-2", "failed")           # 别的单

        self.assertEqual(mgr.count_recent_delivery_failures(oid, within_hours=24), 3)
        self.assertEqual(mgr.count_recent_delivery_failures(oid, within_hours=48), 4)
        self.assertEqual(mgr.count_recent_delivery_failures("TEST-11-NOPE", within_hours=24), 0)

    def test_notice_marker_is_persistent_dedup(self):
        from db_manager import DELIVERY_RETRY_LIMIT_REASON_MARKER
        mgr = self._open()
        oid = "TEST-11-ORDER-3"
        self.assertFalse(mgr.has_delivery_retry_limit_notice(oid), "未播报过却报了已播报")
        self._log(mgr, oid, "skipped", reason=DELIVERY_RETRY_LIMIT_REASON_MARKER + " 已达自动重试上限: 请人工补发")
        self.assertTrue(mgr.has_delivery_retry_limit_notice(oid))
        # 换一个连接（模拟重启）仍然认得出 —— 这正是"只通知一次"能跨重启成立的原因
        mgr2 = self._open()
        self.assertTrue(mgr2.has_delivery_retry_limit_notice(oid))
        self.assertFalse(mgr2.has_delivery_retry_limit_notice("TEST-11-ORDER-4"))

    def test_marker_row_and_failed_rows_are_distinguishable(self):
        """标记行（skipped）不得被计入失败次数 —— 否则每轮 +1，上限判定会自我强化。"""
        from db_manager import DELIVERY_RETRY_LIMIT_REASON_MARKER
        mgr = self._open()
        oid = "TEST-11-ORDER-5"
        self._log(mgr, oid, "failed")
        self._log(mgr, oid, "skipped", reason=DELIVERY_RETRY_LIMIT_REASON_MARKER)
        self.assertEqual(mgr.count_recent_delivery_failures(oid, within_hours=24), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
