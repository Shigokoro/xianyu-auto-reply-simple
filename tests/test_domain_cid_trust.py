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


def call_sites(body: str, first: str, second: str):
    """返回两个**调用点**在函数体里的位置（剥掉 docstring 之后）。

    ★ 2026-10-12 变异检验暴露的假绿：函数 docstring 里写着
      "3) _await_delivery_landing()：等…回执"，于是 `body.find("_await_delivery_landing")`
      先命中**文档里的字样**。实测：把 `_learn_conversation_cid` 插到落地校验**之前**，
      原本的位置断言**仍然通过** —— 护栏形同虚设。
    所以位置断言一律只认调用点形态，且先剥掉 docstring。
    """
    code = re.sub(r'""".*?"""', "", body, flags=re.S)
    return code.find(first), code.find(second)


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
        """每一处学习调用都必须带 source，且 source 限定在**平台给出的证据**之内。"""
        sources = re.findall(r'_learn_conversation_cid\(\s*[^)]*?source="([a-z_]+)"', self.app)
        self.assertGreaterEqual(len(sources), 3, "应至少有三处基于证据的学习点")
        allowed = {
            "platform_conversation_frame",   # 平台推送的 singleChatConversation
            "inbound_chat_message",          # 买家真实入站消息
            "delivery_landed",               # 发送后"内容已进入会话"的回执
            "auto_delivery_landed",
            # ★ 2026-10-13 新增（对齐上游参考实现）：
            "create_chat_response",          # create_chat 的**响应**（由 mid 匹配保证归属本次请求）
            "conversation_list",             # 会话列表反查（**严格校验 pair 含本买家**才采用）
        }
        for src in sources:
            self.assertIn(src, allowed, "未知的证据来源: " + src)

    def test_delivery_landing_is_the_gate_for_learning(self):
        """发送路径的学习必须发生在落会话确认**之后**。"""
        # ★ 2026-10-12：#5 给该函数加了两个**可选**形参（order_id / buyer_id —— 拿不到会话 ID 时
        #   要把单号带进人工补发通知），旧断言写死了完整签名 `...delivery_steps):` ⇒ 锚点失配、
        #   守卫误报。这里改用**前缀**锚定（与下方 133 行同一写法）：不变式不变，只让签名尾部可增长。
        body = function_body(self.app, "async def send_delivery_steps_once(self, toid, item_id, delivery_steps")
        self.assertTrue(body, "找不到 send_delivery_steps_once")
        land, learn = call_sites(body,
                                 "await self._await_delivery_landing(",
                                 "self._learn_conversation_cid(")
        self.assertGreater(land, 0, "发货路径应有落地校验（调用点）")
        self.assertGreater(learn, 0, "发货路径应在确认后学习会话ID（调用点）")
        self.assertLess(land, learn, "必须先确认落会话，再学习会话ID")

    def test_auto_delivery_learns_only_after_landing(self):
        body = function_body(self.app, "async def _handle_auto_delivery(self, websocket, message: dict")
        self.assertTrue(body)
        # 同一处理（见 call_sites 注释）：只认调用点，且剥掉 docstring
        landed, learn = call_sites(body,
                                   "await self._await_delivery_landing(",
                                   "self._learn_conversation_cid(")
        self.assertGreater(landed, 0, "自动发货路径应有落地校验（调用点）")
        self.assertGreater(learn, 0, "自动发货路径应在确认后学习会话ID（调用点）")
        self.assertLess(landed, learn, "自动发货同样必须先确认落会话再学习")

    # ---------------- ★ S3 / F-3 残留窗口：未落地即作废"未确认过"的 cid ----------------

    def test_invalidation_helper_exists(self):
        body = function_body(self.app, "def _invalidate_untrusted_conversation_cid(self, peer_uid)")
        self.assertTrue(body, "应当有作废助手")
        self.assertIn("_conversation_cid_trusted", body, "判据必须是「有没有被证据确认过」")
        self.assertIn("delete_conversation_cid", body, "作废必须连带清持久化行")
        self.assertIn("_conversation_cid_cache.pop", body)

    def test_learned_cid_is_marked_trusted(self):
        body = function_body(self.app, "def _learn_conversation_cid(self, peer_uid, cid_text, *, source: str)")
        self.assertTrue(body)
        self.assertIn("_conversation_cid_trusted.add(peer)", body,
                      "被权威证据确认过的 cid 必须标记为可信（否则落地失败时会把好 cid 删掉）")

    def test_unverified_reads_are_not_trusted(self):
        body = function_body(self.app, "async def request_conversation_cid(self, toid, item_id")
        self.assertTrue(body)
        self.assertGreaterEqual(
            body.count("_conversation_cid_trusted.discard(toid_text)"), 2,
            "持久化行与聊天记录兜底值都必须按「未确认」对待（升级前落库的旧行就在这里被兜住）",
        )

    def test_both_landing_failure_paths_invalidate(self):
        manual = function_body(self.app, "async def _send_delivery_steps_once(self")
        if not manual:
            manual = function_body(self.app, "async def send_delivery_steps_once(self")
        marker_body = self.app
        auto = function_body(self.app, "async def _handle_auto_delivery(self, websocket, message: dict")
        self.assertGreater(
            marker_body.count("_invalidate_untrusted_conversation_cid("), 2,
            "两个落地失败分支都要调用作废助手（定义 1 次 + 调用 ≥2 次）",
        )
        self.assertIn("_invalidate_untrusted_conversation_cid", auto,
                      "自动发货路径的落地失败分支也必须作废")
        self.assertIn("_probe_verifiable", auto,
                      "纯图片卡券属「无法校验」，不能误判成未落地")


