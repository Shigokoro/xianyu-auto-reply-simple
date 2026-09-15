"""S1 域层：F9 订单状态写入收敛 回归测试。

F9（P1）—— 订单状态存在 5 个绕过状态机的写入入口
----------------------------------------------
| # | 入口 | 状态 |
| 1 | 发货进度同步第二次直写 | 已由 F3 修复（写入前重读 + 过状态机） |
| 2 | 强制重发置 paid | 已由 F4 修复（值改为 pending_ship，保留刻意直写并注明理由） |
| 3 | 手动发货失败恢复 shipped | 见下 |
| 4 | 刷新接口平台兜底直写 | **本次修复**（两处） |
| 5 | 详情刷新直写（resolve_external_order_status 的优先级守卫） | **本次修复** |

第 5 处的洞：
    current_priority = self._get_order_status_priority(normalized_current)
    incoming_priority = self._get_order_status_priority(normalized_incoming)
    if current_priority and incoming_priority and incoming_priority < current_priority:
        ... 忽略覆盖 ...
    return normalized_incoming
  未映射状态的优先级是 0，于是 `and incoming_priority` 直接短路，
  整条守卫被跳过 —— 任何不在 status_map 里的字符串都被原样写库。
  生产实例就是 F4 的 paid。

第 4 处的洞：
    db_manager.insert_or_update_order(order_id=..., order_status=platform_status, cookie_id=...)
  绕过状态机校验、pre_refund_status 维护，且**不发 order.updated 事件** ——
  多标签页 / 其它会话的状态不同步。
"""
import importlib.util
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DBM = os.path.join(ROOT, "db_manager.py")
API = os.path.join(ROOT, "reply_server.py")


def code_without_docstring(path: str, marker: str) -> str:
    """取出 marker 之后的源码，并剥掉其中所有文档字符串。

    为什么需要：断言"这里不该出现某个调用"时，文档里对**旧代码**的描述
    会把那个调用名带进来，造成假阳性失败（本次就踩到了）。
    """
    import ast
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return src
    lines = src.split("\n")
    drop = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) \
                and isinstance(node.value.value, str):
            for ln in range(node.value.lineno, (node.value.end_lineno or node.value.lineno) + 1):
                drop.add(ln)
    kept = [ln for i, ln in enumerate(lines, start=1) if i not in drop]
    joined = "\n".join(kept)
    idx = joined.find(marker)
    return joined[idx:] if idx >= 0 else joined


