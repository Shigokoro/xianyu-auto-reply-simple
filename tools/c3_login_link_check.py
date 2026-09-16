# -*- coding: utf-8 -*-
"""C3 第五刀第 14 段（登录成功路径统一到 services/auth_session.py）的真实链路核查。

★ 安全边界：
  · **不**打任何失败分支 —— record_login_failure 会按 IP 累计，多打几次可能把管理员 IP
    自己送进封禁名单（check_ip_blocked 的阈值是给暴力破解准备的）。
  · **不**打邮箱/验证码两条路径（需要真实邮箱与验证码）。
  · 只用管理员凭据登录一次，然后**立刻 /logout** 把自己建的会话删掉 —— 不留多余会话。

本脚本要证的正是第 14 段的核心：三个成功块现在共用 services/auth_session.success_payload，
其产出的 SESSION_TOKENS 条目形状是**所有后续请求的契约**。所以：
  1. /login 的响应字段集合与文案必须与 LOGIN_SUCCESS_MESSAGE 一致；
  2. 拿到的 token 必须能被 /verify 消费，且回显的 user_id / username / is_admin
     与 /login 的响应、与 SESSION_TOKENS 的四个键一一对上（形状对不上这里就会分叉）；
  3. /logout 之后同一 token 必须失效（证明删的确实是刚建的那条）。

用法（容器内）：python3 /app/tools/c3_login_link_check.py <admin密码>
"""
import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8090"
PW = sys.argv[1] if len(sys.argv) > 1 else ""
# ★ 实际响应是 7 个键：成功路径的调用点只传 6 个，captcha_required 是 LoginResponse
#   模型自己带的默认字段（Pydantic 默认会把有默认值的字段一并序列化）—— 三个成功块都一样，
#   故它也是「三个入口形状一致」的一部分。
EXPECTED_LOGIN_KEYS = ["captcha_required", "is_admin", "message", "success",
                       "token", "user_id", "username"]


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
    got = json.loads(body) if st == 200 else {}
    print("POST /login -> %s keys=%s" % (st, sorted(got.keys())))
    tok = got.get("token")
    check("登录成功且字段集合与文案一致",
          st == 200 and got.get("success") is True and sorted(got.keys()) == EXPECTED_LOGIN_KEYS
          and got.get("message") == "登录成功",
          "message 必须逐字面等于 auth_session.LOGIN_SUCCESS_MESSAGE")
    if not tok:
        print("VERDICT=FAIL FAILS=%s" % (fails or ["没有拿到 token"]))
        return 1

    st, body = call("GET", "/verify", token=tok)
    verified = json.loads(body) if st == 200 else {}
    print("GET /verify -> %s %s" % (st, json.dumps(verified, ensure_ascii=False)))
    check("会话条目形状可被下游消费",
          st == 200 and verified.get("authenticated") is True
          and verified.get("user_id") == got.get("user_id")
          and verified.get("username") == got.get("username")
          and verified.get("is_admin") == got.get("is_admin"),
          "user_id/username/is_admin 三个键必须与 /login 响应一致（形状对不上这里就分叉）")

    st, body = call("POST", "/logout", token=tok)
    print("POST /logout -> %s %s" % (st, body[:80]))
    st2, body2 = call("GET", "/verify", token=tok)
    after = json.loads(body2) if st2 == 200 else {}
    check("登出后同一 token 失效", st2 == 200 and after.get("authenticated") is False,
          "证明删掉的就是刚建的那条会话")

    # ---- 第 16 段：两个验证码入口共用同一条 IP 取值链 ----
    st, body = call("GET", "/captcha/check-required")
    try:
        cr = json.loads(body)
    except Exception:
        cr = {}
    print("GET /captcha/check-required -> %s %s" % (st, body[:90]))
    check("验证码入口可用（IP 取值链未抛异常）",
          st == 200 and isinstance(cr.get("failure_count"), int) and isinstance(cr.get("threshold"), int),
          "三个入口共用 login_flow.client_ip —— 取值链一坏这里就 500")

    st, body = call("GET", "/api/login-captcha-enabled")
    try:
        ce = json.loads(body)
    except Exception:
        ce = {}
    print("GET /api/login-captcha-enabled -> %s %s" % (st, body[:90]))
    check("验证码开关接口可用且是布尔",
          st == 200 and isinstance(ce.get("enabled"), bool),
          "同一规则的另一处站点：没配过时必须是 True（安全默认）")

    print("SKIPPED 邮箱+密码 / 邮箱+验证码 两条成功路径（需要真实邮箱与验证码）")
    print("SKIPPED 全部失败分支（record_login_failure 按 IP 累计，会把自己送进封禁名单）")
    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
