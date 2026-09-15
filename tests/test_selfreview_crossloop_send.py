"""自审专用：验证「从另一个事件循环调用 send_delivery_steps_once」是否可行。

为什么必须验：
  Start.py:574 把 uvicorn 跑在**独立线程 + 独立事件循环**里；
  而 F-1 修复后，手动发货接口（uvicorn 循环）会走 ConnectionGuard 拿到**主连接**
  的 websocket，然后 ws.send()。
  如果 websockets 12 的对象绑定创建它的循环，这一步就会失败 ——
  那我的 F-1 修复等于把手动发货改坏了。

  注意：这个模式在代码库里**本来就有**（reply_server.py:2331 / 13741 直接用
  live_instance.ws 发送），所以结论对它们同样适用。
"""
import asyncio
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_conn_integration_fakews import HAS_APP, IMPORT_ERROR, build_live, run_with_server  # noqa: E402


@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestCrossLoopSend(unittest.TestCase):

    def test_send_delivery_from_another_event_loop(self):
        """★ 决定性实验：主循环持有连接，另一个线程的循环调用发货。"""

        async def body(server, live):
            await asyncio.sleep(1.5)
            live._conversation_cid_cache["222"] = "9988"
            base_connections = server.connections

            result = {}

            def other_loop():
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)

                async def run():
                    try:
                        ok = await live.send_delivery_steps_once(
                            "222", "ITEM-X", [{"type": "text", "content": "跨循环测试卡密"}],
                        )
                        result["ok"] = ok
                    except Exception as e:
                        result["error"] = type(e).__name__ + ": " + str(e)[:200]

                try:
                    loop.run_until_complete(run())
                finally:
                    loop.close()

            t = threading.Thread(target=other_loop, daemon=True)
            t.start()
            # ★ 自审修正：这里**必须**用 to_thread 等待。
            #   第一版写的是 t.join(timeout=25) —— 那会在事件循环里同步阻塞，
            #   心跳因此停发 8 秒，看门狗触发重连，测试里看到"连接数 1 -> 2"
            #   误以为是产品问题。实际是**测试自己阻塞了主循环**。
            await asyncio.to_thread(t.join, 25)
            await asyncio.sleep(0.5)
            return {
                "result": result,
                "base": base_connections,
                "after": server.connections,
                "sent": server.count_lwp("/r/MessageSend/sendByReceiverScope"),
                "alive": t.is_alive(),
            }

        r = asyncio.run(run_with_server(build_live, body, total_timeout=90.0))
        print("")
        print("  跨循环调用结果: " + repr(r["result"]))
        print("  连接数 %d -> %d, 发出的发送帧 = %d" % (r["base"], r["after"], r["sent"]))
        self.assertFalse(r["alive"], "另一个循环的调用不应挂死")
        self.assertNotIn("error", r["result"],
                         "★ 跨循环 ws.send() 抛异常了 —— F-1 的手动发货路径会被改坏")


if __name__ == "__main__":
    unittest.main(verbosity=2)
