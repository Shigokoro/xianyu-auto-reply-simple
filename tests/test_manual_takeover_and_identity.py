# -*- coding: utf-8 -*-
"""★ 2026-10-02（第五棒）三处修复的守卫：x5 软通过、上下文级身份、VNC 提前结束退避。

背景（全部来自本仓日志/快照实测，见 docs/handoff/HANDOFF-2026-10-02-SESSION4.md）：

1. **x5 软通过**：干净上下文启动时就会注入账号历史 Cookie（含 x5sec/x5secdata），
   所以"存在 x5sec"在任何时刻都为真。旧判据只查"有没有"，把没通过判成通过：
   16:58:08 与 17:48:54 两次走该分支，而紧接着的 Token 刷新都仍返回
   FAIL_SYS_USER_VALIDATE（16:58:09/17、17:49:03）。
2. **上下文级身份**：有头密码登录链路用 page.add_init_script 的内联轻量片段，
   页面级注入对之后 context.new_page() 出来的页（_probe_context_login_success 的探测页）
   完全无效 —— 实测那类页 navigator.platform = Linux x86_64，而 UA 声明 Windows。
3. **VNC 提前结束退避**：实测 17:41:31/17:42:31/17:43:31 一直在打「退避倒计时进行中」，
   用户只能自己去面板点刷新；自动链路从未因 VNC 接通而提前把验证环境弹出来。
"""
import ast
import io
import os
import unittest
from unittest import mock

from kernel.slider_stealth import XianyuSliderStealth
from XianyuAutoAsync import XianyuLive


# ------------------------------------------------------------------ 替身

class _FakeContext:
    def __init__(self):
        self.init_scripts = []

    def add_init_script(self, script):
        self.init_scripts.append(script)


class _FakePage:
    def __init__(self, context=None):
        self.context = context
        self.init_scripts = []

    def add_init_script(self, script):
        self.init_scripts.append(script)


def _features():
    return {
        "locale": "zh-CN",
        "platform": "Win32",
        "vendor": "Google Inc.",
        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/147.0.0.0",
    }


def _slider():
    slider = XianyuSliderStealth.__new__(XianyuSliderStealth)
    slider.pure_user_id = "unit_test_account"
    slider.active_stealth_mode = "auto"
    slider.headless = False
    slider.automation_backend = "playwright"
    # _install_stealth_init_script 会**先**无条件构建完整脚本、再在 lite 模式下替换
    # （既有实现，见 slider_stealth.py 的 2262/2263）。那条路径依赖一大堆实例属性，
    # 与本文件要守的"注入落到哪一级"无关，这里打桩隔离掉。
    slider._get_stealth_script = lambda _features: "/* full-stealth-stub */"
    return slider


# ------------------------------------------------------------------ 1. x5 软通过

class FreshX5CredentialTest(unittest.TestCase):
    def test_fingerprint_only_keeps_x5_family(self):
        slider = _slider()
        fp = slider._x5_cookie_fingerprint({"x5sec": "a", "x5secdata": "b", "unb": "c", "_m_h5_tk": "d"})
        self.assertEqual(sorted(fp), ["x5sec", "x5secdata"])

    def test_changed_value_counts_as_fresh(self):
        """阳性：与本轮启动基线相比值变了 ⇒ 平台本轮新签发。"""
        slider = _slider()
        slider._password_login_x5_baseline = {"x5sec": "OLD"}
        self.assertTrue(slider._has_fresh_x5_credential({"x5sec": "NEW"}))

    def test_identical_value_is_not_fresh(self):
        """阴性对照（本次事故形态）：值没变 ⇒ 只是启动时注入的历史 Cookie。"""
        slider = _slider()
        slider._password_login_x5_baseline = {"x5sec": "OLD", "x5secdata": "D"}
        self.assertFalse(slider._has_fresh_x5_credential({"x5sec": "OLD", "x5secdata": "D"}))

    def test_extra_new_name_counts_as_fresh(self):
        """阳性：基线里没有 x5sectag，本轮出现了 ⇒ 算新签发。"""
        slider = _slider()
        slider._password_login_x5_baseline = {"x5sec": "OLD"}
        self.assertTrue(slider._has_fresh_x5_credential({"x5sec": "OLD", "x5sectag": "NEW"}))

    def test_empty_baseline_accepts_any_x5(self):
        """阴性对照：未注入历史 Cookie 时，出现即算新（不得把这条路堵死）。"""
        slider = _slider()
        slider._password_login_x5_baseline = {}
        self.assertTrue(slider._has_fresh_x5_credential({"x5sec": "ANY"}))

    def test_no_x5_at_all_is_not_fresh(self):
        slider = _slider()
        slider._password_login_x5_baseline = {"x5sec": "OLD"}
        self.assertFalse(slider._has_fresh_x5_credential({"unb": "c"}))


# ------------------------------------------------------------------ 2. 上下文级身份

