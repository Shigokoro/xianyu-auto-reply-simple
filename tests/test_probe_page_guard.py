# -*- coding: utf-8 -*-
"""探针页护栏（2026-10-12 新增）。

背景：同一症状（“页面被反复拉起又关掉 / 不给机会操作”）**两次复发**：
  · 第一次：滑块在页面上 ⇒ 护栏判据「监控页有滑块才跳过」成立；
  · 第二次：_manual_login_wait 的**淘系登录/验证页本来就没有 goofish 滑块** ⇒ 判据不成立，
    照旧 new_page → goto(/im) → 关闭（实测 2 分钟内 8 次）。

根因不是代码写错，而是**穷举维度用错了**：列了“代码点/调用方”，没列“运行时会处于哪些状态”
（AGENTS §17 要求穷举入口表、不要用关键词检索代替穷举）。

本用例钉住的判据是**与状态无关**的那一条：
    「只要人工接管在场，就不得走到 context.new_page()」。
它一次覆盖全部页面状态（有滑块 / 无滑块 / 淘系登录页 / 验证页 / 已登录未确认…），
因此不会再出现“又一种状态没堵住”。
"""
import ast
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ProbePageGuardTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        path = os.path.join(ROOT, "kernel", "slider_stealth.py")
        cls.src = io.open(path, encoding="utf-8").read()
        tree = ast.parse(cls.src)
        cls.fn = next(n for n in ast.walk(tree)
                      if isinstance(n, ast.FunctionDef) and n.name == "_probe_context_login_success")
        cls.body = ast.get_source_segment(cls.src, cls.fn) or ""

    def test_new_page_happens_only_after_manual_takeover_guard(self):
        """人工接管在场的早退必须出现在 context.new_page() 之前。"""
        pos_guard = self.body.find("manual_takeover_intended()")
        pos_newpage = self.body.find("context.new_page()")
        self.assertNotEqual(pos_guard, -1,
                            "缺少 manual_takeover_intended() 护栏 —— 人工接管在场时会照旧拉起/关闭 /im")
        self.assertNotEqual(pos_newpage, -1, "本函数应只在探测页里调用 new_page（结构变了请同步本用例）")
        self.assertLess(pos_guard, pos_newpage,
                        "人工接管在场的早退必须在 context.new_page() 之前，否则某些页面状态下仍会建探测页")

    def test_guard_returns_early_not_just_logs(self):
        """护栏必须真的 return，而不是只打日志。"""
        head = self.body[:self.body.find("context.new_page()")]
        idx = head.find("manual_takeover_intended()")
        self.assertNotEqual(idx, -1)
        self.assertIn("return", head[idx:idx + 600],
                      "manual_takeover_intended() 之后必须 return，否则仍会继续走到 new_page()")


if __name__ == "__main__":
    unittest.main(verbosity=2)