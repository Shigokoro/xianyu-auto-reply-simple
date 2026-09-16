# -*- coding: utf-8 -*-
"""C3 第五刀第 10 段（账号密码登录族）的真实链路核查。

★ 安全边界：只打三条**校验失败/查不到**分支，它们在创建登录会话、起后台任务、
  打开浏览器之前就返回：
    · POST /password-login {}                       -> 账号ID、登录账号和密码不能为空
    · GET  /password-login/check/<编造 session>      -> 会话不存在或已过期
    · POST /password-login/cancel/<编造 session>     -> 会话不存在或已过期
  绝不进入会真的去登录闲鱼的路径（那需要 refresh_mode/账密，且会起 Playwright）。

用法（容器内）：python3 /app/tools/c3_password_login_link_check.py <admin密码>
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

    # ---- 1. POST /password-login 空体：三个必填都缺 ----
    st, body = call("POST", "/password-login", token=tok, body={})
    got = json.loads(body) if st == 200 else {}
    print("POST /password-login {} -> %s %s" % (st, json.dumps(got, ensure_ascii=False)))
    check("缺账号/账密",
          st == 200 and got == {"success": False, "message": "账号ID、登录账号和密码不能为空"},
          "逐字面比对七个信封之一")

    # ---- 2. GET /password-login/check/<编造> ----
    sid = "TEST-NOPE-" + uuid.uuid4().hex[:12]
    st, body = call("GET", "/password-login/check/" + sid, token=tok)
    got = json.loads(body) if st == 200 else {}
    print("GET /password-login/check/%s -> %s %s" % (sid, st, json.dumps(got, ensure_ascii=False)))
    check("check 未知会话",
          st == 200 and got == {"status": "not_found", "message": "会话不存在或已过期"},
          "逐字面比对（五分支里的 not_found）")

    # ---- 3. POST /password-login/cancel/<编造> ----
    st, body = call("POST", "/password-login/cancel/" + sid, token=tok)
    got = json.loads(body) if st == 200 else {}
    print("POST /password-login/cancel/%s -> %s %s" % (sid, st, json.dumps(got, ensure_ascii=False)))
    check("cancel 未知会话",
          st == 200 and got == {"success": False, "status": "not_found",
                                "message": "会话不存在或已过期"},
          "逐字面比对（五分支里的 not_found）")

    print("SKIPPED 真实登录路径（会起 Playwright 并访问闲鱼，绝不触发）")
    print("SKIPPED 五分支状态映射的其余四支（需要真实会话，由单测双跑对拍覆盖）")
    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
