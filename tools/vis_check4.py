# -*- coding: utf-8 -*-
"""三页逐功能识图（第四版）：先盘点侧栏真实可见项，再按 data-menu-id 精确进入。

为什么这一版能成（前三次失败的原因）：
  侧栏文本 "商品发布" / "消息过滤" 在 DOM 里有**两份** ——
    · #sidebar .nav-item[data-menu-id=...] a.nav-link span   ← 真正的侧栏入口
    · #menuManagementList .menu-sort-item .menu-name          ← 系统设置里的"菜单排序"项
  用 text= 盲点会命中隐藏的那一份然后超时。本版：
    ① 先 dump 全部 #sidebar .nav-item 的 (data-menu-id / 文本 / 是否可见 / 坐标) 作为证据；
    ② 点 data-menu-id 精确选择器（就是用户点的那一个 <a class="nav-link">）；
    ③ 万一该菜单被"菜单管理"关掉了可见性，才退回调用页面自身入口 showSection(id)，
       并把 usedFallback=true 记进证据。

用法（容器内）：python3 /app/tools/vis_check4.py <admin密码> [页面id ...]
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

PAGES = [
    ("message-filters", "消息过滤", "31"),
    ("online-im", "在线客服", "03"),
]

# 每页的 DOM 断言（存在即通过）
# ★ 2026-09-17：删掉 "item-publish": ["#publishSkuEnabled"] —— 该页已随 item-publish 下线，
#   这个 key 也不在 PAGES 里，是永远不会被求值的死配置。
CHECKS = {
    "message-filters": ["#messageFilterPagination"],
    "online-im": [],
}
# 去第三方介入后，这些字样不得再出现在页面可见文本里
FORBIDDEN = ["QQ通知", "亦凡", "yifan", "API接口", "price.78shuk.top", "116.196.116.76"]

INVENTORY_JS = """() => Array.from(document.querySelectorAll('#sidebar .sidebar-nav .nav-item')).map(el => {
    const a = el.querySelector('.nav-link');
    const r = a ? a.getBoundingClientRect() : null;
    return {
        menuId: el.getAttribute('data-menu-id'),
        text: a ? (a.innerText || '').trim() : null,
        visible: !!(a && a.offsetParent !== null && r && r.width > 0 && r.height > 0),
        display: a ? getComputedStyle(a).display : null,
        rect: r ? [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)] : null
    };
})"""

DUP_JS = """(name) => Array.from(document.querySelectorAll('*')).filter(el =>
    el.children.length === 0 && (el.textContent || '').trim() === name
).map(el => ({
    tag: el.tagName, cls: el.className || '', id: el.id || '',
    closest: el.closest('[data-menu-id]') ? el.closest('[data-menu-id]').getAttribute('data-menu-id') : null,
    inSidebar: !!el.closest('#sidebar'),
    visible: !!(el.offsetParent !== null)
}))"""


async def main():
    pw = sys.argv[1] if len(sys.argv) > 1 else ""
    wanted = set(sys.argv[2:]) or {p[0] for p in PAGES}
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(PUB, exist_ok=True)
    made = []
    report = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = await browser.new_context(viewport={"width": 1680, "height": 1050})
        page = await ctx.new_page()
        errors, failed = [], []
        page.on("console", lambda m: errors.append(m.text[:200]) if m.type == "error" else None)
        page.on("requestfailed", lambda r: failed.append((r.url[:160], r.failure)))

        await page.goto(BASE + "/login.html", wait_until="domcontentloaded")
        await page.fill("#username", "admin")
        await page.fill("#password", pw)
        await page.click("#loginForm button[type=submit]")
        await page.wait_for_url("**/admin", timeout=30000)
        await page.wait_for_timeout(2500)
        print("LOGIN_OK url=%s" % page.url)

        inv = await page.evaluate(INVENTORY_JS)
        print("SIDEBAR_INVENTORY " + json.dumps(inv, ensure_ascii=False))
        visible_ids = [i["menuId"] for i in inv if i["visible"]]
        print("VISIBLE_MENU_IDS %s" % json.dumps(visible_ids, ensure_ascii=False))

        for mid, name, tag in PAGES:
            if mid not in wanted:
                continue
            dup = await page.evaluate(DUP_JS, name)
            sel = '#sidebar .nav-item[data-menu-id="%s"] a.nav-link' % mid
            loc = page.locator(sel)
            entry_visible = await loc.is_visible()
            used_fallback = False
            try:
                if entry_visible:
                    await loc.click(timeout=10000)
                else:
                    await page.evaluate("showSection('%s')" % mid)
                    used_fallback = True
            except Exception as exc:  # noqa: BLE001
                print("CLICK_FAIL %s: %s" % (mid, str(exc)[:120]))
                await page.evaluate("showSection('%s')" % mid)
                used_fallback = True

            await page.wait_for_timeout(3000)
            got = await page.evaluate("""(sid) => {
                const s = document.getElementById(sid + '-section');
                if (!s) return {exists: false};
                const cs = getComputedStyle(s);
                return {exists: true, active: s.classList.contains('active'),
                        display: cs.display, textLen: (s.innerText || '').length};
            }""", mid)

            checks = {}
            for c in CHECKS.get(mid, []):
                checks[c] = await page.locator(c).count() > 0

            body_text = await page.evaluate("() => document.body.innerText")
            forbidden = {w: (w in body_text) for w in FORBIDDEN if w in body_text}

            path = os.path.join(OUT, "%s_%s.png" % (tag, name))
            await page.screenshot(path=path)
            made.append(path)
            report.append({"menuId": mid, "name": name, "entryVisible": entry_visible,
                           "usedFallback": used_fallback, "section": got, "checks": checks,
                           "duplicateTextNodes": dup, "forbiddenHits": forbidden,
                           "shot": os.path.basename(path), "bytes": os.path.getsize(path)})

        await browser.close()

    for src in made:
        try:
            shutil.copy(src, os.path.join(PUB, os.path.basename(src)))
        except Exception as exc:  # noqa: BLE001
            print("PUBLISH_FAIL %s: %s" % (src, exc))

    print("REPORT " + json.dumps(report, ensure_ascii=False))
    print("CONSOLE_ERRORS %s" % json.dumps(errors[:10], ensure_ascii=False))
    print("FAILED_REQUESTS %s" % json.dumps(failed[:10], ensure_ascii=False))
    print("MADE %s" % json.dumps([os.path.basename(x) for x in made], ensure_ascii=False))
    bad = [r for r in report if not r["section"].get("active") or r["forbiddenHits"]]
    print("VERDICT=%s" % ("PASS" if not bad else "FAIL"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
