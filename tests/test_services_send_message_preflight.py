"""方案 C3 第五刀·第 6 段：services/send_message_preflight.py 的纯函数回归测试。

双跑对拍：把**原代码里那个内联的 clean_param** 原样抄进本文件，对同一批输入逐字面比较。

钉住的三件事：
  ① 清洗顺序（先删字面「反斜杠+n」两字符，再删真换行）—— 顺序反了会留下孤立的 n；
  ② 必填参数的**判定顺序**（cookie_id -> chat_id -> to_user_id -> message）——
     第一个为空的决定调用方看到哪句提示，属对外契约；
  ③ 三条文案与测试秘钥常量与原文逐字面一致（测试秘钥是个后门，抽取后更要显式钉住）。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import send_message_preflight as pf        # noqa: E402


def original_clean_param(param_str):
    """原代码（/send-message 里那个内联函数，原样抄写）。"""
    if isinstance(param_str, str):
        return param_str.replace("\\n", "").replace("\n", "")
    return param_str


class TestCleanParamDualRun(unittest.TestCase):

    def test_matrix(self):
        cases = [
            "abc",
            "a\\nb",              # 字面 反斜杠+n
            "a\nb",               # 真换行
            "a\\\nb",            # 反斜杠 + 真换行
            "\\n\\n",           # 只有字面标记
            "\n\n",
            "中文\\n中文",
            "",
        ]
        for value in cases:
            self.assertEqual(pf.clean_param(value), original_clean_param(value),
                             "value=%r" % (value,))

    def test_non_string_passthrough(self):
        for value in (None, 123, 4.5, [], {}, True):
            self.assertIs(pf.clean_param(value), value, "非字符串必须原样返回: %r" % (value,))

    def test_order_matters(self):
        """★ 顺序只在「反斜杠 + 真换行 + n」这种输入下才有差别：
        正确顺序（先删字面 「反斜杠+n」）不会碰到它，真换行删掉后**留下**一个反斜杠+n；
        反过来先把真换行删掉，就会**当场造出**一个反斜杠+n，被第二步一起吃掉。

        ⚠ 我第一版把这条写成「顺序反了只剩孤立 n」是不准确的 —— 两个模式互不产生对方，
          只有上面这种「拼接后恰好成形」的输入才暴露差别。测试跑红后才改准。
        """
        value = "a\\\nnb"          # a + 反斜杠 + 真换行 + n + b
        correct = pf.clean_param(value)
        wrong = value.replace("\n", "").replace("\\n", "")   # 故意反着来
        self.assertEqual(correct, "a\\nb", "正确顺序应留下「反斜杠+n」")
        self.assertEqual(wrong, "ab", "反着来会把它也吃掉")
        self.assertNotEqual(correct, wrong)


class TestRequiredParams(unittest.TestCase):

    def test_order_is_the_contract(self):
        self.assertEqual(pf.REQUIRED_PARAMS,
                         ("cookie_id", "chat_id", "to_user_id", "message"))

    def test_first_missing_follows_order(self):
        full = {"cookie_id": "c", "chat_id": "h", "to_user_id": "u", "message": "m"}
        self.assertIsNone(pf.first_missing_param(full))
        for name in pf.REQUIRED_PARAMS:
            broken = dict(full)
            broken[name] = ""
            self.assertEqual(pf.first_missing_param(broken), name)

    def test_first_missing_wins_when_multiple_empty(self):
        """多个为空时返回**最靠前**那个 —— 这正是"顺序即契约"的含义。"""
        broken = {"cookie_id": "c", "chat_id": "", "to_user_id": "", "message": ""}
        self.assertEqual(pf.first_missing_param(broken), "chat_id")

    def test_missing_param_message(self):
        self.assertEqual(pf.missing_param_message("chat_id"), "参数 chat_id 不能为空")


class TestConstants(unittest.TestCase):

    def test_messages_match_original_literals(self):
        self.assertEqual(pf.MSG_API_KEY_EMPTY, "API秘钥不能为空")
        self.assertEqual(pf.MSG_API_KEY_INVALID, "API秘钥验证失败")
        self.assertEqual(pf.MSG_API_KEY_OK, "接口验证成功")

    def test_test_api_key_backdoor_is_explicit(self):
        self.assertEqual(pf.TEST_API_KEY, "zhinina_test_key")
        self.assertTrue(pf.is_test_api_key("zhinina_test_key"))
        for other in ("", None, "zhinina_test_key ", "ZHININA_TEST_KEY"):
            self.assertFalse(pf.is_test_api_key(other), "只有全等才算命中: %r" % (other,))


if __name__ == "__main__":
    unittest.main(verbosity=2)
