"""C-13/C-15 接线（第 3 处）：reply_server 请求期间的 6 个后台作业改由 TaskRegistry 管理。

接线点（全部是"裸 asyncio.create_task"）：
  · process_cookies_background      —— 常量名单例（"确认"被点两次不再起第二条扫描循环）
  · delayed_restart                 —— 常量名单例（连点两次"重启"不再排两个任务）
  · manual-cookie-import:<sid>      —— 按会话命名 + 会话清理时 cancel
  · password-login:<sid>            —— 同上
  · qr-login-lite:<sid>             —— 同上
  · order-history-sync:<job_id>     —— 按作业命名 + 作业过期时 cancel

为什么必须配"清理时 cancel"：registry 的名字是常驻键，只 ensure 不 cancel 会让
名字随会话/作业无限堆积 —— 这是把 create_task 换成 ensure 时最容易漏的一步。
"""
import asyncio
import io
import os
import sys
import tokenize
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

SERVER = os.path.join(ROOT, "reply_server.py")

BARE = ["process_cookies_background()", "delayed_restart()"]
ENSURED = ["process_cookies_background", "delayed_restart",
           "manual-cookie-import:", "password-login:", "qr-login-lite:", "order-history-sync:"]


def code_only(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    try:
        skip = {tokenize.COMMENT, tokenize.STRING, tokenize.NL, tokenize.NEWLINE,
                tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING}
        return " ".join(tok.string for tok in tokenize.generate_tokens(io.StringIO(src).readline)
                        if tok.type not in skip)
    except Exception:
        import re
        return re.sub(r"#[^\n]*", "", src)


class TestReplyServerWiring(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.code = code_only(SERVER)
        with open(SERVER, "r", encoding="utf-8") as fh:
            cls.raw = fh.read()

    def test_no_bare_create_task_left(self):
        self.assertNotIn("asyncio . create_task", self.code,
                         "reply_server 里又有裸 asyncio.create_task（应走 _reply_tasks.ensure）")

    def test_registry_defined_and_used(self):
        self.assertIn("_reply_tasks", self.code)
        self.assertIn("_reply_tasks . ensure", self.code)

    def test_all_six_names_are_ensured(self):
        for name in ENSURED:
            self.assertIn('"%s"' % name, self.raw, "缺少 ensure 名字: " + name)

    def test_every_family_has_a_cancel_on_cleanup(self):
        """★ 只 ensure 不 cancel = 名字无限堆积；四族都必须有对应 cancel。"""
        for name in ("manual-cookie-import:", "password-login:", "qr-login-lite:", "order-history-sync:"):
            self.assertIn('_reply_tasks.cancel("%s"' % name, self.raw,
                          "缺少清理时的 cancel: " + name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
