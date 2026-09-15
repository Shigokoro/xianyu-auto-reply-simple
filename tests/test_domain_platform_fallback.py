"""S1 域层：F7 订单状态的接口兜底接入自动链路 回归测试。

F7（P1）
--------
`fetch_platform_order_status` 此前**只**被 `/api/orders/{id}/refresh` 调用 ——
也就是只有人工点「刷新」才会走接口兜底。其余自动链路（详情刷新、状态信号强刷、
_recover_stale_unsettled_orders、_recover_recent_missing_orders、历史同步）
都只调 fetch_order_detail_info。

页面解析一旦持续失败，状态就永久停更；自动评价（要求 completed）也跟着永不执行。

生产实证：订单 5125871666408017934 平台侧 2026-08-04 已完成，
本地一直是 shipped、is_rated=0；
该账号当日 91 次详情解析为 unknown，而自动链路又不会去查订单列表接口。

修复
----
新增 `_platform_status_fallback(order_id, *, context)`，在**详情链路内部**兜底，
于是所有调用 fetch_order_detail_info 的自动链路自动受益：
  * 详情页状态解析为 unknown 时调用；
  * 详情页整体获取失败时调用。

两条成本控制：
  1. 只在"确实没拿到状态"时才调用；
  2. 按订单限流（XY_PLATFORM_STATUS_FALLBACK_INTERVAL，默认 1800 秒）——
     兜底要起一个无头浏览器去抓历史订单页，不能每条消息都试。

写入仍走 OrderStatusHandler（★ F9 的收敛原则），并用 to_thread 挪出事件循环（★ C-08）。
"""
import asyncio
import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_conn_integration_fakews import HAS_APP, IMPORT_ERROR, build_live, run_with_server  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "XianyuAutoAsync.py")


def code_without_docstring(path: str, marker: str) -> str:
    """取出 marker 之后的源码并剥掉所有文档字符串。

    断言"这里不该出现某个调用"时，文档里对旧代码的描述会带进那个调用名，
    造成假阳性 —— 本会话已被同类问题绊过三次，统一用这个工具。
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


class TestPlatformFallbackContract(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.raw = open(APP, "r", encoding="utf-8").read()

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
    def test_helper_exists_and_is_rate_limited(self):
        self.assertIn("async def _platform_status_fallback", self.raw)
        body = code_without_docstring(APP, "async def _platform_status_fallback")
        body = body[:body.find("\n    async def fetch_platform_order_status")]
        self.assertIn("_platform_status_fallback_interval", body, "必须有按订单限流")
        self.assertIn("return None", body, "限流命中时必须直接返回 None")
        self.assertIn("fetch_platform_order_status", body, "应调用接口兜底")

    def test_helper_writes_through_state_machine_off_loop(self):
        """★ 与 F9 / C-08 一致：走状态机，且不阻塞事件循环。"""
        body = code_without_docstring(APP, "async def _platform_status_fallback")
        body = body[:body.find("\n    async def fetch_platform_order_status")]
        self.assertIn("order_status_handler", body)
        self.assertIn("update_order_status", body)
        self.assertIn("asyncio.to_thread", body)

    def test_both_failure_paths_call_the_fallback(self):
        """★ 详情页 unknown 与整体失败，两条路都要兜底。"""
        self.assertIn(chr(34) + "详情页状态解析为unknown" + chr(34), self.raw)
        self.assertIn(chr(34) + "详情页获取失败" + chr(34), self.raw)
        self.assertGreaterEqual(self.raw.count("await self._platform_status_fallback("), 2,
                                "两处调用点都应在")

    def test_interval_is_configurable(self):
        self.assertIn("XY_PLATFORM_STATUS_FALLBACK_INTERVAL", self.raw)


@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestPlatformFallbackRuntime(unittest.TestCase):

    def test_rate_limit_blocks_second_call(self):
        """★ 限流：同一订单在间隔内第二次调用不得再打接口。"""

        async def body(server, live):
            calls = {"n": 0}

            async def fake_fetch(order_id, max_orders=30):
                calls["n"] += 1
                return "completed", None

            live.fetch_platform_order_status = fake_fetch
            live._platform_status_fallback_times.clear()
            live._platform_status_fallback_interval = 1800.0

            first = await live._platform_status_fallback("TEST-F7-A", context="t")
            second = await live._platform_status_fallback("TEST-F7-A", context="t")
            third = await live._platform_status_fallback("TEST-F7-B", context="t")
            return {
                "first": first, "second": second, "third": third, "calls": calls["n"],
                "times": sorted(live._platform_status_fallback_times.keys()),
            }

        r = asyncio.run(run_with_server(build_live, body, total_timeout=90.0))
        self.assertEqual(r["calls"], 2,
                         "★ 同一订单第二次应被限流跳过；不同订单不受影响")
        self.assertEqual(r["second"], None, "被限流时应返回 None")
        # 注意：这里**不**断言 third 返回了状态 —— 那取决于状态机是否接受写入，
        # 是另一个关注点（已有 F1/F9 的用例覆盖）。本用例只验证限流本身：
        # B 被登记进限流表，说明它没有被限流跳过。
        self.assertIn("TEST-F7-B", r["times"], "另一个订单不应被限流拦住")

    def test_interval_expiry_allows_retry(self):
        async def body(server, live):
            import importlib
            db = importlib.import_module("db_manager").db_manager
            db.insert_or_update_order(
                order_id="TEST-F7-C", item_id="ITEM-F7", buyer_id="700003",
                order_status="pending_ship", cookie_id="default", amount="7.00",
            )
            calls = {"n": 0}

            async def fake_fetch(order_id, max_orders=30):
                calls["n"] += 1
                return "completed", None

            live.fetch_platform_order_status = fake_fetch
            live._platform_status_fallback_times.clear()
            live._platform_status_fallback_interval = 1800.0
            await live._platform_status_fallback("TEST-F7-C", context="t")
            # 把上次时间往前推，模拟间隔已过
            live._platform_status_fallback_times["TEST-F7-C"] = time.time() - 3600
            await live._platform_status_fallback("TEST-F7-C", context="t")
            return {"calls": calls["n"]}

        r = asyncio.run(run_with_server(build_live, body, total_timeout=90.0))
        self.assertEqual(r["calls"], 2, "间隔过后应允许重试")

    def test_no_status_leaves_things_alone(self):
        """接口也没查到状态时不得写库、不得抛异常。"""

        async def body(server, live):
            async def fake_fetch(order_id, max_orders=30):
                return None, None

            live.fetch_platform_order_status = fake_fetch
            live._platform_status_fallback_times.clear()
            result = await live._platform_status_fallback("TEST-F7-D", context="t")
            return {"result": result}

        r = asyncio.run(run_with_server(build_live, body, total_timeout=90.0))
        self.assertIsNone(r["result"])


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
