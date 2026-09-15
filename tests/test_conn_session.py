"""conn/session.py 的单元测试。

重点是把 C-01 / C-02 / C-06 / C-07 / C-13 / C-15 / F-1 每一条都钉成回归用例。
"""
import asyncio
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from conn.session import (  # noqa: E402
    ConnectionGuard,
    LivenessPolicy,
    LivenessVerdict,
    ManualVerificationGate,
    NoActiveConnection,
    SessionMetrics,
    TaskRegistry,
)


class TestLivenessPolicy(unittest.TestCase):
    """★ C-02 回归：旧实现把判据搞反了。"""

    def setUp(self):
        self.p = LivenessPolicy(heartbeat_interval=15.0, heartbeat_timeout=5.0, grace_period=60.0)

    def test_stale_timeout_is_derived(self):
        # 与线上配置一致：HEARTBEAT_TIMEOUT=5, HEARTBEAT_INTERVAL=15
        # 旧代码 XianyuAutoAsync.py:1531 -> max(timeout*2, interval*3) = max(10, 45) = 45
        self.assertEqual(self.p.heartbeat_stale_timeout, 45.0)

    def test_business_idle_with_healthy_heartbeat_is_NOT_a_reconnect(self):
        """旧代码：业务空闲 1800s -> 无条件掐连接（全天 28 次自伤）。新代码：什么都不做。"""
        now = 10000.0
        v = self.p.evaluate(
            now=now,
            connected_at=now - 7200.0,           # 连了 2 小时
            last_heartbeat_response=now - 3.0,   # 3 秒前刚收到心跳应答
        )
        self.assertEqual(v, LivenessVerdict.HEALTHY)
        self.assertFalse(self.p.should_reconnect(v))

    def test_heartbeat_stale_must_reconnect(self):
        """旧代码：if heartbeat_age > stale: continue —— 最危险的场景被跳过。新代码：必须重连。"""
        now = 10000.0
        v = self.p.evaluate(
            now=now,
            connected_at=now - 600.0,
            last_heartbeat_response=now - 300.0,  # 5 分钟没应答
        )
        self.assertEqual(v, LivenessVerdict.HEARTBEAT_STALE)
        self.assertTrue(self.p.should_reconnect(v))

    def test_never_received_heartbeat_becomes_stale(self):
        now = 10000.0
        # 宽限期内先不算故障
        v = self.p.evaluate(now=now, connected_at=now - 10.0, last_heartbeat_response=None)
        self.assertEqual(v, LivenessVerdict.IN_GRACE)
        # 超过 stale 窗口仍未收到过 -> 假在线
        v = self.p.evaluate(now=now, connected_at=now - 120.0, last_heartbeat_response=None)
        self.assertEqual(v, LivenessVerdict.HEARTBEAT_STALE)

    def test_grace_period(self):
        now = 10000.0
        v = self.p.evaluate(now=now, connected_at=now - 5.0, last_heartbeat_response=now - 1.0)
        self.assertEqual(v, LivenessVerdict.IN_GRACE)
        self.assertFalse(self.p.should_reconnect(v))

    def test_not_connected(self):
        v = self.p.evaluate(now=10000.0, connected_at=None, last_heartbeat_response=None)
        self.assertEqual(v, LivenessVerdict.NOT_CONNECTED)
        self.assertFalse(self.p.should_reconnect(v))

    def test_explicit_reconnect_wins(self):
        now = 10000.0
        v = self.p.evaluate(
            now=now, connected_at=now - 10.0, last_heartbeat_response=now - 1.0, explicit_reconnect=True
        )
        self.assertEqual(v, LivenessVerdict.RECONNECT)


