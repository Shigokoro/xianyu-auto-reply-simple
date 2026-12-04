"""P2 shadow：出站回执分类与 send_msg / send_image_msg 的接线回归。

本测试只读源码 + 纯函数分类，不 import XianyuAutoAsync（本机缺 aiohttp/loguru 时也能跑）。
"""
import ast
import io
import os
import unittest

from utils.lwp_result import LwpResult
from utils.outbound_ack import (
    ACK_OK,
    ACK_TOKEN,
    ACK_RETRYABLE,
    ACK_RATE_LIMIT,
    ACK_SESSION_MISSING,
    ACK_BUSINESS,
    classify_outbound_ack,
    should_replay_after_ack,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class OutboundAckClassifyTest(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(classify_outbound_ack(LwpResult('/x', code=200, body={'ok': 1})), ACK_OK)

    def test_empty_400_is_token(self):
        self.assertEqual(classify_outbound_ack(LwpResult('/x', code=400, body={})), ACK_TOKEN)

    def test_rate_limit(self):
        self.assertEqual(
            classify_outbound_ack(LwpResult('/x', code=400, body={'code': '400600001'})),
            ACK_RATE_LIMIT,
        )

    def test_timeout_is_retryable(self):
        self.assertEqual(
            classify_outbound_ack(LwpResult('/x', transport_error='timeout')),
            ACK_RETRYABLE,
        )

    def test_business_is_not_replayed(self):
        status = classify_outbound_ack(LwpResult('/x', code=400, body={'msg': '内容违规'}))
        self.assertEqual(status, ACK_BUSINESS)
        self.assertFalse(should_replay_after_ack(status))

    def test_session_missing_is_not_replayed(self):
        status = classify_outbound_ack(LwpResult('/x', transport_error='not_connected'))
        self.assertEqual(status, ACK_SESSION_MISSING)
        self.assertFalse(should_replay_after_ack(status))

    def test_token_and_retryable_are_replayable(self):
        self.assertTrue(should_replay_after_ack(ACK_TOKEN))
        self.assertTrue(should_replay_after_ack(ACK_RETRYABLE))
        self.assertTrue(should_replay_after_ack(ACK_RATE_LIMIT))


class OutboundAckWiringTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with io.open(os.path.join(ROOT, 'XianyuAutoAsync.py'), encoding='utf-8') as f:
            cls.src = f.read()
        cls.tree = ast.parse(cls.src)

    def _fn_src(self, name):
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                text = ast.get_source_segment(self.src, node)
                if text:
                    return text
        self.fail('找不到函数 %s' % name)

    def test_send_msg_registers_ack_before_send_and_reuses_uuid(self):
        body = self._fn_src('send_msg')
        self.assertEqual(body.count('generate_mid()'), 1, 'mid 只能生成一次')
        self.assertEqual(body.count('generate_uuid()'), 1, 'uuid 只能生成一次')
        self.assertIn('"mid": mid', body)
        self.assertIn('"uuid": uuid', body)
        self.assertLess(
            body.index("_register_outbound_ack_observer(mid, 'text'"),
            body.index('await ws.send(json.dumps(msg))'),
            '必须先登记回执再发送',
        )

    def test_image_send_registers_ack_before_send_and_reuses_uuid(self):
        body = self._fn_src('send_image_msg')
        self.assertEqual(body.count('generate_mid()'), 1, 'mid 只能生成一次')
        self.assertEqual(body.count('generate_uuid()'), 1, 'uuid 只能生成一次')
        self.assertIn('"mid": mid', body)
        self.assertIn('"uuid": uuid', body)
        self.assertLess(
            body.index("_register_outbound_ack_observer(mid, 'image'"),
            body.index('await ws.send(json.dumps(msg))'),
            '必须先登记回执再发送',
        )

    def test_observer_is_shadow_only(self):
        body = self._fn_src('_observe_outbound_ack')
        self.assertIn('asyncio.wait_for(future, timeout=5.0)', body)
        self.assertIn('classify_outbound_ack(result)', body)
        self.assertIn('lwp_response_waiters.pop(mid, None)', body)
        self.assertNotIn('await ws.send', body, 'observer 不得再发帧')

    def test_observer_registration_uses_tracked_task(self):
        body = self._fn_src('_register_outbound_ack_observer')
        self.assertIn("_outbound_ack_mode", body)
        self.assertIn("!= 'shadow'", body)
        self.assertIn('self._create_tracked_task(', body)
        self.assertNotIn('loop.create_task(', body)


if __name__ == '__main__':
    unittest.main(verbosity=2)
