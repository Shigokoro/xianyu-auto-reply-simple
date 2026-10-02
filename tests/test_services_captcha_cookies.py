# -*- coding: utf-8 -*-
"""★ 2.1 回归：滑块取得 x5sec 后必须清掉残留的验证挑战标记。

背景（上游 f45b58fa + 本仓实测，2026-10-01）
-------------------------------------------
x5sec 是通行证，x5secdata / x5sectag / x5step 是"这道验证还没做完"的挑战标记；
两者并存时平台继续返回 FAIL_SYS_USER_VALIDATE —— 表现为"滑块明明过了却一直用不了"。
本仓 protected_merge_cookie_dicts 会把旧 x5secdata 一起保留（日志原文：
「保留旧Cookie字段 (8个): unb, …, x5secdata」），线上 Cookie 三者并存。
"""
import ast
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services.captcha_cookies import (  # noqa: E402
    CHALLENGE_COOKIE_FIELDS,
    drop_challenge_when_fresh_pass,
    drop_stale_captcha_challenge,
)

APP = os.path.join(ROOT, "XianyuAutoAsync.py")


def code_without_docstring(path: str, marker: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return src
    lines = src.split("\n")
    drop = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) \
                and isinstance(node.value.value, str):
            for ln in range(node.value.lineno, (node.value.end_lineno or node.value.lineno) + 1):
                drop.add(ln)
    joined = "\n".join(ln for i, ln in enumerate(lines, start=1) if i not in drop)
    idx = joined.find(marker)
    return joined[idx:] if idx >= 0 else joined


class TestDropStaleCaptchaChallenge(unittest.TestCase):
    """纯函数规则。"""

    def test_drops_all_challenge_markers_when_pass_cookie_present(self):
        cookies = {
            "unb": "123", "x5sec": "PASS", "x5secdata": "CHALLENGE",
            "x5sectag": "999", "x5step": "2", "_m_h5_tk": "tok",
        }
        cleaned, dropped = drop_stale_captcha_challenge(cookies, has_pass_cookie=True)
        self.assertEqual(sorted(dropped), sorted(CHALLENGE_COOKIE_FIELDS))
        for key in CHALLENGE_COOKIE_FIELDS:
            self.assertNotIn(key, cleaned)
        self.assertEqual(cleaned["x5sec"], "PASS", "x5sec 是通行证，绝不能删")

    def test_no_pass_cookie_means_no_change(self):
        """★ 阳性对照：没拿到 x5sec 就不能清 —— 那是唯一线索。"""
        cookies = {"unb": "123", "x5secdata": "CHALLENGE", "x5sectag": "999"}
        cleaned, dropped = drop_stale_captcha_challenge(cookies, has_pass_cookie=False)
        self.assertEqual(dropped, [])
        self.assertEqual(cleaned, cookies)

    def test_keeps_key_order_and_does_not_mutate_input(self):
        cookies = {"a": "1", "x5secdata": "c", "b": "2", "x5sec": "p"}
        cleaned, dropped = drop_stale_captcha_challenge(cookies, has_pass_cookie=True)
        self.assertEqual(list(cleaned.keys()), ["a", "b", "x5sec"])
        self.assertEqual(dropped, ["x5secdata"])
        self.assertIn("x5secdata", cookies, "不得就地修改入参")

    def test_empty_input_is_safe(self):
        self.assertEqual(drop_stale_captcha_challenge({}, has_pass_cookie=True), ({}, []))
        self.assertEqual(drop_stale_captcha_challenge(None, has_pass_cookie=True), ({}, []))

    def test_only_known_markers_are_touched(self):
        cookies = {"x5sec": "p", "x5secdata": "c", "x5sec_other": "keep", "x5": "keep"}
        cleaned, dropped = drop_stale_captcha_challenge(cookies, has_pass_cookie=True)
        self.assertEqual(dropped, ["x5secdata"])
        self.assertIn("x5sec_other", cleaned)
        self.assertIn("x5", cleaned)


class TestCaptchaCleanupWiring(unittest.TestCase):
    """结构守卫：滑块成功路径必须接上清理，且以"是否拿到 x5sec"为前置。"""

    def test_slider_success_path_cleans_challenge_markers(self):
        body = code_without_docstring(APP, "async def _handle_captcha_verification")
        self.assertIn("drop_stale_captcha_challenge", body,
                      "滑块成功路径必须调用挑战标记清理（否则 2.1 的修复会静默失效）")
        self.assertIn("has_pass_cookie=", body,
                      "必须以「确实拿到 x5sec」为前置，不能无条件清")

    def test_cleanup_happens_before_writing_back(self):
        body = code_without_docstring(APP, "async def _handle_captcha_verification")
        cleanup_at = body.find("drop_stale_captcha_challenge")
        write_at = body.find("await self.update_config_cookies()")
        self.assertGreater(cleanup_at, 0)
        self.assertGreater(write_at, cleanup_at,
                           "清理必须发生在写回数据库之前，否则残留仍会入库")


