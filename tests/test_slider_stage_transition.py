# -*- coding: utf-8 -*-
"""★ 2026-10-02：自动链路对「风控跳转滑块」的处理守卫。

背景（交接 §9）：自动链路对"换段/第二段"没有任何显式处理。实测取证（本仓日志 + slider_debug 快照）：

  · 第二段「阿里风控弹窗」实测是 www.goofish.com/im 上的
    <iframe id="baxia-dialog-content" src="…/punish?…&x5step=2&action=captcha"> ——
    它**不是**另一套验证码，里面还是同一个 nc 滑块；
  · 被判负后 widget 落进「验证失败，点击框体重试」态，重试元素的 id **带反引号**
    （现场 DOM 原文：<div id="`nc_1_refresh1`" class="errloading">验证失败，点击框体重试(error:XXXX)</div>）
    ⇒ "#nc_1_refresh1" 这种精确 id 选择器是**死选择器**。

本文件钉住三件事：
  ①「是否脱离验证链路」必须按**滑块所在的框**判定 —— 弹窗形态下顶层页面永远是 goofish
    聊天页（标题"聊天_闲鱼"），拿顶层判必然判成功 ⇒ 假成功（2026-10-02 16:57:53 日志原文）；
  ② 换段态可机检（随 failure.json 的 verification_feedback 一起落盘）；
  ③ 重试元素选择器不得退回精确 id 形式。
"""

import ast
import io
import os
import unittest

from kernel.slider_stealth import XianyuSliderStealth


PUNISH_URL = (
    "https://h5api.m.goofish.com//h5/mtop.taobao.idlemessage.pc.login.token/1.0/"
    "_____tmd_____/punish?x5secdata=abc&x5step=2&action=captcha&pureCaptcha="
)
GOOFISH_IM = "https://www.goofish.com/im"
RETRY_PHRASE = "验证失败，点击框体重试"


class _FakeElement:
    def __init__(self, text=""):
        self._text = text

    def is_visible(self):
        return True

    def text_content(self):
        return self._text


class _FakeFrame:
    """最小 Playwright Frame 替身：有 url / query_selector / inner_text / evaluate，
    **没有 title()**（Playwright 的 Frame 本来就没有），用来钉住取值回退路径。"""

    def __init__(self, url, title="", selectors=None, body_text=""):
        self.url = url
        self._title = title
        self._selectors = selectors or {}
        self._body_text = body_text

    def query_selector(self, selector):
        return self._selectors.get(selector)

    def inner_text(self, _selector=None):
        return self._body_text

    def evaluate(self, _expr):
        return self._title


class _FakePage:
    def __init__(self, url, title="", selectors=None, body_text=""):
        self.url = url
        self._title = title
        self._selectors = selectors or {}
        self._body_text = body_text

    def title(self):
        return self._title

    def query_selector(self, selector):
        return self._selectors.get(selector)

    def inner_text(self, _selector=None):
        return self._body_text


def _make_slider(page):
    slider = XianyuSliderStealth.__new__(XianyuSliderStealth)
    slider.pure_user_id = "unit_test_account"
    slider.page = page
    slider.last_verification_feedback = {}
    slider._merge_runtime_feedback = lambda *_a, **_k: None
    slider._save_debug_snapshot = lambda *_a, **_k: None
    return slider


def _rejected_probe(with_baxia=False):
    """复刻 85/103 份失败快照的现场：重试态元素在、轨道 #nc_1_n1t 消失。"""
    selectors = {
        ".errloading": _FakeElement(RETRY_PHRASE + "(error:WxHxZ2)"),
        "[id*='nc_1_refresh']": _FakeElement(RETRY_PHRASE),
        "[id*='nc_1_nocaptcha']": _FakeElement(),
    }
    if with_baxia:
        selectors["#baxia-dialog-content"] = _FakeElement()
    return _FakeFrame(
        url=PUNISH_URL,
        title="验证码拦截",
        selectors=selectors,
        body_text="亲，请拖动下方滑块完成验证 " + RETRY_PHRASE + "(error:WxHxZ2)",
    )


