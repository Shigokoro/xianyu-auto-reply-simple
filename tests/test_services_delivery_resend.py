"""方案 C3 第五刀·第 1 段：services/delivery_resend.py 的纯函数回归测试。

这一段原本是 manual_deliver_order（588 行 async 路由）里 try 块的第 #27 段，
没有任何测试保护，却决定了"强制重发"这条修复通道的文案口径与传给
reset_delivery_state_for_resend 的 reason。

测试分三层：
  1. 双跑对拍：把**原代码的 f-string 原样抄进来**，与抽出的纯函数逐字面比对；
  2. 语义钉死：门禁用 effective_force、文案/reason 用 force —— 两者不得混用；
  3. 接线守卫：reply_server.py 里不得再出现内联文案（防止将来被改回去）。

★ 不依赖 fastapi/loguru/db —— 本地即可跑。
"""
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import delivery_resend as rs        # noqa: E402


class TestDualRunAgainstOriginalExpressions(unittest.TestCase):
    """双跑对拍：原表达式 vs 新纯函数，逐字面相等。"""

    def test_resend_notice_matches_original_expression(self):
        for order_id in ("OID-1", "", "订单 中文", 12345, None):
            for force in (True, False):
                original = (f"手动发货{'（强制重发）' if force else '（已发货订单补发卡券）'}: "
                            f"订单 {order_id} 先重置发货状态再发送")
                self.assertEqual(rs.resend_notice(order_id, force), original,
                                 "order_id=%r force=%r" % (order_id, force))

    def test_resend_reason_matches_original_expression(self):
        for force in (True, False):
            original = '手动强制重发' if force else '已发货订单补发卡券'
            self.assertEqual(rs.resend_reason(force), original)

    def test_reset_done_notice_matches_original_expression(self):
        for info in ({"reset_units": 0}, {"reset_units": 3}, {}, {"reset_units": "2"},
                     {"reset_units": None}, {"reset_units": 0, "x": 1}):
            original = f"手动发货: 已重置发货单元 {info.get('reset_units', 0)} 条，开始重新发送"
            self.assertEqual(rs.reset_done_notice(info), original, "info=%r" % (info,))

    def test_failure_texts_match_original_expressions(self):
        for err in (ValueError("x"), Exception("平台超时"), "字符串异常", None, 42):
            self.assertEqual(rs.reset_failed_log_text(err), f"手动发货重置失败: {err}")
            self.assertEqual(rs.reset_failed_message(err), f"重置发货状态失败: {err}")


class TestForceVsEffectiveForce(unittest.TestCase):
    """门禁走 effective_force，文案/reason 只认 force —— 混用会静默改口径。"""

    def test_forced_run_uses_force_label_and_reason(self):
        self.assertEqual(rs.resend_notice("OID", True),
                         "手动发货（强制重发）: 订单 OID 先重置发货状态再发送")
        self.assertEqual(rs.resend_reason(True), "手动强制重发")

    def test_auto_card_resend_uses_already_shipped_label_and_reason(self):
        """订单已是"已发货"时 delivery_preflight 会自动抬起 effective_force，
        但操作者并没有点"强制重发" —— 此时文案必须是"已发货订单补发卡券"。"""
        self.assertEqual(rs.resend_notice("OID", False),
                         "手动发货（已发货订单补发卡券）: 订单 OID 先重置发货状态再发送")
        self.assertEqual(rs.resend_reason(False), "已发货订单补发卡券")

    def test_reason_is_not_derived_from_effective_force(self):
        """签名里没有 effective_force —— 传进来的只能是操作者的 force。"""
        import inspect
        params = list(inspect.signature(rs.resend_reason).parameters)
        self.assertEqual(params, ["force"])
        self.assertEqual(list(inspect.signature(rs.resend_notice).parameters),
                         ["order_id", "force"])


class TestFaithfulExceptionSemantics(unittest.TestCase):

    def test_reset_done_notice_raises_on_non_dict(self):
        """忠实保留原实现：非 dict 返回值会抛 AttributeError，由调用方的 try 兜住。"""
        for bad in (None, "oops", 42, ["reset_units"]):
            with self.assertRaises(AttributeError):
                rs.reset_done_notice(bad)

    def test_failure_envelope_shape_unchanged(self):
        """原代码返回的字面量就是 delivery_result.fail(...) 的形状。"""
        from services import delivery_result as dr
        self.assertEqual(dr.fail(rs.reset_failed_message(ValueError("boom"))),
                         {"success": False, "delivered": False,
                          "message": "重置发货状态失败: boom"})


class TestCallSiteWiring(unittest.TestCase):
    """防止将来把内联文案改回来（那时这组纯函数的测试就变成"测了个没人用的模块"）。"""

    @classmethod
    def setUpClass(cls):
        with io.open(os.path.join(ROOT, "reply_server.py"), encoding="utf-8") as f:
            cls.src = f.read()

    def test_reply_server_uses_the_module(self):
        for needle in ("delivery_resend.resend_notice(",
                       "delivery_resend.resend_reason(",
                       "delivery_resend.reset_done_notice(",
                       "delivery_resend.reset_failed_log_text(",
                       "delivery_resend.reset_failed_message("):
            self.assertIn(needle, self.src, needle)

    def test_inline_literals_are_gone(self):
        for needle in ("（已发货订单补发卡券）", "手动强制重发", "已重置发货单元",
                       "重置发货状态失败: "):
            self.assertNotIn(needle, self.src,
                             "内联文案又出现了：%s（应改为调用 services/delivery_resend）" % needle)


if __name__ == "__main__":
    unittest.main(verbosity=2)
