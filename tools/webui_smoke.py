# -*- coding: utf-8 -*-
"""WebUI 三页真实链路冒烟（只读）：登录 + 商品发布/消息过滤/在线客服 的核心读接口。

用法（容器内）：
    python3 /app/tools/webui_smoke.py <密码候选1> [密码候选2]
只做 GET/POST 登录，不写任何业务数据（除登录会话）。
"""
import json
import sys
import urllib.error
import urllib.request
import http.cookiejar

BASE = "http://127.0.0.1:8090"
PAGES = [
    ("商品发布", ["/items", "/product-materials"]),
    ("消息过滤", ["/api/message-filters", "/api/blacklist/personal"]),
    ("在线客服", ["/api/chat/accounts", "/api/chat/sessions?cookie_id=%E8%A8%80%E6%83%85%E8%AF%97%E5%BF%83"]),
    ("（旁证）", ["/cards", "/delivery-rules", "/default-replies", "/api/orders"]),
]


def make_opener():
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def post(op, path, payload):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with op.open(req, timeout=20) as r:
            return r.status, r.read(300).decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.read(300).decode("utf-8", "ignore")


def get(op, path, token=None):
    headers = {"Authorization": "Bearer " + token} if token else {}
    try:
        with op.open(urllib.request.Request(BASE + path, headers=headers), timeout=20) as r:
            return r.status, r.read(260).decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.read(260).decode("utf-8", "ignore")


def main():
    pws = sys.argv[1:] or []
    if not pws:
        print("need password args")
        return 2
    op = make_opener()
    ok_pw = None
    tok = None
    for pw in pws:
        st, body = post(op, "/login", {"username": "admin", "password": pw})
        print("login(%s...) -> %s %s" % (pw[:3] + "***", st, body[:100].replace("\n", " ")))
        if st == 200 and '"success":true' in body.replace(" ", ""):
            ok_pw = pw
            try:
                tok = json.loads(body).get("token")
            except Exception:
                tok = None
            if not tok:
                st2, b2 = post(op, "/login", {"username": "admin", "password": pw})
                _ = st2
                try:
                    tok = json.loads(b2).get("token")
                except Exception:
                    tok = None
            print("TOKEN=%s" % (("len=%d" % len(tok)) if tok else "NONE"))
            break
    if not ok_pw:
        print("LOGIN_FAILED")
        return 1
    print("LOGIN_OK (password 候选 #%d)" % (pws.index(ok_pw) + 1))
    bad = 0
    for page, paths in PAGES:
        print("--- %s ---" % page)
        for p in paths:
            st, body = get(op, p, tok)
            flag = "OK" if st == 200 else "!!"
            if st != 200:
                bad += 1
            print("  %s %-38s %s %s" % (flag, p, st, body[:80].replace("\n", " ")))
    print("NON_200_COUNT=%d" % bad)
    return 0


if __name__ == "__main__":
    sys.exit(main())
