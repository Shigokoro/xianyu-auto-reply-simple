# -*- coding: utf-8 -*-
"""P0/P1 守卫：LWP 完整结果 + 惰性 token 刷新 + 发货等待会话（2026-12-04）。

背景（生产实证）：/reg 后 token 约 4 小时失效，平台对 create / 会话列表
返回顶层 code=400、body 为空；旧实现只把 body 交给调用方，code 被丢掉，
发货链路因此拿不到会话 ID，把「token 暂时失效」误判成「该单需要人工补发」。

本文件钉五件事：
  ① LwpResult 保留顶层 code，400/空 body 归为 token_suspect，明确过期标记归为 token_dead；
  ② 只有证据（400 空 body / 明确过期标记）才刷新 token，不在每个 LWP 前无脑刷新；
  ③ create / 会话列表拿到 token 证据时刷新并**只重放一次**，不新增 create 等待；
  ④ 拿不到会话 ID 时进入等待态：不写 failed、不立即叫人工、不消耗重试预算；
     学到 cid 或阶梯到点由事件唤醒巡检，超过 2 小时才通知人工；
  ⑤ 平台终态停止补确认记 skipped，不把「停止重试」伪装成 success。
"""
import ast
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from utils.lwp_result import (
    LwpResult, classify_lwp_result,
    LWP_OK, LWP_TOKEN_SUSPECT, LWP_TOKEN_DEAD, LWP_RATE_LIMIT,
    LWP_SESSION_MISSING, LWP_TRANSIENT, LWP_BUSINESS, LWP_EMPTY,
)


class LwpClassificationTest(unittest.TestCase):
    """纯函数分类：不联网、不 import aiohttp，容器与本机都能跑。"""

    def test_empty_400_is_token_suspect(self):
        self.assertEqual(classify_lwp_result(LwpResult(lwp="/r/x", code=400, body={})),
                         LWP_TOKEN_SUSPECT)
        self.assertEqual(classify_lwp_result(LwpResult(lwp="/r/x", code=401, body=None)),
                         LWP_TOKEN_SUSPECT)

    def test_explicit_session_expired_is_token_dead(self):
        for body in ({"code": "FAIL_SYS_SESSION_EXPIRED"},
                     {"error": "FAIL_SYS_TOKEN_EXOIRED"},
                     {"message": "保活 auth_failed"},
                     {"msg": "Session过期"}):
            self.assertEqual(classify_lwp_result(LwpResult(lwp="/r/x", code=200, body=body)),
                             LWP_TOKEN_DEAD, body)

    def test_rate_limit_and_ok(self):
        self.assertEqual(classify_lwp_result(LwpResult(lwp="/r/x", code=400,
                                                body={"code": "400600001"})), LWP_RATE_LIMIT)
        self.assertEqual(classify_lwp_result(LwpResult(lwp="/r/x", code=200, body={"ok": 1})), LWP_OK)
        self.assertEqual(classify_lwp_result(LwpResult(lwp="/r/x", code=200, body={})), LWP_OK)

    def test_transport_and_business(self):
        self.assertEqual(classify_lwp_result(LwpResult(lwp="/r/x", code="not_connected",
                                                transport_error="not_connected")), LWP_SESSION_MISSING)
        self.assertEqual(classify_lwp_result(LwpResult(lwp="/r/x", code="timeout",
                                                transport_error="timeout")), LWP_TRANSIENT)
        self.assertEqual(classify_lwp_result(LwpResult(lwp="/r/x", code=400,
                                                body={"msg": "参数错误"})), LWP_BUSINESS)
        self.assertEqual(classify_lwp_result(LwpResult(lwp="/r/x", code=None, body=None)), LWP_EMPTY)