class PageChangedMustJudgeSliderFrameTest(unittest.TestCase):
    """① 假成功收口。"""

    def test_frame_still_on_punish_is_not_success_even_if_top_page_is_chat(self):
        """阳性：顶层是 goofish 聊天页，滑块 frame 仍在惩罚页 ⇒ 必须 False。

        复刻 2026-10-02 16:57:53 的假成功现场（顶层 聊天_闲鱼 / goofish.com/im）。
        """
        page = _FakePage(url=GOOFISH_IM, title="聊天_闲鱼")
        slider = _make_slider(page)
        slider._detected_slider_frame = _FakeFrame(url=PUNISH_URL, title="验证码拦截")

        self.assertFalse(slider.check_page_changed())

    def test_frame_with_neutral_title_but_punish_url_is_not_success(self):
        """阳性（走 URL 分支，不靠标题）：frame 标题普通、URL 仍是惩罚页 ⇒ False。"""
        page = _FakePage(url=GOOFISH_IM, title="聊天_闲鱼")
        slider = _make_slider(page)
        slider._detected_slider_frame = _FakeFrame(url=PUNISH_URL, title="")

        self.assertFalse(slider.check_page_changed())

    def test_frame_left_punish_is_success(self):
        """阴性对照：frame 自己已离开验证链路 ⇒ 仍判 True（不得一律否定）。"""
        page = _FakePage(url=GOOFISH_IM, title="聊天_闲鱼")
        slider = _make_slider(page)
        slider._detected_slider_frame = _FakeFrame(url=GOOFISH_IM, title="聊天_闲鱼")

        self.assertTrue(slider.check_page_changed())

    def test_main_page_behaviour_unchanged(self):
        """阴性对照：没有 frame 时，主页面判定与旧实现逐条一致。"""
        self.assertTrue(_make_slider(_FakePage(url=GOOFISH_IM, title="闲鱼消息")).check_page_changed())
        self.assertFalse(_make_slider(_FakePage(url=PUNISH_URL, title="闲鱼")).check_page_changed())

    def test_explicit_target_frame_argument_wins(self):
        """显式传入的 frame 优先于 _detected_slider_frame。"""
        page = _FakePage(url=GOOFISH_IM, title="聊天_闲鱼")
        slider = _make_slider(page)
        slider._detected_slider_frame = _FakeFrame(url=GOOFISH_IM, title="聊天_闲鱼")

        self.assertFalse(slider.check_page_changed(_FakeFrame(url=PUNISH_URL, title="验证码拦截")))


class SliderStageStateClassificationTest(unittest.TestCase):
    """② 换段态可机检（只观测：不点、不拖、不改判定）。"""

    def test_rejected_retry_state_is_detected(self):
        slider = _make_slider(_FakePage(url=GOOFISH_IM, title="聊天_闲鱼"))
        state = slider._classify_slider_stage_state(_rejected_probe())

        self.assertEqual(state.get("kind"), "nc_rejected_retry_state")
        self.assertTrue(state.get("retry_phrase"))
        self.assertFalse(state.get("track_alive"))
        self.assertIn(".errloading", state.get("selectors") or [])

    def test_live_challenge_returns_empty(self):
        """阴性对照：挑战仍活着（轨道在）时不得报换段态。"""
        live = _FakeFrame(
            url=PUNISH_URL,
            title="验证码拦截",
            # 真实正常态也带 id*=nc_1_nocaptcha 外壳，用它证明光有外壳不算换段
            selectors={"#nc_1_n1t": _FakeElement(), "[id*='nc_1_nocaptcha']": _FakeElement()},
            body_text="亲，请拖动下方滑块完成验证",
        )
        slider = _make_slider(_FakePage(url=GOOFISH_IM, title="聊天_闲鱼"))

        self.assertEqual(slider._classify_slider_stage_state(live), {})

    def test_baxia_dialog_presence_is_detected(self):
        slider = _make_slider(_FakePage(url=GOOFISH_IM, title="聊天_闲鱼"))
        probe = _FakeFrame(
            url=GOOFISH_IM,
            title="聊天_闲鱼",
            selectors={"#baxia-dialog-content": _FakeElement()},
            body_text="聊天_闲鱼",
        )

        state = slider._classify_slider_stage_state(probe)
        self.assertEqual(state.get("kind"), "baxia_dialog_present")
        self.assertTrue(state.get("baxia_dialog"))

    def test_rejected_state_reports_coexisting_baxia_dialog(self):
        """两段同时在场时必须一并报出来（baxia 只是容器，第二段里还是同一个 nc 滑块）。"""
        slider = _make_slider(_FakePage(url=GOOFISH_IM, title="聊天_闲鱼"))
        state = slider._classify_slider_stage_state(_rejected_probe(with_baxia=True))

        self.assertEqual(state.get("kind"), "nc_rejected_retry_state")
        self.assertTrue(state.get("baxia_dialog"))
        self.assertIn("#baxia-dialog-content", state.get("baxia_selectors") or [])

    def test_attach_keeps_status_and_source(self):
        """只加字段：status/source 是下游消费的取值，不得被改写。"""
        slider = _make_slider(_FakePage(url=GOOFISH_IM, title="聊天_闲鱼"))
        slider.last_verification_feedback = {
            "status": "failure",
            "source": "keyword",
            "message": RETRY_PHRASE,
        }

        slider._attach_stage_state(_rejected_probe())

        feedback = slider.last_verification_feedback
        self.assertEqual(feedback["status"], "failure")
        self.assertEqual(feedback["source"], "keyword")
        self.assertEqual(feedback["stage_state"]["kind"], "nc_rejected_retry_state")

    def test_attach_is_noop_when_challenge_alive(self):
        slider = _make_slider(_FakePage(url=GOOFISH_IM, title="聊天_闲鱼"))
        slider.last_verification_feedback = {"status": "failure", "source": "keyword"}

        slider._attach_stage_state(_FakeFrame(url=PUNISH_URL, selectors={"#nc_1_n1t": _FakeElement()}))

        self.assertNotIn("stage_state", slider.last_verification_feedback)


