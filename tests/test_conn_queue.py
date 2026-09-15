"""conn/queue.py 的单元测试。

每个用例都对应一条审计发现，失败即表示该发现未被真正修掉。
"""
import asyncio
import base64
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from conn.queue import (  # noqa: E402
    BoundedMessageQueue,
    Priority,
    QueueItem,
    classify,
    decode_sync_payload,
)


def make_sync_package(inner: dict) -> dict:
    """构造真实的 syncPushPackage 结构：data[0].data 是 base64(JSON)。"""
    raw = base64.b64encode(json.dumps(inner, ensure_ascii=False).encode("utf-8")).decode("ascii")
    return {"body": {"syncPushPackage": {"data": [{"data": raw}]}}}


class TestDecode(unittest.TestCase):
    """C-10 的根因：旧实现直接对 base64 文本匹配关键词。"""

    def test_decode_sync_payload_roundtrip(self):
        inner = {"1": {"10": {"bizTag": "x"}}, "orderId": "3316849681105006567"}
        decoded = decode_sync_payload(make_sync_package(inner))
        self.assertEqual(decoded, inner)

    def test_decode_returns_none_on_garbage(self):
        self.assertIsNone(decode_sync_payload(None))
        self.assertIsNone(decode_sync_payload({"body": {}}))
        self.assertIsNone(decode_sync_payload({"body": {"syncPushPackage": {"data": []}}}))
        self.assertIsNone(
            decode_sync_payload({"body": {"syncPushPackage": {"data": [{"data": "!!!not-base64!!!"}]}}})
        )

    def test_base64_keyword_is_not_matched_before_decode(self):
        """关键字只出现在**解码后**。这正是不解码就匹配会失效的原因。"""
        inner = {"orderId": "3316849681105006567", "paysucc": True}
        pkg = make_sync_package(inner)
        raw_b64 = pkg["body"]["syncPushPackage"]["data"][0]["data"]
        self.assertNotIn("orderid", raw_b64.lower(), "base64 文本里不应出现明文关键词")
        self.assertEqual(classify(pkg), Priority.ORDER)


class TestClassify(unittest.TestCase):

    def test_heartbeat(self):
        self.assertEqual(classify({"code": 200}), Priority.HEARTBEAT)

    def test_order_message_decoded(self):
        self.assertEqual(
            classify(make_sync_package({"orderId": "123", "consign": "ok"})), Priority.ORDER
        )

    def test_chat_message_decoded(self):
        self.assertEqual(
            classify(make_sync_package({"cid": "abc@goofish", "content": "hi"})), Priority.CHAT
        )

    def test_refund_is_order_priority(self):
        self.assertEqual(classify(make_sync_package({"refund": "applied"})), Priority.ORDER)

    def test_unknown_is_system(self):
        self.assertEqual(classify(make_sync_package({"whatever": 1})), Priority.SYSTEM)

    def test_non_dict_is_system(self):
        self.assertEqual(classify("not a dict"), Priority.SYSTEM)
        self.assertEqual(classify(None), Priority.SYSTEM)


class TestAging(unittest.TestCase):
    """C-11：老化机制必须保证不饥饿。"""

    def test_effective_priority_promotes_over_time(self):
        item = QueueItem(seq=1, priority=int(Priority.SYSTEM), enqueued_at=1000.0, data={})
        self.assertEqual(item.effective_priority(now=1000.0, aging_seconds=15, max_promotion=3), 3)
        self.assertEqual(item.effective_priority(now=1015.0, aging_seconds=15, max_promotion=3), 2)
        self.assertEqual(item.effective_priority(now=1030.0, aging_seconds=15, max_promotion=3), 1)
        self.assertEqual(item.effective_priority(now=1045.0, aging_seconds=15, max_promotion=3), 0)
        # 封顶，不会变成负数
        self.assertEqual(item.effective_priority(now=99999.0, aging_seconds=15, max_promotion=3), 0)

    def test_aging_disabled_keeps_base_priority(self):
        item = QueueItem(seq=1, priority=3, enqueued_at=0.0, data={})
        self.assertEqual(item.effective_priority(now=1e9, aging_seconds=0, max_promotion=3), 3)

    def test_starved_item_is_eventually_served(self):
        """持续涌入高优先级消息时，老朋友的低优先级消息仍会被服务。"""

        async def scenario():
            q = BoundedMessageQueue(maxsize=100, aging_seconds=0.05, max_promotion=3)
            # 先塞一条低优先级，并把它"变老"
            await q.put({"body": {"syncPushPackage": {"data": [{"data": ""}]}}}, priority=Priority.SYSTEM)
            old = q._items[0]
            old.enqueued_at = time.time() - 10.0  # 老化到最顶
            # 再塞一堆高优先级
            for i in range(5):
                await q.put(make_sync_package({"orderId": str(i)}), priority=Priority.ORDER)
            first = await q.get(timeout=1.0)
            return first

        first = asyncio.run(scenario())
        self.assertIsNotNone(first)
        self.assertEqual(int(first.priority), int(Priority.SYSTEM), "老化后应优先服务最老的 SYSTEM 项")


