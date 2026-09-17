# -*- coding: utf-8 -*-
"""B-2 验证：品牌图标是否真的换掉了（HTTP 哈希 + 登录页/侧栏识图）。

判据三条：
  ① GET /static/favicon.png 的字节 md5 ≠ 上游原图（4f48a564…）；
  ② 登录页与侧栏的 <img> 都能加载（naturalWidth > 0），不是 404 破图；
  ③ 截图留证。

用法（容器内）：python3 /app/tools/vis_check_brand.py <admin密码>
"""
import asyncio
import hashlib
import json
import os
import shutil
import sys
import urllib.request

from playwright.async_api import async_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from brand_icon_meta import BRAND_ICON_MD5, UPSTREAM_AVATAR_MD5  # noqa: E402

BASE = "http://127.0.0.1:8090"
OUT = "/app/_vis"
PUB = "/app/static/uploads/_vis"
UPSTREAM_MD5 = UPSTREAM_AVATAR_MD5
PW = sys.argv[1] if len(sys.argv) > 1 else ""


async def main():
    fails = []
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(PUB, exist_ok=True)
    made = []

    # ① HTTP 层：服务端真的在发新图
    with urllib.request.urlopen(BASE + "/static/favicon.png", timeout=20) as r:
        blob = r.read()
        status = r.status
    got = hashlib.md5(blob).hexdigest()
    print("GET /static/favicon.png -> %s  bytes=%d  md5=%s" % (status, len(blob), got))
    print("上游原图 md5 = %s" % UPSTREAM_MD5)
    if status != 200:
        fails.append("favicon 非 200")
    if got == UPSTREAM_MD5:
        fails.append("仍是上游作者头像")
    elif got != BRAND_ICON_MD5:
        fails.append("favicon md5=%s，与 brand_icon_meta.BRAND_ICON_MD5 不一致" % got)
    else:
        print("OK  是登记的品牌图标，且不是上游作者头像")

    # ② 页面层：两处 <img> 都要能加载
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = await (await browser.new_context(viewport={"width": 1680, "height": 1050})).new_page()

        await page.goto(BASE + "/login.html", wait_until="domcontentloaded")
        await page.wait_for_timeout(1500)
        login_img = await page.evaluate(
            "() => {const i = document.querySelector('img[alt=Logo]');"
            " return i ? {src: i.getAttribute('src'), w: i.naturalWidth} : null;}")
        print("登录页 Logo = %s" % login_img)
        if not login_img or not login_img.get("w"):
            fails.append("登录页 Logo 未加载")
        shot = os.path.join(OUT, "b2_login.png")
        await page.screenshot(path=shot)
        made.append(shot)

        await page.fill("#username", "admin")
        await page.fill("#password", PW)
        await page.click("#loginForm button[type=submit]")
        await page.wait_for_url("**/admin", timeout=30000)
        await page.wait_for_timeout(2000)
        side_img = await page.evaluate(
            "() => {const i = document.querySelector('.sidebar-brand img');"
            " return i ? {src: i.getAttribute('src'), w: i.naturalWidth} : null;}")
        print("侧栏 Logo = %s" % side_img)
        if not side_img or not side_img.get("w"):
            fails.append("侧栏 Logo 未加载")
        shot2 = os.path.join(OUT, "b2_sidebar.png")
        await page.screenshot(path=shot2, clip={"x": 0, "y": 0, "width": 420, "height": 120})
        made.append(shot2)
        await browser.close()

    for src in made:
        try:
            shutil.copy(src, os.path.join(PUB, os.path.basename(src)))
        except Exception:
            pass
    print("MADE %s" % json.dumps([os.path.basename(x) for x in made]))
    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