class StageHandlingStructureTest(unittest.TestCase):
    """③ 结构：调用点必须传 frame；不得留下死选择器。"""

    @classmethod
    def setUpClass(cls):
        cls.root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def _parse(self, rel):
        # ★ 只读一次：同一次 open 里第二次 fh.read() 返回空串，
        #   ast.parse("") 会得到空模块 ⇒ 结构断言全部"找不到"（本条用例自己先踩过）。
        with io.open(os.path.join(self.root, rel), encoding="utf-8") as fh:
            source = fh.read()
        return source, ast.parse(source, rel)

    def test_check_page_changed_has_single_definition(self):
        _src, tree = self._parse(os.path.join("kernel", "slider_stealth.py"))
        funcs = [n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name == "check_page_changed"]
        self.assertEqual(len(funcs), 1, "check_page_changed 只允许一份定义")

    def test_call_site_passes_the_slider_frame(self):
        """调用点必须显式把滑块所在 frame 传进去 —— 漏传就退回"看顶层页面"的老 bug。"""
        _src, tree = self._parse(os.path.join("kernel", "slider_stealth.py"))
        calls = [n for n in ast.walk(tree)
                 if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Attribute)
                 and n.func.attr == "check_page_changed"]
        self.assertEqual(len(calls), 1, "check_page_changed 的调用点应只有一处")
        self.assertEqual(len(calls[0].args), 1, "调用点必须传入滑块所在 frame（target_frame）")

    def test_failure_branches_attach_stage_state(self):
        _src, tree = self._parse(os.path.join("kernel", "slider_stealth.py"))
        attaches = [n for n in ast.walk(tree)
                    if isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "_attach_stage_state"]
        self.assertEqual(len(attaches), 2, "keyword / selector 两条失败分支都要挂换段态")

    def test_no_exact_id_retry_selectors_remain(self):
        src, _tree = self._parse(os.path.join("kernel", "slider_fallback.py"))
        self.assertNotIn('"#nc_1_refresh1"', src, "真实 id 带反引号，精确 id 选择器是死选择器")
        self.assertNotIn('"#nc_1_refresh2"', src, "同上")
        self.assertIn("[id*='nc_1_refresh1']", src, "必须改为属性子串匹配")
        self.assertIn("[id*='nc_1_refresh2']", src, "必须改为属性子串匹配")

    def test_stage_selectors_use_substring_match_for_backticked_ids(self):
        """换段态判据里凡涉及 nc_1_refresh 的，也必须是子串匹配。"""
        for selector in XianyuSliderStealth._NC_RETRY_STATE_SELECTORS:
            if "nc_1_refresh" in selector:
                self.assertIn("[id*=", selector)


if __name__ == "__main__":
    unittest.main()
