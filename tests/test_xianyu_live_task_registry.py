"""C-13/C-15 接线（第 5 处）：XianyuLive 的账号常驻任务改由 TaskRegistry 管理。

接线前：6 个常驻任务全是裸 asyncio.create_task（心跳 / token 刷新 / 暂停清理 / cookie 刷新
调度 / 业务流看门狗 / cookie 刷新子任务），异常没人取，只靠字段判活。
接线后：命名都是**常量**，所以不存在名字堆积问题。

★ 本文件同时守两件"不能碰"的事：
  1. `_reset_background_tasks` 的语义**不被 registry 覆盖** —— 它只重置心跳，其余 4 个循环
     不依赖 WebSocket、刻意继续跑（该 docstring 是既有契约）；
  2. C-13 点名的 `_create_tracked_task` 必须真的**取异常**（旧写法只 discard）。

刻意保留的裸 create_task（写在这里防止被"顺手改干净"）：
  · _create_tracked_task  —— 多实例追踪机制本身（不是有稳定名字的后台作业）；
  · close_task            —— 局部变量、当场 await wait_for，用完即弃；
  · _delayed_lock_release —— 每 lock_key 一个实例，且该协程自身已有完整 try/except
    （CancelledError + Exception 都记录），异常不会丢；_lock_hold_info 是无界字典，
    按 key 命名反而会让 registry 的名字随订单堆积。
"""
import asyncio
import io
import os
import re
import sys
import tokenize
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

APP = os.path.join(ROOT, "XianyuAutoAsync.py")

NAMES = ["heartbeat", "token_refresh", "cleanup", "cookie_refresh",
         "stream_watchdog", "cookie_refresh_exec"]

try:
    from XianyuAutoAsync import XianyuLive
    IMPORT_ERROR = None
except Exception as _exc:                                    # pragma: no cover
    XianyuLive = None
    IMPORT_ERROR = _exc


def code_only(path: str) -> str:
    """取出可执行代码（剥注释与字符串字面量）—— 与 tests/test_watchdog_wiring.py 同法。"""
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    try:
        skip = {tokenize.COMMENT, tokenize.STRING, tokenize.NL, tokenize.NEWLINE,
                tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING}
        return " ".join(tok.string for tok in tokenize.generate_tokens(io.StringIO(src).readline)
                        if tok.type not in skip)
    except Exception:
        return re.sub(r"#[^\n]*", "", src)


class TestSourceContract(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(APP, "r", encoding="utf-8") as fh:
            cls.raw = fh.read()
        cls.lines = cls.raw.splitlines()

    def test_registry_imported_and_used(self):
        self.assertIn("TaskRegistry", self.raw)
        self.assertIn("self._registry = TaskRegistry(", self.raw)

    def test_six_constant_names_are_ensured(self):
        for name in NAMES:
            pattern = re.compile(r'self\._registry\.ensure\(\s*"%s"' % re.escape(name))
            self.assertIsNotNone(pattern.search(self.raw), "缺少 ensure 名字: " + name)

    def test_reset_background_tasks_semantics_untouched(self):
        """★ registry 不得参与 _reset_background_tasks —— 它只重置心跳。"""
        idx = self.raw.find("def _reset_background_tasks")
        self.assertGreater(idx, 0, "找不到 _reset_background_tasks")
        end = self.raw.find("async def _cancel_background_tasks", idx)
        self.assertGreater(end, idx)
        body = self.raw[idx:end]
        self.assertNotIn("_registry", body, "_reset_background_tasks 里不得出现 registry")
        self.assertNotIn("token_refresh_task.cancel", body, "它不该取消 token 刷新任务")
        self.assertNotIn("stream_watchdog_task.cancel", body, "它不该取消看门狗任务")

    def test_c13_tracked_task_now_retrieves_exception(self):
        self.assertNotIn("add_done_callback(self.background_tasks.discard)", self.raw,
                         "C-13 的旧写法（只 discard 不取异常）又回来了")
        self.assertIn("_on_tracked_task_done", self.raw)
        idx = self.raw.find("def _on_tracked_task_done")
        self.assertGreater(idx, 0)
        body = self.raw[idx:idx + 700]
        self.assertIn("task.exception()", body, "done 回调必须真的取异常")
        self.assertIn("cancelled()", body, "取消不算异常，要先判 cancelled()")
        self.assertIn("tracked_task_errors", body, "异常要计数")

    def test_only_documented_sites_keep_bare_create_task(self):
        """用 tokenize 剥掉字符串/注释后再数 —— 否则 docstring 里那句
        "任何地方都不应再直接 asyncio.create_task(...)" 会被算成一处调用。"""
        code = code_only(APP)
        self.assertEqual(code.count("asyncio . create_task"), 3,
                         "裸 asyncio.create_task 应恰好剩 3 处（追踪机制 / 延迟释放 / 局部关闭任务）")
        for needle in ("asyncio.create_task(coro)",
                       "asyncio.create_task(self._delayed_lock_release(",
                       "close_task = asyncio.create_task("):
            self.assertIn(needle, self.raw, "缺少已登记的豁免点: " + needle)


@unittest.skipUnless(XianyuLive is not None, "XianyuAutoAsync 依赖不可用: %r" % (IMPORT_ERROR,))
class TestTrackedTaskErrorReported(unittest.TestCase):

    def test_exception_is_recorded_and_counted(self):
        """★ C-13 的行为验证：协程抛异常后必须被计数（旧写法什么都不做）。"""

        class _Stub:
            cookie_id = "TEST-stub"

            def __init__(self):
                self.background_tasks = set()
                self.tracked_task_errors = 0

        async def boom():
            raise RuntimeError("TEST-tracked-boom")

        async def scenario():
            stub = _Stub()
            task = asyncio.create_task(boom())
            stub.background_tasks.add(task)
            await asyncio.gather(task, return_exceptions=True)
            XianyuLive._on_tracked_task_done(stub, task)
            await asyncio.sleep(0)
            return len(stub.background_tasks), stub.tracked_task_errors

        left, errors = asyncio.run(scenario())
        self.assertEqual(left, 0, "任务应从 background_tasks 里摘掉")
        self.assertEqual(errors, 1, "异常必须被计数，实际 %d（C-13 会复发）" % errors)

    def test_cancelled_task_is_not_counted_as_error(self):
        class _Stub2:
            cookie_id = "TEST-stub2"

            def __init__(self):
                self.background_tasks = set()
                self.tracked_task_errors = 0

        async def sleeper():
            await asyncio.sleep(3600)

        async def scenario():
            stub = _Stub2()
            task = asyncio.create_task(sleeper())
            stub.background_tasks.add(task)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            XianyuLive._on_tracked_task_done(stub, task)
            return stub.tracked_task_errors

        self.assertEqual(asyncio.run(scenario()), 0, "取消不是异常，不应计数")


if __name__ == "__main__":
    unittest.main(verbosity=2)