class TestRealConfigRegression(unittest.TestCase):
    """用**线上真实配置**复现 C-02 的两个错误分支，钉成回归。"""

    # XianyuAutoAsync.py:2101-2102 实测值
    REAL_GRACE = max(15 * 4, 120)                 # 120
    REAL_WATCHDOG_TIMEOUT = 1800                  # 业务空闲阈值

    def policy(self):
        return LivenessPolicy(heartbeat_interval=15.0, heartbeat_timeout=5.0, grace_period=self.REAL_GRACE)

    def test_cold_but_healthy_account_is_not_reconnected(self):
        """旧代码在这个场景下每 30 分钟掐一次连接，全天 28 次。"""
        p = self.policy()
        now = 100000.0
        verdict = p.evaluate(
            now=now,
            connected_at=now - 7200.0,            # 已连 2 小时
            last_heartbeat_response=now - 2.0,    # 心跳一直正常
        )
        # 业务空闲 = 2 小时 > 1800s 阈值，但心跳健康
        self.assertEqual(verdict, LivenessVerdict.HEALTHY)
        self.assertFalse(p.should_reconnect(verdict))

    def test_tcp_half_dead_is_now_detected(self):
        """旧代码 heartbeat_age > stale 时 continue —— 被顶号/静默失联永不处理。"""
        p = self.policy()
        now = 100000.0
        verdict = p.evaluate(
            now=now,
            connected_at=now - 7200.0,
            last_heartbeat_response=now - 120.0,  # 2 分钟没应答（> 45s）
        )
        self.assertEqual(verdict, LivenessVerdict.HEARTBEAT_STALE)
        self.assertTrue(p.should_reconnect(verdict))


class TestTaskRegistry(unittest.TestCase):

    def test_ensure_is_idempotent(self):
        async def scenario():
            calls = []

            async def body():
                calls.append(1)
                await asyncio.sleep(0.3)

            reg = TaskRegistry()
            t1 = reg.ensure("hb", body)
            await asyncio.sleep(0)   # 让协程真正开始执行，否则 calls 还是空的
            t2 = reg.ensure("hb", body)
            same = t1 is t2
            n = len(calls)
            await reg.cancel_all()
            return same, n, len(calls)

        same, started, total = asyncio.run(scenario())
        self.assertTrue(same, "重复 ensure 不应重复启动")
        self.assertEqual(started, 1)
        self.assertEqual(total, 1)

    def test_restart_replaces_task(self):
        async def scenario():
            reg = TaskRegistry()

            async def slow():
                await asyncio.sleep(10)

            t1 = reg.ensure("hb", slow)
            t2 = reg.ensure("hb", slow, restart=True)
            replaced = t1 is not t2
            await asyncio.sleep(0)
            t1_cancelled = t1.cancelled() or t1.cancelling() > 0 or t1.done()
            await reg.cancel_all()
            return replaced, t1_cancelled

        replaced, cancelled = asyncio.run(scenario())
        self.assertTrue(replaced)
        self.assertTrue(cancelled, "restart 应先取消旧任务")

    def test_replace_group_stops_old_workers(self):
        """C-15：旧实现 self.message_workers = [] 直接丢引用，旧 worker 变孤儿。"""

        async def scenario():
            reg = TaskRegistry()

            async def worker():
                await asyncio.sleep(10)

            first = reg.replace_group("worker-", [worker, worker])
            second = reg.replace_group("worker-", [worker, worker, worker])
            await asyncio.sleep(0)
            old_done = all(t.cancelled() or t.cancelling() > 0 or t.done() for t in first)
            names = reg.running_names()
            await reg.cancel_all()
            return old_done, names

        old_done, names = asyncio.run(scenario())
        self.assertTrue(old_done, "旧 worker 必须被取消")
        self.assertEqual(len(names), 3)
        self.assertTrue(all(n.startswith("worker-") for n in names))

    def test_task_exception_is_reported_not_swallowed(self):
        """C-13：旧 _create_tracked_task 只 discard，异常无人取。"""
        seen = []

        async def scenario():
            reg = TaskRegistry(on_error=lambda name, exc: seen.append((name, str(exc))))

            async def boom():
                raise ValueError("kaboom")

            reg.ensure("bad", boom)
            await asyncio.sleep(0.05)
            await reg.cancel_all()
            return reg.error_count

        count = asyncio.run(scenario())
        self.assertEqual(count, 1)
        self.assertEqual(seen[0][0], "bad")
        self.assertIn("kaboom", seen[0][1])

    def test_cancel_all_covers_every_task(self):
        """C-07：覆盖全部任务，不依赖手写字段清单。"""

        async def scenario():
            reg = TaskRegistry()

            async def slow():
                await asyncio.sleep(30)

            for n in ("a", "b", "c", "d", "e"):
                reg.ensure(n, slow)
            n = await reg.cancel_all()
            return n, reg.running_names()

        n, running = asyncio.run(scenario())
        self.assertEqual(n, 5)
        self.assertEqual(running, [])

    def test_cancel_prefix(self):
        async def scenario():
            reg = TaskRegistry()

            async def slow():
                await asyncio.sleep(30)

            reg.ensure("hb-0", slow)
            reg.ensure("hb-1", slow)
            reg.ensure("other", slow)
            n = reg.cancel_prefix_sync("hb-")
            names = reg.running_names()
            await reg.cancel_all()
            return n, names

        n, names = asyncio.run(scenario())
        self.assertEqual(n, 2)
        self.assertEqual(names, ["other"])


