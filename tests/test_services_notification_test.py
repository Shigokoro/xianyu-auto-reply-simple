"""方案 C3 第五刀·第 3 段：services/notification_test.py 的纯函数回归测试。

双跑对拍：把**原代码里那段内联渲染**原样抄进本文件，对同一批输入逐字面比较。

另外守两条此前没人守的不变量：
  1. **每个受支持的模板类型都必须有测试数据** —— 否则占位符原样发给用户
     （操作者会在飞书/Bark 里看到字面量 {account_id}）；
  2. 渲染后不得残留任何占位符（用真实默认模板全跑一遍）。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import notification_preview as nt        # noqa: E402

NOW = "2026-09-16 12:00:00"

try:
    from utils.notification_dispatcher import (
        SUPPORTED_NOTIFICATION_TEMPLATE_TYPES, DEFAULT_NOTIFICATION_TEMPLATES)
    HAVE_DISPATCHER = True
except Exception:                                    # pragma: no cover
    SUPPORTED_NOTIFICATION_TEMPLATE_TYPES = ()
    DEFAULT_NOTIFICATION_TEMPLATES = {}
    HAVE_DISPATCHER = False


def original_render(template, template_type, test_data):
    """原代码（/notification-templates/test 迁移前的内联写法，原样抄写）。"""
    for key, value in test_data.get(template_type, {}).items():
        template = template.replace(f"{{{key}}}", str(value))
    return template


class TestDualRun(unittest.TestCase):

    def setUp(self):
        self.data = nt.build_test_data(NOW)

    def test_render_matches_original(self):
        templates = [
            "账号: {account_id}",
            "买家: {buyer_name} (ID: {buyer_id}) 商品: {item_id}",
            "没有任何占位符",
            "重复 {account_id} 与 {account_id} 都要替换",
            "未知占位符 {not_a_field} 保持原样",
        ]
        for tpl in templates:
            for ttype in ("message", "delivery", "face_verify", "account_paused", "unknown_type"):
                self.assertEqual(
                    nt.render_template(tpl, ttype, self.data),
                    original_render(tpl, ttype, self.data),
                    "tpl=%r ttype=%r" % (tpl, ttype))

    def test_time_is_injected_not_from_clock(self):
        """原代码每处都调 time.strftime；抽出来后时间由调用方注入 —— 必须是同一个值。"""
        for ttype, fields in self.data.items():
            if "time" in fields:
                self.assertEqual(fields["time"], NOW, ttype)

    def test_unknown_type_leaves_template_untouched(self):
        self.assertEqual(nt.render_template("账号 {account_id}", "nope", self.data),
                         "账号 {account_id}")


class TestInvariants(unittest.TestCase):

    def setUp(self):
        self.data = nt.build_test_data(NOW)

    def test_every_supported_type_has_test_data(self):
        """★ 受支持但缺测试数据 = 占位符原样发出去。"""
        if not HAVE_DISPATCHER:
            self.skipTest("notification_dispatcher 依赖不可用")
        missing = nt.missing_test_data_types(SUPPORTED_NOTIFICATION_TEMPLATE_TYPES, self.data)
        self.assertEqual(missing, [], "这些受支持的模板类型没有测试数据: %s" % missing)

    def test_default_templates_render_without_leftovers(self):
        """用真实默认模板全跑一遍：渲染后不得残留任何 {placeholder}。"""
        if not HAVE_DISPATCHER:
            self.skipTest("notification_dispatcher 依赖不可用")
        checked = 0
        for ttype, tpl in (DEFAULT_NOTIFICATION_TEMPLATES or {}).items():
            rendered = nt.render_template(tpl, ttype, self.data)
            left = nt.leftover_placeholders(rendered)
            if ttype in self.data:
                self.assertEqual(left, [],
                                 "模板 %s 渲染后仍残留 %s（说明测试数据缺字段）" % (ttype, left))
            checked += 1
        self.assertGreater(checked, 0, "没有拿到任何默认模板，断言等于没跑")

    def test_account_paused_is_now_supported(self):
        """account_paused 已放行（2026-09-17，用户批准）。

        原来这里是 assertNotIn + 注释「若已放行，请连同本用例一起更新」—— 现在正是那时候。
        事实依据：db_manager.py:922 的建表 CHECK 里就有它、XianyuAutoAsync 的真实发送路径在用它。
        """
        if not HAVE_DISPATCHER:
            self.skipTest("notification_dispatcher 依赖不可用")
        self.assertIn("account_paused", self.data, "account_paused 的测试数据不应被顺手删掉")
        self.assertIn("account_paused", SUPPORTED_NOTIFICATION_TEMPLATE_TYPES,
                      "account_paused 应在白名单里（与建表 CHECK 约束保持一致）")


if __name__ == "__main__":
    unittest.main(verbosity=2)
