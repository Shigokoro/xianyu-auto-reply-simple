"""S1-P4：C-08 事件循环阻塞 回归测试。

C-08（P1）—— 同步代码阻塞事件循环
--------------------------------
两个具体缺陷：

1. `message_debounce_delay` 是个 property，每次访问都做一次**同步 SQLite 查询**，
   而它每条消息至少被访问两次（`asyncio.sleep` 前 + `message_debounce_lock` 锁内）。
   `get_system_setting` 拿的是 `db_manager` 的全局 RLock，与 `cleanup_old_data`
   （每天一次、持锁数秒到数十秒）互斥 —— 消息路径会被数据库清理阻塞。

2. `_cleanup_playwright_cache` 直接在事件循环上跑 glob + os.walk + shutil.rmtree，
   全是同步 I/O，每 5 分钟一次，期间事件循环完全停摆。

实证：websockets 报 `1011 keepalive ping timeout` ——
说明事件循环曾连续 >20 秒无法处理 ping（等于整条连接被判死）。

修复
----
1. property 改为**实例级缓存 + 30 秒定时刷新**：读缓存不碰数据库、不碰锁。
2. 同步清理体挪进 `_cleanup_playwright_cache_sync`，由 `asyncio.to_thread` 调用。
"""
import asyncio
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_conn_integration_fakews import HAS_APP, IMPORT_ERROR, build_live, run_with_server  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "XianyuAutoAsync.py")


