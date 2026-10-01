# -*- coding: utf-8 -*-
"""★ 2.2 回归：验证失败判定不得把"正常提示 / 页面 JS 字符串"当成失败。

上游同类修复（23Star/xianyu-super-butler d8e87a3d）的原话：
    拿整页 HTML 源码匹配「重试」「失败」这类单字词，"闲鱼自己的『哎哟喂，被挤爆啦，请稍后重试』
    和页面 JS 里的任意提示都会命中"，会把**正在处理中的验证判成失败并触发风控熔断**。

本仓实测（2026-10-01 日志）：13 次"验证失败"判定里 **10 次**来自 .captcha-tips ——
那是滑块自己的提示容器（快照里它的文本是"请按住滑块，拖动到最右边"）；另 3 次关键词命中
读的是整页 HTML，可能命中的是 SDK 的 JS 字符串表。
"""
import ast
import os
import re
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from test_conn_integration_fakews import HAS_APP, IMPORT_ERROR  # noqa: E402
    from kernel import slider_stealth as ss  # noqa: E402
except Exception as _exc:  # pragma: no cover
    HAS_APP = False
    IMPORT_ERROR = repr(_exc)

SLIDER = os.path.join(ROOT, "kernel", "slider_stealth.py")


def function_body(marker: str) -> str:
    with open(SLIDER, "r", encoding="utf-8") as fh:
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
    body = joined[idx:] if idx >= 0 else joined
    return re.split(r"\n    (?:async )?def ", body, maxsplit=1)[0]


class _FakeElement:
    def __init__(self, text=""):
        self._text = text

    def is_visible(self):
        return True

    def text_content(self):
        return self._text


class _FakeTarget:
    """假页面/假 frame：可见文本与 HTML 源码可分别设定。"""

    def __init__(self, visible_text="", html="", elements=None):
        self.visible_text = visible_text
        self.html = html
        self.elements = elements or {}

    def inner_text(self, *_args, **_kwargs):
        return self.visible_text

    def content(self):
        return self.html

    def query_selector(self, selector):
        return self.elements.get(selector)


def _make_slider(target):
    slider = ss.XianyuSliderStealth.__new__(ss.XianyuSliderStealth)
    slider.pure_user_id = "TEST-2.2"
    slider.page = target
    slider.last_verification_feedback = {}
    slider._merge_runtime_feedback = lambda *_a, **_k: None
    slider._save_debug_snapshot = lambda *_a, **_k: None
    return slider


PHRASE = "验证失败，点击框体重试"


@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestVerificationFailureAttribution(unittest.TestCase):

    def _run(self, target):
        slider = _make_slider(target)
        with mock.patch("kernel.slider_stealth.time.sleep", return_value=None):
            return slider.check_verification_failure(), slider

    def test_js_string_in_html_is_not_a_failure(self):
        """★ 阴性对照：短语只出现在 HTML/脚本里、可见文案干净 → 不得判失败。"""
        html = "<html><script>var t='" + PHRASE + "';</script><body>请拖动滑块</body></html>"
        failed, slider = self._run(_FakeTarget(visible_text="亲，请拖动下方滑块完成验证", html=html))
        self.assertFalse(failed, "不得拿整页 HTML 源码当失败证据（会把 SDK 字符串表误判成失败）")
        self.assertEqual(slider.last_verification_feedback, {})

    def test_visible_failure_phrase_is_still_detected(self):
        """阳性对照：失败短语真的渲染出来时必须仍然判失败。"""
        failed, slider = self._run(_FakeTarget(visible_text="亲，" + PHRASE))
        self.assertTrue(failed, "可见文案里出现完整失败短语必须判失败")
        self.assertEqual(slider.last_verification_feedback.get("status"), "failure")
        self.assertEqual(slider.last_verification_feedback.get("message"), PHRASE)

    def test_captcha_tips_is_not_a_failure_marker(self):
        """★ 本仓实测的假阳性来源：.captcha-tips 是滑块自己的提示容器。"""
        target = _FakeTarget(
            visible_text="亲，请拖动下方滑块完成验证",
            elements={".captcha-tips": _FakeElement("亲，请拖动下方滑块完成验证")},
        )
        failed, _ = self._run(target)
        self.assertFalse(failed, ".captcha-tips 是正常提示容器，绝不能当失败提示")

    def test_specific_failure_element_still_detected(self):
        target = _FakeTarget(visible_text="", elements={".wrong-cross": _FakeElement("")})
        failed, slider = self._run(target)
        self.assertTrue(failed, "明确的失败态选择器仍要能判失败")
        self.assertEqual(slider.last_verification_feedback.get("selector"), ".wrong-cross")


class TestVerificationFailureSourceGuards(unittest.TestCase):
    """源码级守卫（走 AST，不受注释/文档字符串影响）：判据必须只认可见文案与明确失败态。"""

    @classmethod
    def setUpClass(cls):
        with open(SLIDER, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        cls.func = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "check_verification_failure":
                cls.func = node

    def _literal_list(self, name):
        if self.func is None:
            return None
        for node in ast.walk(self.func):
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name for t in node.targets
            ):
                return ast.literal_eval(node.value)
        return None

    def test_function_exists(self):
        self.assertIsNotNone(self.func, "找不到 check_verification_failure")

    def test_no_overbroad_selectors_in_literal_list(self):
        selectors = self._literal_list("failure_selectors")
        self.assertIsNotNone(selectors, "找不到 failure_selectors 字面量")
        for bad in (".captcha-tips", "[class*='retry']", "[class*='fail']", "[class*='error']"):
            self.assertNotIn(bad, selectors,
                             "过宽/正常态选择器不得再当失败判据: " + bad)

    def test_keywords_are_complete_phrases(self):
        keywords = self._literal_list("failure_keywords")
        self.assertIsNotNone(keywords, "找不到 failure_keywords 字面量")
        for banned in ("请重试", "重试", "失败"):
            self.assertNotIn(banned, keywords,
                             "单字词会误命中平台限流文案/脚本字符串，不得作为判据: " + banned)

    def test_uses_visible_text_not_raw_html(self):
        calls = [
            node for node in ast.walk(self.func)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "inner_text"
        ] if self.func is not None else []
        self.assertTrue(calls, "关键词必须比对渲染后的可见文本（inner_text），不能用整页 HTML")


if __name__ == "__main__":
    unittest.main(verbosity=2)
