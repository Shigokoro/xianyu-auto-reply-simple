# -*- coding: utf-8 -*-
"""B-3（深浅色切换）验证：决定性实验 + 图标语义识别图。

实验设计（都带阳性对照）：
  ① 首屏预渲染：**屏蔽 app.js**，这样页面上只剩 index.html 内联的首屏脚本在起作用。
     阳性对照 = documentElement 上有 theme-ready 类（内联脚本跑完才会加）——
     没有它就说明实验无效，结论不采信。
  ② 图标语义：放开 app.js，三种模式各读一次 #darkModeIcon 的类与按钮 title，并截图。

用例矩阵（首屏）：
  auto  + 系统深色 -> 期望 dark      ← 本次修复点（改前是 None = 先渲染浅色再跳）
  auto  + 系统浅色 -> 期望 None
  dark  + 系统浅色 -> 期望 dark
  light + 系统深色 -> 期望 None      ← 对照：显式浅色不被系统深色带跑

用法（容器内）：python3 /app/tools/vis_check_theme.py <admin密码>
"""
import asyncio
import json
import os
import shutil
import sys

from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8090"
OUT = "/app/_vis"
PUB = "/app/static/uploads/_vis"

CASES = [
    ("auto", True, "dark"),
    ("auto", False, None),
    ("dark", False, "dark"),
    ("light", True, None),
]


async def main():
    pw = sys.argv[1] if len(sys.argv) > 1 else ""
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(PUB, exist_ok=True)
    fails = []
    made = []
    shots = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = await browser.new_context(viewport={"width": 1680, "height": 1050})
        page = await ctx.new_page()

        # 先正常登录一次，拿到 localStorage 里的 auth_token
        await page.goto(BASE + "/login.html", wait_until="domcontentloaded")
        await page.fill("#username", "admin")
        await page.fill("#password", pw)
        await page.click("#loginForm button[type=submit]")
        await page.wait_for_url("**/admin", timeout=30000)
        await page.wait_for_timeout(1500)
        print("LOGIN_OK")

        # ---------------- ① 首屏预渲染（屏蔽 app.js） ----------------
        for mode, system_dark, expect in CASES:
            await page.emulate_media(color_scheme="dark" if system_dark else "light")
            await page.evaluate("m => localStorage.setItem('darkMode', m)", mode)
            await page.route("**/app.js*", lambda r: r.abort())
            try:
                await page.goto(BASE + "/admin", wait_until="domcontentloaded")
                await page.wait_for_timeout(300)
                got = await page.evaluate(
                    "() => ({theme: document.documentElement.getAttribute('data-theme'),"
                    " ready: document.documentElement.classList.contains('theme-ready')})")
            finally:
                await page.unroute("**/app.js*")
            ctrl_ok = bool(got.get("ready"))
            theme_ok = got.get("theme") == expect
            flag = "OK " if (ctrl_ok and theme_ok) else "!! "
            print("%s首屏 mode=%-5s 系统深色=%-5s -> theme=%-5s（期望 %s）阳性对照 theme-ready=%s" % (
                flag, mode, system_dark, got.get("theme"), expect, ctrl_ok))
            if not ctrl_ok:
                fails.append("阳性对照失败（内联脚本没跑）: %s/%s" % (mode, system_dark))
            elif not theme_ok:
                fails.append("首屏主题不符: %s/%s -> %s" % (mode, system_dark, got.get("theme")))

        # ---------------- ② 图标语义（放开 app.js） ----------------
        expect_icon = {"light": "bi-sun-fill", "dark": "bi-moon-fill", "auto": "bi-circle-half"}
        expect_label = {"light": "浅色模式", "dark": "深色模式", "auto": "跟随系统"}
        for mode in ("light", "dark", "auto"):
            await page.emulate_media(color_scheme="light")
            await page.evaluate("m => localStorage.setItem('darkMode', m)", mode)
            await page.goto(BASE + "/admin", wait_until="domcontentloaded")
            await page.wait_for_timeout(2000)
            info = await page.evaluate(
                "() => {const i = document.getElementById('darkModeIcon');"
                " const b = i && i.closest('.dark-mode-toggle');"
                " return {cls: i ? i.className : null, title: b ? b.title : null,"
                " theme: document.documentElement.getAttribute('data-theme')};}")
            # ★ 断言写错过一次：className 里除了图标类还有基础类 bi（"bi bi-sun-fill"），
            #   不能直接等值比较。改为「目标图标类在其中，且不含另外两个图标类」。
            classes = set((info.get("cls") or "").split())
            icons = {"bi-sun-fill", "bi-moon-fill", "bi-circle-half"}
            ok = (expect_icon[mode] in classes
                  and not (classes & icons - {expect_icon[mode]})
                  and expect_label[mode] in (info.get("title") or ""))
            print("%s图标 mode=%-5s -> class=%-15s title=%r theme=%s" % (
                "OK " if ok else "!! ", mode, info.get("cls"), info.get("title"), info.get("theme")))
            if not ok:
                fails.append("图标语义不符: %s -> %s / %s" % (mode, info.get("cls"), info.get("title")))
            shot = os.path.join(OUT, "b3_%s.png" % mode)
            try:
                await page.locator(".dark-mode-toggle").screenshot(path=shot)
                made.append(shot)
            except Exception as exc:  # noqa: BLE001
                print("   （按钮截图失败: %s）" % str(exc)[:60])
            if mode == "dark":
                full = os.path.join(OUT, "b3_dark_full.png")
                await page.screenshot(path=full)
                made.append(full)

        await browser.close()

    for src in made:
        try:
            shutil.copy(src, os.path.join(PUB, os.path.basename(src)))
        except Exception:  # noqa: BLE001
            pass
    print("MADE %s" % json.dumps([os.path.basename(x) for x in made]))
    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
