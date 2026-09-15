# -*- coding: utf-8 -*-
"""补齐 商品发布 / 消息过滤 两页截图（只点 :visible 的导航项，避开折叠菜单的隐藏副本）。"""
import asyncio
import os
import shutil
import sys

from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8090"
OUT = "/app/_vis"
PUB = "/app/static/uploads/_vis"
TARGETS = [("商品发布", "30"), ("消息过滤", "31")]


async def main():
    pw = sys.argv[1] if len(sys.argv) > 1 else ""
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(PUB, exist_ok=True)
    made = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = await (await browser.new_context(viewport={"width": 1680, "height": 1050})).new_page()
        await page.goto(BASE + "/login.html", wait_until="domcontentloaded")
        await page.fill("#username", "admin")
        await page.fill("#password", pw)
        await page.click("#loginForm button[type=submit]")
        await page.wait_for_url("**/admin", timeout=25000)
        await page.wait_for_timeout(2500)
        print("LOGIN_OK")
        for name, tag in TARGETS:
            try:
                loc = page.locator("a:visible, li:visible, span:visible", has_text=name).first
                await loc.click(timeout=8000)
                await page.wait_for_timeout(2200)
                path = os.path.join(OUT, "%s_%s.png" % (tag, name))
                await page.screenshot(path=path)
                made.append(path)
                print("SHOT %s -> %d bytes ; 当前标题=%r" % (name, os.path.getsize(path),
                      (await page.evaluate("document.title"))))
            except Exception as e:  # noqa: BLE001
                print("FAIL %s: %s" % (name, str(e)[:110]))
        await browser.close()
    for p_ in made:
        try:
            shutil.copy(p_, os.path.join(PUB, os.path.basename(p_)))
        except Exception:  # noqa: BLE001
            pass
    print("MADE =", [os.path.basename(x) for x in made])
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
