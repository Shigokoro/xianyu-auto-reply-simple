# -*- coding: utf-8 -*-
"""发货通知语义守卫（2026-11-27）。

背景（DB 实测）：用户报「实际全部发货成功，却一直提示发货失败」。
根因：平台确认失败被当成发货失败推送，且补确认每 10 分钟重试一次 ⇒ 1 小时 10 条；
成功路径也复用同一条 🚨 模板。本用例用 AST 钉住修复后的三条语义。

为什么用 AST 而不是源码子串：同类守卫曾因「调用文本还在源码里」而假通过
（见 tests/test_delivery_failed_notification.py 的踩坑记录）。
"""
import ast
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DeliveryNotificationSemanticsTest(unittest.TestCase):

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

    @staticmethod
    def _calls(node, attr):
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                if getattr(sub.func, 'attr', getattr(sub.func, 'id', '')) == attr:
                    return True
        return False

    def test_record_log_suppresses_confirm_only_failures(self):
        """确认类失败（卡券已发出、平台确认未完成）不得推送。"""
        fn = self._fn("_record_delivery_log")
        self.assertIsNotNone(fn, "缺少 _record_delivery_log")
        guarded = None
        for node in ast.walk(fn):
            if not isinstance(node, ast.If):
                continue
            for stmt in node.body:
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                    if getattr(stmt.value.func, 'attr', '') == '_schedule_delivery_failed_notification':
                        guarded = node
        self.assertIsNotNone(guarded, "失败通知链路不见了")
        test_src = ast.unparse(guarded.test)
        self.assertIn("confirm_only", test_src, "必须在推送前过滤「确认类失败」")
        self.assertIn("_should_notify_delivery_failure", test_src, "必须做按订单去重")

    def test_dedupe_helper_uses_cooldown(self):
        fn = self._fn("_should_notify_delivery_failure")
        self.assertIsNotNone(fn, "缺少 _should_notify_delivery_failure")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("cooldown_sec", body)
        self.assertIn("time.time()", body)

    def test_send_notification_has_outcome_titles(self):
        fn = self._fn("send_delivery_failure_notification")
        self.assertIsNotNone(fn, "缺少 send_delivery_failure_notification")
        args = [a.arg for a in fn.args.args]
        self.assertIn("outcome", args, "必须能区分成功/部分/失败")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("自动发货成功", body)
        self.assertIn("自动发货部分完成", body)
        self.assertIn("自动发货失败", body)

    def test_no_rule_branches_are_skipped_not_failed(self):
        """「未找到匹配的发货规则」（无效订单）不得记 failed、不得推送。"""
        offenders = []
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, 'attr', getattr(node.func, 'id', '')) != '_record_delivery_log':
                continue
            reason = status = None
            for kw in node.keywords:
                if kw.arg == "reason":
                    reason = ast.unparse(kw.value)
                elif kw.arg == "status":
                    status = ast.unparse(kw.value)
            if reason and '未找到匹配的发货规则' in reason:
                if status not in ("'skipped'", '"skipped"'):
                    offenders.append((getattr(node, 'lineno', 0), status))
        self.assertEqual(offenders, [], '无规则分支必须记 skipped: %s' % offenders)

        notify_after_no_rule = []
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, 'attr', getattr(node.func, 'id', '')) != 'send_delivery_failure_notification':
                continue
            if '未找到匹配的发货规则' in ast.unparse(node):
                notify_after_no_rule.append(getattr(node, 'lineno', 0))
        self.assertEqual(notify_after_no_rule, [], '无规则分支不得推送告警: %s' % notify_after_no_rule)


if __name__ == '__main__':
    unittest.main(verbosity=2)
