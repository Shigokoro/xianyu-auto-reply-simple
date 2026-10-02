# -*- coding: utf-8 -*-
"""浏览器身份同源（UA / Client Hints）回归测试 —— ★ 单一真源守卫。

背景（2026-10-01 实测）
----------------------
阿里风控把 `x5sec` 通行 Cookie 与"过滑块那次请求"的 User-Agent / sec-ch-ua 绑定；
本仓此前有三套互不相同的身份：
  ① Python 发 token 请求：写死 `Chrome/139`（容器内 `_detect_local_browser_info()` 返回 {}）
  ② 有头（VNC）滑块浏览器：画像写死 `Chrome/120`
  ③ 引擎真实身份：`Chromium/147.0.7727.15`（失败快照 `navigator.userAgentData.brands` 实测）
上游 issue `23Star/xianyu-super-butler#62` 把这种分裂判为"验证通过后仍被
FAIL_SYS_USER_VALIDATE 拒"的成因；协议依据是 CDP `Network.setUserAgentOverride`：
`userAgentMetadata` "To be sent in Sec-CH-UA-* headers and returned in navigator.userAgentData"。

修法：身份收归 `utils/browser_identity` 一处；有头链路也下发 CDP Client Hints。
本文件守两件事：① 身份解析规则；② **token 请求与浏览器两处的 UA/sec-ch-ua 必须逐字相等**。
"""
import ast
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from utils import browser_identity as bi

    PURE_OK = True
    PURE_ERROR = ""
except Exception as _exc:  # pragma: no cover - 本机可能没装 loguru
    bi = None
    PURE_OK = False
    PURE_ERROR = repr(_exc)

try:
    from test_conn_integration_fakews import HAS_APP, IMPORT_ERROR  # noqa: E402
    from XianyuAutoAsync import XianyuLive  # noqa: E402
    from kernel.slider_stealth import XianyuSliderStealth  # noqa: E402
except Exception as _exc:  # pragma: no cover
    HAS_APP = False
    IMPORT_ERROR = repr(_exc)

APP = os.path.join(ROOT, "XianyuAutoAsync.py")
SLIDER = os.path.join(ROOT, "kernel", "slider_stealth.py")


def code_without_docstring(path: str, marker: str) -> str:
    """取出 marker 之后的源码并剥掉所有文档字符串（避免注释/文档造成假阳性/假阴性）。"""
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


def function_body(path: str, marker: str) -> str:
    body = code_without_docstring(path, marker)
    return re.split(r"\n    (?:async )?def ", body, maxsplit=1)[0]


