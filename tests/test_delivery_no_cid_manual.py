# -*- coding: utf-8 -*-
"""#5「拿不到会话 ID ⇒ 进入等待态，超时才叫人工」守卫（2026-12-04 更新）。

背景（只读取证）：10-10 订单 5127844501045023046 的买家与该账号**从无会话** ⇒
`request_conversation_cid` 三级兜底全空（内存 / 持久化 / 聊天记录）⇒ `create_chat` 等回填
20 秒超时 ⇒ 旧代码只写一行 error 就 `return False`，于是被巡检每 15 分钟重投、连投 8+ 次，
买家什么都没收到、最后退货；**失败全程无人知晓**。
用户口径：「无会话 ID 时不自动建连，通知我、我手机发」。
F-1 单连接原则下不能额外建连 ⇒ 唯一正解就是叫人工来发。

本文件钉四件事：
  ① 该分支必须**进入等待态 + 返回 False**（不是静默失败，也不立即叫人工）；
  ② 等待态必须带订单上下文；超过 2 小时仍未恢复才由 `_note_delivery_waiting` 通知人工；
  ③ 信息从唯一调用方一路传进共用函数（`send_delivery_steps_once` 的 order_id/buyer_id 形参）；
  ④ 去重与标记复用 #11 同一套机制（`has_delivery_log_marker` 唯一 SQL），
     且 #5 的标记与 #11 的标记**互不满足**（两种情形话术不同）。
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
MARKER_SQL = "SELECT 1 FROM delivery_logs WHERE order_id = ? AND reason LIKE ? LIMIT 1"


class NoCidManualNoticeSourceTest(unittest.TestCase):
    """结构守卫（AST）。"""

    @classmethod
    def setUpClass(cls):
        cls.src = io.open(os.path.join(ROOT, "XianyuAutoAsync.py"), encoding="utf-8").read()
        cls.tree = ast.parse(cls.src)
        cls.db_src = io.open(os.path.join(ROOT, "db_manager.py"), encoding="utf-8").read()
        cls.db_tree = ast.parse(cls.db_src)

    def _fn(self, tree, name):
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
                return n
        return None

    def _no_cid_branch(self):
        fn = self._fn(self.tree, "send_delivery_steps_once")
        self.assertIsNotNone(fn, "缺少 send_delivery_steps_once（共用发送函数）")
        for n in ast.walk(fn):
            if isinstance(n, ast.If) and isinstance(n.test, ast.UnaryOp) \
                    and isinstance(n.test.op, ast.Not) and getattr(n.test.operand, "id", "") == "cid":
                return n
        return None

    # ① ------------------------------------------------------------------
    def test_no_cid_branch_enters_waiting_instead_of_immediate_manual_notice(self):
        branch = self._no_cid_branch()
        self.assertIsNotNone(branch, "找不到 `if not cid:` 分支（结构变了请同步本用例）")
        calls = [c for c in ast.walk(branch)
                 if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "_note_delivery_waiting"]
        self.assertTrue(calls, "拿不到会话 ID 时必须进入等待态，而不是静默失败或立即叫人工")
        kws = {k.arg for k in calls[0].keywords}
        for need in ("order_id", "toid", "item_id", "buyer_id"):
            self.assertIn(need, kws, "等待态必须带 %s，否则唤醒/人工通知没有上下文" % need)
        immediate = [c for c in ast.walk(branch)
                     if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "_notify_manual_delivery_required"]
        self.assertFalse(immediate, "无会话分支不应立即通知人工；等待超过 2 小时由 _note_delivery_waiting 兜底")
        has_warning = any(
            isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
            and c.func.attr == "warning" and getattr(c.func.value, "id", "") == "logger"
            for c in ast.walk(branch)
        )
        self.assertTrue(has_warning, "该分支必须留下明确的 WARNING 级等待记录")
        sets_waiting = [n for n in ast.walk(branch) if isinstance(n, ast.Assign)
                        and any(isinstance(t, ast.Attribute) and t.attr == "last_delivery_waiting" for t in n.targets)]
        self.assertTrue(sets_waiting, "该分支必须置 last_delivery_waiting=True，供上层识别等待态")
        returns_false = [r for r in ast.walk(branch)
                         if isinstance(r, ast.Return) and isinstance(r.value, ast.Constant)
                         and r.value.value is False]
        self.assertTrue(returns_false, "该分支必须仍然返回 False（单连接原则：不发就是不发）")

    # ② ------------------------------------------------------------------
    def test_waiting_helper_notifies_with_order_context_after_timeout(self):
        fn = self._fn(self.tree, "_note_delivery_waiting")
        self.assertIsNotNone(fn, "缺少 _note_delivery_waiting")
        calls = [c for c in ast.walk(fn)
                 if isinstance(c, ast.Call)
                 and getattr(c.func, "attr", "") == "_notify_manual_delivery_required"]
        self.assertTrue(calls, "等待超过 2 小时却没有人工通知出口 —— 又会变成「失败无人知晓」")
        kws = {k.arg for k in calls[0].keywords}
        self.assertIn("order_id", kws, "通知必须带 order_id —— 否则用户不知道哪一单要人工补发")
        self.assertIn("item_id", kws, "通知必须带 item_id")
        seg = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("_delivery_waiting_manual_notified", seg, "人工通知必须只发一次")
        self.assertIn("7200", seg, "等待超过 2 小时才转人工")

    # ③ ------------------------------------------------------------------
    def test_context_is_threaded_from_the_only_call_site(self):
        fn = self._fn(self.tree, "send_delivery_steps_once")
        args = [a.arg for a in fn.args.args] + [a.arg for a in fn.args.kwonlyargs]
        for need in ("order_id", "buyer_id"):
            self.assertIn(need, args, "send_delivery_steps_once 必须能接收 %s（否则通知里没有上下文）" % need)
        call_sites = [c for c in ast.walk(self.tree)
                      if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "send_delivery_steps_once"]
        self.assertTrue(call_sites, "找不到调用点（结构变了请同步本用例）")
        missing = [c.lineno for c in call_sites
                   if "order_id" not in {k.arg for k in c.keywords}]
        self.assertEqual(missing, [], "这些调用点没传 order_id（第 %s 行）：拿不到会话 ID 时通知里就没有单号" % missing)

    # ④ ------------------------------------------------------------------
    def test_marker_query_has_single_implementation(self):
        self.assertEqual(self.db_src.count(MARKER_SQL), 2,
                         "delivery_logs 的 reason 标记查询应恰好两处（F5 既有 + 新的通用查询），"
                         "现在 %d 处 —— 新增标记请走 has_delivery_log_marker，不要复制 SQL"
                         % self.db_src.count(MARKER_SQL))
        generic = self._fn(self.db_tree, "has_delivery_log_marker")
        self.assertIsNotNone(generic, "缺少通用标记查询 has_delivery_log_marker")
        for wrapper in ("has_delivery_retry_limit_notice", "has_delivery_no_cid_notice"):
            fn = self._fn(self.db_tree, wrapper)
            self.assertIsNotNone(fn, "缺少 %s" % wrapper)
            seg = ast.get_source_segment(self.db_src, fn) or ""
            self.assertNotIn("SELECT", seg, "%s 不许自己写 SQL —— 必须委托 has_delivery_log_marker" % wrapper)
            self.assertIn("has_delivery_log_marker", seg, "%s 必须委托 has_delivery_log_marker" % wrapper)
        # 两个标记常量必须不同值（否则 #5 会把 #11 的通知吞掉，反之亦然）
        consts = {}
        for n in ast.walk(self.db_tree):
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant):
                for t in n.targets:
                    if getattr(t, "id", "") in ("DELIVERY_RETRY_LIMIT_REASON_MARKER",
                                                "DELIVERY_NO_CID_MANUAL_REASON_MARKER"):
                        consts[t.id] = n.value.value
        self.assertEqual(len(consts), 2, "两个标记常量都应存在: %s" % consts)
        self.assertNotEqual(consts["DELIVERY_RETRY_LIMIT_REASON_MARKER"],
                            consts["DELIVERY_NO_CID_MANUAL_REASON_MARKER"],
                            "两个标记不能同值 —— 否则两种情形会互相吞掉通知")

    def test_shared_notice_checks_marker_before_sending(self):
        fn = self._fn(self.tree, "_notify_manual_delivery_required")
        seg = ast.get_source_segment(self.src, fn) or ""
        i_check = seg.find("has_delivery_log_marker")
        i_log = seg.find("_record_delivery_log(")
        i_notify = seg.find("_schedule_delivery_failed_notification")
        self.assertNotEqual(i_check, -1, "共用收口必须先查标记")
        self.assertLess(i_check, i_log, "查标记必须在写标记之前（否则永远查不到、每轮都播报）")
        self.assertLess(i_log, i_notify, "先落痕迹再通知：通知发出后若写盘失败会重复播报")


@unittest.skipUnless(HAS_DEPS, "需要容器环境（loguru）")
class NoCidManualNoticeDbTest(unittest.TestCase):
    """标记行为用例（自带临时库，不写应用库 ⇒ 无 TEST- 残留）。"""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="TEST-5-NOCID-")
        self.db_path = os.path.join(self.tmpdir, "nocid.db")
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

    def test_markers_are_distinct_and_persistent(self):
        from db_manager import DELIVERY_NO_CID_MANUAL_REASON_MARKER, DELIVERY_RETRY_LIMIT_REASON_MARKER
        mgr = self._open()
        oid = "TEST-5-ORDER-1"
        self.assertFalse(mgr.has_delivery_no_cid_notice(oid))

        mgr.create_delivery_log(user_id=1, cookie_id="TEST-5-CID", order_id=oid, item_id="TEST-5-ITEM",
                                status="skipped",
                                reason=DELIVERY_NO_CID_MANUAL_REASON_MARKER + " 无法获取会话ID",
                                channel="auto")
        self.assertTrue(mgr.has_delivery_no_cid_notice(oid))
        self.assertFalse(mgr.has_delivery_retry_limit_notice(oid),
                         "#5 的标记不该满足 #11 的查询（两种情形话术不同，各播报各的）")

        # 换个连接（模拟重启）仍认得出 ⇒「只播报一次」跨重启成立
        mgr2 = self._open()
        self.assertTrue(mgr2.has_delivery_no_cid_notice(oid))
        self.assertFalse(mgr2.has_delivery_no_cid_notice("TEST-5-ORDER-2"))

    def test_retry_limit_marker_does_not_satisfy_no_cid_query(self):
        from db_manager import DELIVERY_RETRY_LIMIT_REASON_MARKER
        mgr = self._open()
        oid = "TEST-5-ORDER-3"
        mgr.create_delivery_log(user_id=1, cookie_id="TEST-5-CID", order_id=oid, item_id="TEST-5-ITEM",
                                status="skipped", reason=DELIVERY_RETRY_LIMIT_REASON_MARKER + " 已达上限",
                                channel="auto")
        self.assertTrue(mgr.has_delivery_retry_limit_notice(oid))
        self.assertFalse(mgr.has_delivery_no_cid_notice(oid), "两个标记的语义必须互不混淆")

    def test_marker_query_needs_order_id(self):
        mgr = self._open()
        self.assertFalse(mgr.has_delivery_log_marker("", "ANY"))
        self.assertFalse(mgr.has_delivery_log_marker("TEST-5-ORDER-4", ""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
