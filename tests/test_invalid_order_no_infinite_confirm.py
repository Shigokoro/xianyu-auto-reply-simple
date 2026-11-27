# -*- coding: utf-8 -*-
"""无效订单不得驱动自动发货 / 不得无限补确认（2026-11-28）。

生产实证（订单 3316591779044163496）：历史订单列表始终报 pending_ship，
详情页连续 4 次解析失败，平台确认接口每轮返回「B01::物流订单不存在」；
旧代码把列表状态当待发货、把 B01 当可重试 ⇒ 删除后 15 分钟被巡检插回，
并每 30 分钟重试一次补确认 + 推送一次失败通知。
"""
import ast
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class InvalidOrderNoInfiniteConfirmTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with io.open(os.path.join(ROOT, "XianyuAutoAsync.py"), encoding="utf-8") as fh:
            cls.src = fh.read()
        cls.tree = ast.parse(cls.src)

    def _fn(self, name):
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                return node
        return None

    def test_b01_logistics_order_missing_is_non_retryable(self):
        fn = self._fn("_is_non_retryable_platform_confirm_error")
        self.assertIsNotNone(fn, "缺少 _is_non_retryable_platform_confirm_error")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("NON_RETRYABLE_CONFIRM_MARKERS", body,
                      "分类器必须复用唯一真源，不得另写一份标记清单")

    def test_secure_confirm_stops_on_terminal_error(self):
        """B01 必须在 secure_confirm 内即判终态：否则重试 4 次后只剩「重试次数过多」，
        调用方拿不到真实原因（生产 2026-11-28 02:12 实证）。"""
        with io.open(os.path.join(ROOT, "secure_confirm_decrypted.py"), encoding="utf-8") as fh:
            sc_src = fh.read()
        tree = ast.parse(sc_src)
        markers = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "NON_RETRYABLE_CONFIRM_MARKERS":
                        markers = [ast.literal_eval(e) for e in node.value.elts
                                   if isinstance(e, ast.Constant)]
        self.assertIsNotNone(markers, "缺少模块级 NON_RETRYABLE_CONFIRM_MARKERS")
        self.assertIn("B01::物流订单不存在", markers)
        self.assertIn("物流订单不存在", markers)
        fn = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "auto_confirm":
                fn = node
                break
        self.assertIsNotNone(fn)
        body = ast.get_source_segment(sc_src, fn) or ""
        self.assertIn("NON_RETRYABLE_CONFIRM_MARKERS", body,
                      "auto_confirm 必须在重试前就识别终态错误")

    def test_list_fallback_refuses_pending_ship(self):
        fn = self._fn("_platform_status_fallback")
        self.assertIsNotNone(fn, "缺少 _platform_status_fallback")
        guarded = False
        for node in ast.walk(fn):
            if not isinstance(node, ast.If):
                continue
            test_src = ast.unparse(node.test)
            if "platform_status" in test_src and "pending_ship" in test_src:
                if any(isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Constant)
                       and stmt.value.value is None for stmt in node.body):
                    guarded = True
                    break
        self.assertTrue(guarded, "列表兜底必须在写库前拒绝 pending_ship")

    def test_watchdog_requires_detail_verified_pending(self):
        fn = self._fn("_recover_recent_missing_orders")
        self.assertIsNotNone(fn, "缺少 _recover_recent_missing_orders")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("detail_verified_pending", body)
        delivered = []
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, 'attr', '') != '_auto_deliver_recovered_pending_order':
                continue
            delivered.append({k.arg: ast.unparse(k.value) for k in node.keywords if k.arg})
        self.assertTrue(delivered, "巡检里必须仍能触发自动发货")
        self.assertTrue(any(kw.get('detail_verified') == 'True' for kw in delivered))

    def test_watchdog_skips_insert_when_detail_unverified(self):
        """详情未确认时必须跳过补录：否则用户删掉后 15 分钟内又被巡检插回。"""
        fn = self._fn("_recover_recent_missing_orders")
        self.assertIsNotNone(fn)
        skip_line = None
        for node in ast.walk(fn):
            if not isinstance(node, ast.If):
                continue
            test_src = ast.unparse(node.test)
            if "should_refresh_detail" in test_src and "detail_verified_pending" in test_src:
                if any(isinstance(stmt, ast.Continue) for stmt in node.body):
                    skip_line = node.lineno
        self.assertIsNotNone(skip_line, "详情未验证时必须 continue（跳过补录），不得落库")
        save_lines = [n.lineno for n in ast.walk(fn)
                      if isinstance(n, ast.Call)
                      and getattr(n.func, 'attr', '') == '_save_recent_order_candidate']
        self.assertTrue(save_lines, "巡检里仍应保留正常补录路径")
        self.assertLess(skip_line, min(save_lines), "跳过分支必须先于写库调用")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("近期订单巡检跳过补录", body)

    def test_user_delete_is_durable_against_watchdog_backfill(self):
        """删除必须持久：用户删掉的单不得被巡检补录（否则「删了又出现」）。"""
        with io.open(os.path.join(ROOT, "db_manager.py"), encoding="utf-8") as fh:
            db_src = fh.read()
        self.assertIn("CREATE TABLE IF NOT EXISTS dismissed_orders", db_src)
        tree = ast.parse(db_src)
        delete_fn = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "delete_order":
                delete_fn = node
                break
        self.assertIsNotNone(delete_fn)
        delete_body = ast.get_source_segment(db_src, delete_fn) or ""
        self.assertIn("dismissed_orders", delete_body,
                      "删除订单必须登记忽略，否则巡检 15 分钟内把它补录回来")
        for helper in ("get_dismissed_order_ids", "is_order_dismissed", "undismiss_order"):
            self.assertIn("def " + helper, db_src)
        fn = self._fn("_recover_recent_missing_orders")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("get_dismissed_order_ids", body)
        self.assertIn("if order_id in dismissed_order_ids:", body)
        saver = self._fn("_save_recent_order_candidate")
        saver_body = ast.get_source_segment(self.src, saver) or ""
        self.assertIn("is_order_dismissed", saver_body)

    def test_auto_deliver_rejects_unverified_detail(self):
        fn = self._fn("_auto_deliver_recovered_pending_order")
        self.assertIsNotNone(fn, "缺少 _auto_deliver_recovered_pending_order")
        args = [a.arg for a in fn.args.args] + [a.arg for a in fn.args.kwonlyargs]
        self.assertIn("detail_verified", args)
        guarded = False
        for node in ast.walk(fn):
            if not isinstance(node, ast.If):
                continue
            test_src = ast.unparse(node.test)
            if "detail_verified" in test_src and "not" in test_src:
                if any(isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Constant)
                       and stmt.value.value is False for stmt in node.body):
                    guarded = True
                    break
        self.assertTrue(guarded)


if __name__ == "__main__":
    unittest.main()