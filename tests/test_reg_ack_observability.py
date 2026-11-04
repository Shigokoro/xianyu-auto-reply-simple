"""★ 2026-11-05：`/reg` 的应答必须被读出来并落日志。

为什么要这条用例
----------------
`docs/handoff/EVIDENCE-2026-11-05-INBOUND-CHANNEL.md` §4 记着：`init()` 发完 `/reg`
就无条件打「连接注册完成」，平台回的那一帧从来没被读、没被记 —— 重连后到底注册
成功还是被拒，日志里看不出来，入站断流排查就卡在这里。

实现上的硬约束：`main()` 里 `await self.init(websocket)` 在
`async for message in websocket:` **之前**，收帧循环还没起，所以 init() 里不能等
应答（会死等）。方案是「init() 留 mid 记号、收帧时认领」，本用例钉住这两半都在。

两段式：源码守卫（只读文本，本机就能跑）+ 行为断言（要 import 主模块，缺依赖时 skip）。
"""
import ast
import collections
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE_PATH = os.path.join(ROOT, "XianyuAutoAsync.py")

try:  # 本机（py3.9、无 loguru/websockets）走 except，只有容器里才 import 得动
    from loguru import logger  # noqa: E402
    import XianyuAutoAsync as mod  # noqa: E402

    HAS_APP = True
    IMPORT_ERROR = ""
except Exception as _import_error:  # pragma: no cover - 缺依赖环境才走
    logger = None
    mod = None
    HAS_APP = False
    IMPORT_ERROR = repr(_import_error)

SKIP_REASON = "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150]


def _read_source():
    with open(SOURCE_PATH, encoding="utf-8") as fh:
        return fh.read()


def _capture(fn):
    """把 loguru 的输出收进列表（loguru 不吃 stdlib 的 assertLogs）。"""
    lines = []
    sink_id = logger.add(lambda message: lines.append(str(message)), level="DEBUG")
    try:
        fn()
    finally:
        logger.remove(sink_id)
    return lines


class RegAckSourceGuard(unittest.TestCase):
    """源码守卫：记号要在、认领要在、顺序要对。不需要 import 主模块。"""

    @classmethod
    def setUpClass(cls):
        cls.src = _read_source()
        cls.tree = ast.parse(cls.src)

    def test_init_sends_reg_with_explicit_mid(self):
        self.assertIn("reg_mid = generate_mid()", self.src)
        self.assertIn('"mid": reg_mid', self.src)
        self.assertLess(
            self.src.index("reg_mid = generate_mid()"),
            self.src.index('"mid": reg_mid'),
            "mid 必须在 /reg 报文之前就定下来",
        )

    def test_init_records_pending_ack_state(self):
        self.assertIn('self._reg_ack_state = {"mid": reg_mid', self.src)
        self.assertLess(
            self.src.index('"mid": reg_mid'),
            self.src.index('self._reg_ack_state = {"mid": reg_mid'),
            "先发再留记号 —— 记号里的 mid 就是刚发出去那个",
        )

    def test_receive_loop_claims_ack(self):
        self.assertIn("self._observe_reg_ack(message, message_data)", self.src)
        self.assertLess(
            self.src.index("self._observe_reg_ack(message, message_data)"),
            self.src.index("if self._resolve_lwp_response_waiter(message_data)"),
            "注册应答要在 LWP waiter 之前就被看见（否则会被当普通响应吞掉）",
        )

    def test_observer_is_sync_and_exists(self):
        sync_fn = None
        async_fn = None
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_observe_reg_ack":
                sync_fn = node
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "_observe_reg_ack":
                async_fn = node
        self.assertIsNotNone(sync_fn, "缺少 _observe_reg_ack")
        self.assertIsNone(async_fn, "_observe_reg_ack 不该是 async：它只写日志，不许 await")


