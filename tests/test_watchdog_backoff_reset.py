"""★ 2026-11-05：6 小时退避必须有解除路径。

原实现：`_recover_recent_missing_orders` 遇到 `permission_denied` / `session_expired`
就把 `_recent_order_watchdog_disabled_until` 设成 `now + 6h`，但**没有任何地方清零**
—— session 过期后即使 Cookie 刷新链路确认恢复，近期订单巡检仍被卡满 6 小时。

解除点选在 `_execute_cookie_refresh` 的 `if clear_message_received_flag:` 分支：
那里已经是「刷新链路确认恢复可用」的唯一判据（密码登录刷新成功 / Cookie 验证通过）。
本用例钉住两件事：清零语句在**那个 if 里面**，以及**不在 else 分支里**。
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE_PATH = os.path.join(ROOT, "XianyuAutoAsync.py")
FLAG = "_recent_order_watchdog_disabled_until"


def _load_source_and_tree():
    with open(SOURCE_PATH, encoding="utf-8") as fh:
        src = fh.read()
    return src, ast.parse(src)


def _find_function(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


def _has_zero_reset(node):
    """node 子树里有没有 `self._recent_order_watchdog_disabled_until = 0`。"""
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Assign):
            continue
        if not (isinstance(sub.value, ast.Constant) and sub.value.value == 0):
            continue
        for target in sub.targets:
            if isinstance(target, ast.Attribute) and target.attr == FLAG:
                return True
    return False


def _flag_ifs(fn_node):
    """函数里所有以 clear_message_received_flag 为条件的 if。"""
    found = []
    for node in ast.walk(fn_node):
        if not isinstance(node, ast.If):
            continue
        test = node.test
        if isinstance(test, ast.Name) and test.id == "clear_message_received_flag":
            found.append(node)
    return found


class WatchdogBackoffResetGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src, cls.tree = _load_source_and_tree()

    def test_backoff_is_still_set_on_permission_or_session_errors(self):
        """不能为了「能解除」把原来的限流一并删掉。"""
        fn = _find_function(self.tree, "_recover_recent_missing_orders")
        self.assertIsNotNone(fn, "找不到 _recover_recent_missing_orders")
        self.assertIn("permission_denied", self.src)
        self.assertIn("session_expired", self.src)
        assigned = False
        for node in ast.walk(fn):
            if isinstance(node, ast.Attribute) and node.attr == FLAG:
                assigned = True
        self.assertTrue(assigned, "6 小时退避的写入点不该被删")

    def test_reset_lives_inside_confirmed_recovery_branch(self):
        fn = _find_function(self.tree, "_execute_cookie_refresh")
        self.assertIsNotNone(fn, "找不到 _execute_cookie_refresh")
        ifs = _flag_ifs(fn)
        self.assertEqual(len(ifs), 1, "只应有一个以 clear_message_received_flag 为条件的 if")
        branch = ifs[0]
        self.assertTrue(
            _has_zero_reset(branch),
            "解除退避的赋值必须落在 if clear_message_received_flag: 里面",
        )
        self.assertFalse(
            any(_has_zero_reset(else_node) for else_node in branch.orelse),
            "未确认恢复的分支里不许清零（真没权限的账号会每轮打一次接口）",
        )

    def test_reset_has_its_own_log_line(self):
        self.assertIn("解除近期订单巡检退避", self.src, "解除了就必须留痕，否则事后无法判断")


if __name__ == "__main__":
    unittest.main()
