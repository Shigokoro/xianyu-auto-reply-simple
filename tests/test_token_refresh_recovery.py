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
import ast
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

    def test_b5_state_no_longer_triggers_recovery(self):
        """2026-10-08 需求变更（用户拍板，废弃定时取 token）：

        原用例断言「保活成功 + 无令牌 + 超龄 ⇒ HEAVY_RECOVERY」，其依据是「没令牌 = 假在线」。
        该依据已被线上实测证伪：token 只是建连时 /reg 的鉴权字段，连接建好后业务不依赖它
        （实测 token 过期 5.8 小时内 ws/session 均 True、收消息 526、订单 115、发货 37、
        滑块流程 0 次）。而定时去打 token 接口本身会持续惊动平台风控，是净负面。
        因此本用例改为断言 IDLE —— **是需求变了，不是为让测试通过而放松断言**。
        """
        got = decide_keepalive_action(
            keepalive_ok=True,
            keepalive_status="success",
            has_token=False,
            token_age_seconds=15841.0,
        )
        self.assertIs(got, KeepaliveAction.IDLE,
                      "保活成功即不再为令牌打接口（令牌改由建连路径按需取）")

    def test_new_rule_matches_old_loop_on_this_input(self):
        """2026-10-08：这条对照的结论**反转**了 —— 新规则在「保活成功 + 无令牌」下
        与旧循环一致地判「不取令牌」（旧循环 idle_continue vs 新规则 IDLE）。

        这正是本轮需求变更的意图：把 B-5 当初特意加上的「无令牌就去取」去掉。
        保留本用例是为了让「反转」这件事在测试里可见，而不是悄悄消失。
        """
        old_verdict = old_loop_decision(True, "success")
        new_verdict = decide_keepalive_action(
            keepalive_ok=True, keepalive_status="success",
            has_token=False, token_age_seconds=15841.0,
        )
        # 字面量不同（旧循环返回 idle_continue，枚举是 idle），按语义断言：都不去取令牌
        self.assertIn("idle", old_verdict, "旧循环在此输入下不取令牌")
        self.assertIs(new_verdict, KeepaliveAction.IDLE, "新规则在此输入下同样不取令牌")

    def test_missing_token_with_unknown_age_also_idles(self):
        """同上（2026-10-08 需求变更）：年龄未知也不再触发取令牌。"""
        self.assertIs(
            decide_keepalive_action(keepalive_ok=True, keepalive_status="success",
                                    has_token=False, token_age_seconds=None),
            KeepaliveAction.IDLE)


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

    def test_age_threshold_no_longer_gates_recovery(self):
        """2026-10-08：年龄阈值不再是「是否取令牌」的开关（保活成功一律 IDLE）。"""
        common = dict(keepalive_ok=True, keepalive_status="success", has_token=False)
        for age in (0.0, 3600.0, 3600.1, 99999.0):
            self.assertIs(decide_keepalive_action(**common, token_age_seconds=age),
                          KeepaliveAction.IDLE, "age=%r" % age)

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