class ContextLevelIdentityTest(unittest.TestCase):
    def test_install_stealth_writes_both_page_and_context(self):
        """阳性：页面级 + 上下文级都要写（后者才覆盖后开的探测页）。"""
        slider = _slider()
        ctx = _FakeContext()
        page = _FakePage(context=ctx)

        slider._install_stealth_init_script(page, _features(), mode_override="lite")

        self.assertEqual(len(page.init_scripts), 1)
        self.assertEqual(len(ctx.init_scripts), 1)
        self.assertIn("platform", ctx.init_scripts[0])

    def test_install_stealth_survives_context_without_add_init_script(self):
        """阴性对照：page.context 不可用/没有该方法时不得抛异常。"""
        slider = _slider()
        page = _FakePage(context=object())

        slider._install_stealth_init_script(page, _features(), mode_override="lite")

        self.assertEqual(len(page.init_scripts), 1)

    def test_apply_identity_on_context_uses_lite(self):
        slider = _slider()
        ctx = _FakeContext()

        self.assertTrue(slider._apply_identity_init_script_on_context(ctx, _features(), mode_override="lite"))
        self.assertEqual(len(ctx.init_scripts), 1)
        self.assertIn("Navigator.prototype", ctx.init_scripts[0])
        self.assertIn("platform", ctx.init_scripts[0])

    def test_apply_identity_on_context_rejects_none(self):
        slider = _slider()
        self.assertFalse(slider._apply_identity_init_script_on_context(None, _features()))

    def test_apply_identity_off_mode_is_noop(self):
        slider = _slider()
        ctx = _FakeContext()
        self.assertFalse(slider._apply_identity_init_script_on_context(ctx, _features(), mode_override="off"))
        self.assertEqual(ctx.init_scripts, [])


# ------------------------------------------------------------------ 3. VNC 提前结束退避

class ManualTakeoverBackoffTest(unittest.TestCase):
    def _live(self):
        live = XianyuLive.__new__(XianyuLive)
        live.cookie_id = "unit_test_account"
        return live

    def test_bypassable_reasons_are_the_recoverable_ones(self):
        self.assertEqual(
            set(XianyuLive._MANUAL_TAKEOVER_BYPASSABLE_REASONS),
            {"slider_failed", "verification_required", "browser_crash"},
        )

    def test_vnc_present_plus_recoverable_reason_bypasses(self):
        """阳性：VNC 在场 + 可恢复退避 ⇒ 不等退避，立刻把验证环境交给人工。"""
        live = self._live()
        with mock.patch.object(XianyuLive, "_manual_takeover_active", return_value=True):
            self.assertTrue(live._manual_takeover_bypasses_backoff({"reason": "slider_failed"}))

    def test_no_vnc_does_not_bypass(self):
        """阴性对照：没人在场时退避照旧（退避的本意是无人时的自我保护）。"""
        live = self._live()
        with mock.patch.object(XianyuLive, "_manual_takeover_active", return_value=False):
            self.assertFalse(live._manual_takeover_bypasses_backoff({"reason": "slider_failed"}))

    def test_non_recoverable_reason_never_bypasses(self):
        """阴性对照：风控处罚 / 账密错误类不退避豁免（拖滑块没意义，只会加重处罚）。"""
        live = self._live()
        with mock.patch.object(XianyuLive, "_manual_takeover_active", return_value=True):
            for reason in ("risk_control", "credentials", "unknown", ""):
                self.assertFalse(live._manual_takeover_bypasses_backoff({"reason": reason}), reason)

    def test_empty_backoff_does_not_bypass(self):
        live = self._live()
        with mock.patch.object(XianyuLive, "_manual_takeover_active", return_value=True):
            self.assertFalse(live._manual_takeover_bypasses_backoff(None))
            self.assertFalse(live._manual_takeover_bypasses_backoff({}))


# ------------------------------------------------------------------ 4. 结构守卫

class FixStructureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def _parse(self, rel):
        with io.open(os.path.join(self.root, rel), encoding="utf-8") as fh:
            source = fh.read()
        return source, ast.parse(source, rel)

    def _calls(self, tree, attr):
        return [n for n in ast.walk(tree)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == attr]

    def test_soft_pass_requires_freshness_check(self):
        """软通过那一条日志所在分支，必须同时受 _has_fresh_x5_credential 保护。"""
        src, _tree = self._parse(os.path.join("kernel", "slider_stealth.py"))
        idx = src.find("判定本轮验证已通过，继续收取Cookie")
        self.assertNotEqual(idx, -1, "找不到软通过分支")
        window = src[max(0, idx - 700):idx]
        self.assertIn("_has_fresh_x5_credential", window, "软通过必须要求 x5 是本轮新签发的")

    def test_clean_context_applies_context_level_identity(self):
        src, tree = self._parse(os.path.join("kernel", "slider_stealth.py"))
        funcs = [n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name == "_launch_clean_cookie_seeded_context"]
        self.assertEqual(len(funcs), 1)
        dump = ast.dump(funcs[0])
        self.assertIn("_apply_identity_init_script_on_context", dump,
                      "干净上下文（有头密码登录）必须挂 context 级身份脚本")
        self.assertIn("_password_login_x5_baseline", dump,
                      "必须在启动时记录 x5 基线，否则无从判「本轮是否新签发」")

    def test_countdown_loop_checks_manual_takeover(self):
        """初始化鉴权倒计时循环里必须有机会因 VNC 在场而提前结束。"""
        _src, tree = self._parse(os.path.join("XianyuAutoAsync.py"))
        loops = [n for n in ast.walk(tree) if isinstance(n, ast.While)]
        hit = [n for n in loops if "_manual_takeover_bypasses_backoff" in ast.dump(n)]
        self.assertGreaterEqual(len(hit), 1, "倒计时循环必须调 _manual_takeover_bypasses_backoff")

    def test_single_implementation_of_bypass_verdict(self):
        """口径单一实现：老的多原因集合字面量不得再出现在跳闸判据里。"""
        src, _tree = self._parse(os.path.join("XianyuAutoAsync.py"))
        self.assertNotIn(
            "backoff_reason in {'slider_failed', 'verification_required', 'browser_crash'}",
            src,
            "判据应走 _manual_takeover_bypasses_backoff，别留第二份集合字面量",
        )


if __name__ == "__main__":
    unittest.main()
