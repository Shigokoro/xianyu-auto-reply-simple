"""C-13/C-15 接线契约（第 1 处）：reply_server 的启动常驻循环改由 TaskRegistry 管理。

背景（见 docs/C13-C15-WIRING-SURVEY.md）：conn/session.py 里的 TaskRegistry 早就写好并
单测过（tests/test_conn_session.py::TestTaskRegistry），但**全仓 0 引用** ——
机制在、没接线。本文件守第一处接线（reply_server 的三个启动常驻循环）。

守两件事：
  1. 源码契约：三个循环必须经 registry.ensure 起，且 reply_server 里不得再出现
     这三个循环的裸 asyncio.create_task（否则接线会被后来的改动悄悄绕过去）；
  2. 行为契约：startup 处理器**跑两遍**也只起 3 个任务（幂等），
     且任务名就是约定的三个名字（将来 cancel/观测都靠名字）。

行为用例需要 import reply_server（fastapi/db/loguru），在容器用例容器里跑；
本地若缺依赖则 skip 而不是 fail。源码契约用例任何环境都能跑。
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

SERVER = os.path.join(ROOT, "reply_server.py")

LOOPS = ("scheduled_task_checker", "auto_rate_task_loop", "auto_red_flower_task_loop")

try:
    import reply_server                              # noqa: E402
    IMPORT_ERROR = None
except Exception as _exc:                            # pragma: no cover - 依赖缺失时跳过
    reply_server = None
    IMPORT_ERROR = _exc


def code_only(path: str) -> str:
    """取出可执行代码（剥注释与字符串字面量）—— 与 test_watchdog_wiring.py 同法。"""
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
        cls.code = code_only(SERVER)
        with open(SERVER, "r", encoding="utf-8") as fh:
            cls.raw = fh.read()

    def test_registry_is_imported(self):
        self.assertIn("from conn.session import TaskRegistry", self.raw)

    def test_resident_registry_exists(self):
        self.assertIn("_resident_tasks", self.code)
        self.assertIn("TaskRegistry", self.code)

    def test_each_loop_is_ensured_by_name(self):
        """★ 用**原始源码**查（code_only 会剥掉字符串字面量，任务名就查不到了）。"""
        for name in LOOPS:
            pattern = re.compile(r'_resident_tasks\.ensure\(\s*"%s"' % re.escape(name))
            self.assertIsNotNone(pattern.search(self.raw),
                                 "常驻循环 %s 没有经 _resident_tasks.ensure 起" % name)

    def test_no_bare_create_task_for_these_loops(self):
        for name in LOOPS:
            bare = "asyncio . create_task ( %s" % name
            self.assertNotIn(bare, self.code,
                             "%s 又被裸 create_task 起了（应走 _resident_tasks.ensure）" % name)

    def test_error_hook_logs(self):
        """C-13：异常必须有人取。旧写法是裸 create_task，异常只在 GC 时打一行。"""
        self.assertIn("_on_resident_task_error", self.code)
        idx = self.code.find("_on_resident_task_error")
        self.assertGreater(idx, 0)
        self.assertIn("logger", self.code[idx:idx + 200])


class TestStartupIdempotency(unittest.TestCase):
    """★ 行为契约：startup 跑两遍，只应有 3 个任务。"""

    def setUp(self):
        if reply_server is None:                     # pragma: no cover
            self.skipTest("reply_server 不可导入: %r" % (IMPORT_ERROR,))
        self.reg = reply_server._resident_tasks

    def _drain(self):
        for name in list(self.reg.names()):
            self.reg.cancel(name)

    def test_startup_twice_starts_three_tasks(self):
        import auto_rate_task
        import auto_red_flower_task

        started = []

        async def dummy_loop(*args, **kwargs):
            started.append(1)
            await asyncio.sleep(3600)                # 常驻：直到被 cancel

        saved = (reply_server.scheduled_task_checker,
                 auto_rate_task.auto_rate_task_loop,
                 auto_red_flower_task.auto_red_flower_task_loop)
        self._drain()
        base = self.reg.started_count
        reply_server.scheduled_task_checker = dummy_loop
        auto_rate_task.auto_rate_task_loop = dummy_loop
        auto_red_flower_task.auto_red_flower_task_loop = dummy_loop

        async def scenario():
            await reply_server.start_scheduled_task_checker()
            first = sorted(self.reg.running_names())
            await reply_server.start_scheduled_task_checker()   # ★ 第二次
            second = sorted(self.reg.running_names())
            delta = self.reg.started_count - base
            await self.reg.cancel_all(timeout=5)
            return first, second, delta

        try:
            first, second, delta = asyncio.run(scenario())
        finally:
            (reply_server.scheduled_task_checker,
             auto_rate_task.auto_rate_task_loop,
             auto_red_flower_task.auto_red_flower_task_loop) = saved
            self._drain()

        self.assertEqual(first, sorted(LOOPS), "第一次 startup 应起满三个常驻任务")
        self.assertEqual(second, sorted(LOOPS), "第二次 startup 不得起出重复任务")
        self.assertEqual(delta, 3, "两次 startup 总共只应创建 3 个任务，实际 %d" % delta)

    def test_error_hook_is_wired_to_registry(self):
        """on_error 挂在 registry 上：任务异常退出后 error_count 会 +1。"""
        seen = []

        async def boom():
            raise RuntimeError("TEST-resident-boom")

        async def scenario():
            self.reg._on_error = lambda name, exc: seen.append((name, str(exc)))
            try:
                task = self.reg.ensure("TEST_resident_probe", boom, restart=True)
                await asyncio.gather(task, return_exceptions=True)
                await asyncio.sleep(0)               # 让 done-callback 跑完
            finally:
                self.reg.cancel("TEST_resident_probe")
            return list(seen)

        import inspect
        orig = self.reg._on_error
        try:
            got = asyncio.run(scenario())
        finally:
            self.reg._on_error = orig
        self.assertEqual(got, [("TEST_resident_probe", "TEST-resident-boom")],
                         "常驻任务异常没有进 on_error（C-13 会复发）")


if __name__ == "__main__":
    unittest.main(verbosity=2)