@unittest.skipUnless(HAS_APP, SKIP_REASON)
class RegAckBehaviour(unittest.TestCase):
    """行为：认领、告警、疑似、不误认心跳。"""

    class _Stub:
        cookie_id = "test-cid"

        def __init__(self, reg_mid="REG-MID-1", age=0.0):
            self._reg_ack_state = {
                "mid": reg_mid,
                "sent_at": time.time() - age,
                "logged": False,
            }
            self.pending_heartbeat_mids = collections.deque(["HB-MID-1"], maxlen=32)
            self.last_sent_heartbeat_mid = "HB-MID-1"

        def _safe_str(self, value):
            return mod.XianyuLive._safe_str(self, value)

        def frame(self, payload, raw=None):
            return mod.XianyuLive._observe_reg_ack(
                self, raw if raw is not None else json.dumps(payload), payload
            )

    def test_mid_match_code_200_logs_info(self):
        stub = self._Stub("REG-MID-1")
        payload = {"code": 200, "headers": {"mid": "REG-MID-1"}, "body": {"ok": True}}
        lines = _capture(lambda: stub.frame(payload))
        joined = "\n".join(lines)
        self.assertIn("注册应答", joined)
        self.assertIn("code=200", joined)
        self.assertNotIn("疑似", joined)
        self.assertTrue(stub._reg_ack_state["logged"])
        self.assertEqual(stub._reg_ack_state["code"], 200)

    def test_mid_match_non_200_warns(self):
        stub = self._Stub("REG-MID-2")
        payload = {"code": 503, "headers": {"mid": "REG-MID-2"}, "body": {"msg": "refused"}}
        lines = _capture(lambda: stub.frame(payload))
        joined = "\n".join(lines)
        self.assertIn("返回非200", joined)
        self.assertIn("code=503", joined)
        self.assertIn("refused", joined)

    def test_matched_mid_without_code_warns(self):
        """命中 mid 但帧里没有 code —— 也要留痕，不能静默当成成功。"""
        stub = self._Stub("REG-MID-9")
        lines = _capture(lambda: stub.frame({"headers": {"mid": "REG-MID-9"}}))
        self.assertIn("没有 code 字段", "\n".join(lines))

    def test_missing_mid_is_marked_suspected(self):
        stub = self._Stub("REG-MID-3")
        payload = {"code": 200, "headers": {"mid": "SOMETHING-ELSE"}}
        lines = _capture(lambda: stub.frame(payload))
        self.assertIn("疑似", "\n".join(lines))

    def test_heartbeat_ack_is_never_mistaken_for_reg(self):
        stub = self._Stub("REG-MID-4")
        payload = {"code": 200, "headers": {"mid": "HB-MID-1"}}
        lines = _capture(lambda: stub.frame(payload))
        self.assertEqual(lines, [])
        self.assertFalse(stub._reg_ack_state["logged"])

    def test_outside_window_is_ignored(self):
        stub = self._Stub("REG-MID-5", age=30.0)
        payload = {"code": 200, "headers": {"mid": "REG-MID-5"}}
        lines = _capture(lambda: stub.frame(payload))
        self.assertEqual(lines, [])

    def test_logged_once_only(self):
        stub = self._Stub("REG-MID-6")
        payload = {"code": 200, "headers": {"mid": "REG-MID-6"}}
        first = _capture(lambda: stub.frame(payload))
        second = _capture(lambda: stub.frame(payload))
        self.assertTrue(first)
        self.assertEqual(second, [], "同一轮注册只记一次")

    def test_first_frame_without_code_is_logged_once(self):
        """平台若回一帧不带 code 的东西，也要把「注册后首帧」原样留一次。"""
        stub = self._Stub("REG-MID-7")
        payload = {"headers": {"mid": "SOMETHING-ELSE"}, "body": {"x": 1}}
        first = _capture(lambda: stub.frame(payload))
        self.assertIn("/reg 后首帧", "\n".join(first))
        second = _capture(lambda: stub.frame(payload))
        self.assertEqual(second, [], "首帧只记一次")


if __name__ == "__main__":
    unittest.main()
