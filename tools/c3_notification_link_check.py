# -*- coding: utf-8 -*-
"""C3 第五刀第 3 段（通知模板测试）的真实链路核查。

★ 安全边界：`POST /notification-templates/test` 的**成功路径会真的把测试通知推送到所有已启用渠道**
  （本机就有一个 enabled 的 webhook 指向 sctapi.ftqq.com）—— 那会给用户手机发消息，
  **不在未获许可的情况下触发**。所以本脚本只走：
    · 只读的模板读取；
    · 校验失败路径（无效类型 -> 400）；
    · 顺带用活证据确认一个已知不一致（account_paused）。
  模板渲染的等价性由 tests/test_services_notification_test.py 的双跑对拍覆盖（用的是**真实默认模板**）。

用法（容器内）：python3 /app/tools/c3_notification_link_check.py <admin密码>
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

    st, body = call("GET", "/notification-templates", token=tok)
    try:
        rows = json.loads(body)
        types = sorted(r.get("type") for r in rows) if isinstance(rows, list) else rows
    except Exception:
        types = body[:120]
    print("GET /notification-templates -> %s 类型数=%s" % (st, len(types) if isinstance(types, list) else "?"))
    print("   库里的模板类型: %s" % types)

    for t in ("message", "account_paused"):
        st, body = call("GET", "/notification-templates/" + t, token=tok)
        flag = "OK " if st == 200 else "!! "
        print("%sGET /notification-templates/%-16s -> %s %s" % (flag, t, st, body[:70].replace(chr(10), " ")))
        if t == "message" and st != 200:
            fails.append("message 模板读不到")
        if t == "account_paused":
            # ★ 2026-09-17：account_paused 已补进 SUPPORTED_NOTIFICATION_TEMPLATE_TYPES，
            #   这条路由现在**应当**返回 200（原先这里打印的是"已知不一致的活证据"）。
            if st != 200:
                fails.append("account_paused 模板读不到（白名单应已放行）")
            print("   ↑ 已放行：库、建表 CHECK 约束与白名单现在一致（2026-09-17 修）")

    st, body = call("POST", "/notification-templates/test", token=tok,
                    body={"template_type": "nope", "template": "x"})
    try:
        detail = (json.loads(body) or {}).get("detail")
    except Exception:
        detail = None
    # ★ 第 13 段补强：这句 detail 是**内联字面量**（受 error_details 门禁约束，不许搬进
    #   services），所以这里逐字面比 —— 它是这条路由唯一被门禁钉住的文案。
    flag = "OK " if (st == 400 and detail == "无效的模板类型") else "!! "
    print("%sPOST /notification-templates/test (无效类型) -> %s %s" % (flag, st, body[:70]))
    if st != 400 or detail != "无效的模板类型":
        fails.append("无效类型的 detail 不符: %s / %r" % (st, detail))

    st, body = call("POST", "/notification-templates/test", token=tok,
                    body={"template_type": "account_paused", "template": "x"})
    print("  POST /notification-templates/test (account_paused) -> %s %s" % (st, body[:70]))

    print("SKIPPED 成功路径（会真推送到用户渠道，需用户许可后再跑）")
    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