def raw_code(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return re.sub(r"#[^\n]*", "", fh.read())


class TestStatusFunnelContract(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.db = raw_code(DBM)
        cls.api = raw_code(API)

    @classmethod
    def tearDownClass(cls):
        """清掉本类建出来的测试订单/账号（★ 否则会出现在 WebUI 里污染统计）。"""
        try:
            from l4_test_cleanup import purge_all
            db = getattr(cls, "db", None)
            if db is None:
                import importlib
                db = importlib.import_module("db_manager").db_manager
            purge_all(db)
        except Exception:
            pass
    def test_known_status_set_exists(self):
        self.assertIn("KNOWN_ORDER_STATUSES = frozenset({", self.db)
        for st in ("processing", "pending_ship", "shipped", "completed",
                   "refunding", "refund_cancelled", "cancelled"):
            self.assertIn(chr(39) + st + chr(39) + ",", self.db,
                          "KNOWN_ORDER_STATUSES 应包含 " + st)

    def test_guard_rejects_unmapped_incoming(self):
        """★ 第 5 处：守卫必须在优先级比较**之前**拒绝未映射状态。"""
        start = self.db.find("def resolve_external_order_status")
        self.assertGreater(start, 0)
        end = self.db.find("\n    def ", start + 10)
        body = self.db[start:end if end > start else start + 3000]
        idx_reject = body.find("not in self.KNOWN_ORDER_STATUSES")
        idx_priority = body.find("incoming_priority < current_priority")
        self.assertGreater(idx_reject, 0, "必须显式拒绝未映射状态")
        if idx_priority > 0:
            self.assertLess(idx_reject, idx_priority,
                            "拒绝必须发生在优先级比较之前（否则 0 优先级又会短路）")
        self.assertIn("return normalized_current", body[idx_reject:],
                      "拒绝时应保留现有状态")

    def test_fallback_helper_goes_through_state_machine(self):
        """★ 第 4 处：兜底必须走 OrderStatusHandler，而不是直写。"""
        self.assertIn("async def _apply_platform_status_fallback", self.api)
        body = code_without_docstring(API, "async def _apply_platform_status_fallback")
        end = body.find("\n@app.")
        body = body[:end] if end > 0 else body[:2200]
        self.assertIn("order_status_handler", body, "必须走状态机")
        self.assertIn("update_order_status", body)
        self.assertIn("asyncio.to_thread", body,
                      "update_order_status 是同步的，必须挪出事件循环（与 C-08 同理）")
        self.assertNotIn("insert_or_update_order", body,
                         "兜底助手本身不得直接写库")

    def test_refresh_route_no_longer_writes_status_directly(self):
        """★ 刷新路由里不得再有面向 order_status 的直写。"""
        start = self.api.find("async def refresh_order_status")
        self.assertGreater(start, 0)
        end = self.api.find("\n@app.", start + 10)
        body = self.api[start:end if end > start else start + 9000]
        self.assertNotIn("order_status=platform_status", body,
                         "刷新路由里仍有把平台状态直写的语句")
        self.assertGreaterEqual(body.count("_apply_platform_status_fallback"), 2,
                                "两处兜底都应改走统一入口")


@unittest.skipUnless(importlib.util.find_spec("loguru") is not None,
                     "需要完整运行环境（容器内执行）")
class TestStatusFunnelRuntime(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        import importlib
        cls.db = importlib.import_module("db_manager").db_manager

    def test_unmapped_status_is_rejected(self):
        """★ 生产实例：paid 曾被原样写库。"""
        for bad in ("paid", "some_garbage", "已付款"):
            result = self.db.resolve_external_order_status("completed", bad, source="test")
            self.assertEqual(result, "completed",
                             "未映射状态 %r 不得覆盖已知状态" % bad)

    def test_known_statuses_still_pass_through(self):
        """防修过头：合法的推进仍须放行。"""
        self.assertEqual(self.db.resolve_external_order_status("pending_ship", "shipped", source="t"), "shipped")
        self.assertEqual(self.db.resolve_external_order_status("shipped", "completed", source="t"), "completed")
        self.assertEqual(self.db.resolve_external_order_status("pending_ship", "refunding", source="t"), "refunding")
        self.assertEqual(self.db.resolve_external_order_status("processing", "pending_ship", source="t"), "pending_ship")

    def test_unknown_and_empty_still_return_none(self):
        self.assertIsNone(self.db.resolve_external_order_status("shipped", "", source="t"))
        self.assertIsNone(self.db.resolve_external_order_status("shipped", "unknown", source="t"))
        self.assertIsNone(self.db.resolve_external_order_status("shipped", None, source="t"))

    def test_unmapped_can_still_fill_an_empty_current(self):
        """当前状态为空时，未映射状态同样不该被写进去。"""
        result = self.db.resolve_external_order_status("", "paid", source="t")
        self.assertNotEqual(result, "paid", "空当前状态也不能接受未映射状态")

    def test_normalization_still_maps_external_aliases(self):
        """外部别名走 _normalize_order_status 归一化后应当仍被接受。"""
        self.assertEqual(self.db.resolve_external_order_status("pending_ship", "success", source="t"), "completed")
        self.assertEqual(self.db.resolve_external_order_status("pending_ship", "已发货", source="t"), "shipped")


def tearDownModule():
    """模块级清理 —— 放在这里而不是某个类的 tearDownClass 里。

    原因：这些文件里往往有多个测试类，只有其中一部分会写库；
    按类插入时容易装到"不写库的那个类"上（实测踩过：清理装在 Contract 类，
    而建订单的是 Runtime 类，于是订单残留）。模块级钩子无论类结构如何都必然执行。
    """
    try:
        import importlib
        from l4_test_cleanup import purge_all
        purge_all(importlib.import_module("db_manager").db_manager)
    except Exception:
        pass

if __name__ == "__main__":
    unittest.main(verbosity=2)
