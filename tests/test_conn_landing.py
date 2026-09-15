"""conn.session.LandingWaiter 的单元测试（★ F-2 落地校验）。

为什么用 waiter 表而不是 websocket.recv()：
  主连接的 async for message 循环在消费全部入站帧，旁路 recv() 会把帧偷走。
  所以落地校验必须"由主循环喂帧"，本类就是那个匹配器。
"""
import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from conn.session import LandingWaiter  # noqa: E402


class TestLandingWaiter(unittest.TestCase):

    def test_feed_confirms_matching_probe(self):
        async def scenario():
            w = LandingWaiter(probe_chars=24)
            h = w.create("衣柜管理系统新版卡密 ABC-123")
            self.assertEqual(w.pending(), 1)
            hit = w.feed('{"body":{"singleChatConversation":{"lastMessage":"衣柜管理系统新版卡密 ABC-123"}}}')
            ok = await w.wait(h, timeout=1.0)
            return hit, ok, w.confirmed_count

        hit, ok, confirmed = asyncio.run(scenario())
        self.assertEqual(len(hit), 1)
        self.assertTrue(ok, "命中探针后 wait 应返回 True")
        self.assertEqual(confirmed, 1)

    def test_feed_ignores_non_matching_frame(self):
        async def scenario():
            w = LandingWaiter()
            h = w.create("卡密 XYZ")
            hit = w.feed('{"body":{"syncPushPackage":{"data":[]}}}')
            still_pending = w.pending()
            ok = await w.wait(h, timeout=0.05)
            return hit, still_pending, ok, w.timeout_count

        hit, pending, ok, timeouts = asyncio.run(scenario())
        self.assertEqual(hit, [])
        self.assertEqual(pending, 1)
        self.assertFalse(ok, "没命中应超时返回 False")
        self.assertEqual(timeouts, 1)

    def test_probe_is_truncated_to_probe_chars(self):
        async def scenario():
            w = LandingWaiter(probe_chars=8)
            h = w.create("0123456789ABCDEF")
            return h["probe"]

        probe = asyncio.run(scenario())
        self.assertEqual(probe, "01234567", "探针只取前 probe_chars 个字符")

    def test_only_matching_waiter_is_confirmed(self):
        async def scenario():
            w = LandingWaiter()
            h1 = w.create("AAA-111")
            h2 = w.create("BBB-222")
            hit = w.feed("会话里有 BBB-222 这一段")
            ok1 = await w.wait(h1, timeout=0.05)
            ok2 = await w.wait(h2, timeout=1.0)
            return hit, ok1, ok2

        hit, ok1, ok2 = asyncio.run(scenario())
        self.assertEqual(len(hit), 1)
        self.assertFalse(ok1, "不匹配的那个不应被确认")
        self.assertTrue(ok2, "匹配的那个应被确认")

    def test_overflow_drops_oldest(self):
        async def scenario():
            w = LandingWaiter(max_pending=2)
            h1 = w.create("FIRST")
            h2 = w.create("SECOND")
            h3 = w.create("THIRD")
            # 注意：wait 超时会把 waiter 摘掉，所以上界要在等待之前查
            pending_after = w.pending()
            ok1 = await w.wait(h1, timeout=0.05)
            return ok1, pending_after, w.dropped_count

        ok1, pending, dropped = asyncio.run(scenario())
        self.assertEqual(pending, 2, "上界 max_pending 应被遵守")
        self.assertFalse(ok1, "最老的应在溢出时被丢弃")
        self.assertEqual(dropped, 1)

    def test_fail_all_resolves_pending_as_false(self):
        async def scenario():
            w = LandingWaiter()
            h1 = w.create("A-1")
            h2 = w.create("B-2")
            n = w.fail_all("reconnect")
            ok1 = await w.wait(h1, timeout=0.05)
            ok2 = await w.wait(h2, timeout=0.05)
            return n, ok1, ok2, w.pending()

        n, ok1, ok2, pending = asyncio.run(scenario())
        self.assertEqual(n, 2)
        self.assertFalse(ok1)
        self.assertFalse(ok2)
        self.assertEqual(pending, 0)

    def test_empty_probe_never_matches(self):
        async def scenario():
            w = LandingWaiter()
            h = w.create("   ")
            hit = w.feed("任何内容")
            ok = await w.wait(h, timeout=0.05)
            return hit, ok

        hit, ok = asyncio.run(scenario())
        self.assertEqual(hit, [])
        self.assertFalse(ok, "空探针不应匹配任何内容")

    def test_feed_without_waiters_is_cheap_noop(self):
        w = LandingWaiter()
        self.assertEqual(w.feed("anything"), [])
        self.assertEqual(w.pending(), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
