"""方案 C3 第四刀：services/delivery_unit.py 的形状回归测试。

核心：**键集与键序就是契约**（API 响应的 response_keys、发货日志、进度统计都依赖它们）。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import delivery_unit as du        # noqa: E402


class TestRuleMetaShape(unittest.TestCase):

    def test_key_set_and_order_are_frozen(self):
        meta = du.rule_meta(unit_index=3)
        self.assertEqual(tuple(meta.keys()), du.RULE_META_KEYS)
        self.assertEqual(len(du.RULE_META_KEYS), 14)

    def test_success_is_always_true(self):
        self.assertIs(du.rule_meta()["success"], True)

    def test_all_values_passed_through(self):
        meta = du.rule_meta(
            rule_id=1, rule_keyword="kw", card_id=2, card_type="text", match_mode="keyword",
            order_spec_mode="a", rule_spec_mode="b", item_config_mode="c",
            data_card_pending_consume=True, data_line="L", data_reservation_id=9,
            data_reservation_status="reserved", unit_index=4)
        self.assertEqual(meta["rule_id"], 1)
        self.assertEqual(meta["rule_keyword"], "kw")
        self.assertEqual(meta["card_id"], 2)
        self.assertEqual(meta["match_mode"], "keyword")
        self.assertIs(meta["data_card_pending_consume"], True)
        self.assertEqual(meta["delivery_unit_index"], 4)

    def test_defaults_are_none(self):
        meta = du.rule_meta()
        for key in du.RULE_META_KEYS:
            if key == "success":
                continue
            self.assertIsNone(meta[key], key)


class TestPreparedUnitShape(unittest.TestCase):

    def test_shape(self):
        meta = du.rule_meta(unit_index=1)
        unit = du.prepared_unit(1, [{"type": "text"}], "text", meta)
        self.assertEqual(list(unit.keys()), ["unit_index", "delivery_steps", "card_type", "rule_meta"])
        self.assertIs(unit["rule_meta"], meta, "内层字典原样引用，不复制")


class TestUnitResults(unittest.TestCase):

    def test_failed(self):
        self.assertEqual(du.unit_failed(2, "炸了"),
                         {"unit_index": 2, "status": "failed", "error": "炸了"})
        self.assertEqual(du.unit_failed(2, None)["error"], None)

    def test_card_sent_and_finalized_have_no_error_key(self):
        self.assertEqual(list(du.unit_card_sent(1).keys()), ["unit_index", "status"])
        self.assertEqual(list(du.unit_finalized(1).keys()), ["unit_index", "status"])

    def test_waiting_session_shape(self):
        item = du.unit_waiting_session(5, "等待会话建立")
        self.assertEqual(list(item.keys()), ["unit_index", "status", "error"])
        self.assertEqual(item["status"], "waiting_session")
        self.assertEqual(item["error"], "等待会话建立")

    def test_pending_finalize_error_key_is_optional(self):
        self.assertEqual(list(du.unit_pending_finalize(1).keys()), ["unit_index", "status"])
        self.assertEqual(list(du.unit_pending_finalize(1, "x").keys()),
                         ["unit_index", "status", "error"])
        self.assertEqual(du.unit_pending_finalize(1, "x")["error"], "x")
        # ★ 显式传 None 也要带键（原代码就是 'error': finalize_result.get('error')）
        self.assertEqual(list(du.unit_pending_finalize(1, None).keys()),
                         ["unit_index", "status", "error"])

    def test_status_vocabulary_is_the_one_progress_stats_reads(self):
        """进度统计（services/delivery_result.unit_message_parts）按这些字符串分类。"""
        from services import delivery_result as dr
        results = [du.unit_finalized(1), du.unit_card_sent(2),
                   du.unit_pending_finalize(3), du.unit_waiting_session(4, "e"),
                   du.unit_failed(5, "e")]
        parts = dr.unit_message_parts(0, results)
        self.assertEqual(parts, ["仅补发卡券成功 1 个单元（未调用平台确认发货）",
                                 "本次补发成功 1 个单元",
                                 "仍有 1 个单元待补确认",
                                 "仍有 1 个单元等待会话建立（未计为失败）",
                                 "仍有 1 个单元补发失败"])


class TestFailureMessages(unittest.TestCase):

    def test_step_build_failed(self):
        self.assertEqual(du.step_build_failed(3), "第 3 个发货单元发货步骤构建失败")

    def test_no_rule_matched_prefers_underlying_reason(self):
        self.assertEqual(du.no_rule_matched(2, "卡券已停用"), "卡券已停用")
        self.assertEqual(du.no_rule_matched(2),
                         "第 2 个发货单元未匹配到发货规则，请检查卡券和发货规则配置")
        self.assertEqual(du.no_rule_matched(2, ""),
                         "第 2 个发货单元未匹配到发货规则，请检查卡券和发货规则配置",
                         "空串按未提供处理（与原代码 or 语义一致）")


if __name__ == "__main__":
    unittest.main(verbosity=2)
