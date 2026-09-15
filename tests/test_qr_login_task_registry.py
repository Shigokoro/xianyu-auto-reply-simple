"""C-13/C-15 接线（第 2 处）：扫码登录后台任务改由 TaskRegistry 管理。

接线前（utils/qr_login.py）的两个真实缺陷：
  · generate_qr_code 里 `asyncio.create_task(self._monitor_qr_status(session_id))`
    —— 引用都没存，会话被 cleanup_expired_sessions 删掉后它仍要轮询最长 5 分钟；
  · verification_task 的"只启动一次"靠字段判活，而该字段会被 _launch_verification_page
    的收尾置 None，并发路径下可能重复起。

接线后命名约定：qr:<session_id>:<kind>（kind = monitor / verify），
于是清理时一次 cancel_prefix 就能把该会话的全部后台任务收干净。

本文件守两件事：源码契约（不得再有裸 create_task + 必须走 registry）与行为契约
（ensure 幂等 / 清理取消两个任务 / 异常进 on_error）。
"""
import asyncio
import io
import os
import sys
import tokenize
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

QR_LOGIN = os.path.join(ROOT, "utils", "qr_login.py")

try:
    from utils.qr_login import QRLoginManager, QRLoginSession   # noqa: E402
    IMPORT_ERROR = None
except Exception as _exc:                                       # pragma: no cover
    QRLoginManager = None
    QRLoginSession = None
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
        import re
        return re.sub(r"#[^\n]*", "", src)


class TestSourceContract(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.code = code_only(QR_LOGIN)
        with open(QR_LOGIN, "r", encoding="utf-8") as fh:
            cls.raw = fh.read()

    def test_no_bare_create_task_left(self):
        self.assertNotIn("asyncio . create_task", self.code,
                         "qr_login 里又有裸 asyncio.create_task（应走 self._tasks.ensure）")

    def test_registry_is_used(self):
        self.assertIn("TaskRegistry", self.code)
        self.assertIn("_tasks . ensure", self.code)
        self.assertIn("cancel_prefix_sync", self.code)

    def test_naming_convention(self):
        self.assertIn("qr:%s:", self.raw, "任务命名前缀必须是 qr:<session_id>:")


@unittest.skipUnless(QRLoginManager is not None, "qr_login 依赖（httpx/qrcode）不可用")
class TestWiringBehavior(unittest.TestCase):

    def setUp(self):
        self.m = QRLoginManager()
        self.s = QRLoginSession("TEST-qr-sid")
        self.m.sessions[self.s.session_id] = self.s

        async def dummy_verify(session_id):
            await asyncio.sleep(3600)

        async def dummy_monitor(session_id):
            await asyncio.sleep(3600)

        self.m._launch_verification_page = dummy_verify
        self.m._monitor_qr_status = dummy_monitor

    def test_ensure_verification_task_is_idempotent(self):
        async def scenario():
            self.m._ensure_verification_task(self.s)
            first = self.s.verification_task
            self.m._ensure_verification_task(self.s)
            second = self.s.verification_task
            running = len(self.m._tasks.running_names())
            started = self.m._tasks.started_count
            await self.m._tasks.cancel_all(timeout=5)
            return first is second, running, started

        same, running, started = asyncio.run(scenario())
        self.assertTrue(same, "第二次 ensure 应复用同一个任务")
        self.assertEqual(running, 1, "同一会话的验证页任务只能有一个")
        self.assertEqual(started, 1, "started_count 应为 1，实际 %d" % started)

    def test_cleanup_cancels_monitor_and_verify(self):
        """★ 旧实现只取消 verification_task；监控任务是孤儿。"""
        async def scenario():
            self.m._tasks.ensure(
                self.m._task_name(self.s.session_id, "monitor"),
                lambda: self.m._monitor_qr_status(self.s.session_id),
            )
            self.m._ensure_verification_task(self.s)
            before = sorted(self.m._tasks.running_names())
            self.m._cleanup_session_assets(self.s)          # 同步方法
            await asyncio.sleep(0)
            after = sorted(self.m._tasks.running_names())
            await self.m._tasks.cancel_all(timeout=5)
            return before, after

        before, after = asyncio.run(scenario())
        self.assertEqual(len(before), 2, "应有 monitor + verify 两个任务，实际 %s" % before)
        self.assertEqual(after, [], "会话清理后该会话的全部后台任务都必须取消，实际 %s" % after)

    def test_errors_go_to_on_error(self):
        async def boom(session_id):
            raise RuntimeError("TEST-qr-boom")

        seen = []
        async def scenario():
            self.m._launch_verification_page = boom
            self.m._tasks._on_error = lambda name, exc: seen.append((name, str(exc)))
            self.m._ensure_verification_task(self.s)
            t = self.s.verification_task
            await asyncio.gather(t, return_exceptions=True)
            await asyncio.sleep(0)
            self.m._tasks.cancel(self.m._task_name(self.s.session_id, "verify"))
            return list(seen)

        got = asyncio.run(scenario())
        self.assertEqual(got, [("qr:TEST-qr-sid:verify", "TEST-qr-boom")],
                         "验证页任务异常没有进 on_error（C-13 会复发）")


if __name__ == "__main__":
    unittest.main(verbosity=2)
