"""conn.session.liveness_watchdog_loop 的行为测试（C-02 的执行体）。

这里不碰 XianyuLive、不碰网络：探针、sleep、重连回调全部注入。
LivenessPolicy 的纯逻辑已在 test_conn_session.py 覆盖，本文件测的是
"按节拍采样 → 问策略 → 该动手才动手"这段执行逻辑。
"""
import asyncio
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from conn.session import (  # noqa: E402
    LivenessPolicy,
    LivenessProbe,
    SessionMetrics,
    liveness_watchdog_loop,
)


async def _no_delay(_seconds):
    await asyncio.sleep(0)


async def run_loop(probes, max_ticks=6):
    """跑 N 拍看门狗，返回 (metrics, reconnect_reasons)。"""
    policy = LivenessPolicy(heartbeat_interval=15.0, heartbeat_timeout=5.0, grace_period=120.0)
    metrics = SessionMetrics()
    reasons = []
    calls = {"n": 0}
    seq = list(probes)
    state = {"v": seq[0]}

    def probe():
        idx = min(calls["n"], len(seq) - 1)
        state["v"] = seq[idx]
        calls["n"] += 1
        return state["v"]

    async def on_reconnect(reason):
        reasons.append(reason)
        return True

    await liveness_watchdog_loop(
        policy=policy,
        metrics=metrics,
        probe=probe,
        on_reconnect=on_reconnect,
        check_interval=0.0,
        should_stop=lambda: calls["n"] >= max_ticks,
        sleep=_no_delay,
    )
    return metrics, reasons


def healthy_probe():
    now = time.time()
    return LivenessProbe(connected_at=now - 3600.0, last_heartbeat_response=now - 2.0)


def stale_probe():
    now = time.time()
    return LivenessProbe(connected_at=now - 3600.0, last_heartbeat_response=now - 600.0)


def dropping_probe():
    """前 N 次健康，之后心跳失联。"""
    now = time.time()
    return LivenessProbe(connected_at=now - 3600.0, last_heartbeat_response=now - 2.0)


class TestWatchdogLoop(unittest.TestCase):

    def test_idle_healthy_account_is_never_reconnected(self):
        """★ C-02 核心断言：冷清账号不能被自掐（旧代码在这里每 30 分钟掐一次）。"""
        metrics, reasons = asyncio.run(run_loop([healthy_probe()] * 20, max_ticks=20))
        self.assertEqual(reasons, [], "心跳健康时不应发起任何重连")
        self.assertEqual(metrics.reconnects_self_inflicted, 0)
        self.assertEqual(metrics.reconnects_heartbeat_stale, 0)
        self.assertEqual(metrics.watchdog_ticks, 20)
        self.assertEqual(metrics.watchdog_idle_skips, 20)
        # 验收门断言也必须过
        metrics.assert_no_self_inflicted_reconnect()

    def test_heartbeat_stale_triggers_reconnect(self):
        """★ 旧代码在这里 continue 跳过 —— 被顶号/半死连接永远发现不了。"""
        metrics, reasons = asyncio.run(run_loop([stale_probe()], max_ticks=1))
        self.assertEqual(len(reasons), 1)
        self.assertIn("心跳失联", reasons[0])
        self.assertEqual(metrics.reconnects_heartbeat_stale, 1)
        self.assertEqual(metrics.reconnects_self_inflicted, 0)

    def test_transition_healthy_to_stale(self):
        probes = [healthy_probe()] * 3 + [stale_probe()] * 3
        metrics, reasons = asyncio.run(run_loop(probes, max_ticks=6))
        self.assertEqual(len(reasons), 3, "后三拍应各触发一次")
        self.assertEqual(metrics.watchdog_idle_skips, 3)
        self.assertEqual(metrics.reconnects_heartbeat_stale, 3)

    def test_grace_period_suppresses_action(self):
        now = time.time()
        fresh = LivenessProbe(connected_at=now - 5.0, last_heartbeat_response=None)
        metrics, reasons = asyncio.run(run_loop([fresh] * 5, max_ticks=5))
        self.assertEqual(reasons, [], "宽限期内不应动作")
        self.assertEqual(metrics.reconnects_heartbeat_stale, 0)

    def test_disconnected_is_skipped(self):
        now = time.time()
        off = LivenessProbe(connected_at=None, last_heartbeat_response=None, is_connected=False)
        metrics, reasons = asyncio.run(run_loop([off] * 5, max_ticks=5))
        self.assertEqual(reasons, [])
        self.assertEqual(metrics.watchdog_ticks, 0, "未连接时不应计入判定次数")

    def test_probe_exception_does_not_kill_loop(self):
        policy = LivenessPolicy(heartbeat_interval=15.0, heartbeat_timeout=5.0, grace_period=120.0)
        metrics = SessionMetrics()
        calls = {"n": 0}

        def bad_probe():
            calls["n"] += 1
            if calls["n"] <= 3:
                raise RuntimeError("probe exploded")
            return healthy_probe()

        async def on_reconnect(reason):
            return True

        asyncio.run(
            liveness_watchdog_loop(
                policy=policy,
                metrics=metrics,
                probe=bad_probe,
                on_reconnect=on_reconnect,
                check_interval=0.0,
                should_stop=lambda: calls["n"] > 8,
                sleep=_no_delay,
            )
        )
        self.assertGreater(metrics.watchdog_ticks, 0, "探针恢复后应继续工作")

    def test_stop_condition_exits_cleanly(self):
        stopped = {"v": False}

        async def scenario():
            policy = LivenessPolicy(heartbeat_interval=15.0, heartbeat_timeout=5.0, grace_period=120.0)
            metrics = SessionMetrics()
            calls = {"n": 0}

            def probe():
                calls["n"] += 1
                if calls["n"] >= 3:
                    stopped["v"] = True
                return healthy_probe()

            async def on_reconnect(reason):
                return True

            await asyncio.wait_for(
                liveness_watchdog_loop(
                    policy=policy,
                    metrics=metrics,
                    probe=probe,
                    on_reconnect=on_reconnect,
                    check_interval=0.0,
                    should_stop=lambda: stopped["v"],
                    sleep=_no_delay,
                ),
                timeout=2.0,
            )
            return calls["n"]

        n = asyncio.run(scenario())
        self.assertGreater(n, 0)

    def test_loop_body_is_reused_by_the_app(self):
        """确认 XianyuAutoAsync 真的调用了这个函数，而不是留着自己那份旧实现。"""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "XianyuAutoAsync.py"), "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("liveness_watchdog_loop", src, "应用未接线到 conn.session.liveness_watchdog_loop")


if __name__ == "__main__":
    unittest.main(verbosity=2)
