"""方案 C3 第五刀·第 4 段：services/auth_session.py 的纯函数回归测试。

双跑对拍：把**原代码两处成功块**（用户名登录 / 邮箱密码登录）原样抄进本文件，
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
    """原代码两处成功块的日志（原样抄写；kind 决定"邮箱"前缀）。"""
    user_is_admin = user.get("is_admin", False)
    prefix = "" if kind == "用户名" else "邮箱"
    if user_is_admin:
        return f"【{user['username']}#{user['id']}】{prefix}登录成功（管理员）(IP: {client_ip})"
    return f"【{user['username']}#{user['id']}】{prefix}登录成功 (IP: {client_ip})"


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
