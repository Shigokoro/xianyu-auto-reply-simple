"""conn.locks.CrossLoopLock 的单元测试（★ F10 跨事件循环互斥）。

为什么不能用 asyncio.Lock：
  本进程里有两个事件循环 —— WS 客户端在主循环，uvicorn（Web API）在后台线程
  自己的循环里。asyncio.Lock 绑定首次 await 的循环，跨循环会抛错；
  旧代码"发现循环不匹配就换一把新锁"，而那等于**没有互斥**：
  WS 线程持有锁 A 抓详情的同一时刻，API 线程拿着新建的锁 B 也在抓同一订单 ——
  两个无头浏览器 + 两个 read-modify-write 周期。
"""
import asyncio
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from conn.locks import CrossLoopLock  # noqa: E402


class TestCrossLoopLock(unittest.TestCase):

    def test_basic_mutual_exclusion_in_one_loop(self):
        lock = CrossLoopLock(poll_interval=0.01)
        order = []

        async def scenario():
            async def worker(name):
                async with lock:
                    order.append("enter-" + name)
                    await asyncio.sleep(0.05)
                    order.append("exit-" + name)

            await asyncio.gather(worker("1"), worker("2"), worker("3"))

        asyncio.run(scenario())
        # 每对 enter/exit 必须相邻 —— 说明同一时刻只有一个持有者
        for i in range(0, len(order), 2):
            self.assertTrue(order[i].startswith("enter"), order)
            self.assertTrue(order[i + 1].startswith("exit"), order)
            self.assertEqual(order[i].split("-")[1], order[i + 1].split("-")[1], order)
        self.assertEqual(lock.acquire_count, 3)

    def test_mutual_exclusion_across_two_event_loops(self):
        """★ F10 核心：模拟 WS 主循环 + uvicorn 后台循环，两者必须互斥。"""
        lock = CrossLoopLock(poll_interval=0.01)
        events = []

        def other_loop():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            async def main():
                async with lock:
                    events.append(("enter", "B"))
                    await asyncio.sleep(0.25)
                    events.append(("exit", "B"))

            try:
                loop.run_until_complete(main())
            finally:
                loop.close()

        async def scenario():
            snapshot = None
            async with lock:
                events.append(("enter", "A"))
                t = threading.Thread(target=other_loop, daemon=True)
                t.start()
                # B 在这段时间里应当**拿不到**锁
                await asyncio.sleep(0.12)
                snapshot = list(events)
                await asyncio.sleep(0.20)
                events.append(("exit", "A"))
            t.join(timeout=3)
            return snapshot

        snapshot = asyncio.run(scenario())
        self.assertEqual(snapshot, [("enter", "A")],
                         "★ A 持有期间 B 不得进入 —— 旧实现会换一把新锁直接放行")
        self.assertEqual([e[0] for e in events], ["enter", "exit", "enter", "exit"], events)
        self.assertEqual(events[0][1], "A")
        self.assertEqual(events[2][1], "B")
        self.assertGreaterEqual(lock.contend_count, 1, "B 应当发生过竞争等待")

    def test_locked_reflects_state(self):
        """locked() 供清理逻辑判断"这个锁正在被用"，不能删。"""
        lock = CrossLoopLock(poll_interval=0.01)

        async def scenario():
            before = lock.locked()
            async with lock:
                inside = lock.locked()
            return before, inside, lock.locked()

        before, inside, after = asyncio.run(scenario())
        self.assertFalse(before)
        self.assertTrue(inside)
        self.assertFalse(after)

    def test_locked_is_true_while_held_from_another_loop(self):
        lock = CrossLoopLock(poll_interval=0.01)
        observed = {}

        def other_loop():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            async def main():
                async with lock:
                    await asyncio.sleep(0.2)

            try:
                loop.run_until_complete(main())
            finally:
                loop.close()

        async def scenario():
            t = threading.Thread(target=other_loop, daemon=True)
            t.start()
            for _ in range(50):
                await asyncio.sleep(0.01)
                if lock.locked():
                    break
            observed["locked"] = lock.locked()
            t.join(timeout=3)
            return lock.locked()

        final = asyncio.run(scenario())
        self.assertTrue(observed["locked"], "另一个循环持有时 locked() 必须为 True")
        self.assertFalse(final, "释放后 locked() 必须为 False")

    def test_release_on_exception(self):
        lock = CrossLoopLock(poll_interval=0.01)

        async def scenario():
            try:
                async with lock:
                    raise ValueError("boom")
            except ValueError:
                pass
            return lock.locked()

        self.assertFalse(asyncio.run(scenario()), "异常路径也必须释放锁")

    def test_cancellation_while_waiting_does_not_leak(self):
        lock = CrossLoopLock(poll_interval=0.01)

        async def scenario():
            async with lock:
                waiter = asyncio.create_task(_take(lock))
                await asyncio.sleep(0.05)
                waiter.cancel()
                try:
                    await waiter
                except asyncio.CancelledError:
                    pass
            # 持有者已释放；被取消的等待者不应把锁"吃掉"
            return lock.locked(), lock.acquire_count

        locked, acquires = asyncio.run(scenario())
        self.assertFalse(locked)
        self.assertEqual(acquires, 1, "被取消的等待者不应计入成功获取")


async def _take(lock):
    async with lock:
        await asyncio.sleep(1)


class TestOrderDetailLockWiring(unittest.TestCase):
    """F10 接线契约：应用层必须真的用上跨循环锁。"""

    @classmethod
    def setUpClass(cls):
        import re as _re
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "XianyuAutoAsync.py"), "r", encoding="utf-8") as fh:
            cls.app = _re.sub(r"#[^\n]*", "", fh.read())

    def test_lock_container_uses_cross_loop_lock(self):
        self.assertIn("from conn.locks import CrossLoopLock", self.app)
        self.assertIn("_order_detail_locks = defaultdict(CrossLoopLock)", self.app,
                      "订单详情锁容器必须换成跨循环锁")

    def test_rebuild_on_loop_mismatch_is_gone(self):
        """★ 不得再出现"循环不匹配就换一把新锁" —— 那等于放弃互斥。"""
        self.assertNotIn("lock_loop is not current_loop", self.app)
        self.assertNotIn("事件循环不匹配，已重建", self.app)

    def test_cleanup_skips_held_locks(self):
        """★ 清理不得删除仍被持有的锁（否则下一个调用者会拿到新锁 → 并发抓取）。"""
        idx = self.app.find("expired_detail_locks:")
        self.assertGreater(idx, 0)
        block = self.app[idx:idx + 900]
        self.assertIn("locked", block, "清理前必须检查 locked()")
        self.assertIn("continue", block, "被持有的锁必须跳过，不能删")

if __name__ == "__main__":
    unittest.main(verbosity=2)