class TestConnectionGuard(unittest.TestCase):
    """F-1：宁可抛异常，也绝不为同一账号悄悄新建连接。"""

    def test_require_raises_without_connection(self):
        g = ConnectionGuard()
        with self.assertRaises(NoActiveConnection):
            g.require()
        self.assertEqual(g.rejected_count, 1)

    def test_bind_and_require(self):
        g = ConnectionGuard()
        ws = object()
        g.bind(ws)
        self.assertTrue(g.bound)
        self.assertIs(g.require(), ws)
        self.assertTrue(g.is_current(ws))
        self.assertFalse(g.is_current(object()))

    def test_unbind(self):
        g = ConnectionGuard()
        ws = object()
        g.bind(ws)
        g.unbind(ws)
        self.assertFalse(g.bound)
        with self.assertRaises(NoActiveConnection):
            g.require()


class TestManualVerificationGate(unittest.TestCase):
    """C-01：等待必须在连接主循环之外。"""

    def test_open_does_not_block(self):
        gate = ManualVerificationGate(default_timeout=5.0)
        started = time.time()
        gate.open("manual_required_vnc_wait")
        elapsed = time.time() - started
        self.assertLess(elapsed, 0.05, "open() 必须立即返回，不能阻塞")
        self.assertTrue(gate.is_open)
        self.assertEqual(gate.opened_count, 1)
        self.assertGreater(gate.remaining(), 0)

    def test_satisfy(self):
        gate = ManualVerificationGate(default_timeout=5.0)
        gate.open("x")
        self.assertTrue(gate.satisfy("vnc_connected"))
        self.assertFalse(gate.is_open)
        self.assertEqual(gate.satisfied_count, 1)
        self.assertFalse(gate.satisfy(), "重复 satisfy 应为 no-op")

    def test_wait_times_out(self):
        async def scenario():
            gate = ManualVerificationGate(default_timeout=0.05)
            gate.open("x")
            ok = await gate.wait()
            return ok, gate.timed_out_count

        ok, timeouts = asyncio.run(scenario())
        self.assertFalse(ok)
        self.assertEqual(timeouts, 1)

    def test_wait_returns_true_when_satisfied(self):
        async def scenario():
            gate = ManualVerificationGate(default_timeout=5.0)
            gate.open("x")

            async def helper():
                await asyncio.sleep(0.05)
                gate.satisfy()

            asyncio.create_task(helper())
            return await gate.wait()

        self.assertTrue(asyncio.run(scenario()))

    def test_wait_returns_true_when_not_open(self):
        gate = ManualVerificationGate()
        self.assertTrue(asyncio.run(gate.wait()))


class TestSessionMetrics(unittest.TestCase):
    """验收门：连续运行期间自掐重连必须为 0。"""

    def test_no_self_inflicted_reconnect_passes(self):
        m = SessionMetrics()
        m.note_reconnect("heartbeat stale", heartbeat_stale=True)
        m.note_reconnect("connection closed", self_inflicted=False)
        m.assert_no_self_inflicted_reconnect()
        self.assertEqual(m.reconnects_heartbeat_stale, 1)
        self.assertEqual(m.reconnects_external, 1)
        self.assertEqual(m.reconnects_self_inflicted, 0)

    def test_self_inflicted_reconnect_fails_the_gate(self):
        m = SessionMetrics()
        m.note_reconnect("业务消息流长时间只有心跳，疑似假在线", self_inflicted=True)
        with self.assertRaises(AssertionError):
            m.assert_no_self_inflicted_reconnect()

    def test_snapshot_shape(self):
        m = SessionMetrics()
        m.note_reconnect("x", heartbeat_stale=True)
        s = m.snapshot()
        for k in ("connects", "reconnects_self_inflicted", "watchdog_idle_skips", "uptime_seconds"):
            self.assertIn(k, s)
        self.assertIn("x", s["reason_counts"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
