"""S1-P4 域层：F-3 会话ID只信回执 回归测试。

F-3（P1）
--------
send_msg() 里有一段**无条件**的会话ID学习（甚至写在 ws.send 之前）：

    peer_uid = str(toid or "").split("@")[0].strip()
    cid_text = str(cid or "").split("@")[0].strip()
    if peer_uid and cid_text:                      # 只校验"非空"
        self._conversation_cid_cache[peer_uid] = cid_text
        _db_for_cid.save_conversation_cid(...)     # 并且落库

而会话ID 解析顺序的第 ④ 步 create_chat() 会**主动向平台新建会话** ——
若目标买家其实已有会话，新建的可能是错的 cid；它一旦被写进缓存+落库，
就会永久污染后续所有发送（自锁死循环）。

修复：只信三种证据
--------
  platform_conversation_frame  平台推送的 singleChatConversation（cid 与 pair 由平台给出）
  inbound_chat_message         买家真实入站消息（chat_id 与 senderUserId 由平台给出）
  delivery_landed              发送后收到"内容已进入会话"的回执（F-2 落地校验）

三者统一走 _learn_conversation_cid(peer, cid, source=...)，它会写内存并持久化；
send_msg() 不再学习任何会话ID。
"""
import io
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "XianyuAutoAsync.py")


def raw_code(path: str) -> str:
    """剥掉 # 注释，保留缩进（契约检查要按函数边界切片）。"""
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    return re.sub(r"#[^\n]*", "", src)


def function_body(app: str, marker: str, limit: int = 12000) -> str:
    fn = app.find(marker)
    if fn < 0:
        return ""
    nxt = app.find("\n    async def ", fn + 10)
    nxt2 = app.find("\n    def ", fn + 10)
    nxt3 = app.find("\n    @staticmethod", fn + 10)
    cands = [x for x in (nxt, nxt2, nxt3) if x > 0]
    end = min(cands) if cands else fn + limit
    return app[fn:end]


class TestConversationCidTrust(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = raw_code(APP)

    def test_send_msg_no_longer_learns_cid(self):
        """★ F-3 核心：send_msg 里不得再出现任何会话ID写入。"""
        body = function_body(self.app, "async def send_msg(self, ws, cid, toid, text):")
        self.assertTrue(body, "找不到 send_msg")
        self.assertNotIn("_conversation_cid_cache[", body,
                         "send_msg 又直接写会话ID缓存了")
        self.assertNotIn("save_conversation_cid", body,
                         "send_msg 又持久化会话ID了")
        self.assertNotIn("_learn_conversation_cid", body,
                         "send_msg 不得学习会话ID —— 它拿不到任何证据")

    def test_learn_helper_exists_and_persists(self):
        self.assertIn("def _learn_conversation_cid(self, peer_uid, cid_text, *, source: str)", self.app)
        body = function_body(self.app, "def _learn_conversation_cid(self, peer_uid, cid_text")
        self.assertIn("_conversation_cid_cache[peer] = cid", body)
        self.assertIn("save_conversation_cid", body, "学习到可信ID后应持久化")
        self.assertIn("source", body, "必须记录证据来源，便于排查")

    def test_all_learn_sites_are_evidence_based(self):
        """每一处学习调用都必须带 source，且 source 限定在三种证据内。"""
        sources = re.findall(r'_learn_conversation_cid\(\s*[^)]*?source="([a-z_]+)"', self.app)
        self.assertGreaterEqual(len(sources), 3, "应至少有三处基于证据的学习点")
        allowed = {"platform_conversation_frame", "inbound_chat_message",
                   "delivery_landed", "auto_delivery_landed"}
        for src in sources:
            self.assertIn(src, allowed, "未知的证据来源: " + src)

    def test_delivery_landing_is_the_gate_for_learning(self):
        """发送路径的学习必须发生在落会话确认**之后**。"""
        body = function_body(self.app, "async def send_delivery_steps_once(self, toid, item_id, delivery_steps):")
        self.assertTrue(body)
        land = body.find("_await_delivery_landing")
        learn = body.find("_learn_conversation_cid")
        self.assertGreater(land, 0, "发货路径应有落地校验")
        self.assertGreater(learn, 0, "发货路径应在确认后学习会话ID")
        self.assertLess(land, learn, "必须先确认落会话，再学习会话ID")

    def test_auto_delivery_learns_only_after_landing(self):
        body = function_body(self.app, "async def _handle_auto_delivery(self, websocket, message: dict")
        self.assertTrue(body)
        landed = body.find("_await_delivery_landing")
        learn = body.find("_learn_conversation_cid")
        self.assertGreater(landed, 0)
        self.assertGreater(learn, 0)
        self.assertLess(landed, learn, "自动发货同样必须先确认落会话再学习")


if __name__ == "__main__":
    unittest.main(verbosity=2)
