"""方案 C3 第五刀·第 4/14 段：services/auth_session.py 的纯函数回归测试。

★ 第 14 段补：/login 里其实有**三处**成功块，第 4 段漏了「邮箱 + 验证码」那处。
  本文件除原有的两处双跑外，补上第三处的逐字面双跑与一条**全仓结构守卫**
  （reply_server 里每一处 SESSION_TOKENS 赋值都必须是 payload.session）——
  那条守卫才是能防止「又漏一处」的东西：光靠人读代码找重复，第 4 段已经漏过一次。

双跑对拍：把**原代码三处成功块**（用户名登录 / 邮箱密码登录 / 邮箱验证码登录）原样抄进来，
对同一批 user 记录逐字段比较 —— 这两处此前是逐字面重复，改一处忘另一处就会让
"邮箱登录进去的人看不到管理员菜单"这类问题只在一半入口出现。

★ 钉住 SESSION_TOKENS 的形状：/login 之后的**每个**请求都靠它取 user_id / is_admin，
  它的键集就是鉴权契约。
★ 钉住原代码的排版怪癖：（管理员）与 (IP 之间没有空格；非管理员时"登录成功"后有空格。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import auth_session as aas        # noqa: E402

TS = 1757970000.0
TOKEN = "TEST-TOKEN-abc"

ADMIN = {"id": 1, "username": "admin", "is_admin": True}
PLAIN = {"id": 7, "username": "someone"}
EXPLICIT_FALSE = {"id": 9, "username": "x", "is_admin": False}


def original_session(user, token, timestamp):
    """原代码两处成功块里的 SESSION_TOKENS 条目（原样抄写）。"""
    user_is_admin = user.get("is_admin", False)
    return {
        "user_id": user["id"],
        "username": user["username"],
        "is_admin": user_is_admin,
        "timestamp": timestamp,
    }


def original_log_text(user, client_ip, kind):
    """原代码前两处成功块的日志（原样抄写；kind 决定"邮箱"前缀）。"""
    user_is_admin = user.get("is_admin", False)
    prefix = "" if kind == "用户名" else "邮箱"
    if user_is_admin:
        return f"【{user['username']}#{user['id']}】{prefix}登录成功（管理员）(IP: {client_ip})"
    return f"【{user['username']}#{user['id']}】{prefix}登录成功 (IP: {client_ip})"


def original_log_text_verification(user, client_ip):
    """★ 第三处（邮箱 + 验证码）的日志，原样抄写 —— 注意前缀是"验证码"不是"邮箱"。"""
    user_is_admin = user.get("is_admin", False)
    if user_is_admin:
        return f"【{user['username']}#{user['id']}】验证码登录成功（管理员）(IP: {client_ip})"
    return f"【{user['username']}#{user['id']}】验证码登录成功 (IP: {client_ip})"


def original_verification_session(user, token, timestamp):
    """★ 第三处手搓的 SESSION_TOKENS 条目，原样抄写。"""
    user_is_admin = user.get("is_admin", False)
    return {
        'user_id': user['id'],
        'username': user['username'],
        'is_admin': user_is_admin,
        'timestamp': timestamp,
    }


class TestDualRun(unittest.TestCase):

    def test_session_entry_matches_original(self):
        for user in (ADMIN, PLAIN, EXPLICIT_FALSE):
            got = aas.success_payload(user, token=TOKEN, timestamp=TS)
            self.assertEqual(got.session, original_session(user, TOKEN, TS),
                             "user=%r" % (user,))

    def test_response_fields_match_original(self):
        for user in (ADMIN, PLAIN, EXPLICIT_FALSE):
            got = aas.success_payload(user, token=TOKEN, timestamp=TS)
            self.assertEqual(got.token, TOKEN)
            self.assertEqual(got.user_id, user["id"])
            self.assertEqual(got.username, user["username"])
            self.assertEqual(got.is_admin, user.get("is_admin", False))

    def test_log_text_matches_original(self):
        for user in (ADMIN, PLAIN, EXPLICIT_FALSE):
            for kind in ("用户名", "邮箱"):
                self.assertEqual(
                    aas.success_log_text(user, "10.0.0.9", kind=kind),
                    original_log_text(user, "10.0.0.9", kind),
                    "user=%r kind=%r" % (user, kind))

    def test_verification_path_double_run(self):
        """★ 第 14 段：第三处（邮箱 + 验证码）与服务的产出逐字面对齐。"""
        for user in (ADMIN, PLAIN, EXPLICIT_FALSE):
            self.assertEqual(
                aas.success_log_text(user, "10.0.0.9", kind="验证码"),
                original_log_text_verification(user, "10.0.0.9"),
                "user=%r" % (user,))
            got = aas.success_payload(user, token=TOKEN, timestamp=TS)
            self.assertEqual(got.session, original_verification_session(user, TOKEN, TS),
                             "user=%r" % (user,))

    def test_verification_prefix_is_not_email(self):
        """★ 原实现把「非用户名」一律写成「邮箱」—— 第三处接进来时必须先修这个，
        否则日志会写成「邮箱登录成功」，与真实的「验证码登录成功」对不上。"""
        got = aas.success_log_text(PLAIN, "ip", kind="验证码")
        self.assertIn("验证码登录成功", got)
        self.assertNotIn("邮箱登录成功", got)
        self.assertEqual(got, original_log_text_verification(PLAIN, "ip"))


class TestSessionContract(unittest.TestCase):

    def test_session_keys_are_exactly_four(self):
        """★ 鉴权契约：/login 之后所有请求都按这 4 个键取数据。"""
        got = aas.success_payload(ADMIN, token=TOKEN, timestamp=TS)
        self.assertEqual(sorted(got.session.keys()),
                         ["is_admin", "timestamp", "user_id", "username"])

    def test_missing_is_admin_defaults_to_false(self):
        """原代码用 .get(..., False)：没有该字段的用户不得被当成管理员。"""
        got = aas.success_payload(PLAIN, token=TOKEN, timestamp=TS)
        self.assertIs(got.is_admin, False)
        self.assertIs(got.session["is_admin"], False)
        self.assertNotIn("（管理员）", aas.success_log_text(PLAIN, "1.2.3.4"))

    def test_admin_flag_is_truthy_passthrough(self):
        got = aas.success_payload(EXPLICIT_FALSE, token=TOKEN, timestamp=TS)
        self.assertIs(got.is_admin, False)
        self.assertEqual(sorted(got.session.keys()),
                         sorted(original_session(EXPLICIT_FALSE, TOKEN, TS).keys()))

    def test_whitespace_quirk_preserved(self):
        """★ 原代码排版怪癖：管理员没有空格、非管理员有 —— 别在重构时"顺手美化"。"""
        admin = aas.success_log_text(ADMIN, "ip")
        plain = aas.success_log_text(PLAIN, "ip")
        self.assertIn("登录成功（管理员）(IP: ip)", admin)
        self.assertIn("登录成功 (IP: ip)", plain)
        self.assertNotIn("登录成功 （管理员）", admin, "不要给管理员分支加空格")

    def test_success_message_constant(self):
        self.assertEqual(aas.LOGIN_SUCCESS_MESSAGE, "登录成功")


class TestNoMoreMissedLoginPaths(unittest.TestCase):
    """★ 全仓结构守卫 —— 这才是能防止「又漏一处」的东西。

    第 4 段的判断是「两处逐字面重复」，实际有三处。靠人读代码找重复已经漏过一次，
    所以这里改成**按结构断言**：reply_server 里每一处 SESSION_TOKENS 赋值，
    都必须是 auth_session 产出的那个形状。将来再加第四种登录方式而忘了接，
    这条会立刻红（赋值点会变成 4 个，或者形状不再是 payload.session）。
    """

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, 'reply_server.py'), encoding='utf-8') as f:
            cls.src = f.read()
        start = cls.src.index("async def login(")
        body = cls.src[start:]
        cls.login_seg = body[:body.index("\n# 验证token接口")]

    def test_every_session_write_uses_the_service(self):
        import re
        writes = re.findall(r'SESSION_TOKENS\[[^\]]+\]\s*=(?!=)\s*([^\n]+)', self.src)
        self.assertEqual(len(writes), 3, '预期三处成功块各自一次: %r' % (writes,))
        for w in writes:
            self.assertEqual(w.strip(), 'payload.session',
                             '每一处都必须是 auth_session 产出的会话条目')

    def test_login_has_three_success_payloads(self):
        self.assertEqual(self.login_seg.count('auth_session.success_payload('), 3)
        self.assertEqual(self.login_seg.count('auth_session.success_log_text('), 3)
        self.assertEqual(self.login_seg.count('auth_session.LOGIN_SUCCESS_MESSAGE'), 3)

    def test_no_inline_session_dict_left(self):
        """不再有手搓的会话字典（原第三处就是它）。"""
        self.assertNotIn("'is_admin': user_is_admin", self.login_seg)
        self.assertNotIn('user_is_admin', self.login_seg)

    def test_three_kinds_are_distinct(self):
        for kind in ('kind="用户名"', 'kind="邮箱"', 'kind="验证码"'):
            self.assertIn(kind, self.login_seg, kind)
        with open(os.path.join(ROOT, 'services', 'auth_session.py'), encoding='utf-8') as f:
            module_src = f.read()
        self.assertIn('LOGIN_KINDS', module_src)
        for kind in ('"用户名"', '"邮箱"', '"验证码"'):
            self.assertIn(kind, module_src, kind)

    def test_reads_and_deletes_survive(self):
        """★ 阳性对照：守卫只约束**赋值**；取用与登出删除必须原样在。"""
        self.assertEqual(self.src.count('token_data = SESSION_TOKENS[token]'), 2)
        self.assertEqual(self.src.count('del SESSION_TOKENS['), 2)

    def test_session_key_order_is_stable(self):
        """键序也是原样保留的（原来两处与第三处都是这个顺序）。"""
        got = aas.success_payload(ADMIN, token=TOKEN, timestamp=TS)
        self.assertEqual(list(got.session.keys()),
                         ['user_id', 'username', 'is_admin', 'timestamp'])


if __name__ == "__main__":
    unittest.main(verbosity=2)
