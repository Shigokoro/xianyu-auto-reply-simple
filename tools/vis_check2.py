# -*- coding: utf-8 -*-
"""补齐两页视觉检查：商品发布（在"商品管理"内）与 消息过滤（在"系统设置"内）。

用法：python3 /app/tools/vis_check2.py <admin密码>
产物：/app/_vis/*.png（并自动复制到 static/uploads/_vis/ 以便 HTTP 取回）
"""
import asyncio
import os
import shutil
import sys

from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8090"
OUT = "/app/_vis"
PUB = "/app/static/uploads/_vis"


async def shot(page, name, tag):
    path = os.path.join(OUT, "%s_%s.png" % (tag, name))
    await page.screenshot(path=path)
    print("SHOT %s -> %d bytes" % (path, os.path.getsize(path)))
    return path


async def click_first(page, text, timeout=6000):
    try:
        await page.locator("text=%s" % text).first.click(timeout=timeout)
        await page.wait_for_timeout(1800)
        return True
    except Exception as e:  # noqa: BLE001
        print("   click(%s) 失败: %s" % (text, str(e)[:80]))
        return False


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
        navs = await page.eval_on_selector_all("nav a, .nav-link, .sidebar a", "els => els.map(e => e.innerText.trim()).filter(Boolean)")
        print("侧栏项 =", navs[:24])

        # 商品发布：商品管理 → 发布表单
        if await click_first(page, "商品管理"):
            made.append(await shot(page, "商品管理", "10"))
            for t in ("商品发布", "发布商品", "新建商品"):
                if await click_first(page, t, 4000):
                    made.append(await shot(page, "商品发布", "11"))
                    break
        # 消息过滤：系统设置 → 消息过滤
        if await click_first(page, "系统设置"):
            made.append(await shot(page, "系统设置", "20"))
            if await click_first(page, "消息过滤", 5000):
                made.append(await shot(page, "消息过滤", "21"))
            else:
                tabs = await page.evaluate("Array.from(document.querySelectorAll('button,.nav-link,.tab,[onclick]')).map(e=>e.innerText.trim()).filter(t=>t&&t.length<12)")
                print("系统设置里的可点文案(片段) =", tabs[:30])
        await browser.close()
    for p_ in made:
        try:
            shutil.copy(p_, os.path.join(PUB, os.path.basename(p_)))
        except Exception as e:  # noqa: BLE001
            print("copy 失败", e)
    print("PUBLISHED_DIR =", PUB)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
