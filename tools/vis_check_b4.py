# -*- coding: utf-8 -*-
"""B-4 验证：自动发货规则里「商品ID」是否显示成商品名。

做法（真实链路，不做假的 DOM 注入）：
  ① 登录；② GET /items 取一个**真实商品**（阳性对照：必须有 item_id 且有标题）；
  ③ 建一条 TEST- 前缀的发货规则，keyword 用该商品的 item_id（正是「选择商品」填出来的形态）；
  ④ 打开自动发货页，读规则行第一个单元格的文本，断言同时含**商品名**与**商品ID**；
  ⑤ 无论成败都删掉这条 TEST- 规则（finally），并打印残留扫描结果。

用法（容器内）：python3 /app/tools/vis_check_b4.py <admin密码>
"""
import asyncio
import json
import os
import shutil
import sys
import urllib.error
import urllib.request

from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8090"
OUT = "/app/_vis"
PUB = "/app/static/uploads/_vis"
PW = sys.argv[1] if len(sys.argv) > 1 else ""


def call(method, path, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    hdr = {"Content-Type": "application/json"} if data else {}
    if token:
        hdr["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=data, headers=hdr, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")
    except Exception as e:
        return -1, str(e)[:200]


async def main():
    fails = []
    st, body = call("POST", "/login", body={"username": "admin", "password": PW})
    tok = json.loads(body).get("token") if st == 200 else None
    print("LOGIN %s token=%s" % (st, "yes" if tok else "no"))
    if not tok:
        return 2

    # ---- 阳性对照：必须有一个既有 id 又有标题的真实商品 ----
    st, body = call("GET", "/items", token=tok)
    data = json.loads(body) if st == 200 else {}
    items = data.get("items") if isinstance(data, dict) else data
    target = None
    for it in (items or []):
        iid = str(it.get("item_id") or it.get("itemId") or "").strip()
        title = str(it.get("item_title") or it.get("title") or "").strip()
        if iid and title:
            target = (iid, title)
            break
    print("阳性对照：拿到带标题的真实商品 = %s" % (target,))
    if not target:
        print("VERDICT=FAIL FAILS=[没有可用于对照的真实商品]")
        return 1
    item_id, item_title = target

    st, body = call("GET", "/cards", token=tok)
    cards = json.loads(body) if st == 200 else []
    card_id = None
    for c in (cards or []):
        if c.get("enabled"):
            card_id = c.get("id")
            break
    print("用卡券 = %s（%s 张卡券）" % (card_id, len(cards or [])))
    if card_id is None:
        print("VERDICT=FAIL FAILS=[没有启用中的卡券，无法建规则]")
        return 1

    rule_id = None
    try:
        st, body = call("POST", "/delivery-rules", token=tok, body={
            "keyword": item_id,
            "card_id": card_id,
            "delivery_count": 1,
            "enabled": True,
            "description": "TEST-B4 商品名显示验证",
        })
        print("建 TEST- 规则 -> %s %s" % (st, body[:90]))
        if st != 200:
            print("VERDICT=FAIL FAILS=[建规则失败]")
            return 1
        rule_id = json.loads(body).get("id")

        os.makedirs(OUT, exist_ok=True)
        os.makedirs(PUB, exist_ok=True)
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True,
                                              args=["--no-sandbox", "--disable-dev-shm-usage"])
            page = await (await browser.new_context(
                viewport={"width": 1680, "height": 1050})).new_page()
            errors = []
            page.on("console", lambda m: errors.append(m.text[:150]) if m.type == "error" else None)
            await page.goto(BASE + "/login.html", wait_until="domcontentloaded")
            await page.fill("#username", "admin")
            await page.fill("#password", PW)
            await page.click("#loginForm button[type=submit]")
            await page.wait_for_url("**/admin", timeout=30000)
            await page.wait_for_timeout(2000)
            await page.evaluate("() => showSection('auto-delivery')")
            await page.wait_for_timeout(3500)

            cell = await page.evaluate(
                "() => {const rows = document.querySelectorAll('#deliveryRulesTableBody tr');"
                " for (const r of rows) {const t = r.cells[0] ? r.cells[0].innerText.trim() : '';"
                "  if (t.includes(" + json.dumps(item_id) + ")) return t;} return null;}")
            shot = os.path.join(OUT, "b4_delivery_rules.png")
            await page.screenshot(path=shot)
            await browser.close()
        print("规则行首单元格文本 = %r" % cell)
        print("期望包含商品名 = %r" % item_title)
        ok_name = bool(cell) and item_title[:12] in (cell or "")
        ok_id = bool(cell) and item_id in (cell or "")
        print("%s含商品名   %s" % ("OK " if ok_name else "!! ", item_title[:40]))
        print("%s含商品ID   %s" % ("OK " if ok_id else "!! ", item_id))
        if not ok_name:
            fails.append("规则行没有显示商品名")
        if not ok_id:
            fails.append("规则行没有保留商品ID（排查时看不到）")
        print("CONSOLE_ERRORS %s" % json.dumps(errors[:5], ensure_ascii=False))
    finally:
        if rule_id is not None:
            st, body = call("DELETE", "/delivery-rules/%s" % rule_id, token=tok)
            print("清理 TEST- 规则 -> %s %s" % (st, body[:60]))
        st, body = call("GET", "/delivery-rules", token=tok)
        left = [c for c in (json.loads(body) if st == 200 else [])
                if "TEST-B4" in str(c.get("description") or "")]
        print("残留 TEST-B4 规则 = %s" % left)
        if left:
            fails.append("残留未清")

    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
