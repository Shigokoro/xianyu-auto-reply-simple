"""B-3 守卫：深浅色切换按钮的图标必须与**当前状态**一致，且首屏不闪浅色。

两个被修掉的真缺陷（都留了断言防回归）：
  ① 图标语义曾是「下一个动作」——深色模式下画太阳，用户读到的是「现在是浅色」。
     现在 meta 表把三种模式各自钉到唯一图标：light→太阳 / dark→月亮 / auto→半圆。
  ② index.html 的首屏内联脚本只认 localStorage 的 'dark'，**不认 'auto'** ——
     auto + 系统深色时先按浅色渲染，等 app.js 的 initDarkMode() 跑完才跳深色（肉眼可见闪一下）。

做法：源码契约（本文件，毫秒级可跑）+ 决定性实验（tools/vis_check_theme.py，在真浏览器里
屏蔽 app.js 后量首屏 data-theme，并用 theme-ready 作阳性对照）。
"""
import io
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

APP_JS = os.path.join(ROOT, "static", "js", "app.js")
INDEX = os.path.join(ROOT, "static", "index.html")


def read(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


class TestIconMatchesCurrentState(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.js = read(APP_JS)

    def test_meta_table_pins_all_three_modes(self):
        for mode, icon in (("light", "bi-sun-fill"), ("dark", "bi-moon-fill"),
                           ("auto", "bi-circle-half")):
            pattern = re.compile(r"'%s':\s*\{\s*cls:\s*'%s'" % (mode, re.escape(icon)))
            self.assertIsNotNone(pattern.search(self.js),
                                 "meta 表里 %s 必须对应 %s（图标=当前状态）" % (mode, icon))

    def test_old_action_semantics_is_gone(self):
        """旧写法：mode==='dark' 时加 bi-sun-fill（深色下画太阳）。"""
        pattern = re.compile(r"mode === 'dark'\s*\)\s*\{\s*icon\.classList\.add\('bi-sun-fill'\)")
        self.assertIsNone(pattern.search(self.js), "「深色模式显示太阳」的旧语义又回来了")

    def test_title_carries_current_and_next(self):
        self.assertIn("当前：", self.js)
        self.assertIn("点击切换到", self.js)
        self.assertIn("setAttribute('aria-label'", self.js, "按钮应同步 aria-label")

    def test_icon_classes_are_cleared_before_set(self):
        idx = self.js.find("function updateDarkModeIcon")
        self.assertGreater(idx, 0)
        body = self.js[idx:idx + 900]
        self.assertIn("classList.remove('bi-moon-fill', 'bi-sun-fill', 'bi-circle-half')", body)


class TestFirstPaintHandlesAuto(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX)

    def test_inline_script_considers_auto_and_system(self):
        """首屏脚本必须同时看 darkMode 与 prefers-color-scheme。"""
        self.assertIn("savedMode === 'auto' && systemPrefersDark", self.html,
                      "首屏脚本没有把 auto 纳入判断 —— auto + 系统深色会先闪浅色")
        self.assertIn("prefers-color-scheme: dark", self.html)

    def test_inline_script_defaults_to_light(self):
        self.assertIn("localStorage.getItem('darkMode') || 'light'", self.html)

    def test_theme_ready_marker_still_present(self):
        """theme-ready 是"首屏脚本跑完了"的标志（实验里的阳性对照就靠它）。"""
        self.assertIn("classList.add('theme-ready')", self.html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
