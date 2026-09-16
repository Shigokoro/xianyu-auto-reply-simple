"""方案 C3 第五刀·第 12 段：services/send_message_result.py 的纯函数回归测试。

双跑对拍 + 阳性对照。重点钉住三件事：
  1. 六条文案逐字面 —— 这是**对外 API**（第三方直接调用）能看到的话；
  2. rejected_detail 的 \`or\` 语义：detail 为 None/空串/假值都走兜底，其余原样透传；
  3. ★ 两处 except 里的 \`'clean_param' in locals()\` 守卫必须**原样保留** ——
     本段只搬文案，不动异常路径；用阳性对照把它钉住（共 4 处）。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import send_message_result as smr      # noqa: E402


def original_rejected_detail(detail):
    return str(detail or "发送消息失败，请稍后重试")


class TestLiterals(unittest.TestCase):

    def test_exact_texts(self):
        self.assertEqual(smr.no_instance(), "账号实例不存在或未连接，请检查账号状态")
        self.assertEqual(smr.ws_state_abnormal("CONNECTING"), "账号WebSocket连接状态异常(CONNECTING)，请等待重连")
        self.assertEqual(smr.ws_not_ready(), "账号WebSocket连接未就绪，请等待重连")
        self.assertEqual(smr.send_ok(), "消息发送成功")
        self.assertEqual(smr.send_failed(), "发送消息失败，请稍后重试")

    def test_constants_equal_functions(self):
        self.assertEqual(smr.no_instance(), smr.MSG_NO_INSTANCE)
        self.assertEqual(smr.ws_not_ready(), smr.MSG_WS_NOT_READY)
        self.assertEqual(smr.send_ok(), smr.MSG_SEND_OK)
        self.assertEqual(smr.send_failed(), smr.MSG_SEND_FAILED)

    def test_ws_state_uses_the_raw_value(self):
        """★ 文案里带原始状态值，调用方靠它排查 —— 别改成只写「异常」。"""
        for v in ("CONNECTING", "DISCONNECTED", "RECONNECTING", 0, None):
            got = smr.ws_state_abnormal(v)
            self.assertIn("(%s)" % v, got, repr(v))
            self.assertTrue(got.startswith("账号WebSocket连接状态异常"))
            self.assertTrue(got.endswith("，请等待重连"))

    def test_two_failure_texts_are_one_literal(self):
        """兜底 except 与 HTTPException 的空 detail 兜底必须是同一句话。"""
        self.assertEqual(smr.send_failed(), smr.rejected_detail(None))
        self.assertEqual(smr.send_failed(), smr.rejected_detail(""))
        self.assertEqual(smr.MSG_SEND_FAILED, "发送消息失败，请稍后重试")


class TestRejectedDetail(unittest.TestCase):

    def test_double_run(self):
        for d in (None, "", "被拒绝：缺少参数", 0, False, "0", " ", 123, ["x"]):
            self.assertEqual(smr.rejected_detail(d), original_rejected_detail(d), repr(d))

    def test_truthy_detail_passes_through(self):
        self.assertEqual(smr.rejected_detail("黑名单拦截"), "黑名单拦截")
        self.assertNotEqual(smr.rejected_detail("黑名单拦截"), smr.send_failed(),
                            "本用例要有区分度：有 detail 时不该用兜底文案")

    def test_falsy_detail_falls_back(self):
        """★ or 的语义：None / 空串 / 0 / False 都走兜底。"""
        for d in (None, "", 0, False):
            self.assertEqual(smr.rejected_detail(d), "发送消息失败，请稍后重试", repr(d))

    def test_result_is_always_str(self):
        for d in (123, None, ["x"], {"a": 1}):
            self.assertIsInstance(smr.rejected_detail(d), str, repr(d))


class TestReplyServerWiring(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, 'reply_server.py'), encoding='utf-8') as f:
            cls.src = f.read()
        start = cls.src.index('async def send_message_api')
        body = cls.src[start:]
        cls.seg = body[:body.index("\n@app.")]

    def test_literals_moved_out(self):
        for lit in ("账号实例不存在或未连接，请检查账号状态",
                    "账号WebSocket连接未就绪，请等待重连",
                    "消息发送成功",
                    "发送消息失败，请稍后重试"):
            self.assertNotIn(lit, self.seg, lit)
        self.assertNotIn('账号WebSocket连接状态异常(', self.seg)

    def test_call_sites(self):
        for fn in ('no_instance(', 'ws_state_abnormal(', 'ws_not_ready(',
                   'send_ok(', 'send_failed(', 'rejected_detail('):
            self.assertEqual(self.seg.count('send_message_result.' + fn), 1, fn)

    def test_locals_guards_are_untouched(self):
        """★ 阳性对照：本段只搬文案，两处 except 的 locals() 守卫必须原样在（共 4 行）。"""
        self.assertEqual(self.seg.count("if 'clean_param' in locals()"), 4,
                         'cookie_id / to_user_id 各两处（HTTPException 分支 + 兜底分支）')

    def test_preflight_module_still_used(self):
        """★ 阳性对照：第 6 段的前置校验模块不能被本段顺手替换掉。"""
        self.assertIn('send_message_preflight.clean_param', self.seg)
        self.assertIn('send_message_preflight.first_missing_param(', self.seg)
        self.assertIn('send_message_preflight.is_test_api_key(', self.seg)
        self.assertIn('send_message_preflight.missing_param_message(', self.seg)

    def test_response_model_unchanged(self):
        self.assertIn("@app.post('/send-message', response_model=SendMessageResponse)", self.src)


if __name__ == '__main__':
    unittest.main(verbosity=2)
