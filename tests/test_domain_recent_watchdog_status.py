"""S1 域层：F10 近期订单巡检把平台状态写回**已存在**的订单 回归测试。

F10（P1）
--------
`_recover_recent_missing_orders` 每 15 分钟拉一次平台订单列表（生产日志实测链路本身是好的：
2026-09-23 04:07 scanned=10 candidates=10），但旧实现只对"本地没有的单"入库 ——
`_save_recent_order_candidate` 写在 `if not existing_order:` 里面，
**本地已有的单**连平台状态都不看一眼。

后果：本地状态永久停在 shipped；而自动补评价只认 `order_status='completed'`
（`db_manager.get_pending_auto_comment_orders`），买家确认收货后自动评价永不触发。
手动路径读的是平台「待评价列表」（`/api/auto-comment/batch-rate` → `fetch_merchant_rate_list`），
不看本地状态，所以只有手动能动 —— 正是"收货后的自动评价失效、手动可以"。

生产实证（2026-09-23 04:20 只读取证）：平台待评价 6 单，本地状态 shipped×5 / refunding×1；
本地 `completed 且 is_rated=0` 的订单 **0 条**，自动补评价一轮都没跑起来。

修复
----
已存在的单改走 `_resolve_external_order_status` 合并（拒绝降级、拒绝未知状态），
只在"确实需要纠正"时写库；写库仍复用 `_save_recent_order_candidate`，
连 `platform_completed_at` 一起落库 —— 自动补评价的 10 天回溯窗口用的就是它。
"""
import asyncio
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_conn_integration_fakews import HAS_APP, IMPORT_ERROR, build_live, run_with_server  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "XianyuAutoAsync.py")

WATCHDOG_MARKER = "async def _recover_recent_missing_orders"
RECONCILE_LOG = "近期订单巡检纠正订单状态"