class LwpRecoverySourceTest(unittest.TestCase):
    """结构守卫：钉住「证据驱动」与「等待会话」的关键路径。"""

    @classmethod
    def setUpClass(cls):
        cls.src = io.open(os.path.join(ROOT, "XianyuAutoAsync.py"), encoding="utf-8").read()
        cls.tree = ast.parse(cls.src)

    def _fn(self, name):
        for n in ast.walk(self.tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
                return n
        return None

    def _seg(self, name):
        fn = self._fn(name)
        self.assertIsNotNone(fn, "缺少函数 %s" % name)
        return ast.get_source_segment(self.src, fn) or ""

    def test_lwp_request_keeps_top_level_code_and_token_age(self):
        fn = self._fn("_request_lwp_on_current_ws")
        self.assertIsNotNone(fn)
        args = [a.arg for a in fn.args.args] + [a.arg for a in fn.args.kwonlyargs]
        self.assertIn("with_meta", args, "LWP 请求必须能返回完整结果（含顶层 code）")
        seg = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("LwpResult(", seg)
        self.assertIn("token_age", seg)
        self.assertIn("_note_lwp_result", seg, "拿到结果后必须记录 token 证据")

    def test_lazy_refresh_is_evidence_driven_and_single_flight(self):
        seg = self._seg("_ensure_token_fresh_lazy")
        self.assertIn("last_token_refresh_status", seg)
        self.assertIn("allow_password_login_recovery=False", seg,
                      "惰性刷新不得走密码登录恢复（可能触发验证码）")
        self.assertIn("token_refresh_lock.locked()", seg,
                      "已有刷新在跑时必须放弃本次，不排队")
        self.assertIn("_lazy_token_refresh_cooldown", seg, "刷新必须有冷却")
        self.assertIn("_lazy_token_refresh_inflight", seg, "刷新必须单飞")

    def test_create_and_list_replay_once_after_refresh(self):
        seg = self._seg("request_conversation_cid")
        self.assertIn("with_meta=True", seg)
        self.assertGreaterEqual(seg.count("_request_lwp_on_current_ws("), 2,
                                "刷新后必须重放 create 一次")
        self.assertIn("_ensure_token_fresh_lazy", seg)
        self.assertNotIn("await self.create_chat(", seg,
                         "解析主路仍应走等响应版本，不得新增 create_chat 等待")
        find_seg = self._seg("_find_cid_in_conversations")
        self.assertIn("with_meta=True", find_seg)
        self.assertIn("_ensure_token_fresh_lazy", find_seg)
        self.assertIn("token_unavailable", find_seg)

    def test_no_cid_enters_waiting_without_immediate_manual_notice(self):
        seg = self._seg("send_delivery_steps_once")
        self.assertIn("_note_delivery_waiting(", seg, "无会话必须记录等待态")
        self.assertIn("last_delivery_waiting = True", seg)
        self.assertIn("会话ID暂不可用，进入等待重试", seg)
        self.assertNotIn("_notify_manual_delivery_required(", seg,
                         "无会话不是失败，不应立即叫人工")

    def test_waiting_wrapper_persists_waiting_session(self):
        seg = self._seg("_send_recovered_delivery_without_sid")
        self.assertIn("waiting_session", seg)
        self.assertIn("_is_delivery_waiting_for_order(order_id=order_id)", seg,
                      "必须按订单键判断等待，不能用会被并发覆盖的实例标志")
        self.assertIn("return True", seg, "等待会话不得让上层按失败记账")

    def test_waiting_helper_escalates_after_two_hours(self):
        seg = self._seg("_note_delivery_waiting")
        self.assertIn("7200", seg, "等待超过 2 小时才转人工")
        self.assertIn("1800", seg, "同一单 warning 至少 30 分钟一次")
        self.assertIn("_delivery_waiting_manual_notified", seg, "人工通知只发一次")
        self.assertIn("_notify_manual_delivery_required", seg)

    def test_waiting_wake_ladder_and_learning(self):
        seg = self._seg("_schedule_delivery_waiting_wake")
        self.assertIn("15.0, 60.0, 300.0, 900.0", seg, "重试阶梯必须是 15s/1m/5m/15m")
        self.assertIn("_recent_order_wakeup.set()", seg)
        learn = self._seg("_learn_conversation_cid")
        self.assertIn("_delivery_waiting_peers", learn, "学到 cid 时必须检查是否有等待发货")
        self.assertIn("_recent_order_wakeup.set()", learn, "学到 cid 必须唤醒巡检立即补发")

    def test_cleanup_loop_can_be_woken_by_event(self):
        self.assertIn("wake_event=self._recent_order_wakeup", self.src)
        self.assertIn("wake_requested = self._recent_order_wakeup.is_set()", self.src)
        self.assertIn("_recover_recent_missing_orders(max_orders=30)", self.src)

    def test_watchdog_does_not_count_waiting_as_recovered(self):
        seg = self._seg("_recover_recent_missing_orders")
        self.assertIn("_is_delivery_waiting_for_order(order_id=order_id)", seg,
                      "巡检必须按订单键排除等待，避免并发单误记补偿成功")
        self.assertIn("不计入本轮补偿", seg)

    def test_waiting_state_is_keyed_by_order(self):
        seg = self._seg("_is_delivery_waiting_for_order")
        self.assertIn("_delivery_waiting_key(order_id", seg)
        self.assertIn("in self._delivery_waiting", seg,
                      "等待判断必须落在按订单键的等待表上")

    def test_no_connection_enters_waiting_instead_of_failing(self):
        seg = self._seg("send_delivery_steps_once")
        self.assertIn("except NoActiveConnection:", seg)
        self.assertIn("主连接不可用，进入等待重试", seg)
        self.assertIn("reason='主连接不可用，等待连接恢复后自动补发'", seg)
        self.assertNotIn("_notify_manual_delivery_required(", seg,
                         "主连接短暂不可用应先等待，不立即叫人工")

    def test_terminal_confirm_stop_is_skipped_not_success(self):
        found = False
        for call in ast.walk(self.tree):
            if not (isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "_record_delivery_log"):
                continue
            kws = {k.arg: k.value for k in call.keywords}
            reason = kws.get("reason")
            if not isinstance(reason, ast.JoinedStr):
                continue
            text = "".join(v.value for v in reason.values
                           if isinstance(v, ast.Constant) and isinstance(v.value, str))
            if "停止补确认重试" not in text:
                continue
            found = True
            status = kws.get("status")
            self.assertIsInstance(status, ast.Constant, "终态停止必须显式写 status")
            self.assertEqual(status.value, "skipped", "终态停止不是发货成功")
        self.assertTrue(found, "找不到「停止补确认重试」的 delivery_log 记录")


    def test_token_recovery_helper_replays_once(self):
        seg = self._seg("_request_lwp_with_token_recovery")
        self.assertIn("with_meta=True", seg)
        self.assertIn("_ensure_token_fresh_lazy", seg)
        self.assertIn("LWP_TOKEN_SUSPECT", seg)
        self.assertIn("LWP_TOKEN_DEAD", seg)
        self.assertEqual(seg.count("_request_lwp_on_current_ws("), 2,
                         "刷新后只允许重放一次")

    def test_list_paths_recover_token_before_empty_result(self):
        for name in ("list_newest_conversations", "list_conversation_messages_page"):
            seg = self._seg(name)
            self.assertIn("_request_lwp_with_token_recovery(", seg)
            self.assertIn("classify_lwp_result", seg)
            self.assertIn("token_unavailable", seg,
                          "token 不可用必须显式返回，不得伪装成空列表")


class ReplyServerManualWaitingTest(unittest.TestCase):
    """手动发货的主连接路径也必须与自动路径一致：无 cid 进入等待。"""

    @classmethod
    def setUpClass(cls):
        cls.src = io.open(os.path.join(ROOT, "reply_server.py"), encoding="utf-8").read()
        cls.tree = ast.parse(cls.src)

    def _seg(self, name):
        for n in ast.walk(self.tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
                return ast.get_source_segment(self.src, n) or ""
        self.fail("缺少函数 %s" % name)

    def test_manual_main_connection_enters_waiting(self):
        seg = self._seg("manual_deliver_order")
        self.assertIn("_note_delivery_waiting(", seg)
        self.assertIn("手动发货未能获取会话ID（主连接未回填）", seg)
        self.assertIn("if xianyu_instance._is_delivery_waiting_for_order(order_id=order_id):", seg)
        self.assertIn("手动发货: 会话ID暂不可用", seg)
        self.assertIn("_clear_delivery_waiting(order_id=order_id, toid=buyer_id)", seg,
                      "手动发送成功后必须清掉该单等待，避免后续被误判")
        self.assertEqual(seg.count("delivery_unit.unit_waiting_session("), 2,
                         "手动发货两条等待分支都必须把该组标成 waiting_session，不能落成空进度")
        self.assertNotIn("已取消发送以避免额外建连踢掉主会话", seg,
                         "手动主连接无 cid 应进入等待，不得再按失败抛出")


if __name__ == "__main__":
    unittest.main(verbosity=2)
