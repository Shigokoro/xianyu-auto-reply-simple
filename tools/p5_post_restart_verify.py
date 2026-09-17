# -*- coding: utf-8 -*-
"""P5 删除后复核：容器内直连 Web 端口，验证失效路由 404 / 关键路由仍 200。

用法（容器内）：python3 /app/tools/p5_post_restart_verify.py <admin密码>
"""
import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8090"
PW = sys.argv[1] if len(sys.argv) > 1 else ""
# ★ 期望路由数**不写死**，直接取运行时契约基线条数（单一真源）。
#   2026-09-17 订正：原版硬编码 214，而实际早已是 206 —— 那是条恒 FAIL 的死守卫，
#   会把真实回归淹没在假故障里。判据应该是「运行时 == 基线」，不是某个写死的数字。
RUNTIME_BASELINE = "/app/docs/contract/api-contract-runtime.json"


def expected_route_count():
    with open(RUNTIME_BASELINE, encoding="utf-8") as fh:
        return len(json.load(fh))

# 已删路由（期望 404）
GONE = [("GET", "/ai-reply-settings"), ("POST", "/items/search")]
# 仍在用路由（期望 200）
KEEP = ["/health", "/items", "/api/message-filters",
        "/api/blacklist/personal", "/api/chat/accounts", "/system-settings", "/cookies"]
# 与已删路由同族的参数版，必须仍然活着（证明删的是"集合版"而不是整个族）
FAMILY = ["/ai-reply-settings/%E8%A8%80%E6%83%85%E8%AF%97%E5%BF%83", "/items/search_multiple"]


def call(method, path, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    hdr = {"Content-Type": "application/json"} if data else {}
    if token:
        hdr["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=data, headers=hdr, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.read(200).decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.read(200).decode("utf-8", "ignore")
    except Exception as e:  # noqa: BLE001
        return -1, str(e)[:150]


def route_table_check():
    """权威判据：直接读 FastAPI 上的运行时路由表（不经 HTTP）。"""
    import os
    import sys as _s
    for p in ("/app", os.getcwd()):
        if p not in _s.path:
            _s.path.insert(0, p)
    import reply_server
    # 与 tools/api_contract.py runtime_routes() 同口径：排除 /docs /redoc /openapi.json
    skip = ("/docs", "/redoc", "/openapi.json")
    keys = set()
    for r in reply_server.app.routes:
        path = getattr(r, "path", None)
        if not path or path.startswith(skip):
            continue
        for m in (getattr(r, "methods", None) or set()):
            if m not in ("HEAD", "OPTIONS"):
                keys.add("%s %s" % (m, path))
    gone = [g[0] + " " + g[1] for g in GONE]
    present = [g for g in gone if g in keys]
    print("ROUTE TABLE: total=%d ; 已删路由仍存在=%s" % (len(keys), present))
    return len(keys), present


def main():
    fails = []
    total, present = route_table_check()
    if present:
        fails.append("routes still registered: %s" % present)
    exp = expected_route_count()
    if total != exp:
        fails.append("route table size=%d (expect %d = 运行时基线)" % (total, exp))
    st, _ = call("GET", "/health")
    print("HEALTH %s" % st)
    if st != 200:
        fails.append("health=%s" % st)

    st, body = call("POST", "/login", body={"username": "admin", "password": PW})
    tok = None
    if st == 200:
        try:
            tok = json.loads(body).get("token")
        except Exception:
            tok = None
    print("LOGIN %s token=%s" % (st, "yes" if tok else "no"))
    if st != 200 or not tok:
        fails.append("login=%s" % st)

    for p in KEEP:
        st, _ = call("GET", p, token=tok)
        flag = "OK " if st == 200 else "!! "
        print("  %s%-34s %s" % (flag, p, st))
        if st != 200:
            fails.append("%s=%s" % (p, st))

    print("--- 已删路由（期望：既不是 200，也不在路由表里） ---")
    for m, p in GONE:
        st, b = call(m, p, token=tok, body={} if m == "POST" else None)
        # 405 是"路径被同前缀的参数路由吃掉"（POST /items/search 命中 GET /items/{cid} 的形状），
        # 说明该 POST 处理器确实没了；404 表示路径也不存在。两者都算删除成功，只要不是 200。
        flag = "OK " if st in (404, 405) else "!! "
        note = " (路径被 /items/{cid} 吃掉)" if (m, p) == ("POST", "/items/search") and st == 405 else ""
        print("  %s%-6s %-28s %s%s  %s" % (flag, m, p, st, note, b[:60].replace("\n", " ")))
        if st not in (404, 405):
            fails.append("GONE %s %s -> %s" % (m, p, st))

    print("--- 同族参数版（期望非 404；证明只删了集合版） ---")
    for p in FAMILY[:1]:
        st, _ = call("GET", p, token=tok)
        print("  %-6s %-52s %s" % ("GET", p, st))
        if st == 404:
            fails.append("FAMILY %s -> 404" % p)
    # 空 body -> FastAPI 422（证明路由存在但参数校验失败）；不触发真实闲鱼搜索
    st, _ = call("POST", "/items/search_multiple", token=tok, body={})
    print("  %-6s %-52s %s (期望 422：路由在、参数缺)" % ("POST", "/items/search_multiple", st))
    if st == 404:
        fails.append("FAMILY /items/search_multiple -> 404")

    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