def code_without_docstring(path: str, marker: str) -> str:
    """取出 marker 之后的源码并剥掉所有文档字符串（与 F7 用例同款工具）。

    断言"这里必须有/不得有某个调用"时，文档里对旧代码的描述会带进那个调用名，
    造成假阳性 —— 统一用这个工具。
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
    joined = "\n".join(ln for i, ln in enumerate(lines, start=1) if i not in drop)
    idx = joined.find(marker)
    return joined[idx:] if idx >= 0 else joined


def watchdog_body() -> str:
    """`_recover_recent_missing_orders` 的函数体（截到下一个同级定义）。"""
    body = code_without_docstring(APP, WATCHDOG_MARKER)
    return re.split(r"\n    (?:async )?def ", body, maxsplit=1)[0]


class _FakeHistoryFetcher:
    """假的历史订单抓取器：只回放预设候选，不起浏览器、不出网。"""

    candidates = []

    def __init__(self, *args, **kwargs):
        pass

    async def fetch_recent_orders(self, max_orders=100, max_scroll_rounds=12, utc_start=None,
                                  utc_end_exclusive=None):
        items = [dict(c) for c in type(self).candidates]
        return {
            "orders": items,
            "scanned_count": len(items),
            "matched_count": len(items),
            "out_of_range_count": 0,
            "pages_scanned": 1,
            "stopped_by_range": False,
        }

    async def close(self):
        pass


def _pick_cookie_id(db) -> str:
    """挑一个库里已存在的 cookie_id —— orders 写入要求 cookie 存在，否则会被拒绝。

    库里一个 cookie 都没有时才建一个 TEST- 的（tearDownModule 会清掉）。
    """
    try:
        cookies = db.get_all_cookies() or {}
    except Exception:
        cookies = {}
    if cookies:
        return sorted(cookies.keys())[0]
    with db.lock:
        db.conn.execute(
            "INSERT OR REPLACE INTO cookies (id, value, user_id) VALUES (?, ?, ?)",
            ("TEST-F10-COOKIE", "unb=3346603064; cookie2=fake; _m_h5_tk=fake_1", 1),
        )
        db.conn.commit()
    return "TEST-F10-COOKIE"


def _candidate(order_id: str, platform_status: str, **overrides) -> dict:
    candidate = {
        "order_id": order_id,
        "item_id": "ITEM-F10",
        "buyer_id": "700010",
        "buyer_nick": "TEST-F10-BUYER",
        "sid": "TEST-F10-SID",
        "amount": "7.00",
        "order_status": platform_status,
        "platform_created_at": "2026-09-22 04:49:15",
        "platform_paid_at": "2026-09-22 04:50:00",
        "platform_completed_at": "2026-09-22 05:10:43",
    }
    candidate.update(overrides)
    return candidate


class TestRecentWatchdogStatusContract(unittest.TestCase):
    """源码级守卫：补录分支不许被替换掉，纠正分支必须走合并规则。"""

    @classmethod
    def setUpClass(cls):
        with open(APP, "r", encoding="utf-8") as fh:
            cls.raw = fh.read()

    def test_scan_window_covers_delayed_receipts(self):
        """★ 实证：买家**延迟几天**才确认收货时，10 单窗口会把那单挤出去。

        2026-09-23 实测两单（09-16 下单 / 09-21 完成、09-10 下单 / 09-20 完成）
        一直停在 shipped，自动补评价永远看不到 → 窗口不得低于 30。
        """
        signature = re.search(
            r"async def _recover_recent_missing_orders\(self, max_orders: int = (\d+)\)", self.raw)
        self.assertIsNotNone(signature, "找不到巡检函数签名")
        self.assertGreaterEqual(int(signature.group(1)), 30, "巡检窗口默认值至少 30 单")
        call = re.search(r"_recover_recent_missing_orders\(max_orders=(\d+)\)", self.raw)
        self.assertIsNotNone(call, "找不到常驻调用点")
        self.assertGreaterEqual(int(call.group(1)), 30, "常驻调用点的窗口至少 30 单")

    def test_missing_order_branch_survives(self):
        body = watchdog_body()
        self.assertIn("if not existing_order:", body, "补录漏单的分支必须保留")
        self.assertIn("近期订单巡检补录漏单", body, "补录仍要有可观测日志")

    def test_existing_order_branch_reconciles_status(self):
        body = watchdog_body()
        self.assertIn("_resolve_external_order_status", body,
                      "已存在的单必须走合并规则（拒绝降级/未知状态）")
        self.assertIn(RECONCILE_LOG, body, "纠正状态要有可观测日志")
        self.assertIn("_save_recent_order_candidate", body,
                      "写库仍复用候选落地函数（platform_completed_at 才会一起落库）")


@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestRecentWatchdogStatusRuntime(unittest.TestCase):

    def _run(self, orders, candidates, *, max_orders=10):
        """建订单 -> 回放假候选 -> 跑一轮巡检，返回 {order_id: 行} 与 recovered。"""

        async def body(server, live):
            import importlib
            db = importlib.import_module("db_manager").db_manager
            live.cookie_id = _pick_cookie_id(db)
            live._recent_order_watchdog_disabled_until = 0

            for order in orders:
                db.insert_or_update_order(cookie_id=live.cookie_id, **order)

            _FakeHistoryFetcher.candidates = candidates
            with mock.patch("utils.order_history_sync.OrderHistoryPageFetcher", _FakeHistoryFetcher):
                recovered = await live._recover_recent_missing_orders(max_orders=max_orders)

            return {
                "recovered": recovered,
                "rows": {c["order_id"]: (db.get_order_by_id(c["order_id"]) or {}) for c in candidates},
            }

        return asyncio.run(run_with_server(build_live, body, total_timeout=90.0))

    def test_platform_completed_reaches_existing_shipped_order(self):
        """★ 主症状：买家已收货（平台「交易成功」）→ 本地 shipped 必须被纠正成 completed。"""
        r = self._run(
            [{"order_id": "TEST-F10-A", "item_id": "ITEM-F10", "buyer_id": "700010",
              "order_status": "shipped", "amount": "7.00"}],
            [_candidate("TEST-F10-A", "交易成功")],
        )
        row = r["rows"]["TEST-F10-A"]
        self.assertEqual(row.get("order_status"), "completed",
                         "★ 平台已完成必须写回本地的 shipped 单（否则自动补评价永不触发）")
        self.assertEqual(row.get("platform_completed_at"), "2026-09-22 05:10:43",
                         "platform_completed_at 要一起落库 —— 自动补评价的 10 天回溯窗口用它")
        self.assertGreaterEqual(r["recovered"], 1, "纠正应计入本轮巡检的处理数")

    def test_english_completed_alias_also_works(self):
        """平台侧也可能是英文别名（ORDER_STATUS_ALIASES 里的 completed）。"""
        r = self._run(
            [{"order_id": "TEST-F10-B", "item_id": "ITEM-F10", "buyer_id": "700010",
              "order_status": "shipped", "amount": "7.00"}],
            [_candidate("TEST-F10-B", "completed")],
        )
        self.assertEqual(r["rows"]["TEST-F10-B"].get("order_status"), "completed")

    def test_pending_ship_must_not_downgrade_local_shipped(self):
        """★ 阴性对照：平台还停在「待发货」时，本地的 shipped 绝不能被降级。"""
        r = self._run(
            [{"order_id": "TEST-F10-C", "item_id": "ITEM-F10", "buyer_id": "700010",
              "order_status": "shipped", "amount": "7.00"}],
            [_candidate("TEST-F10-C", "待发货", platform_completed_at=None)],
        )
        self.assertEqual(r["rows"]["TEST-F10-C"].get("order_status"), "shipped",
                         "低优先级状态不得覆盖本地已发货")
        self.assertEqual(r["recovered"], 0, "没有真正的状态变化就不该算作已处理")

    def test_missing_order_is_still_inserted(self):
        """回归：本地没有的单仍然要被补录（别把原来的用途改坏）。"""
        r = self._run([], [_candidate("TEST-F10-D", "交易成功")])
        row = r["rows"]["TEST-F10-D"]
        self.assertEqual(row.get("order_status"), "completed", "补录的单要带上平台状态")
        self.assertGreaterEqual(r["recovered"], 1, "补录仍应计数")

    def test_unchanged_status_writes_nothing(self):
        """已 completed 的单再来一次同样的平台状态：不重复计数。"""
        r = self._run(
            [{"order_id": "TEST-F10-E", "item_id": "ITEM-F10", "buyer_id": "700010",
              "order_status": "completed", "amount": "7.00"}],
            [_candidate("TEST-F10-E", "交易成功", platform_completed_at=None)],
        )
        self.assertEqual(r["rows"]["TEST-F10-E"].get("order_status"), "completed")
        self.assertEqual(r["recovered"], 0, "状态没变就不该算作已处理")


def tearDownModule():
    """模块级清理（★ 与 F7 用例同款：装在类上容易装错类，模块级必然执行）。"""
    try:
        import importlib
        from l4_test_cleanup import purge_all
        purge_all(importlib.import_module("db_manager").db_manager)
    except Exception:
        pass


if __name__ == "__main__":
    unittest.main(verbosity=2)
