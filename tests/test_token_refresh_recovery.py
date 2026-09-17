"""B-5 回归：token 恢复不能被「保活成功」永久挡住。

背景（2026-09-17 实测，详见 docs/BACKLOG.md B-5）：
  账号「言情诗心」处于 connection_state=connected / 心跳正常 / session_keepalive=success，
  但 has_current_token=false、token_cached=false、message_stream_status=suspended_stale，
  token_age_seconds=15841（4.4 小时）。3 小时内 refresh_token() 被调用 0 次。

  原因在 token_refresh_loop 的控制流：保活成功就 `continue`，
  只有「保活失败且 status==auth_failed」才走 refresh_token()。
  而 keep_session_alive 把 FAIL_SYS_ILLEGAL_ACCESS 归为 api_failed（不在 auth 关键词表里），
  于是从保活恢复成功那一刻起，取令牌这条路就永远走不到了。

本文件钉住新规则：「保活成功 ≠ 有令牌」。
"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from conn.session import (                       # noqa: E402
    KeepaliveAction,
    KEEPALIVE_API_FAILURE_RECOVERY_THRESHOLD,
    decide_keepalive_action,
)


def old_loop_decision(keepalive_ok, keepalive_status):
    """旧逻辑（原样复刻，用于证明本用例有区分度）。"""
    if keepalive_ok:
        return "idle_continue"            # 保活成功 -> 本轮结束，永不取令牌
    if keepalive_status == "auth_failed":
        return "heavy_recovery"
    return "retry_keepalive"


class TestB5Reproduction(unittest.TestCase):
    """★ 复现 B-5 那个状态：保活成功 + 手上没有令牌。"""

    def test_b5_state_now_triggers_recovery(self):
        got = decide_keepalive_action(
            keepalive_ok=True,
            keepalive_status="success",
            has_token=False,                 # <- 实测 has_current_token=false
            token_age_seconds=15841.0,       # <- 实测 token_age_seconds=15841
        )
        self.assertIs(got, KeepaliveAction.HEAVY_RECOVERY,
                      "保活成功但没令牌，必须去取令牌，否则永久假在线")

    def test_old_logic_would_have_stalled(self):
        """★ 阳性对照：同一组输入下旧逻辑判「继续」，证明本用例有区分度。"""
        self.assertEqual(old_loop_decision(True, "success"), "idle_continue")
        self.assertNotEqual(
            old_loop_decision(True, "success"),
            decide_keepalive_action(keepalive_ok=True, keepalive_status="success",
                                    has_token=False, token_age_seconds=15841.0).value,
            "新旧判定必须不同 —— 相同就说明没修到点子上")

    def test_missing_token_with_unknown_age_also_recovers(self):
        """令牌年龄未知（从未成功刷新过）同样要取 —— 否则这个状态没有出路。"""
        self.assertIs(
            decide_keepalive_action(keepalive_ok=True, keepalive_status="success",
                                    has_token=False, token_age_seconds=None),
            KeepaliveAction.HEAVY_RECOVERY)


class TestBoundaries(unittest.TestCase):

    def test_healthy_path_is_untouched(self):
        """有令牌 + 保活成功 -> IDLE（不能因为本次修复变成高频打接口）。"""
        for age in (0.0, 60.0, 3599.0):
            self.assertIs(
                decide_keepalive_action(keepalive_ok=True, keepalive_status="success",
                                        has_token=True, token_age_seconds=age),
                KeepaliveAction.IDLE, "age=%r" % age)

    def test_fresh_token_without_cache_does_not_thrash(self):
        """刚取过（年龄未超阈值）但缓存为空 -> IDLE，不重复打接口。"""
        self.assertIs(
            decide_keepalive_action(keepalive_ok=True, keepalive_status="success",
                                    has_token=False, token_age_seconds=60.0),
            KeepaliveAction.IDLE)

    def test_age_threshold_is_strictly_greater(self):
        common = dict(keepalive_ok=True, keepalive_status="success", has_token=False)
        self.assertIs(decide_keepalive_action(**common, token_age_seconds=3600.0),
                      KeepaliveAction.IDLE)
        self.assertIs(decide_keepalive_action(**common, token_age_seconds=3600.1),
                      KeepaliveAction.HEAVY_RECOVERY)

    def test_auth_failed_still_recovers(self):
        """原有行为必须保持：会话级失效直接重型恢复。"""
        self.assertIs(
            decide_keepalive_action(keepalive_ok=False, keepalive_status="auth_failed",
                                    has_token=True, token_age_seconds=10.0),
            KeepaliveAction.HEAVY_RECOVERY)

    def test_repeated_api_failure_escalates(self):
        """连续 api_failed 达阈值后升级为重型恢复（有界，靠指数退避兜频率）。"""
        make = lambda n: decide_keepalive_action(   # noqa: E731
            keepalive_ok=False, keepalive_status="api_failed",
            has_token=False, token_age_seconds=10.0, consecutive_api_failures=n)
        self.assertIs(make(0), KeepaliveAction.RETRY)
        self.assertIs(make(KEEPALIVE_API_FAILURE_RECOVERY_THRESHOLD - 1), KeepaliveAction.RETRY)
        self.assertIs(make(KEEPALIVE_API_FAILURE_RECOVERY_THRESHOLD), KeepaliveAction.HEAVY_RECOVERY)

    def test_transient_failures_stay_retry(self):
        for st in ("network_failed", "exception", "response_parse_failed", "started", None):
            self.assertIs(
                decide_keepalive_action(keepalive_ok=False, keepalive_status=st,
                                        has_token=True, token_age_seconds=1.0),
                KeepaliveAction.RETRY, repr(st))


class TestLoopWiring(unittest.TestCase):
    """源码守卫：循环必须真的按新规则走，而不是仍然「保活成功就 continue」。"""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "XianyuAutoAsync.py"), encoding="utf-8") as fh:
            src = fh.read()
        start = src.index("async def token_refresh_loop")
        body = src[start:]
        end = body.index("async def ", 10)
        cls.loop = body[:end]

    def test_loop_consults_the_decision_function(self):
        self.assertIn("decide_keepalive_action(", self.loop)
        self.assertIn("KeepaliveAction", self.loop)

    def test_keepalive_success_no_longer_short_circuits(self):
        """保活成功之后不能再出现「sleep 完直接 continue」这种一刀切。"""
        pattern = re.compile(r"if keepalive_ok:\s*\n\s*await self\._interruptible_sleep\(60\)\s*\n\s*continue")
        self.assertIsNone(pattern.search(self.loop),
                          "保活成功直接 continue = B-5 的根因，不能留着")

    def test_heavy_recovery_path_calls_refresh_token(self):
        idx = self.loop.index("HEAVY_RECOVERY")
        tail = self.loop[idx:]
        self.assertIn("refresh_token()", tail, "重型恢复分支必须真的去取令牌")

    def test_heavy_recovery_is_backed_off(self):
        idx = self.loop.index("HEAVY_RECOVERY")
        self.assertIn("_compute_token_retry_wait_seconds", self.loop[idx:],
                      "重型恢复必须走既有退避，避免形成打接口风暴")

    def test_no_token_alert_present(self):
        self.assertIn("无可用令牌", self.loop, "持续无令牌必须有明确告警日志")


if __name__ == "__main__":
    unittest.main(verbosity=2)