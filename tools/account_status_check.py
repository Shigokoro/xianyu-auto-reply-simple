# -*- coding: utf-8 -*-
"""账号状态快速核查（容器内跑）。只读。"""
import json, sys, urllib.request, urllib.error
BASE = "http://127.0.0.1:8090"
PW = sys.argv[1] if len(sys.argv) > 1 else ""

def call(method, path, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    hdr = {"Content-Type": "application/json"} if data else {}
    if token: hdr["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=data, headers=hdr, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")
    except Exception as e:
        return -1, str(e)[:200]

st, body = call("POST", "/login", body={"username": "admin", "password": PW})
tok = json.loads(body).get("token") if st == 200 else None
print("LOGIN", st, "token=", bool(tok))
if not tok: sys.exit(2)

for path in ("/cookies", "/api/accounts"):
    st, body = call("GET", path, token=tok)
    print("GET", path, "->", st)
    if st == 200:
        try: rows = json.loads(body)
        except Exception: print("   (非 JSON)", body[:120]); continue
        print("   RAW:", body[:700].replace(chr(10), " ")) if len(body) < 900 else print("   RAW(head):", body[:500])
        if isinstance(rows, dict): rows = rows.get("cookies") or rows.get("data") or rows
        if not isinstance(rows, list): print("   ", str(rows)[:200]); continue
        for c in rows:
            if not isinstance(c, dict): continue
            cid = c.get("id") or c.get("cookie_id")
            print("   账号 id=%-28s nick=%-12s status=%-4s enabled=%-5s note=%s" % (
                str(cid)[:28], str(c.get("nickname") or c.get("unb") or "")[:12],
                c.get("cookie_status"), c.get("enabled"), str(c.get("status_note") or c.get("last_error") or "")[:40]))
        break

st, body = call("GET", "/api/accounts/status", token=tok)
print("GET /api/accounts/status ->", st, body[:160])