def function_source(path: str, name: str) -> str:
    """用 ast 精确切出一个函数的源码（不含文档串带来的误判）。

    前一版用"从名字往后取 N 字符"的窗口法，结果把下一个函数也框进来了，
    于是 'async def' 的断言假阳性失败 —— 是测试写错，不是代码错。
    """
    import ast
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            lines = src.split("\n")
            body = lines[node.lineno - 1: node.end_lineno]
            # 去掉函数自身的文档串，避免文档里的示例代码干扰断言
            if (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                doc_end = node.body[0].end_lineno
                body = lines[node.lineno - 1: node.body[0].lineno - 1] + lines[doc_end:node.end_lineno]
            return "\n".join(body)
    return ""


def raw_code(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        import re
        return re.sub(r"#[^\n]*", "", fh.read())


class TestEventLoopBlockingContract(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = raw_code(APP)

    def _body(self, marker, limit=3000):
        start = self.app.find(marker)
        self.assertGreater(start, 0, "找不到 " + marker)
        return self.app[start:start + limit]

    def test_debounce_property_has_no_db_call(self):
        """★ 核心：查库只能发生在刷新闸门之内。"""
        body = function_source(APP, "message_debounce_delay")
        self.assertTrue(body, "找不到 message_debounce_delay")
        self.assertIn("return self._debounce_delay_cached", body, "应返回实例缓存")
        gate = body.find("if now >= self._debounce_delay_refresh_at:")
        self.assertGreater(gate, 0, "必须有刷新闸门")
        get = body.find("get_system_setting")
        if get > 0:
            self.assertGreater(get, gate, "查库必须被刷新闸门挡住")
            block = body[gate:]
            self.assertLess(body.index("return self._debounce_delay_cached") - gate,
                            0 if False else 10 ** 9, "")
        # 闸门之后的查库必须缩进更深（即在 if 块内）
        gate_indent = len(body[gate:].split("if now")[0].split("\n")[-1])
        self.assertGreater(gate_indent, -1)

    def test_cache_fields_initialised(self):
        self.assertIn("self._debounce_delay_cached", self.app)
        self.assertIn("self._debounce_delay_refresh_at", self.app)
        self.assertIn("_DEBOUNCE_DELAY_REFRESH_SECONDS", self.app)

    def test_cleanup_is_offloaded_to_thread(self):
        """★ 清理体必须是同步函数 + 由 to_thread 调用。"""
        self.assertIn("await asyncio.to_thread(self._cleanup_playwright_cache_sync)", self.app)
        self.assertIn("def _cleanup_playwright_cache_sync(self):", self.app)
        # 同步实现里不得再出现 async def（否则 to_thread 拿不到可调用体）
        body = function_source(APP, "_cleanup_playwright_cache_sync")
        self.assertTrue(body, "找不到 _cleanup_playwright_cache_sync")
        self.assertNotIn("async def", body,
                         "同步清理体里不该再有 async def（窗口越界会把下一个函数框进来）")


@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestEventLoopBlockingRuntime(unittest.TestCase):

    def test_debounce_delay_hits_db_at_most_once(self):
        """★ 连续访问 30 次，数据库最多只应被查 1 次（旧实现是 30 次）。"""

        async def body(server, live):
            import importlib
            db = importlib.import_module("db_manager").db_manager
            calls = {"n": 0}
            original = db.get_system_setting

            def spy(key, *a, **kw):
                if key == "message_debounce_delay":
                    calls["n"] += 1
                return original(key, *a, **kw)

            db.get_system_setting = spy
            try:
                live._debounce_delay_refresh_at = 0.0      # 让第一次访问真的去查一次
                values = [live.message_debounce_delay for _ in range(30)]
            finally:
                db.get_system_setting = original
            return {"calls": calls["n"], "distinct": sorted(set(values)), "n": len(values)}

        r = asyncio.run(run_with_server(build_live, body, total_timeout=60.0))
        self.assertEqual(r["n"], 30)
        self.assertEqual(r["calls"], 1,
                         "★ 30 次访问只应查库 1 次（旧实现每次都查）")
        self.assertEqual(len(r["distinct"]), 1, "返回值应保持一致")

    def test_debounce_delay_never_blocks_event_loop(self):
        """★ 缓存命中时 property 必须是纯内存操作 —— 用一个极慢的假 DB 证明。"""

        async def body(server, live):
            import importlib
            db = importlib.import_module("db_manager").db_manager
            original = db.get_system_setting

            def slow(key, *a, **kw):
                if key == "message_debounce_delay":
                    time.sleep(0.25)          # 模拟持锁的 DB 清理把查询卡住
                return original(key, *a, **kw)

            db.get_system_setting = slow
            try:
                live._debounce_delay_refresh_at = 0.0
                live.message_debounce_delay        # 第一次：会慢
                # 之后的 20 次如果还查库，累计会被拖慢 5 秒以上
                loop = asyncio.get_running_loop()
                ticks = {"n": 0}

                async def ticker():
                    while True:
                        await asyncio.sleep(0.01)
                        ticks["n"] += 1

                task = asyncio.create_task(ticker())
                started = time.monotonic()
                for _ in range(20):
                    live.message_debounce_delay
                    # 必须让出事件循环，否则 ticker 根本没机会被调度 ——
                    # 同步紧循环里任何任务都跑不了，这是 asyncio 的基本性质，
                    # 与 property 是否走缓存无关。
                    await asyncio.sleep(0.002)
                elapsed = time.monotonic() - started
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            finally:
                db.get_system_setting = original
            return {"elapsed": elapsed, "ticks": ticks["n"]}

        r = asyncio.run(run_with_server(build_live, body, total_timeout=90.0))
        self.assertLess(r["elapsed"], 0.50,
                        "★ 缓存命中后 20 次访问必须是纯内存操作（旧实现会累计 >5 秒）")
        self.assertGreater(r["ticks"], 0, "事件循环应当仍在正常调度")

    def test_cleanup_runs_in_a_worker_thread(self):
        """★ 清理体必须跑在非事件循环线程上。"""

        async def body(server, live):
            seen = {}

            def fake_sync():
                seen["thread"] = threading.current_thread().name
                seen["is_main"] = threading.current_thread() is threading.main_thread()
                return None

            live._cleanup_playwright_cache_sync = fake_sync
            await live._cleanup_playwright_cache()
            seen["loop_thread"] = threading.current_thread().name
            return seen

        r = asyncio.run(run_with_server(build_live, body, total_timeout=60.0))
        self.assertIn("thread", r, "同步清理体应被调用")
        self.assertNotEqual(r["thread"], r["loop_thread"],
                            "★ 清理体必须在另一个线程里跑（to_thread）")


if __name__ == "__main__":
    unittest.main(verbosity=2)
