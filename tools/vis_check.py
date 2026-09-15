# -*- coding: utf-8 -*-
"""三页视觉检查（容器内 headless Chromium）：截图 + DOM 断言。

用法：python3 /app/tools/vis_check.py <admin密码>
输出：/app/_vis/*.png（挂在 L4 目录，可从 NAS 侧取回）+ 控制台 DOM 断言
"""
import asyncio
import os
import sys

from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8090"
OUT = "/app/_vis"
PAGES = ["商品发布", "消息过滤", "在线客服"]


async def main():
    pw = sys.argv[1] if len(sys.argv) > 1 else ""
    os.makedirs(OUT, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = await browser.new_context(viewport={"width": 1680, "height": 1050})
        page = await ctx.new_page()

        await page.goto(BASE + "/login.html", wait_until="domcontentloaded")
        await page.fill("#username", "admin")
        await page.fill("#password", pw)
        await page.click("#loginForm button[type=submit]")
        try:
            await page.wait_for_url("**/admin", timeout=25000)
        except Exception as e:  # noqa: BLE001
            print("LOGIN_NAV_FAIL:", str(e)[:120])
            await page.screenshot(path=os.path.join(OUT, "00_login_fail.png"))
            await browser.close()
            return 1
        await page.wait_for_timeout(3000)
        print("LOGIN_OK  url =", page.url)

        # ---- DOM 断言：本次改造相关 ----
        try:
            opts = await page.eval_on_selector_all("#cardType option", "els => els.map(e => e.value)")
            print("卡券类型下拉 options =", opts)
        except Exception as e:  # noqa: BLE001
            print("cardType 读取失败:", str(e)[:100])
        try:
            sku = await page.query_selector("#publishSkuEnabled")
            print("商品发布-多规格开关存在 =", bool(sku))
        except Exception as e:  # noqa: BLE001
            print("SKU 检查失败:", str(e)[:100])
        try:
            txt = await page.evaluate("document.body.innerText")
            print("页面文本含 'QQ通知' =", ("QQ通知" in txt))
            print("页面文本含 '亦凡' =", ("亦凡" in txt))
            print("页面文本含 'API接口' =", ("API接口" in txt))
        except Exception as e:  # noqa: BLE001
            print("文本检查失败:", str(e)[:100])

        # ---- 三页截图 ----
        for i, name in enumerate(PAGES, 1):
            try:
                await page.locator("text=%s" % name).first.click(timeout=8000)
                await page.wait_for_timeout(2000)
                path = os.path.join(OUT, "%02d_%s.png" % (i, name))
                await page.screenshot(path=path)
                print("SHOT %s -> %s (%d bytes)" % (name, path, os.path.getsize(path)))
            except Exception as e:  # noqa: BLE001
                print("SHOT_FAIL %s: %s" % (name, str(e)[:120]))
        await browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
