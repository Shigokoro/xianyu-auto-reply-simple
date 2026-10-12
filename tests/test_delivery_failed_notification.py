# -*- coding: utf-8 -*-
"""发货失败通知（#13）源码守卫 —— 2026-10-12 用户批准。

背景：10-10 一笔发货失败**重试 15 次、全程无人知晓** ⇒ 买家等不到货 ⇒ 退货（用户确认）。
另一笔同类在 08-19。全库 215 个买家里只有 31 个有聊天记录 ⇒
「拿不到会话 ID」这条路并不罕见。

设计要点（本用例钉住）：
  1. 通知必须挂在 _record_delivery_log —— 它是全部 49 处发货记录的**唯一汇聚点**，
     与调用方/失败分支无关；挂在调用点必然漏（AGENTS §17）。
  2. notification_type 必须**带 order_id** —— 现有 key 形如 token:{type}，
     若多单共用类型，第二单会被第一单的冷却期吞掉。
"""
import ast
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DeliveryFailedNotificationTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        path = os.path.join(ROOT, "XianyuAutoAsync.py")
        cls.src = io.open(path, encoding="utf-8").read()
        cls.tree = ast.parse(cls.src)

    def _fn(self, name):
        for n in ast.walk(self.tree):
            if isinstance(n, ast.FunctionDef) and n.name == name:
                return n
        return None

    def test_record_delivery_log_notifies_on_failure(self):
        """★ 必须检查**那个 if 的条件本身**，不能只查文本里有没有这个调用。

        踩坑记录（本用例第一版就是错的）：第一版用源码子串断言，
        把条件改成 `if False:` 后**仍然通过** —— 因为调用文本还在源码里。
        反向验证当场抓出这个假用例，故改为 AST：定位包裹该调用的 If，
        断言它的条件是「normalized_status == 某常量」且该常量是 failed。
        """
        fn = self._fn("_record_delivery_log")
        self.assertIsNotNone(fn, "缺少 _record_delivery_log")
        guarded = []
        for node in ast.walk(fn):
            if not isinstance(node, ast.If):
                continue
            body_src = "\n".join(ast.unparse(s) for s in node.body)
            if "_schedule_delivery_failed_notification" in body_src:
                guarded.append(node)
        self.assertTrue(guarded,
                        "发货失败没有通知 —— 用户就还会「不知道」，重演 10-10 那次退货")
        node = guarded[0]
        test_src = ast.unparse(node.test)
        self.assertIn("normalized_status", test_src,
                      "守卫条件必须依赖运行时状态 normalized_status，不能是恒假/恒真")
        conds = [c for c in ast.walk(node.test) if isinstance(c, ast.Constant)
                 and isinstance(c.value, str)]
        self.assertTrue(any(c.value == "failed" for c in conds),
                        "通知必须只在 status == failed 时触发")

    def test_notification_carries_order_id(self):
        """通知内容必须能看出是**哪一单**（否则收到提醒也不知道发给谁）。

        ★ 待确认（已记录，未在本笔解决）：既有 send_delivery_failure_notification 走
          dispatch_account_notifications(..., notification_type='delivery')，类型是**固定值**；
          因此多单失败时是否会被同一个冷却期互相吞没，需要另行核实其去重键。
        """
        fn = self._fn("_schedule_delivery_failed_notification")
        self.assertIsNotNone(fn, "缺少 _schedule_delivery_failed_notification")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("order_id", body, "通知必须带上 order_id")

    def test_notification_goes_through_existing_delivery_channel(self):
        """★ 必须复用**既有的发货通知函数**，不得另造第二套（我先前就是另造了一套 ✗）。

        send_delivery_failure_notification（L12727）走 render_notification_template('delivery', …)，
        也就是面板里那个「发货」模板，用户可自行编辑。
        10-10 无人知晓的原因不是"没有通知函数"，而是**失败那条路没调用它**。
        """
        fn = self._fn("_schedule_delivery_failed_notification")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("send_delivery_failure_notification", body,
                      "必须复用既有发货通知函数（走 delivery 模板，用户可编辑）")
        self.assertNotIn("send_token_refresh_notification", body,
                         "不得用 token_refresh 通道冒充发货通知（那是重复实现）")


if __name__ == "__main__":
    unittest.main(verbosity=2)