# -*- coding: utf-8 -*-
"""诊断 tap 的「行为不变」守卫（2026-10-13）。

用户明确要求：**不要因为修这个 bug 引入新 bug**。本次只加"观测"，因此把
"加的东西不能改变行为"写成可失败的断言，而不是写在注释里：

  ① `create_chat` 发送的**帧载荷形状不变**（lwp 路径 + headers.mid + body 三项），
     且函数里**只有一个 await**（就是那次 `ws.send`）—— 不许偷偷加等待/重试/额外发送；
  ② 主循环里对 tap 的调用**必须被 try/except 包住**，异常绝不能打断消息处理；
  ③ `_tap_diag_frame` 是**同步函数**，体内不得出现 await / `ws.send` / `create_task`；
  ④ tap 的**窗口判断必须在做任何工作之前**（窗口外只是一次浮点比较）；
  ⑤ tap 的两个方法各自只有一份定义（工作区 AGENTS §11：同名定义计数必须为 1）。
"""
import ast
import importlib.util
import io
import json
import os
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HAS_DEPS = importlib.util.find_spec("loguru") is not None


class DiagnosticsSourceTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.src = io.open(os.path.join(ROOT, "XianyuAutoAsync.py"), encoding="utf-8").read()
        cls.tree = ast.parse(cls.src)

    def _fn(self, name, tree=None):
        for n in ast.walk(tree or self.tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
                return n
        return None

    def _enclosing_try(self, node):
        parents = {}
        for p in ast.walk(self.tree):
            for c in ast.iter_child_nodes(p):
                parents[id(c)] = p
        cur = node
        while id(cur) in parents:
            cur = parents[id(cur)]
            if isinstance(cur, ast.Try):
                return cur
        return None

    # ① ------------------------------------------------------------------
    def test_create_chat_payload_and_single_await_unchanged(self):
        fn = self._fn("create_chat")
        self.assertIsNotNone(fn, "缺少 create_chat")
        self.assertTrue(isinstance(fn, ast.AsyncFunctionDef), "create_chat 必须是 async")
        awaits = [n for n in ast.walk(fn) if isinstance(n, ast.Await)]
        self.assertEqual(len(awaits), 1,
                         "create_chat 只允许一个 await（那次 ws.send）—— 加了等待/重试就是行为变更")
        call = awaits[0].value
        self.assertIsInstance(call, ast.Call)
        self.assertEqual(getattr(call.func, "attr", ""), "send", "唯一的 await 必须是 ws.send(...)")
        self.assertEqual(len(call.args), 1, "ws.send 只接一个参数")
        seg = ast.get_source_segment(self.src, fn) or ""
        self.assertIn('"lwp": "/r/SingleChatConversation/create"', seg,
                      "create_chat 的 lwp 路径不得改动（改协议是本轮明确不做的）")
        self.assertIn("generate_mid()", seg, "mid 生成方式不得改动")
        self.assertIn("_build_create_chat_body(", seg,
                      "请求体必须走唯一实现 _build_create_chat_body（两条路共用同一份载荷）")
        self.assertIn("return mid", seg, "create_chat 应返回 mid（供上层按 mid 等响应/排查）")
        builder = ast.get_source_segment(self.src, self._fn("_build_create_chat_body")) or ""
        for key in ('"pairFirst"', '"pairSecond"', '"bizType"', '"itemId"', '"appVersion"', '"platform"'):
            self.assertIn(key, builder, "请求体缺少 %s" % key)

    def test_tap_is_registered_in_the_real_send_paths(self):
        """★ 2026-10-13 教训：第一版 tap 登记被 edit 锚点误插到 `init()`（/reg 帧）里，
        而当时的守卫**只断言"没破坏什么"**，于是全绿却没验到意图（假绿）。
        这里把「登记必须出现在哪两个函数里、且不得出现在 init」写成会失败的断言。"""
        create_seg = ast.get_source_segment(self.src, self._fn("create_chat")) or ""
        lwp_seg = ast.get_source_segment(self.src, self._fn("_request_lwp_on_current_ws")) or ""
        init_seg = ast.get_source_segment(self.src, self._fn("init")) or ""
        self.assertIn("_note_diag_frame_tap(", create_seg,
                      "create_chat 里必须登记 tap（否则等不到 create 的响应证据）")
        self.assertIn("_note_diag_frame_tap(mid, lwp)", lwp_seg,
                      "按 mid 等响应的 LWP 请求也必须登记 tap")
        self.assertNotIn("_note_diag_frame_tap", init_seg,
                         "tap 登记**不得**出现在 init()（/reg）里 —— 那是误插，不是意图")
        # 登记必须在 send 之前（否则响应可能先到而被丢掉）
        self.assertLess(create_seg.find("_note_diag_frame_tap("),
                        create_seg.find("await ws.send("),
                        "create_chat 的 tap 登记必须在发送之前")

    # ② ------------------------------------------------------------------
    def test_tap_call_in_main_is_exception_guarded(self):
        main_fn = self._fn("main")
        self.assertIsNotNone(main_fn, "缺少 main")
        calls = [n for n in ast.walk(main_fn)
                 if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "_tap_diag_frame"]
        self.assertEqual(len(calls), 1, "主循环里应恰好有一处 tap 调用，实际 %d" % len(calls))
        self.assertIsNotNone(self._enclosing_try(calls[0]),
                             "tap 调用必须被 try/except 包住 —— 诊断绝不允许打断消息处理")

    # ③ ------------------------------------------------------------------
    def test_tap_is_sync_and_side_effect_free(self):
        fn = self._fn("_tap_diag_frame")
        self.assertIsNotNone(fn, "缺少 _tap_diag_frame")
        self.assertIsInstance(fn, ast.FunctionDef,
                              "tap 必须是同步函数（不得引入 await 点）")
        for node in ast.walk(fn):
            self.assertNotIsInstance(node, ast.Await, "tap 里不得出现 await")
            if isinstance(node, ast.Call):
                attr = getattr(node.func, "attr", "")
                self.assertNotIn(attr, ("send", "create_task", "ensure_future"),
                                 "tap 里不得发帧或起任务（attr=%s）" % attr)
        note = self._fn("_note_diag_frame_tap")
        self.assertIsNotNone(note, "缺少 _note_diag_frame_tap")
        self.assertIsInstance(note, ast.FunctionDef, "_note_diag_frame_tap 必须是同步函数")

    # ④ ------------------------------------------------------------------
    def test_window_check_happens_first(self):
        fn = self._fn("_tap_diag_frame")
        seg = ast.get_source_segment(self.src, fn) or ""
        i_guard = seg.find("_diag_tap_until")
        i_log = seg.find("logger.")
        self.assertNotEqual(i_guard, -1, "缺少窗口判断")
        self.assertNotEqual(i_log, -1, "tap 里应有日志输出")
        self.assertLess(i_guard, i_log,
                        "窗口判断必须在任何日志/取值之前 —— 窗口外不应有额外开销")

    def test_tap_window_is_bounded(self):
        init = None
        for n in ast.walk(self.tree):
            if isinstance(n, ast.FunctionDef) and n.name == "__init__":
                cand = ast.get_source_segment(self.src, n) or ""
                if "self._diag_tap_seconds" in cand:
                    init = cand
                    break
        self.assertIsNotNone(init, "未找到带 tap 状态的 __init__")
        self.assertIn("self._diag_tap_until", init)
        self.assertIn("self._diag_tap_mids", init)
        note = ast.get_source_segment(self.src, self._fn("_note_diag_frame_tap")) or ""
        self.assertIn("len(taps) > 20", note, "tap 的 mid 集合必须有上界（避免长期累积）")

    # ⑤ ------------------------------------------------------------------
    def test_resolver_layers_order(self):
        """解析层次顺序即正确性：④ create 等响应取 cid → ⑤ 会话列表反查 → ⑥ 等推送兜底。"""
        seg = ast.get_source_segment(self.src, self._fn("request_conversation_cid")) or ""
        i_create = seg.find("_request_lwp_on_current_ws(")
        i_resp = seg.find("_extract_cid_from_create_chat_response(")
        i_list = seg.find("_find_cid_in_conversations(")
        i_wait = seg.find("等待会话ID超时")
        for name, pos in (("create 等响应", i_create), ("从响应取 cid", i_resp),
                          ("会话列表反查", i_list), ("等推送兜底", i_wait)):
            self.assertNotEqual(pos, -1, "缺少解析层次: %s" % name)
        self.assertLess(i_create, i_resp)
        self.assertLess(i_resp, i_list, "会话列表反查应在响应解析之后（先便宜、后昂贵）")
        self.assertLess(i_list, i_wait, "等推送兜底必须留到最后")
        self.assertIn("_build_create_chat_body(", seg,
                      "create 请求体必须复用唯一实现（否则两条路会分叉）")
        self.assertIn('source="create_chat_response"', seg, "必须标记证据来源")
        self.assertIn('source="conversation_list"', seg, "必须标记证据来源")
        self.assertNotIn("await self.create_chat(", seg,
                         "解析主路应走等响应版本；create_chat（只发不等）不再用于本函数")

    def test_single_definitions(self):
        for name in ("_tap_diag_frame", "_note_diag_frame_tap", "create_chat"):
            count = sum(1 for n in ast.walk(self.tree)
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)
            self.assertEqual(count, 1, "%s 定义次数应为 1，实际 %d（工作区 AGENTS §11）" % (name, count))


@unittest.skipUnless(HAS_DEPS, "需要容器环境（loguru）")
class DiagnosticsBehaviorTest(unittest.TestCase):
    """合成样本：tap 真能识别 create_chat 的响应帧（不联网、不碰平台、无副作用）。

    为什么值得测：诊断代码如果"加了但认不出响应"，我们下次拿到日志仍会误判成「平台没回」，
    从而把修法带向错误方向（本轮的核心教训：先让观测可信，再谈改流）。
    """

    def _bare_live(self):
        from XianyuAutoAsync import XianyuLive
        obj = object.__new__(XianyuLive)      # 刻意不跑 __init__：避免真连网/建对象图
        obj.cookie_id = "TEST-DIAG"
        obj.myid = "111"
        obj._diag_tap_until = 0.0
        obj._diag_tap_mids = []
        obj._diag_tap_seconds = 60.0
        return obj

    def test_matching_mid_is_reported_as_response(self):
        obj = self._bare_live()
        obj._note_diag_frame_tap("MID-1", "create_chat")
        self.assertGreater(obj._diag_tap_until, 0.0, "登记后窗口应开启")
        frame = {
            "code": 200,
            "headers": {"mid": "MID-1"},
            "lwp": "/r/SingleChatConversation/create",
            "body": {"singleChatConversation": {
                "cid": "67679587585@goofish",
                "pairFirst": "222@goofish",
                "pairSecond": "111@goofish",
            }},
        }
        self.assertTrue(obj._tap_diag_frame(json.dumps(frame), frame),
                        "命中被等待 mid 的响应帧必须被识别为「响应」")

    def test_other_mid_is_not_a_response(self):
        obj = self._bare_live()
        obj._note_diag_frame_tap("MID-2", "create_chat")
        frame = {"code": 200, "headers": {"mid": "OTHER"}, "lwp": "/!"}
        self.assertFalse(obj._tap_diag_frame(json.dumps(frame), frame),
                         "别的 mid 不能被当成 create_chat 的响应")

    def test_outside_window_is_noop(self):
        obj = self._bare_live()
        frame = {"headers": {"mid": "MID-3"}, "lwp": "/!"}
        self.assertFalse(obj._tap_diag_frame(json.dumps(frame), frame), "窗口未开启应为空操作")
        obj._note_diag_frame_tap("MID-3", "create_chat")
        obj._diag_tap_until = time.time() - 1.0
        self.assertFalse(obj._tap_diag_frame(json.dumps(frame), frame), "窗口过期应为空操作")

    def test_mid_set_is_bounded(self):
        obj = self._bare_live()
        for i in range(30):
            obj._note_diag_frame_tap("MID-%d" % i, "create_chat")
        self.assertLessEqual(len(obj._diag_tap_mids), 20, "mid 集合必须有上界，不得无限累积")

    def test_malformed_frames_never_raise(self):
        obj = self._bare_live()
        obj._note_diag_frame_tap("MID-4", "create_chat")
        for bad in (None, "", "not-json", [], {"headers": None}, {"headers": {"mid": "MID-4"}}):
            try:
                obj._tap_diag_frame(bad, bad if isinstance(bad, dict) else {})
            except Exception as exc:                      # pragma: no cover
                self.fail("畸形帧不得抛出（会打断消息处理）: %r -> %r" % (bad, exc))

    # ---- 多形状解析：上游实测 5 种（2026-10-13 对齐 zhinianboke） ----
    def test_extract_cid_from_all_known_shapes(self):
        obj = self._bare_live()
        cases = [
            ("形状1 body[0].singleChatConversation",
             [{"singleChatConversation": {"cid": "111@goofish"}}], "111"),
            ("形状2 body[0].singleChatUserConversation.singleChatConversation",
             [{"singleChatUserConversation": {"singleChatConversation": {"cid": "222@goofish"}}}], "222"),
            ("形状3 body[0].data.singleChatConversation",
             [{"data": {"singleChatConversation": {"cid": "333@goofish"}}}], "333"),
            ("形状4 body[0] 本身就是会话对象",
             [{"cid": "444@goofish"}], "444"),
            ("形状5 body 不是数组",
             {"singleChatConversation": {"cid": "555@goofish"}}, "555"),
            ("完整响应（含 body 键）",
             {"code": 200, "body": [{"singleChatUserConversation": {"singleChatConversation": {"cid": "666@goofish"}}}]}, "666"),
        ]
        for label, payload, expect in cases:
            self.assertEqual(obj._extract_cid_from_create_chat_response(payload), expect, label)

    def test_unknown_shapes_yield_no_cid(self):
        obj = self._bare_live()
        for payload in ({}, [], None, "x", {"code": 400, "body": []}, [{"foo": "bar"}], {"cid": ""}):
            self.assertEqual(obj._extract_cid_from_create_chat_response(payload), "",
                             "未知/空形状不得给出 cid（宁可失败，也不发错会话）: %r" % (payload,))

    def test_peer_uid_extraction(self):
        obj = self._bare_live()          # myid = "111"
        self.assertEqual(
            obj._conversation_peer_uid({"cid": "1", "pairFirst": "222@goofish", "pairSecond": "111@goofish"}),
            "222")
        self.assertEqual(
            obj._conversation_peer_uid({"cid": "2", "extension": {"pairFirst": "111@goofish", "pairSecond": "333@goofish"}}),
            "333")
        self.assertEqual(obj._conversation_peer_uid({}), "", "没有 pair 信息时必须返回空串")
        self.assertEqual(obj._conversation_peer_uid(None), "")

    def test_cid_strips_suffix(self):
        obj = self._bare_live()
        self.assertEqual(obj._conversation_cid({"cid": "67679587585@goofish"}), "67679587585")
        self.assertEqual(obj._conversation_cid({"id": "99887766"}), "99887766")
        self.assertEqual(obj._conversation_cid({}), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