class TestOrdering(unittest.TestCase):

    def test_priority_then_fifo(self):
        async def scenario():
            q = BoundedMessageQueue(maxsize=50, aging_seconds=0)  # 关掉老化，纯看优先级
            await q.put("sys1", priority=Priority.SYSTEM, msg_id="sys1")
            await q.put("ord1", priority=Priority.ORDER, msg_id="ord1")
            await q.put("ord2", priority=Priority.ORDER, msg_id="ord2")
            await q.put("chat1", priority=Priority.CHAT, msg_id="chat1")
            out = []
            for _ in range(4):
                it = await q.get(timeout=1.0)
                out.append(it.msg_id)
            return out

        self.assertEqual(asyncio.run(scenario()), ["ord1", "ord2", "chat1", "sys1"])


class TestOverflow(unittest.TestCase):
    """C-04：满队列绝不能静默丢弃业务消息。"""

    def test_spill_hook_is_called_and_returns_true(self):
        spilled = []

        async def scenario():
            q = BoundedMessageQueue(
                maxsize=2,
                aging_seconds=0,
                expire_seconds=0,  # 关掉过期，强制走 spill 分支
                on_spill=lambda item, reason: spilled.append((item.msg_id, reason)),
            )
            r1 = await q.put("a", priority=Priority.ORDER, msg_id="a")
            r2 = await q.put("b", priority=Priority.ORDER, msg_id="b")
            r3 = await q.put("c", priority=Priority.ORDER, msg_id="c")
            return r1, r2, r3, q.stats["spilled"]

        r1, r2, r3, spilled_count = asyncio.run(scenario())
        self.assertTrue(r1 and r2, "前两条应正常入队")
        self.assertTrue(r3, "溢出时应 spill 成功并返回 True（消息已落库，不算丢）")
        self.assertEqual(spilled_count, 1)
        self.assertEqual(spilled[0][0], "c")

    def test_without_spill_hook_returns_false(self):
        """没有 spill 通道时必须如实返回 False，让调用方处理 —— 不能假装成功。"""

        async def scenario():
            q = BoundedMessageQueue(maxsize=1, aging_seconds=0, expire_seconds=0)
            await q.put("a", priority=Priority.ORDER)
            return await q.put("b", priority=Priority.ORDER)

        self.assertFalse(asyncio.run(scenario()))

    def test_spill_hook_exception_is_counted_not_swallowed(self):
        def boom(item, reason):
            raise RuntimeError("db down")

        async def scenario():
            q = BoundedMessageQueue(maxsize=1, aging_seconds=0, expire_seconds=0, on_spill=boom)
            await q.put("a", priority=Priority.ORDER)
            ok = await q.put("b", priority=Priority.ORDER)
            return ok, q.stats["spill_errors"]

        ok, errors = asyncio.run(scenario())
        self.assertFalse(ok, "spill 失败必须返回 False")
        self.assertEqual(errors, 1)


class TestExpiry(unittest.TestCase):

    def test_only_system_expires(self):
        async def scenario():
            q = BoundedMessageQueue(maxsize=50, aging_seconds=0, expire_seconds=0.05)
            await q.put("order", priority=Priority.ORDER, msg_id="order")
            await q.put("chat", priority=Priority.CHAT, msg_id="chat")
            await q.put("sys", priority=Priority.SYSTEM, msg_id="sys")
            time.sleep(0.12)
            removed = q._purge_expired(time.time())
            return removed, [i.msg_id for i in q._items]

        removed, remaining = asyncio.run(scenario())
        self.assertEqual(removed, 1, "只应清掉 SYSTEM 一条")
        self.assertIn("order", remaining, "订单消息永不过期")
        self.assertIn("chat", remaining, "聊天消息永不过期")
        self.assertNotIn("sys", remaining)


class TestClear(unittest.TestCase):
    """C-05：重连/停止时必须能一次排空。"""

    def test_clear_empties_queue(self):
        async def scenario():
            q = BoundedMessageQueue(maxsize=50, aging_seconds=0)
            for i in range(5):
                await q.put("m%d" % i, priority=Priority.CHAT)
            n = await q.clear_async("reconnect")
            return n, q.qsize(), q.stats["cleared"]

        n, size, cleared = asyncio.run(scenario())
        self.assertEqual(n, 5)
        self.assertEqual(size, 0)
        self.assertEqual(cleared, 5)

    def test_get_timeout_returns_none(self):
        async def scenario():
            q = BoundedMessageQueue(maxsize=5, aging_seconds=0)
            started = time.time()
            item = await q.get(timeout=0.05)
            return item, time.time() - started

        item, elapsed = asyncio.run(scenario())
        self.assertIsNone(item)
        self.assertGreaterEqual(elapsed, 0.04)


class TestStats(unittest.TestCase):

    def test_snapshot_shape(self):
        async def scenario():
            q = BoundedMessageQueue(maxsize=10, aging_seconds=0)
            await q.put("a", priority=Priority.ORDER)
            await q.put("b", priority=Priority.SYSTEM)
            return q.snapshot()

        s = asyncio.run(scenario())
        for k in ("received", "dequeued", "spilled", "expired", "cleared", "qsize", "maxsize"):
            self.assertIn(k, s)
        self.assertEqual(s["qsize"], 2)
        self.assertEqual(s["pending_p1"], 1)
        self.assertEqual(s["pending_p3"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
