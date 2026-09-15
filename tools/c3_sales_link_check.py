# -*- coding: utf-8 -*-
"""C3 第五刀第 2 段（销售额）的真实链路验收：两个端点逐条打印状态与响应形状。

为什么必须做：过滤+聚合搬进 services/sales_stats.py 后，源码里再也看不到
{"date","amount"} 这些响应键（AST 门禁对这两条路由会报"响应键丢失"，已按既有机制
在 docs/api-delegated-keys.json 逐键放行）—— 所以只有真实链路能钉住响应形状。

用法（容器内）：python3 /app/tools/c3_sales_link_check.py <admin密码>
"""
import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8090"
PW = sys.argv[1] if len(sys.argv) > 1 else ""


def call(method, path, token=None):
    hdr = {"Authorization": "Bearer " + token} if token else {}
    req = urllib.request.Request(BASE + path, headers=hdr, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")
    except Exception as e:
        return -1, str(e)[:200]


def main():
    fails = []
    st, body = call("POST", "/login")
    import urllib.request as ur
    data = json.dumps({"username": "admin", "password": PW}).encode()
    req = ur.Request(BASE + "/login", data=data, headers={"Content-Type": "application/json"})
    with ur.urlopen(req, timeout=25) as r:
        body = r.read().decode()
        st = r.status
    tok = json.loads(body).get("token") if st == 200 else None
    print("LOGIN %s token=%s" % (st, "yes" if tok else "no"))
    if not tok:
        return 2

    for path in ("/api/sales", "/api/sales?start_date=2026-09-01&end_date=2026-09-30",
                 "/api/sales/summary"):
        st, body = call("GET", path, tok)
        try:
            parsed = json.loads(body)
            data = parsed.get("data")
            keys = sorted(data.keys()) if isinstance(data, dict) else type(data).__name__
        except Exception:
            parsed, keys = {}, "?"
        flag = "OK " if st == 200 and parsed.get("success") else "!! "
        print("%s%-46s -> %s success=%s data_keys=%s" % (
            flag, path, st, parsed.get("success"), keys))
        if st != 200 or not parsed.get("success"):
            fails.append(path)
        if path == "/api/sales":
            sales = (data or {}).get("sales")
            if not isinstance(sales, list):
                fails.append("sales 不是列表")
            elif sales:
                print("     首条 sales 条目键 = %s" % sorted(sales[0].keys()))
                if sorted(sales[0].keys()) != ["amount", "date"]:
                    fails.append("sales 条目键不是 {date,amount}")
        if path == "/api/sales/summary":
            want = {"today_sales", "week_sales", "month_sales", "update_time"}
            missing = want - set(data or {})
            if missing:
                fails.append("summary 缺键 %s" % sorted(missing))
        if "start_date" in path:
            print("     带日期过滤: count=%s total=%s" % ((data or {}).get("count"), (data or {}).get("total")))

    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
