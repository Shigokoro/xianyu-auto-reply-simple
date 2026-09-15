"""方案 C3 第三刀：services/delivery_reason.py 的往返测试。

核心不变量：**写入方追加的模式后缀，读取方必须能原样摘出来**。
两边原本分别埋在两条 async 路由里，漂移了也没人知道 —— 这里把它钉死。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import delivery_reason as dr       # noqa: E402


class TestFormatReason(unittest.TestCase):

    def test_no_context_returns_reason_untouched(self):
        self.assertEqual(dr.format_reason("发货成功"), "发货成功")
        self.assertEqual(dr.format_reason(""), "")
        self.assertEqual(dr.format_reason(None), None)

    def test_appends_only_provided_modes_in_fixed_order(self):
        self.assertEqual(
            dr.format_reason("发货成功", order_spec_mode="spec", rule_spec_mode="rule"),
            "发货成功 [order_spec_mode=spec, rule_spec_mode=rule]")
        self.assertEqual(
            dr.format_reason("x", item_config_mode="item"),
            "x [item_config_mode=item]")

    def test_empty_reason_gets_fallback_text(self):
        self.assertEqual(dr.format_reason("   ", order_spec_mode="s"),
                         "未提供发货日志原因 [order_spec_mode=s]")
        self.assertEqual(dr.format_reason(None, rule_spec_mode="r"),
                         "未提供发货日志原因 [rule_spec_mode=r]")

    def test_reason_already_containing_a_mode_key_is_not_appended_again(self):
        self.assertEqual(
            dr.format_reason("已有 order_spec_mode=old 的原因", order_spec_mode="new"),
            "已有 order_spec_mode=old 的原因")


class TestRoundTrip(unittest.TestCase):

    def test_round_trip_single_mode(self):
        text = dr.format_reason("发货失败: 平台确认失败", order_spec_mode="multi_spec")
        cleaned, ctx = dr.extract_spec_mode_context(text)
        self.assertEqual(cleaned, "发货失败: 平台确认失败")
        self.assertEqual(ctx, {"order_spec_mode": "multi_spec",
                               "rule_spec_mode": None, "item_config_mode": None})

    def test_round_trip_all_three_modes(self):
        text = dr.format_reason("批量发货", order_spec_mode="a", rule_spec_mode="b",
                                item_config_mode="c")
        cleaned, ctx = dr.extract_spec_mode_context(text)
        self.assertEqual(cleaned, "批量发货")
        self.assertEqual(ctx, {"order_spec_mode": "a", "rule_spec_mode": "b",
                               "item_config_mode": "c"})

    def test_round_trip_keeps_brackets_inside_the_reason(self):
        text = dr.format_reason("原因里有 [方括号] 文本", rule_spec_mode="r")
        cleaned, ctx = dr.extract_spec_mode_context(text)
        self.assertEqual(cleaned, "原因里有 [方括号] 文本")
        self.assertEqual(ctx["rule_spec_mode"], "r")


class TestExtractSpecModeContext(unittest.TestCase):

    def test_plain_reason_returns_defaults(self):
        cleaned, ctx = dr.extract_spec_mode_context("普通原因")
        self.assertEqual(cleaned, "普通原因")
        self.assertEqual(ctx, {k: None for k in dr.MODE_KEYS})

    def test_empty_and_none(self):
        for value in ("", None, "   "):
            cleaned, ctx = dr.extract_spec_mode_context(value)
            self.assertEqual(cleaned, "" if value is None else (value or "").strip())
            self.assertEqual(ctx, {k: None for k in dr.MODE_KEYS})

    def test_brackets_without_known_keys_are_left_alone(self):
        text = "发货失败 [错误码=500]"
        cleaned, ctx = dr.extract_spec_mode_context(text)
        self.assertEqual(cleaned, text)
        self.assertEqual(ctx, {k: None for k in dr.MODE_KEYS})

    def test_unknown_keys_inside_the_suffix_are_ignored(self):
        cleaned, ctx = dr.extract_spec_mode_context("失败 [order_spec_mode=a, 其它=b]")
        self.assertEqual(cleaned, "失败")
        self.assertEqual(ctx["order_spec_mode"], "a")
        self.assertIsNone(ctx["rule_spec_mode"])

    def test_malformed_suffix_is_not_swallowed(self):
        text = "失败 [order_spec_mode="
        cleaned, ctx = dr.extract_spec_mode_context(text)
        self.assertEqual(cleaned, text)
        self.assertEqual(ctx, {k: None for k in dr.MODE_KEYS})


if __name__ == "__main__":
    unittest.main(verbosity=2)