class TestDropChallengeWhenFreshPass(unittest.TestCase):
    """★ A4（2026-10-02）：差量派生判据 —— 内存写入口与写库层共用的唯一规则。"""

    def test_new_pass_value_drops_markers(self):
        incoming = {"unb": "1", "x5sec": "NEW", "x5secdata": "CH", "x5sectag": "9"}
        cleaned, dropped = drop_challenge_when_fresh_pass(incoming, {"x5sec": "OLD"})
        self.assertEqual(sorted(dropped), ["x5secdata", "x5sectag"])
        self.assertEqual(cleaned["x5sec"], "NEW", "x5sec 是通行证，绝不能删")

    def test_same_pass_value_keeps_markers(self):
        """★ 负数对照（SEC-2 教训）：x5sec 没变 = 不是新取得 ⇒ 不许清，否则丢挑战上下文。"""
        incoming = {"x5sec": "SAME", "x5secdata": "CH"}
        cleaned, dropped = drop_challenge_when_fresh_pass(incoming, {"x5sec": "SAME"})
        self.assertEqual(dropped, [])
        self.assertEqual(cleaned, incoming)

    def test_first_time_pass_drops_markers(self):
        """上一份没有 x5sec（从无到有）= 新取得 ⇒ 清。"""
        incoming = {"x5sec": "FIRST", "x5secdata": "CH"}
        cleaned, dropped = drop_challenge_when_fresh_pass(incoming, {"unb": "1"})
        self.assertEqual(dropped, ["x5secdata"])

    def test_no_incoming_pass_never_cleans(self):
        incoming = {"x5secdata": "CH"}
        cleaned, dropped = drop_challenge_when_fresh_pass(incoming, {"x5sec": "OLD"})
        self.assertEqual(dropped, [])
        self.assertEqual(cleaned, incoming)


class TestWriteLayerChallengeCleanup(unittest.TestCase):
    """★ A4：清理收口到**写库层** —— 直写 db_manager 的路径也必须清。

    事故面：清理原先只挂在内存写入口（XianyuAutoAsync._set_runtime_cookie_state），
    而 reply_server 的 9 处直写 + utils/* 若干处绕过它，带 x5secdata 的串长期留库。
    用临时库验证，不碰生产库（设计要求 §5）。
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="TEST-A4-")
        self.db_path = os.path.join(self.tmpdir, "a4.db")
        self._managers = []

    def tearDown(self):
        for mgr in self._managers:
            try:
                mgr.conn.close()
            except Exception:
                pass
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _open(self):
        from db_manager import DBManager
        mgr = DBManager(db_path=self.db_path)
        self._managers.append(mgr)
        return mgr

    def test_save_cookie_drops_markers_when_pass_changes(self):
        db = self._open()
        db.save_cookie("TEST-a4", "unb=1; x5sec=OLD; x5secdata=CH1")
        db.save_cookie("TEST-a4", "unb=1; x5sec=NEW; x5secdata=CH2; x5sectag=9")
        stored = db.get_cookie("TEST-a4")
        self.assertIn("x5sec=NEW", stored)
        self.assertNotIn("x5secdata", stored, "新取得 x5sec 后挑战标记不得落库")
        self.assertNotIn("x5sectag", stored)

    def test_save_cookie_keeps_markers_when_pass_unchanged(self):
        """★ 负数对照：同一通行证重复写入（差量为 0）不得清。"""
        db = self._open()
        db.save_cookie("TEST-a4b", "unb=1; x5sec=SAME; x5secdata=CH1")
        db.save_cookie("TEST-a4b", "unb=1; x5sec=SAME; x5secdata=CH2")
        stored = db.get_cookie("TEST-a4b")
        self.assertIn("x5secdata=CH2", stored)

    def test_update_cookie_account_info_drops_markers_when_pass_changes(self):
        db = self._open()
        db.save_cookie("TEST-a4c", "unb=1; x5sec=OLD; x5secdata=CH1")
        db.update_cookie_account_info("TEST-a4c", cookie_value="unb=1; x5sec=NEW; x5secdata=CH2")
        stored = db.get_cookie("TEST-a4c")
        self.assertIn("x5sec=NEW", stored)
        self.assertNotIn("x5secdata", stored)

    def test_new_record_without_baseline_is_not_cleaned(self):
        """★ 保守边界：库里没有基线时不清 —— 无法确知 x5sec 是新取得还是旧的。"""
        db = self._open()
        db.save_cookie("TEST-a4d", "unb=1; x5sec=X; x5secdata=CH1")
        stored = db.get_cookie("TEST-a4d")
        self.assertIn("x5secdata=CH1", stored)

    def test_memory_entry_uses_the_same_rule(self):
        """结构：内存写入口必须用共享差量函数（单一真源），不得再内联派生。"""
        with open(APP, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        nodes = [n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name == "_set_runtime_cookie_state"]
        self.assertEqual(len(nodes), 1, "_set_runtime_cookie_state 应只有一份定义")
        self.assertIn("drop_challenge_when_fresh_pass", ast.dump(nodes[0]),
                      "内存写入口必须与写库层共用同一份差量规则")

    def test_db_write_paths_call_the_cleanup(self):
        """结构：两个写库函数都必须接上清理（否则直写路径会重新绕过）。"""
        with open(os.path.join(ROOT, "db_manager.py"), "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        wanted = {"save_cookie", "update_cookie_account_info"}
        found = {n.name: n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name in wanted}
        self.assertEqual(set(found), wanted, "找不到写库函数定义")
        for name, node in found.items():
            self.assertIn("_clean_challenge_before_write", ast.dump(node),
                          "%s 必须在落库前清挑战标记（A4 收口）" % name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
