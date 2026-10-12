"""S1-P4 域层：F-1 单连接原则回归测试。

F-1（P0）
--------
主连接之外，代码里还有三处会为**同一账号、同一 cookie** 新建 WebSocket：
    send_msg_once                  单发消息
    send_delivery_steps_once       发货（自动发货 + 手动接口都走它）
    fetch_conversation_last_message 会话核验
平台把同账号多连接当成并发会话，回 RGV587_ERROR::哎呦喂,被挤爆啦，
并可能踢掉主连接、使 Cookie 失效。

本次修复
--------
  send_msg_once                    删除（全仓库零调用的死代码）
  _handle_websocket_connection      删除（随 send_msg_once 成为孤儿）
  _handle_websocket_connection_steps 删除（随重写成为孤儿）
  _read_conversation_from_ws        删除（随重写成为孤儿）
  send_delivery_steps_once          改为走主连接：request_conversation_cid ->
                                    _send_delivery_steps -> _await_delivery_landing
  fetch_conversation_last_message   改为走主连接：create_chat 触发推送 ->
                                    主循环把 singleChatConversation 写进快照缓存 -> 轮询缓存
  新增 ConnectionGuard 接线          拿不到连接就抛 NoActiveConnection，
                                    **宁可抛异常也绝不悄悄新建连接**

结果：全文件 websockets.connect 只剩 2 处，都在主连接工厂 _create_websocket_connection 内。
"""
import asyncio
import io
import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_conn_integration_fakews import HAS_APP, IMPORT_ERROR, build_live, run_with_server  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "XianyuAutoAsync.py")


def raw_code(path: str) -> str:
    """剥掉 # 注释，保留缩进（契约检查要按函数边界切片）。"""
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    return re.sub(r"#[^\n]*", "", src)


class TestSingleConnectionContract(unittest.TestCase):
    """源码契约：全文件只允许主连接工厂建连。"""

    @classmethod
    def setUpClass(cls):
        cls.app = raw_code(APP)

    def test_only_main_connection_factory_opens_a_socket(self):
        hits = [m.start() for m in re.finditer(r"websockets\.connect\(", self.app)]
        self.assertEqual(
            len(hits), 2,
            "websockets.connect 应只出现在主连接工厂里（两个分支：extra_headers / additional_headers）",
        )
        fn = self.app.find("async def _create_websocket_connection(self, headers):")
        nxt = self.app.find("\n    async def ", fn + 10)
        self.assertGreater(fn, 0)
        for pos in hits:
            self.assertGreater(pos, fn)
            self.assertLess(pos, nxt, "建连点必须落在 _create_websocket_connection 内部")

    def test_extra_connection_functions_are_gone(self):
        for name in ("async def send_msg_once(self",
                     "async def _handle_websocket_connection(self",
                     "async def _handle_websocket_connection_steps(self",
                     "async def _read_conversation_from_ws(self"):
            self.assertNotIn(name, self.app, name + " 应已删除")

    def test_delivery_refuses_to_open_a_new_connection(self):
        """发货走 ConnectionGuard；拿不到连接时**不许**退回额外建连。"""
        # ★ 2026-10-12：同上 —— 用**前缀**锚定，避免"签名加可选形参 ⇒ 守卫误报"。
        fn = self.app.find("async def send_delivery_steps_once(self, toid, item_id, delivery_steps")
        self.assertGreater(fn, 0)
        nxt = self.app.find("\n    async def ", fn + 10)
        body = self.app[fn: nxt if nxt > 0 else fn + 6000]
        self.assertIn("self._connection_guard.require()", body)
        self.assertIn("NoActiveConnection", body)
        self.assertNotIn("websockets.connect", body, "发货路径不得再自己建连")
        self.assertIn("_await_delivery_landing", body, "发货后应做落地校验（F-2）")

    def test_conversation_read_uses_main_connection(self):
        fn = self.app.find("async def fetch_conversation_last_message(self, toid, item_id")
        self.assertGreater(fn, 0)
        nxt = self.app.find("\n    async def ", fn + 10)
        end2 = self.app.find("\n    @staticmethod", fn + 10)
        cands = [x for x in (nxt, end2) if x > 0]
        body = self.app[fn: min(cands) if cands else fn + 4000]
        self.assertNotIn("websockets.connect", body)
        self.assertIn("_conversation_snapshot_cache", body)


@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestSingleConnectionRuntime(unittest.TestCase):

    def test_delivery_goes_through_main_connection(self):
        """★ F-1：发货经主连接发出，连接数不增，且能拿到落会话回执。"""

        async def body(server, live):
            await asyncio.sleep(1.5)                 # 等主循环进入 async for
            base_connections = server.connections
            live._conversation_cid_cache["222"] = "9988"   # 预置会话ID，避免 create_chat

            async def echo():
                deadline = time.time() + 8.0
                while time.time() < deadline:
                    await asyncio.sleep(0.2)
                    if server.count_lwp("/r/MessageSend/sendByReceiverScope") > 0:
                        await server.push_raw({
                            "headers": {"mid": "ECHO-DELIVERY"},
                            "body": {"singleChatConversation": {
                                "cid": "9988@goofish",
                                "pairFirst": "3346603064",
                                "pairSecond": "222",
                                "lastMessage": {"message": {
                                    "extension": {"reminderContent": "卡密ABC-999"},
                                }},
                            }},
                        })
                        return

            asyncio.create_task(echo())
            ok = await live.send_delivery_steps_once(
                "222", "ITEM-1", [{"type": "text", "content": "卡密ABC-999"}]
            )
            await asyncio.sleep(0.5)
            return {
                "ok": ok,
                "base": base_connections,
                "after": server.connections,
                "sent": server.count_lwp("/r/MessageSend/sendByReceiverScope"),
                "landed": live.last_delivery_landed,
            }

        r = asyncio.run(run_with_server(build_live, body, total_timeout=90.0))
        self.assertTrue(r["ok"], "发货应返回成功（帧已被平台接受）")
        self.assertEqual(r["after"], r["base"],
                         "★ 发货不得为同一账号额外建连（F-1）")
        self.assertGreaterEqual(r["sent"], 1, "应经主连接发出 sendByReceiverScope")
        self.assertTrue(r["landed"], "应收到落会话回执（F-2 的落地校验生效）")


if __name__ == "__main__":
    unittest.main(verbosity=2)
