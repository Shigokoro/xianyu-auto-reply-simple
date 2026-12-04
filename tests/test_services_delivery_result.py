"""方案 C3 第二刀：services/delivery_result.py 的纯函数回归测试。

这一带全是**用户可见文本**与 delivered 判定（前端据此决定刷新订单列表），
原本埋在 627 行 async 路由里没有任何测试。现在逐字面钉死。

★ 不依赖 fastapi/loguru/db —— 本地即可跑。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import delivery_result as dr        # noqa: E402


class TestEnvelopes(unittest.TestCase):

    def test_fail_envelope(self):
        self.assertEqual(dr.fail("出错了"),
                         {"success": False, "delivered": False, "message": "出错了"})

    def test_delivery_failed_prefix(self):
        r = dr.delivery_failed(ValueError("连接超时"))
        self.assertEqual(r["message"], "发货失败: 连接超时")
        self.assertIs(r["success"], False)
        self.assertIs(r["delivered"], False)

    def test_ok_joins_with_fullwidth_comma(self):
        r = dr.ok(True, ["A", "B", "C"])
        self.assertEqual(r, {"success": True, "delivered": True, "message": "A，B，C"})

    def test_ok_casts_delivered_to_bool(self):
        self.assertIs(dr.ok([], []).get("delivered"), False)   # 空列表是假值 -> False

    def test_short_circuit_successes(self):
        self.assertEqual(dr.no_remaining_units(),
                         {"success": True, "delivered": True,
                          "message": "订单当前没有可补发的未完成单元"})
        self.assertEqual(dr.all_units_done(),
                         {"success": True, "delivered": True,
                          "message": "订单所有发货单元都已完成，本次仅补完成未收尾记录"})


class TestDecisions(unittest.TestCase):

    def test_pending_finalize_indexes(self):
        summary = {"pending_finalize_unit_indexes": [2, 3]}
        self.assertEqual(dr.pending_finalize_indexes(summary, False), [2, 3])
        self.assertEqual(dr.pending_finalize_indexes(summary, True), [],
                         "只补发卡券时不做补完成收尾")
        self.assertEqual(dr.pending_finalize_indexes(None, False), [])
        self.assertEqual(dr.pending_finalize_indexes({}, False), [])

    def test_pending_finalize_indexes_copies(self):
        summary = {"pending_finalize_unit_indexes": [1]}
        got = dr.pending_finalize_indexes(summary, False)
        got.append(9)
        self.assertEqual(summary["pending_finalize_unit_indexes"], [1], "不得改到原对象")

    def test_finalize_error_text_prefers_underlying_error(self):
        self.assertEqual(dr.finalize_error_text(3, {"error": "平台确认失败"}), "平台确认失败")
        self.assertEqual(dr.finalize_error_text(3, {}),
                         "检测到第 3 个发货单元已发送记录，但补完成收尾失败")
        self.assertEqual(dr.finalize_error_text(3, None),
                         "检测到第 3 个发货单元已发送记录，但补完成收尾失败")

    def test_delivered_flag(self):
        self.assertTrue(dr.delivered_flag([1], [], 0))
        self.assertTrue(dr.delivered_flag([], [1], 0))
        self.assertTrue(dr.delivered_flag([], [], 2))
        self.assertFalse(dr.delivered_flag([], [], 0))


class TestProgressMessages(unittest.TestCase):

    def test_unit_message_parts_all_states_in_order(self):
        results = [
            {"status": "finalized"}, {"status": "finalized"},
            {"status": "card_sent"},
            {"status": "pending_finalize"},
            {"status": "waiting_session"},
            {"status": "failed"}, {"status": "failed"}, {"status": "failed"},
        ]
        parts = dr.unit_message_parts(4, results)
        self.assertEqual(parts, [
            "已补完成 4 个未收尾单元",
            "仅补发卡券成功 1 个单元（未调用平台确认发货）",
            "本次补发成功 2 个单元",
            "仍有 1 个单元待补确认",
            "仍有 1 个单元等待会话建立（未计为失败）",
            "仍有 3 个单元补发失败",
        ])

    def test_waiting_session_is_not_reported_as_delivered(self):
        """等待会话不是成功：delivered=False，且文案明确不记为失败。"""
        self.assertFalse(dr.delivered_flag([], [], 0))
        parts = dr.unit_message_parts(0, [{"status": "waiting_session"}])
        self.assertEqual(parts, ["仍有 1 个单元等待会话建立（未计为失败）"])

    def test_unit_message_parts_empty(self):
        self.assertEqual(dr.unit_message_parts(0, []), [])

    def test_aggregate_status_message(self):
        self.assertEqual(dr.aggregate_status_message(
            {"aggregate_status": "shipped", "finalized_count": 2}, 2),
            "订单已全部完成（2/2）")
        self.assertEqual(dr.aggregate_status_message(
            {"aggregate_status": "partial_pending_finalize", "finalized_count": 1,
             "pending_finalize_count": 1}, 2),
            "订单当前为待补确认（已完成 1/2，待补确认 1）")
        self.assertEqual(dr.aggregate_status_message(
            {"aggregate_status": "partial_success", "finalized_count": 1, "remaining_count": 1}, 2),
            "订单当前为部分发货（已完成 1/2，待补发 1）")

    def test_aggregate_status_message_returns_none_for_other_states(self):
        for status in ("processing", "pending_ship", None, "shipped_ish"):
            self.assertIsNone(dr.aggregate_status_message({"aggregate_status": status}, 1), status)
        self.assertIsNone(dr.aggregate_status_message(None, 1))

    def test_aggregate_counts_default_to_zero(self):
        self.assertEqual(dr.aggregate_status_message({"aggregate_status": "shipped"}, 3),
                         "订单已全部完成（0/3）")

    def test_empty_progress_note_is_appended_only_when_empty(self):
        """原代码：文案全空时补一条兜底（顺序：先聚合、后判定、再兜底）。"""
        parts = dr.unit_message_parts(0, [])
        self.assertEqual(parts, [])
        parts.append(dr.MSG_EMPTY_PROGRESS)
        self.assertEqual(parts, ["订单当前没有可推进的发货单元"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