@unittest.skipUnless(PURE_OK, "缺少依赖: " + PURE_ERROR[:150])
class TestBrowserIdentityPure(unittest.TestCase):
    """纯函数规则：一份版本 → 一套自洽的 UA/CH。"""

    def test_chrome_identity_is_self_consistent(self):
        ua = bi.build_user_agent("147.0.7727.15", "chrome")
        self.assertIn("Chrome/147.0.7727.15", ua)
        profile = bi.build_client_hint_profile(ua, family="chrome")
        self.assertEqual(profile["majorVersion"], "147")
        self.assertEqual(profile["fullVersion"], "147.0.7727.15")
        # 品牌顺序与 CDP 实测输出一致：Not.A/Brand → Chromium → Google Chrome
        self.assertEqual([b["brand"] for b in profile["brands"]],
                         ["Not.A/Brand", "Chromium", "Google Chrome"])
        self.assertEqual(profile["secChUa"],
                         '"Not.A/Brand";v="8", "Chromium";v="147", "Google Chrome";v="147"')
        self.assertEqual([b["brand"] for b in profile["fullVersionList"]],
                         ["Not.A/Brand", "Chromium", "Google Chrome"])

    def test_edge_family_uses_edge_brand_and_suffix(self):
        ua = bi.build_user_agent("151.0.0.0", "edge")
        self.assertIn("Edg/151.0.0.0", ua)
        profile = bi.build_client_hint_profile(ua, family="edge")
        self.assertIn('"Microsoft Edge";v="151"', profile["secChUa"])

    def test_family_sniffed_from_ua_when_not_passed(self):
        ua = bi.build_user_agent("151.0.0.0", "edge")
        self.assertIn('"Microsoft Edge";v="151"', bi.build_client_hint_profile(ua)["secChUa"])

    def test_local_browser_version_wins_over_engine(self):
        identity = bi.resolve_browser_identity({"version": "151.0.0.0", "family": "chrome"})
        self.assertEqual(identity["fullVersion"], "151.0.0.0")
        self.assertEqual(identity["source"], "local_browser")

    def test_resolution_order_engine_then_cache_then_constant(self):
        """解析顺序（★ U-1，2026-10-02）：本机浏览器 > 引擎探测 > 上次成功值 > 兜底常量。

        加 cached_engine 这一档的原因：兜底常量（139）与真实引擎（147）不一致时，
        token 请求与滑块浏览器会再次分裂 —— 正是上游 bde458ac / issue #62 那类成因。
        本用例把缓存路径指向临时目录，避免读到跑测试时写下的真实缓存。
        """
        import tempfile

        real_probe = bi.detect_engine_version
        real_cache_env = os.environ.get("XY_BROWSER_VERSION_CACHE")
        with tempfile.TemporaryDirectory() as tmp:
            cache = os.path.join(tmp, "engine_version")
            os.environ["XY_BROWSER_VERSION_CACHE"] = cache
            try:
                # ① 引擎探测可用 > 缓存
                bi.detect_engine_version = lambda force=False: "147.0.7727.15"
                self.assertEqual(bi.resolve_browser_identity({})["source"], "playwright_engine")
                self.assertEqual(bi.resolve_browser_identity({})["fullVersion"], "147.0.7727.15")

                # ② 探测失败 + 有缓存 ⇒ 用缓存（不许悄悄退回写死常量）
                #    注意：真实 detect_engine_version 成功时会自己落盘；这里探测被打了桩，
                #    所以要显式写缓存来模拟"上次成功探测过"。
                bi._remember_engine_version("147.0.7727.15")
                bi._engine_version_cache.clear()
                bi.detect_engine_version = lambda force=False: ""
                cached = bi.resolve_browser_identity({})
                self.assertEqual(cached["source"], "cached_engine")
                self.assertEqual(cached["fullVersion"], "147.0.7727.15")
                self.assertNotEqual(cached["fullVersion"], bi.FALLBACK_VERSION)

                # ③ 探测失败 + 无缓存 ⇒ 才轮到兜底常量
                os.remove(cache)
                bi._engine_version_cache.clear()
                fallback = bi.resolve_browser_identity({})
                self.assertEqual(fallback["source"], "fallback")
                self.assertEqual(fallback["fullVersion"], bi.FALLBACK_VERSION)
            finally:
                bi.detect_engine_version = real_probe
                bi._engine_version_cache.clear()
                if real_cache_env is None:
                    os.environ.pop("XY_BROWSER_VERSION_CACHE", None)
                else:
                    os.environ["XY_BROWSER_VERSION_CACHE"] = real_cache_env

    def test_invalid_local_version_falls_through(self):
        real_probe = bi.detect_engine_version
        try:
            bi.detect_engine_version = lambda force=False: "147.0.7727.15"
            identity = bi.resolve_browser_identity({"version": "not-a-version"})
            self.assertEqual(identity["source"], "playwright_engine")
        finally:
            bi.detect_engine_version = real_probe


