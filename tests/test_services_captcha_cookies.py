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
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services.captcha_cookies import (  # noqa: E402
    CHALLENGE_COOKIE_FIELDS,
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
