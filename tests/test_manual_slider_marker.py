# -*- coding: utf-8 -*-
"""人工滑块接管「强制开关」标记文件的回归测试（2026-09-17 新增实现）。

背景：docs/恢复指引.md 与 scripts/启用恢复模式.bat / 退出恢复模式.bat 一直在描述
data/manual_slider_mode 这个「强制人工」开关，但代码里**没有任何地方读它** ——
是文档写出来的、不存在的机制（2026-09-17 全仓审计发现）。
本次补上实现：kernel/slider_stealth.py 的 is_manual_slider_forced() /
manual_slider_marker_path()，判定优先级最高；XianyuAutoAsync 的
_is_manual_slider_takeover_active() 读同一个函数，两处保持一致。

本文件用环境变量 XY_MANUAL_SLIDER_MARKER 把标记指到临时文件，
**绝不碰真实的 data/manual_slider_mode**。
"""
import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from kernel import slider_stealth as ss  # noqa: E402


class TestMarkerPath(unittest.TestCase):

    def test_default_path_is_under_project_root_data(self):
        os.environ.pop(ss.MANUAL_SLIDER_MARKER_ENV, None)
        p = ss.manual_slider_marker_path()
        self.assertEqual(p, os.path.join(PROJECT_ROOT, "data", "manual_slider_mode"))
        self.assertTrue(os.path.isabs(p), "必须是绝对路径：相对路径会随进程 CWD 漂移")

    def test_env_override(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "marker")
            os.environ[ss.MANUAL_SLIDER_MARKER_ENV] = target
            try:
                self.assertEqual(ss.manual_slider_marker_path(), target)
            finally:
                os.environ.pop(ss.MANUAL_SLIDER_MARKER_ENV, None)


class TestForcedManual(unittest.TestCase):

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.marker = os.path.join(self._dir.name, "manual_slider_mode")
        self._old = os.environ.get(ss.MANUAL_SLIDER_MARKER_ENV)
        os.environ[ss.MANUAL_SLIDER_MARKER_ENV] = self.marker

    def tearDown(self):
        if self._old is None:
            os.environ.pop(ss.MANUAL_SLIDER_MARKER_ENV, None)
        else:
            os.environ[ss.MANUAL_SLIDER_MARKER_ENV] = self._old
        self._dir.cleanup()

    def test_absent_marker_is_false(self):
        self.assertFalse(os.path.exists(self.marker))
        self.assertFalse(ss.is_manual_slider_forced())

    def test_present_marker_is_true(self):
        with open(self.marker, "wb"):
            pass
        self.assertTrue(ss.is_manual_slider_forced())

    def test_takeover_active_reads_the_marker(self):
        """XianyuAutoAsync 侧必须读同一个标记。

        阴性对照用 XY_ENABLE_AUTO_SLIDER=1（显式自动）把 VNC 那条判据排除掉 ——
        否则这条用例会耦合到「当前有没有 VNC 客户端连着」（本仓踩过这种环境耦合）。
        """
        from XianyuAutoAsync import XianyuLive
        old = os.environ.get("XY_ENABLE_AUTO_SLIDER")
        try:
            os.environ["XY_ENABLE_AUTO_SLIDER"] = "1"
            self.assertFalse(XianyuLive._is_manual_slider_takeover_active(),
                             "没有标记文件、且显式指定自动时，不应判成人工模式")
            with open(self.marker, "wb"):
                pass
            self.assertTrue(XianyuLive._is_manual_slider_takeover_active(),
                            "标记文件存在时必须强制人工（优先级高于环境变量）")
        finally:
            if old is None:
                os.environ.pop("XY_ENABLE_AUTO_SLIDER", None)
            else:
                os.environ["XY_ENABLE_AUTO_SLIDER"] = old


class TestMarkerIsWiredIn(unittest.TestCase):
    """结构守卫：两个判定点都必须真的接上标记（§8：改代码必须同步改测试）。"""

    def _read(self, rel):
        with open(os.path.join(PROJECT_ROOT, rel), "r", encoding="utf-8") as fh:
            return fh.read()

    def test_slider_stealth_has_the_helper_and_uses_it_first(self):
        src = self._read(os.path.join("kernel", "slider_stealth.py"))
        self.assertIn("def is_manual_slider_forced", src)
        self.assertIn("forced_manual = is_manual_slider_forced()", src)
        self.assertIn("if forced_manual:", src)

    def test_xianyu_async_consults_the_same_helper(self):
        src = self._read("XianyuAutoAsync.py")
        self.assertIn("is_manual_slider_forced", src,
                      "_is_manual_slider_takeover_active 必须读标记，否则两处判定会不一致")


if __name__ == "__main__":
    unittest.main(verbosity=2)