@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestBrowserIdentityRuntime(unittest.TestCase):
    """运行时守卫：三处身份必须同源。"""

    @classmethod
    def setUpClass(cls):
        cls.detector = XianyuSliderStealth.__new__(XianyuSliderStealth)
        cls.local_info = cls.detector._detect_local_browser_info() or {}

    def _slider_hints(self):
        slider = XianyuSliderStealth.__new__(XianyuSliderStealth)
        slider.local_browser_info = dict(self.local_info)
        slider.browser_channel = None
        slider.executable_path = None
        features = slider._apply_runtime_browser_profile({
            "profile_id": "win_chrome_120_desktop",
            "user_agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"),
            "platform": "Win32",
            "viewport_width": 1600,
            "viewport_height": 900,
            "is_mobile": False,
            "accept_lang": "zh-CN,zh;q=0.9",
        })
        return features, slider._build_client_hint_profile(features)

    def test_token_request_identity_equals_browser_identity(self):
        """★ 核心不变量：token 请求的 UA/sec-ch-ua 必须与浏览器逐字相同。"""
        features, hints = self._slider_hints()
        token_ua, token_ch = XianyuLive._get_local_token_browser_identity()
        self.assertEqual(token_ua, features["user_agent"],
                         "token 请求 UA 必须等于浏览器 UA（指纹分裂会让 x5sec 失效）")
        self.assertEqual(token_ch, hints["secChUa"],
                         "token 请求 sec-ch-ua 必须等于浏览器 Client Hints")

    def test_profile_no_longer_pins_stale_chrome_120(self):
        """容器内探测不到本机浏览器时，必须用引擎真实版本，而不是画像里写死的 120。"""
        features, hints = self._slider_hints()
        engine = bi.detect_engine_version() if PURE_OK else ""
        if not engine:
            self.skipTest("容器内未探测到 Playwright 引擎版本")
        self.assertNotIn("Chrome/120.0.0.0", features["user_agent"],
                         "画像里写死的 Chrome/120 不得再出现（与引擎 147 矛盾）")
        self.assertIn(f"Chrome/{engine}", features["user_agent"])
        self.assertIn(f'"Chromium";v="{engine.split(".")[0]}"', hints["secChUa"])
        self.assertIn(features.get("browser_identity_source"), {"local_browser", "playwright_engine"})

    def test_engine_version_is_probeable_in_container(self):
        """引擎版本探测是"同源"的根基：探不到就会退回兜底常量，必须能被发现。"""
        if not PURE_OK:
            self.skipTest("缺少依赖")
        version = bi.detect_engine_version()
        self.assertRegex(version or "", r"^\d+\.\d+\.\d+\.\d+$",
                         "容器内应能探测到 Playwright chromium 的真实版本")


class TestBrowserIdentityStructure(unittest.TestCase):
    """源码级守卫：有头链路必须下发 Client Hints；身份只从真源取。"""

    def test_headed_path_also_sends_client_hints(self):
        body = function_body(SLIDER, "def _apply_headless_network_fingerprint")
        self.assertNotIn("not self.headless", body,
                         "★ 不得再以 headless 为门槛早退 —— 有头（VNC）链路同样要下发 Client Hints")
        self.assertIn("Network.setUserAgentOverride", body)
        self.assertIn("userAgentMetadata", body)

    def test_runtime_profile_uses_single_source(self):
        body = function_body(SLIDER, "def _apply_runtime_browser_profile")
        self.assertIn("resolve_browser_identity", body,
                      "画像版本必须来自唯一真源（本机浏览器 > 引擎 > 兜底）")

    def test_client_hint_builder_is_delegated(self):
        body = function_body(SLIDER, "def _build_client_hint_profile")
        self.assertIn("utils.browser_identity", body,
                      "Client Hints 构造只允许有一份实现（kernel 侧必须是委派）")

    def test_token_identity_uses_single_source(self):
        body = function_body(APP, "def _get_local_token_browser_identity")
        self.assertIn("resolve_browser_identity", body,
                      "token 请求身份必须与滑块浏览器同源")


if __name__ == "__main__":
    unittest.main(verbosity=2)
