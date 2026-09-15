"""conn/router.py 的单元测试（纯函数，无网络、无事件循环依赖）。"""
import base64
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from conn.queue import Priority  # noqa: E402
from conn.router import (  # noqa: E402
    InboundKind,
    RoutingDecision,
    decide,
    extract_cid_from_conversation,
    extract_msg_id,
    inspect,
)


def sync_package(inner: dict) -> dict:
    raw = base64.b64encode(json.dumps(inner, ensure_ascii=False).encode("utf-8")).decode("ascii")
    return {"headers": {"mid": "MID-1"}, "body": {"syncPushPackage": {"data": [{"data": raw}]}}}


def conversation(cid, a, b, my_id=None) -> dict:
    return {"body": {"singleChatConversation": {"cid": cid, "pairFirst": a, "pairSecond": b}}}


class TestInspect(unittest.TestCase):

    def test_heartbeat_response(self):
        m = inspect({"code": 200})
        self.assertEqual(m.kind, InboundKind.HEARTBEAT_RESPONSE)
        self.assertEqual(m.priority, int(Priority.HEARTBEAT))

    def test_sync_package_order_priority(self):
        m = inspect(sync_package({"orderId": "3316849681105006567", "consign": "ok"}))
        self.assertEqual(m.kind, InboundKind.SYNC_PACKAGE)
        self.assertTrue(m.is_sync_package)
        self.assertEqual(m.priority, int(Priority.ORDER))
        self.assertEqual(m.msg_id, "MID-1")
        self.assertEqual(m.payload["orderId"], "3316849681105006567")

    def test_sync_package_chat_priority(self):
        m = inspect(sync_package({"cid": "x@goofish", "content": "在吗"}))
        self.assertEqual(m.kind, InboundKind.SYNC_PACKAGE)
        self.assertEqual(m.priority, int(Priority.CHAT))

    def test_conversation_message_extracts_cid_and_peer(self):
        m = inspect(conversation("9988@goofish", "111@goofish", "222@goofish"), my_id="111")
        self.assertEqual(m.kind, InboundKind.SINGLE_CHAT_CONVERSATION)
        self.assertEqual(m.cid, "9988")
        self.assertEqual(m.peer_uid, "222")

    def test_conversation_peer_excludes_self_second_position(self):
        m = inspect(conversation("9988@goofish", "222@goofish", "111@goofish"), my_id="111")
        self.assertEqual(m.peer_uid, "222")

    def test_lwp_response(self):
        m = inspect({"headers": {"mid": "M9"}, "body": {"code": 200, "data": {}}})
        self.assertEqual(m.kind, InboundKind.LWP_RESPONSE)
        self.assertEqual(m.msg_id, "M9")

    def test_unknown(self):
        m = inspect({"foo": "bar"})
        self.assertEqual(m.kind, InboundKind.UNKNOWN)

    def test_non_dict(self):
        m = inspect("garbage")
        self.assertEqual(m.kind, InboundKind.UNKNOWN)
        self.assertEqual(m.msg_id, "unknown")

    def test_preview_markers(self):
        self.assertEqual(inspect(sync_package({"a": 1})).preview, "[同步包]")
        self.assertEqual(inspect({"body": {"ack": 1}}).preview, "[确认]")


class TestExtractors(unittest.TestCase):

    def test_extract_msg_id(self):
        self.assertEqual(extract_msg_id({"headers": {"mid": "abc"}}), "abc")
        self.assertEqual(extract_msg_id({"headers": {}}), "unknown")
        self.assertEqual(extract_msg_id(None), "unknown")

    def test_extract_cid_ignores_self(self):
        cid, peer = extract_cid_from_conversation(conversation("77@goofish", "me", "you"), my_id="me")
        self.assertEqual(cid, "77")
        self.assertEqual(peer, "you")

    def test_extract_cid_no_myid_returns_first_other(self):
        cid, peer = extract_cid_from_conversation(conversation("77@goofish", "a", "b"))
        self.assertEqual(cid, "77")
        self.assertEqual(peer, "a")

    def test_extract_cid_missing(self):
        self.assertEqual(extract_cid_from_conversation({"body": {}}), (None, None))
        self.assertEqual(extract_cid_from_conversation(None), (None, None))
        self.assertEqual(
            extract_cid_from_conversation({"body": {"singleChatConversation": {"cid": ""}}}),
            (None, None),
        )


class TestDecide(unittest.TestCase):

    def test_heartbeat_inline(self):
        self.assertEqual(decide(inspect({"code": 200})), RoutingDecision.INLINE_FAST)

    def test_sync_package_goes_to_queue(self):
        self.assertEqual(decide(inspect(sync_package({"orderId": "1"}))), RoutingDecision.QUEUE)

    def test_lwp_inline_only_when_waiter_pending(self):
        m = inspect({"headers": {"mid": "M"}, "body": {"code": 200}})
        self.assertEqual(decide(m, has_pending_lwp=True), RoutingDecision.INLINE_FAST)
        self.assertEqual(decide(m, has_pending_lwp=False), RoutingDecision.QUEUE)

    def test_pure_conversation_is_cache_only(self):
        m = inspect(conversation("1@goofish", "a", "b"))
        self.assertEqual(decide(m), RoutingDecision.CACHE_ONLY)

    def test_unknown_goes_to_queue(self):
        self.assertEqual(decide(inspect({"foo": 1})), RoutingDecision.QUEUE)

    def test_is_business_flag(self):
        self.assertTrue(inspect(sync_package({"a": 1})).is_business)
        self.assertFalse(inspect({"code": 200}).is_business)


if __name__ == "__main__":
    unittest.main(verbosity=2)
