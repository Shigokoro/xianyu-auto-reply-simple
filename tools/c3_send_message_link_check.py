# -*- coding: utf-8 -*-
"""C3 第五刀第 6 段（对外发消息 API）的真实链路核查。

★ 安全边界：本脚本只走**校验阶梯**，不发送任何真实消息 ——
  · 空秘钥 / 错误秘钥：在查库之前就被拒；
  · 内置测试秘钥 zhinina_test_key：命中后**直接返回成功、不发送**（这正是它的用途）。
  参数校验分支需要有效秘钥才能到达，由单测覆盖（不在这里用真秘钥）。

用法（容器内）：python3 /app/tools/c3_send_message_link_check.py
"""
import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8090"


def call(path, payload):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")
    except Exception as e:
        return -1, str(e)[:200]


def main():
    fails = []
    base = {"cookie_id": "x", "chat_id": "x", "to_user_id": "x", "message": "x"}

    cases = [
        ("空秘钥",    dict(base, api_key=""),               False, "API秘钥不能为空"),
        ("测试秘钥",  dict(base, api_key="zhinina_test_key"), True, "接口验证成功"),
        ("错误秘钥",  dict(base, api_key="definitely-wrong"), False, "API秘钥验证失败"),
    ]
    for name, payload, want_success, want_msg in cases:
        st, body = call("/send-message", payload)
        try:
            got = json.loads(body)
        except Exception:
            got = {}
        ok = (st == 200 and got.get("success") is want_success
              and want_msg in str(got.get("message") or ""))
        print("%s%-10s -> %s success=%-5s message=%r" % (
            "OK " if ok else "!! ", name, st, got.get("success"), got.get("message")))
        if not ok:
            fails.append("%s -> %s / %s" % (name, st, body[:80]))

    print("SKIPPED 参数校验分支（需要有效秘钥才能到达；由 tests/test_services_send_message_preflight.py 覆盖）")
    print("SKIPPED 真实发送（需要有效秘钥 + 真实买家，且会真的发出去）")
    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
