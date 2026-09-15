"""方案 C3：services/delivery_preflight.py 的纯函数回归测试。

这一批的价值就在这里：手动发货路由（627 行）的前置判定原本埋在 async + 数据库
+ 实例调用之间，**一个分支都测不了**；抽成纯函数后，每个拒绝分支都能用几行钉死。

★ 本文件不依赖 fastapi/loguru/db —— 本地就能跑。
★ 拒绝文案逐字面断言：这些文案会直接显示给用户，改错就是用户可见的回归。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import delivery_preflight as pf       # noqa: E402


class TestPreflightGuards(unittest.TestCase):

    def test_order_basic_guard(self):
        r = pf.order_basic_guard(None)
        self.assertEqual(r, {"success": False, "delivered": False, "message": "订单不存在"})
        r = pf.order_basic_guard({"cookie_id": ""})
        self.assertEqual(r["message"], "订单缺少账号信息")
        self.assertIsNone(pf.order_basic_guard({"cookie_id": "c1"}))

    def test_cookie_owner_guard(self):
        # 缺失与不属于同一文案（与原代码一致）
        for info in (None, {}, {"user_id": 7}):
            r = pf.cookie_owner_guard(info, 42)
            self.assertEqual(r["message"], "无权操作此订单")
        self.assertIsNone(pf.cookie_owner_guard({"user_id": 42}, 42))

    def test_instance_guard(self):
        r = pf.instance_guard("acc-1", None)
        self.assertEqual(r["message"], "账号 acc-1 未运行，请先启动账号")
        self.assertIsNone(pf.instance_guard("acc-1", object()))

    def test_order_target_guard(self):
        r = pf.order_target_guard({"item_id": "", "buyer_id": "b"})
        self.assertEqual(r["message"], "订单缺少商品信息")
        r = pf.order_target_guard({"item_id": "i", "buyer_id": ""})
        self.assertEqual(r["message"], "订单缺少买家信息，无法发送消息")
        self.assertIsNone(pf.order_target_guard({"item_id": "i", "buyer_id": "b"}))

    def test_every_rejection_has_the_same_envelope(self):
        """所有拒绝响应必须是同一个信封 —— 前端按 success/delivered 判断。"""
        rejections = [
            pf.order_basic_guard(None),
            pf.order_basic_guard({"cookie_id": ""}),
            pf.cookie_owner_guard(None, 1),
            pf.instance_guard("c", None),
            pf.order_target_guard({}),
            pf.blacklist_rejection("被拉黑", {"scope": "buyer"}),
        ]
        for r in rejections:
            self.assertIs(r["success"], False)
            self.assertIs(r["delivered"], False)
            self.assertTrue(r["message"])


class TestPreflightDecisions(unittest.TestCase):

    def test_parse_expected_quantity(self):
        cases = [({}, 1), ({"quantity": 3}, 3), ({"quantity": "4"}, 4),
                 ({"quantity": None}, 1), ({"quantity": 0}, 1), ({"quantity": -5}, 1),
                 ({"quantity": "abc"}, 1), ({"quantity": 2.9}, 2)]
        for order, want in cases:
            self.assertEqual(pf.parse_expected_quantity(order), want, order)

    def test_normalize_order_status_uses_injected_normalizer(self):
        order = {"order_status": "  Shipped "}
        self.assertEqual(pf.normalize_order_status(order, lambda s: str(s).strip().lower()),
                         "shipped")

    def test_normalize_order_status_falls_back_when_normalizer_raises(self):
        def boom(_):
            raise RuntimeError("db down")
        self.assertEqual(pf.normalize_order_status({"order_status": " COmpleted "}, boom),
                         "completed")
        self.assertEqual(pf.normalize_order_status({}, boom), "")

    def test_delivery_mode_flags(self):
        # (status, force, send_only) -> (already_shipped, send_only_eff, force_eff)
        cases = [
            ("pending_ship", False, False, (False, False, False)),
            ("pending_ship", True, False, (False, False, True)),
            ("pending_ship", False, True, (False, True, False)),
            ("shipped", False, False, (True, True, True)),
            ("completed", False, False, (True, True, True)),
            ("completed", True, True, (True, True, True)),
            ("", False, False, (False, False, False)),
            (None, False, False, (False, False, False)),
        ]
        for status, force, send_only, want in cases:
            self.assertEqual(pf.delivery_mode_flags(status, force, send_only), want,
                             (status, force, send_only))

    def test_already_shipped_implies_reset_even_without_force(self):
        """已发货订单必须重置发货状态，否则发货单元已标记完成会走成空转。"""
        _, send_only_eff, force_eff = pf.delivery_mode_flags("shipped", False, False)
        self.assertTrue(send_only_eff, "已发货 -> 只补发卡券")
        self.assertTrue(force_eff, "已发货 -> 必须先重置")

    def test_blacklist_rejection_shape(self):
        """★ 这两个键（blocked/blacklist）现在由本模块提供 —— docs/api-delegated-keys.json
        把它们从契约门禁里豁免了，形状由这条用例钉死。"""
        hit = {"scope": "buyer", "buyer_id": "b1"}
        r = pf.blacklist_rejection("买家在黑名单中", hit)
        self.assertEqual(r, {
            "success": False,
            "delivered": False,
            "blocked": True,
            "message": "买家在黑名单中",
            "blacklist": hit,
        })
        self.assertIs(r["blacklist"], hit)      # 原样透传，不复制


if __name__ == "__main__":
    unittest.main(verbosity=2)
