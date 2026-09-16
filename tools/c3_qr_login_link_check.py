# -*- coding: utf-8 -*-
"""C3 第五刀第 8 段（扫码登录流程）的真实链路核查。

★ 安全边界：**只**打两条校验失败分支，它们在构造 XianyuLive / 调用闲鱼平台之前就返回：
    · POST /qr-login/refresh-cookies  {}                      -> 缺少扫码登录cookie
    · POST /qr-login/refresh-cookies  {qr_cookies: '...'}     -> 缺少cookie_id
  绝不进入会真的去平台上取 cookie 的成功路径。

  GET /qr-login/check/{session_id} 只用一个**编造的 session_id**：
  它只会走「清理过期记录 -> 抢锁 -> get_session_status(未知会话)」，
  不会命中 status == 'success' 分支（那才会起后台抓 cookie 的任务）。

用法（容器内）：python3 /app/tools/c3_qr_login_link_check.py <admin密码>
"""
import json
import sys
import urllib.error
import urllib.request
import uuid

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

    def check(name, cond, detail):
        print("%s%s  %s" % ("OK   " if cond else "!!   ", name, detail))
        if not cond:
            fails.append("%s: %s" % (name, detail))

    st, body = call("POST", "/login", body={"username": "admin", "password": PW})
    tok = json.loads(body).get("token") if st == 200 else None
    print("LOGIN %s token=%s" % (st, "yes" if tok else "no"))
    if not tok:
        return 2

    # ---- 分支 1：缺少扫码登录cookie ----
    st, body = call("POST", "/qr-login/refresh-cookies", token=tok, body={})
    try:
        got = json.loads(body)
    except Exception:
        got = {}
    print("POST /qr-login/refresh-cookies {} -> %s %s" % (st, json.dumps(got, ensure_ascii=False)))
    check("refresh-cookies 缺 qr_cookies",
          st == 200 and got == {"success": False, "message": "缺少扫码登录cookie"},
          "逐字面比对六个信封之一")

    # ---- 分支 2：缺少cookie_id ----
    st, body = call("POST", "/qr-login/refresh-cookies", token=tok,
                    body={"qr_cookies": "unb=TEST-NOPE; cookie2=TEST-NOPE"})
    try:
        got = json.loads(body)
    except Exception:
        got = {}
    print("POST /qr-login/refresh-cookies {qr_cookies} -> %s %s" % (st, json.dumps(got, ensure_ascii=False)))
    check("refresh-cookies 缺 cookie_id",
          st == 200 and got == {"success": False, "message": "缺少cookie_id"},
          "逐字面比对")

    # ---- 分支 3：未知 session 的状态查询（不会起后台任务）----
    sid = "TEST-NOPE-" + uuid.uuid4().hex[:12]
    st, body = call("GET", "/qr-login/check/" + sid, token=tok)
    try:
        got = json.loads(body)
    except Exception:
        got = {}
    print("GET /qr-login/check/%s -> %s %s" % (sid, st, json.dumps(got, ensure_ascii=False)))
    check("check/未知 session 不落进 success 分支",
          st == 200 and isinstance(got, dict) and got.get("status") != "success",
          "status=%r（success 才会起后台抓 cookie 任务）" % (got.get("status"),))

    print("SKIPPED 真实抓 cookie 路径（会构造 XianyuLive 并访问闲鱼平台，绝不触发）")
    print("SKIPPED 已处理记录映射（需要后台任务真的跑完，由单测双跑对拍覆盖）")
    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
