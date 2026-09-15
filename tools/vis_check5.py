# -*- coding: utf-8 -*-
"""全站逐页实测（第 5 版）：按侧栏真实可见项遍历，每页记录
  ① 区块是否 active ② 页面触发的**全部后端请求与状态码** ③ console error ④ 截图。

为什么这样测：删除路由（P5）、抽纯函数（C3）、改常驻任务（C-13/C-15）之后，
最有力的回归证据是"像用户一样把每个页面点一遍，并记录每个页面实际打了哪些接口、返回什么"。
任何 404/500 都会当场暴露（例如误删了某个页面在用的路由）。

用法（容器内）：python3 /app/tools/vis_check5.py <admin密码> [只测这些menuId...]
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

INVENTORY_JS = """() => Array.from(document.querySelectorAll('#sidebar .sidebar-nav .nav-item')).map(el => {
    const a = el.querySelector('.nav-link');
    const r = a ? a.getBoundingClientRect() : null;
    return {menuId: el.getAttribute('data-menu-id'), text: a ? (a.innerText||'').trim() : null,
            visible: !!(a && a.offsetParent !== null && r && r.width > 0 && r.height > 0)};
})"""


def is_api(url):
    if "/static/" in url:
        return False
    return True


async def main():
    pw = sys.argv[1] if len(sys.argv) > 1 else ""
    only = set(sys.argv[2:])
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(PUB, exist_ok=True)
    shots, report = [], []
    con_errors = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = await browser.new_context(viewport={"width": 1680, "height": 1050})
        page = await ctx.new_page()
        page.on("console", lambda m: con_errors.append(m.text[:180]) if m.type == "error" else None)

        calls = []
        page.on("response", lambda r: calls.append((r.request.method, r.url, r.status))
                if is_api(r.url) else None)

        await page.goto(BASE + "/login.html", wait_until="domcontentloaded")
        await page.fill("#username", "admin")
        await page.fill("#password", pw)
        await page.click("#loginForm button[type=submit]")
        await page.wait_for_url("**/admin", timeout=30000)
        await page.wait_for_timeout(2500)
        print("LOGIN_OK")

        inv = await page.evaluate(INVENTORY_JS)
        targets = [i for i in inv if i["visible"] and i["menuId"]]
        if only:
            targets = [i for i in targets if i["menuId"] in only]
        print("WALK_TARGETS %s" % json.dumps([i["menuId"] for i in targets], ensure_ascii=False))

        for idx, item in enumerate(targets, 1):
            mid, name = item["menuId"], item["text"]
            calls.clear()
            con_errors.clear()
            sel = '#sidebar .nav-item[data-menu-id="%s"] a.nav-link' % mid
            try:
                await page.locator(sel).click(timeout=10000)
            except Exception as exc:  # noqa: BLE001
                report.append({"menuId": mid, "name": name, "error": str(exc)[:120]})
                continue
            # ★ 踩过的坑：2200ms 对懒加载页（如 risk-control-logs）会偶发取数未回，
            #   表现为 textLen/api 数骤降，看起来像回归其实是时序抖动（单独复跑即正常）。
            #   统一给 3000ms，降低误报。
            await page.wait_for_timeout(3000)
            state = await page.evaluate("""(sid) => {
                const s = document.getElementById(sid + '-section');
                if (!s) return {exists: false};
                return {exists: true, active: s.classList.contains('active'),
                        textLen: (s.innerText || '').length};
            }""", mid)
            api = {}
            for method, url, status in calls:
                path = url.split("8090", 1)[-1].split("?")[0]
                key = "%s %s" % (method, path)
                api.setdefault(key, []).append(status)
            bad = {k: v for k, v in api.items() if any(s >= 400 for s in v)}
            shot = os.path.join(OUT, "50_%02d_%s.png" % (idx, name))
            await page.screenshot(path=shot)
            shots.append(shot)
            report.append({"menuId": mid, "name": name, "section": state,
                           "apiCalls": {k: v for k, v in api.items()},
                           "badCalls": bad, "consoleErrors": list(con_errors),
                           "shot": os.path.basename(shot), "bytes": os.path.getsize(shot)})
            print("PAGE %-22s active=%s textLen=%-5s api=%-3d bad=%-2d consoleErr=%d" % (
                mid, state.get("active"), state.get("textLen"), len(api), len(bad), len(con_errors)))

        await browser.close()

    for src in shots:
        try:
            shutil.copy(src, os.path.join(PUB, os.path.basename(src)))
        except Exception:  # noqa: BLE001
            pass
    print("REPORT " + json.dumps(report, ensure_ascii=False))
    problems = [r for r in report if r.get("badCalls") or r.get("consoleErrors")
                or not (r.get("section") or {}).get("active")]
    print("PROBLEM_PAGES %s" % json.dumps([r["menuId"] for r in problems], ensure_ascii=False))
    print("VERDICT=%s" % ("PASS" if not problems else "CHECK"))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