class TestTokenDeferralRespectsManualTakeover(unittest.TestCase):
    """源码守卫（2026-10-09 用户拍板）：WS 在线时是否延后取 token，必须看 VNC 是否在场。

    规矩：「WS 在线就延后」的立意是**避免无人值守时机器人反复撞风控**；
    人在场时该顾虑不成立（人能把滑块过掉，且这正是拿到新 token 的途径），
    继续延后只会把 token 一直拖着、并把人晾在 VNC 前。

    若有人把内层判据删掉（退回「一律延后」），本用例必须变红。
    """

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "XianyuAutoAsync.py"), encoding="utf-8") as fh:
            cls.src = fh.read()
        cls.tree = ast.parse(cls.src)

    def _find_gate(self):
        """定位「WS 仍在线」这道门 —— 条件是：外层判 connection_state == CONNECTED，
        且其分支内出现 manual_takeover（否则会误匹配 _calculate_retry_delay 里的同名状态集合）。"""
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.If):
                continue
            test_src = ast.unparse(node.test)
            body_src = "\n".join(ast.unparse(s) for s in node.body)
            if ("connection_state == ConnectionState.CONNECTED" in test_src
                    and "manual_takeover" in body_src):
                return node
        return None

    def test_gate_exists_and_consults_manual_takeover(self):
        gate = self._find_gate()
        self.assertIsNotNone(gate, "未找到「WS 在线」判定门（可能被改写或删除）")
        inner = gate.body[0]
        self.assertIsInstance(inner, ast.If, "门内应有一层在场判定")
        self.assertIn("_manual_takeover_active", ast.unparse(inner.test),
                      "在场判据必须复用 _manual_takeover_active（VNC 唯一判据），不得另立一套")

    def test_manual_branch_does_not_defer(self):
        inner = self._find_gate().body[0]
        manual_body = "\n".join(ast.unparse(s) for s in inner.body)
        self.assertNotIn("return None", manual_body,
                         "VNC 在场时不得 return None —— 那等于继续延后，把 token 拖住、把人晾着")
        self.assertNotIn("token_refresh_deferred_ws_alive", manual_body,
                         "VNC 在场时不得标记为「已延后重试」")

    def test_non_manual_branch_still_defers(self):
        inner = self._find_gate().body[0]
        else_body = "\n".join(ast.unparse(s) for s in inner.orelse)
        self.assertIn("return None", else_body, "无人值守时仍须延后，避免反复撞风控")
        self.assertIn("token_refresh_deferred_ws_alive", else_body,
                      "无人值守时的延后状态必须保留（_calculate_retry_delay 依赖它走长等待）")


class TestManualTakeoverTriggersRefresh(unittest.TestCase):
    """2026-10-09（用户拍板）：**VNC 在场 + 手上没令牌 ⇒ 主动取一次**，让滑块当场弹给人工。

    背景：10-08 去掉「保活成功就取令牌」之后，续签只在**失败事件**时发生；
    实测 10-09：17:11 那次延后之后整整 3 小时没有任何续签尝试 ⇒
    用户实拍「token 的 VNC 例外似乎没有生效」—— 因为 VNC 例外那道门根本轮不到执行。

    边界：只在**真的没有令牌**时才主动取；有令牌就维持 IDLE，不折腾。
    """

    def test_manual_takeover_without_token_recovers(self):
        self.assertIs(
            decide_keepalive_action(
                keepalive_ok=True, keepalive_status="success",
                has_token=False, token_age_seconds=60.0, manual_takeover=True),
            KeepaliveAction.HEAVY_RECOVERY,
            "VNC 在场且无令牌时必须主动取一次（否则滑块永远不弹给人）")

    def test_manual_takeover_with_token_stays_idle(self):
        """有令牌就别折腾 —— 弹滑块只在真的需要时才发生。"""
        self.assertIs(
            decide_keepalive_action(
                keepalive_ok=True, keepalive_status="success",
                has_token=True, token_age_seconds=10.0, manual_takeover=True),
            KeepaliveAction.IDLE)

    def test_without_manual_takeover_behaviour_unchanged(self):
        """无人值守 ⇒ 维持 10-08 的「保活成功一律 IDLE」，不主动打接口。"""
        self.assertIs(
            decide_keepalive_action(
                keepalive_ok=True, keepalive_status="success",
                has_token=False, token_age_seconds=99999.0, manual_takeover=False),
            KeepaliveAction.IDLE)

    def test_manual_takeover_does_not_affect_failed_keepalive(self):
        """保活失败时的判定不受新参数影响（会话级失效仍走重型恢复）。"""
        self.assertIs(
            decide_keepalive_action(
                keepalive_ok=False, keepalive_status="auth_failed",
                has_token=True, token_age_seconds=1.0, manual_takeover=True),
            KeepaliveAction.HEAVY_RECOVERY)


if __name__ == "__main__":
    unittest.main(verbosity=2)