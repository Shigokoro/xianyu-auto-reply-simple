# -*- coding: utf-8 -*-
"""账号运行时状态核查（只读）：把「掉线」还原成可数的事实。

数据来自 GET /cookies/{cid}/runtime-status（reply_server._build_live_runtime_status），
里面的重连指标由 conn/session.py 的 SessionMetrics.note_reconnect 在**真实重连发生时**累加 ——
所以它是运行时事实，不是配置或推断。
"""
import json, sys, urllib.parse, urllib.request, urllib.error

BASE = "http://127.0.0.1:8090"
PW = sys.argv[1] if len(sys.argv) > 1 else ""
CID = sys.argv[2] if len(sys.argv) > 2 else "言情诗心"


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

path = "/cookies/%s/runtime-status" % urllib.parse.quote(CID)
st, body = call("GET", path, token=tok)
print("GET", path, "->", st)
if st != 200:
    print(body[:400]); sys.exit(1)
data = json.loads(body)
rt = data.get("runtime_status") or data
print()
print("=== 全部字段（原样）===")
for k in sorted(rt.keys()) if isinstance(rt, dict) else []:
    v = rt[k]
    s = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
    print("  %-42s %s" % (k, s[:110]))
