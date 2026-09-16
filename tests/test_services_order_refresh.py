"""方案 C3 第五刀·第 7 段：services/order_refresh.py 的纯函数回归测试。

双跑对拍：把原代码里那 7 处内联信封与两条判据原样抄进本文件逐字面比较。
重点钉住两处容易写错的地方：
  ① **状态是否变化要两侧都归一化** —— 只归一化一边的话，paid/已付款 这类同义写法
     会被当成「变了」，前端就会做无意义刷新；
  ② 「解析不出状态」的集合恰为 {'', 'unknown'} —— 多一个少一个都会改变兜底时机。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import order_refresh as orf        # noqa: E402


def original_status_changed(old_status, new_status, normalize):
    """原代码（原样抄写）。"""
    return normalize(old_status) != normalize(new_status)


def normalize(status):
    """测试用归一化：把几种同义写法收敛（模拟 db_manager._normalize_order_status）。"""
    mapping = {"paid": "pending_ship", "已付款": "pending_ship", "shipped": "shipped", "": "", None: ""}
    return mapping.get(status, status)


class TestEnvelopes(unittest.TestCase):

    def test_failure_shape(self):
        for env in (orf.not_found(), orf.no_cookie(), orf.forbidden(),
                    orf.account_not_running("cid"), orf.detail_failed(),
                    orf.refresh_failed(ValueError("x"))):
            self.assertEqual(sorted(env.keys()), ["message", "success", "updated"])
            self.assertIs(env["success"], False)
            self.assertIs(env["updated"], False)

    def test_messages_match_original_literals(self):
        self.assertEqual(orf.not_found()["message"], "订单不存在")
        self.assertEqual(orf.no_cookie()["message"], "订单缺少账号信息")
        self.assertEqual(orf.forbidden()["message"], "无权操作此订单")
        self.assertEqual(orf.account_not_running("c1")["message"], "账号 c1 未运行，请先启动账号")
        self.assertEqual(orf.detail_failed()["message"], "获取订单详情失败，请稍后重试")
        self.assertEqual(orf.refresh_failed(ValueError("boom"))["message"], "刷新失败: boom")

    def test_refreshed_envelope(self):
        env = orf.refreshed("shipped", True)
        self.assertEqual(env, {"success": True, "updated": True, "new_status": "shipped",
                               "message": "状态已更新: shipped"})
        env2 = orf.refreshed("shipped", False)
        self.assertEqual(env2["message"], "订单状态无变化")
        self.assertIs(env2["updated"], False)

    def test_refreshed_casts_updated_to_bool(self):
        self.assertIs(orf.refreshed("x", 0)["updated"], False)
        self.assertIs(orf.refreshed("x", 1)["updated"], True)


class TestDecisions(unittest.TestCase):

    def test_fallback_trigger_set(self):
        self.assertTrue(orf.needs_platform_fallback(""))
        self.assertTrue(orf.needs_platform_fallback("unknown"))
        for other in ("pending_ship", "shipped", "Unknown", "UNKNOWN", None, "unknow"):
            self.assertFalse(orf.needs_platform_fallback(other), "不该触发兜底: %r" % (other,))

    def test_status_changed_dual_run(self):
        cases = [("paid", "已付款"), ("paid", "shipped"), ("shipped", "shipped"),
                 ("", "unknown"), (None, ""), ("pending_ship", "paid")]
        for old, new in cases:
            self.assertEqual(orf.status_changed(old, new, normalize),
                             original_status_changed(old, new, normalize),
                             "old=%r new=%r" % (old, new))

    def test_normalizing_both_sides_matters(self):
        """★ 只归一化一边会把「同义写法」误判成变化。"""
        self.assertFalse(orf.status_changed("paid", "已付款", normalize),
                         "两侧都归一化后二者相同，不该算变化")
        one_sided = normalize("paid") != "已付款"
        self.assertTrue(one_sided, "这正是只归一化一边会踩的坑（证明本用例有区分度）")

    def test_updated_message(self):
        self.assertEqual(orf.updated_message("shipped", True), "状态已更新: shipped")
        self.assertEqual(orf.updated_message("shipped", False), "订单状态无变化")


if __name__ == "__main__":
    unittest.main(verbosity=2)
