# -*- coding: utf-8 -*-
"""C3 第五刀第 7 段（刷新订单状态）的真实链路核查。

★ 安全边界：只用一个**不存在的订单号**，命中「订单不存在」这条信封 ——
  它在查 cookie 归属与调用闲鱼平台之前就返回，不会触发任何平台请求、不改任何数据。

用法（容器内）：python3 /app/tools/c3_order_refresh_link_check.py <admin密码>
"""
import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8090"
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


def main():
    fails = []
    st, body = call("POST", "/login", body={"username": "admin", "password": PW})
    tok = json.loads(body).get("token") if st == 200 else None
    print("LOGIN %s token=%s" % (st, "yes" if tok else "no"))
    if not tok:
        return 2

    st, body = call("POST", "/api/orders/TEST-NOPE-REFRESH/refresh", token=tok)
    try:
        got = json.loads(body)
    except Exception:
        got = {}
    print("POST /api/orders/TEST-NOPE-REFRESH/refresh -> %s %s" % (st, json.dumps(got, ensure_ascii=False)))
    ok = (st == 200 and got.get("success") is False and got.get("updated") is False
          and got.get("message") == "订单不存在")
    print("%s信封形状与文案符合（success/updated/message 三键齐全且文案逐字面）" % ("OK " if ok else "!! "))
    if not ok:
        fails.append("not_found 信封不符: %s" % body[:120])

    print("SKIPPED 状态变化分支（需要真实订单 + 平台调用，由单测的双跑对拍覆盖）")
    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
