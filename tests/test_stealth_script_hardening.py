# -*- coding: utf-8 -*-
"""★ 2.3 回归：注入的反检测脚本必须（a）语法有效、（b）不破坏页面核心对象。

背景（2026-10-01 实测 + 上游 f45b58fa）
--------------------------------------
上游那份事故是"脚本顶层重复 const → 解析期 SyntaxError → 一行都没执行"。
本仓实测到的是**另一类**：脚本把核心对象换成了**缺方法的普通对象**，
阿里自家 tracker 拿去当 EventTarget 用就崩：
    var a = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
    if (a) { ...; a.addEventListener("change", s) }        ← pageerror 就出在这一列
容器内 3/3 稳定复现（对照与 lite 脚本均无），删掉伪造后恢复与对照一致。

本文件钉住四件事：
1. `_get_stealth_script` 在模块里**只能有一份定义**（此前有两份，后者覆盖前者，
   我据此改错了地方 —— 死代码留着就会反复坑人）；
2. 生成的脚本不得再伪造 navigator.connection / document.fonts（EventTarget 契约）；
3. lite 脚本必须隐藏 navigator.webdriver（实测此前为 true）；
4. 两份生成的脚本都必须能通过 JS 语法检查。
"""
import ast
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from test_conn_integration_fakews import HAS_APP, IMPORT_ERROR  # noqa: E402
    from kernel.slider_stealth import XianyuSliderStealth  # noqa: E402
except Exception as _exc:  # pragma: no cover
    HAS_APP = False
    IMPORT_ERROR = repr(_exc)

SLIDER = os.path.join(ROOT, "kernel", "slider_stealth.py")

FEATURES = {
    "profile_id": "win_chrome_147_1600x900",
    "window_size": "1600,900",
    "lang": "zh-CN",
    "accept_lang": "zh-CN,zh;q=0.9,en;q=0.8",
    "locale": "zh-CN",
    "user_agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/147.0.7727.15 Safari/537.36"),
    "viewport_width": 1600,
    "viewport_height": 900,
    "device_scale_factor": 1.0,
    "is_mobile": False,
    "has_touch": False,
    "timezone_id": "Asia/Shanghai",
    "platform": "Win32",
    "vendor": "Google Inc.",
    "device_memory": 16,
    "hardware_concurrency": 8,
    "max_touch_points": 0,
    "color_depth": 24,
    "connection_type": "4g",
    "connection_rtt": 50,
    "connection_downlink": 10,
    "color_scheme": "light",
    "plugin_count": 5,
    "notification_permission": "default",
    "do_not_track": "0",
    "battery_charging": True,
    "battery_level": 0.76,
}


def _slider():
    slider = XianyuSliderStealth.__new__(XianyuSliderStealth)
    slider.pure_user_id = "TEST-2.3"
    slider.local_browser_info = {}
    slider.browser_channel = None
    slider.executable_path = None
    slider.headless = False
    return slider


class TestStealthScriptSourceGuards(unittest.TestCase):
    """不依赖浏览器/依赖的静态守卫。"""

    def test_only_one_stealth_script_definition(self):
        with open(SLIDER, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        names = [
            node.name for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "_get_stealth_script"
        ]
        self.assertEqual(
            len(names), 1,
            "★ _get_stealth_script 只允许一份定义：同名多份时后者覆盖前者，"
            "改到被覆盖的那份会静默失效（2026-10-01 实际踩过）",
        )

    def test_no_connection_or_fonts_or_permissions_fake_in_source(self):
        body = _slider()
        full = body._get_stealth_script(FEATURES)
        # 只检查**代码**：脚本里的 // 注释会说明"删掉了什么"，命中注释不算违规
        code_only = "\n".join(
            line for line in full.splitlines() if not line.strip().startswith("//")
        )
        for banned, why in (
            ("'connection'", "navigator.connection 是 NetworkInformation(EventTarget)，伪造会让 tracker 崩"),
            ('"connection"', "同上"),
            ("'fonts'", "document.fonts 是 FontFaceSet(EventTarget)"),
            ("'permissions'", "navigator.permissions 的对象是 PermissionStatus(EventTarget)"),
        ):
            self.assertNotIn(banned, code_only, f"不得再伪造核心对象: {banned} —— {why}")

    def test_lite_script_hides_webdriver(self):
        lite = _slider()._get_light_stealth_script(FEATURES)
        self.assertRegex(
            lite, r"webdriver['\"]?\s*,\s*\(\)\s*=>\s*undefined",
            "lite 脚本必须把 navigator.webdriver 覆写为 undefined（实测此前为 true）",
        )


@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestStealthScriptSyntax(unittest.TestCase):
    """两份生成的脚本都必须能通过 JS 语法检查（上游 f45b58fa 的语法错就是这类）。"""

    @classmethod
    def setUpClass(cls):
        node = None
        for candidate in ("node", "nodejs"):
            try:
                subprocess.run([candidate, "--version"], stdout=subprocess.PIPE, timeout=10, check=True)
                node = candidate
                break
            except Exception:
                continue
        cls.node = node

    def _check(self, script: str):
        if not self.node:
            self.skipTest("容器内无 node，跳过 JS 语法检查")
        path = os.path.join(tempfile.gettempdir(), "dsh_stealth_syntax_check.js")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(script)
        completed = subprocess.run(
            [self.node, "--check", path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60
        )
        self.assertEqual(
            completed.returncode, 0,
            "反检测脚本语法错误（注入后会一行都不执行，且 add_init_script 只冒 pageerror）: "
            + (completed.stdout or b"").decode("utf-8", "replace")[:400],
        )

    def test_full_script_is_valid_js(self):
        self._check(_slider()._get_stealth_script(FEATURES))

    def test_lite_script_is_valid_js(self):
        self._check(_slider()._get_light_stealth_script(FEATURES))

    def test_full_script_keeps_overrides(self):
        full = _slider()._get_stealth_script(FEATURES)
        self.assertIn("webdriver", full, "full 脚本仍须隐藏 navigator.webdriver")
        self.assertIn("getParameter", full, "full 脚本仍须做 WebGL 取值伪装")
        self.assertRegex(full, r"147", "脚本内应带引擎口径版本（147）")


if __name__ == "__main__":
    unittest.main(verbosity=2)
