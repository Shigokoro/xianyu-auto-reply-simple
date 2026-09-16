# -*- coding: utf-8 -*-
"""C3 第五刀第 5 段（历史补评价批处理）的真实链路核查。

★ 安全边界：这条路由的**成功路径会真的去闲鱼给买家写评价**，绝不能拿生产账号试。
  所以只走「空账号 -> 400 请选择账号」这条路径 —— 它恰好经过本次改动的
  normalize_account_ids（空列表不回退、去重后为空），是本段最直接的活证据。

用法（容器内）：python3 /app/tools/c3_rate_link_check.py <admin密码>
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

    cases = [
        ("空 account_ids", {"account_ids": [], "page_size": 100}),
        ("空 cookie_ids", {"cookie_ids": [], "account_ids": ["x"]}),
        ("只有空白 id", {"account_ids": ["   ", ""], "page_size": 100}),
    ]
    for name, payload in cases:
        st, body = call("POST", "/api/auto-comment/batch-rate", token=tok, body=payload)
        try:
            detail = (json.loads(body) or {}).get("detail")
        except Exception:
            detail = None
        # ★ 第 15 段补强：逐字面比对 —— 这句 detail 是内联字面量（受 error_details 门禁约束），
        #   而本次抽取只动了**循环内部**的记账，这条前置判据必须一字不变。
        ok = st == 400 and detail == "请选择账号"
        print("%s%-18s -> %s detail=%r" % ("OK " if ok else "!! ", name, st, detail))
        if not ok:
            fails.append("%s -> %s / %r" % (name, st, detail))

    st, body = call("GET", "/api/task-logs?task_type=rate", token=tok)
    print("旁证 GET /api/task-logs -> %s（不该因为这次失败调用产生记录）" % st)

    print("SKIPPED 账号级记账路径（auto_comment_off / no_template / no_cookie / no_pending /")
    print("        list_failure / account_done 六条）—— 需要真实账号且会访问闲鱼，由单测双跑覆盖。")
    print("SKIPPED 成功路径（会真的到闲鱼写评价，需真实账号且需用户许可）")
    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