@unittest.skipUnless(
    __import__("importlib").util.find_spec("loguru") is not None,
    "需要容器环境（loguru）",
)
class TestCidInvalidationRuntime(unittest.TestCase):
    """运行时验证：未确认的 cid 在落地失败时被作废，已确认的必须保留。"""

    COOKIE = "TEST-F3-COOKIE"
    PEER = "TEST-F3-PEER"

    @classmethod
    def setUpClass(cls):
        import importlib
        cls.mod = importlib.import_module("XianyuAutoAsync")
        cls.db = importlib.import_module("db_manager").db_manager

    def setUp(self):
        self.db.delete_conversation_cid(self.COOKIE, self.PEER)

    def tearDown(self):
        self.db.delete_conversation_cid(self.COOKIE, self.PEER)

    def _fake_instance(self, trusted=False, cid="cid-from-old-row"):
        inst = object.__new__(self.mod.XianyuLive)
        inst.cookie_id = self.COOKIE
        inst._conversation_cid_cache = {self.PEER: cid}
        inst._conversation_cid_trusted = {self.PEER} if trusted else set()
        return inst

    def _seed_row(self, cid="cid-from-old-row"):
        self.assertTrue(self.db.save_conversation_cid(self.COOKIE, self.PEER, cid))
        self.assertEqual(self.db.get_conversation_cid(self.COOKIE, self.PEER), cid)

    def test_untrusted_cid_is_dropped_on_failed_landing(self):
        self._seed_row()
        inst = self._fake_instance(trusted=False)

        self.assertTrue(inst._invalidate_untrusted_conversation_cid(self.PEER))
        self.assertNotIn(self.PEER, inst._conversation_cid_cache, "内存缓存必须清掉")
        self.assertIsNone(
            self.db.get_conversation_cid(self.COOKIE, self.PEER),
            "★ 升级前落库的未确认行必须被作废（这正是 F-3 的残留窗口）",
        )

    def test_trusted_cid_is_kept_on_failed_landing(self):
        self._seed_row(cid="cid-verified")
        inst = self._fake_instance(trusted=True, cid="cid-verified")

        self.assertFalse(
            inst._invalidate_untrusted_conversation_cid(self.PEER),
            "已确认过的 cid 不得因一次丢帧就作废（否则下次 create_chat 会另建会话）",
        )
        self.assertEqual(inst._conversation_cid_cache.get(self.PEER), "cid-verified")
        self.assertEqual(self.db.get_conversation_cid(self.COOKIE, self.PEER), "cid-verified")

    def test_empty_peer_is_noop(self):
        inst = self._fake_instance()
        self.assertFalse(inst._invalidate_untrusted_conversation_cid(""))
        self.assertFalse(inst._invalidate_untrusted_conversation_cid(None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
