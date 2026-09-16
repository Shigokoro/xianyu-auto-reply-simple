"""通知渠道表单守卫：Server酱³ 只该填 SendKey。

用户原话（2026-09-16）：
  「1、uid 自行推导就好，不需要填写输入框；
    2、标题/内容/摘要是通过发送消息填写的，也不需要填写输入框。（填写输入框指的是编辑通知渠道中的）」

为什么这三项不该出现在渠道表单里：
  · uid      —— SendKey 形如 sctp<uid>T...，后端 resolve_serverchan3_uid 会推导
                （显式配置只是覆盖手段，正常场景用不到）；
  · 标题/摘要 —— 属于**要发出去的那条消息**，不是渠道属性。放在渠道里填，
                反而会盖掉消息自带的标题（build_serverchan3_request(config, message, title=...)）。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

APP_JS = os.path.join(ROOT, "static", "js", "app.js")


def read(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def sc3_form_block(src):
    """截出 serverchan3 的渠道定义块（到下一个渠道 email 为止）。"""
    start = src.index("serverchan3: {")
    end = src.index("email: {", start)
    return src[start:end]


class TestSc3FormFields(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.js = read(APP_JS)
        cls.block = sc3_form_block(cls.js)

    def test_sendkey_is_the_only_required_field(self):
        self.assertIn("id: 'sendkey'", self.block)
        self.assertIn("required: true", self.block)
        self.assertEqual(self.block.count("required: true"), 1,
                         "SendKey 应是唯一必填项")

    def test_no_uid_input(self):
        self.assertNotIn("id: 'uid'", self.block, "uid 不该有输入框（后端会推导）")

    def test_no_title_or_summary_input(self):
        for field in ("title", "short"):
            self.assertNotIn("id: '%s'" % field, self.block,
                             "%s 不该有输入框（它来自消息本身）" % field)

    def test_tags_survive(self):
        """tag 是渠道级属性（不是每条消息的内容），保留。"""
        self.assertIn("id: 'tags'", self.block)

    def test_field_count(self):
        self.assertEqual(self.block.count("id: '"), 2, "只剩 SendKey 与 tag 两个字段")

    def test_description_says_what_is_derived(self):
        self.assertIn("uid 自动推导", self.block)
        self.assertIn("消息本身", self.block)


class TestBackendStillDerivesUid(unittest.TestCase):
    """★ 阳性对照：前端去掉 uid 框的前提是**后端真的会推导** —— 钉住这个前提。"""

    @classmethod
    def setUpClass(cls):
        cls.disp = read(os.path.join(ROOT, "utils", "notification_dispatcher.py"))

    def test_resolver_exists(self):
        self.assertIn("def resolve_serverchan3_uid(", self.disp)

    def test_resolver_reads_sendkey(self):
        block = self.disp[self.disp.index("def resolve_serverchan3_uid("):]
        block = block[:block.index("def build_serverchan3_request(")]
        self.assertIn("sendkey", block)
        self.assertIn("send_key", block, "两种写法都要认")
        self.assertIn("_SC3_UID_PATTERN", block, "从 SendKey 推导必须靠那个正则")


if __name__ == "__main__":
    unittest.main(verbosity=2)
