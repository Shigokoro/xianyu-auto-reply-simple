# -*- coding: utf-8 -*-
"""无效订单不得驱动无限补确认；正常订单不得因详情解析失败被丢弃（2026-12-01 回归）。

历史：2026-11-28 为修「无效订单 3316591779044163496 删了又出现 / 无限补确认」，
曾以「详情页未解析为 pending_ship」为由跳过补录与自动发货。生产后果（2026-11-30）：
详情文案「买家拍下了宝贝，并且已经付款」未被归一化 ⇒ 状态 unknown ⇒ 正常订单
3317042569010006988 / 3316596423008022388 既无补录也无法发货。

现在的判据：
  * 详情页状态文案必须归一化（「买家拍下了宝贝」= 已付款待发货）；
  * 详情解析失败 ≠ 订单无效，列表 pending_ship 仍可补录/驱动发货；
  * 「删除持久化」（dismissed_orders）与「平台明确说不存在」（B01）继续兜底。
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

    def test_buyer_paid_status_text_maps_to_pending_ship(self):
        """生产实证（2026-11-30）：详情 orderStatusName=「买家拍下了宝贝，并且已经付款」
        必须归一为 pending_ship，否则正常订单会被写成 unknown。

        本机精简 Python 没有 aiohttp，无法 import utils.order_history_sync；
        因此先用 AST 断言关键字表（任何环境都能跑），能 import 时再补行为断言。
        """
        with io.open(os.path.join(ROOT, "utils", "order_history_sync.py"), encoding="utf-8") as fh:
            sync_src = fh.read()
        tree = ast.parse(sync_src)
        keywords = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "ORDER_STATUS_NAME_KEYWORDS":
                        keywords = ast.literal_eval(node.value)
        self.assertIsNotNone(keywords, "缺少 ORDER_STATUS_NAME_KEYWORDS")
        pending = dict(keywords).get("pending_ship", ())
        for text in ("买家拍下了宝贝，并且已经付款", "买家已付款", "买家拍下了宝贝"):
            self.assertTrue(
                any(k in text for k in pending),
                "已付款待发货文案必须能归一为 pending_ship: " + text,
            )
        try:
            from utils.order_history_sync import normalize_platform_status_name
        except ImportError:
            return
        for text in ("买家拍下了宝贝，并且已经付款", "买家已付款", "买家拍下了宝贝"):
            self.assertEqual(normalize_platform_status_name(text), "pending_ship")
        self.assertIsNone(normalize_platform_status_name("平台未知新文案XYZ"))

    def test_list_fallback_accepts_pending_ship(self):
        """详情解析失败时，平台订单列表的 pending_ship 必须能写库。
        2026-11-28 的「不据此写库」守卫是正常订单收不到的直接原因之一。"""
        fn = self._fn("_platform_status_fallback")
        self.assertIsNotNone(fn, "缺少 _platform_status_fallback")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertNotIn("不据此写库", body)
        self.assertIn("update_order_status", body)

    def test_watchdog_backfills_pending_ship_without_detail_gate(self):
        """巡检必须保留补录路径，且不得再以 detail_verified 门控补录/发货。"""
        fn = self._fn("_recover_recent_missing_orders")
        self.assertIsNotNone(fn, "缺少 _recover_recent_missing_orders")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertNotIn("detail_verified_pending", body,
                         "详情解析失败不得再作为补录/发货门槛")
        self.assertNotIn("近期订单巡检跳过补录", body)
        self.assertNotIn("跳过自动发货: 详情未解析", body)
        self.assertIn("_save_recent_order_candidate", body)
        delivered = []
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, "attr", "") != "_auto_deliver_recovered_pending_order":
                continue
            delivered.append({k.arg: ast.unparse(k.value) for k in node.keywords if k.arg})
        self.assertTrue(delivered, "巡检里必须仍能触发自动发货")
        self.assertFalse(any("detail_verified" in kw for kw in delivered),
                         "自动发货调用不得再要求 detail_verified")

    def test_watchdog_prefers_known_detail_status_over_list(self):
        """详情已明确 shipped/completed 时不得按列表 pending_ship 补录/覆盖。

        2026-12-01 恢复「列表 pending_ship 即补录」后出现的新边界：
        详情页已解析为 shipped，列表仍是 pending_ship；若按列表补录，
        会把已发货订单写成待发货并再次触发自动发货（重复发货）。
        判据：详情给出已知状态时以详情为准；只有详情 unknown/None 才回退列表。
        """
        fn = self._fn("_recover_recent_missing_orders")
        self.assertIsNotNone(fn, "缺少 _recover_recent_missing_orders")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("candidate_to_save", body,
                      "新单补录必须能按详情状态改写待保存状态")
        self.assertIn("detail_status in self._DELIVERY_STATUS_NO_SEND", body,
                      "详情为已发货/已完成/已取消时必须优先于列表 pending_ship")
        self.assertIn("candidate_to_save['order_status'] = detail_status", body)
        self.assertIn("detail_status_trusted", body,
                      "已存在订单的合并也必须区分详情是否可信")
        self.assertIn(
            "effective_incoming = detail_status if detail_status_trusted else incoming_status",
            body,
        )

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

    def test_auto_deliver_has_no_detail_verified_gate(self):
        fn = self._fn("_auto_deliver_recovered_pending_order")
        self.assertIsNotNone(fn, "缺少 _auto_deliver_recovered_pending_order")
        args = [a.arg for a in fn.args.args] + [a.arg for a in fn.args.kwonlyargs]
        self.assertNotIn("detail_verified", args,
                         "详情解析失败不能阻止列表 pending_ship 驱动发货")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertNotIn("detail_verified", body)


if __name__ == "__main__":
    unittest.main()
