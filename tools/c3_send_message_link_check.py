# -*- coding: utf-8 -*-
"""对外发消息 API 的真实链路核查（C3 第五刀第 6 段建立，第 12 段扩充）。

第 6 段建立时覆盖三支秘钥阶梯；第 12 段把「结果文案」也收口到 services 后，
本脚本仍原样打这三支 —— 它们同时是第 6 段（秘钥文案）与第 12 段（发出去之后的文案）
两批常量的线上证据。

★ 安全边界：三条都**不会真的发出消息** ——
    · 空体                 -> 在秘钥判定就返回（API秘钥不能为空）
    · 错误秘钥             -> verify_api_key 查库返回 False（API秘钥验证失败），只读
    · 内置测试秘钥         -> 命中后门，当场返回成功，**不查库也不发消息**
  绝不带真实秘钥 + 完整参数（那会真的往买家发消息）。

★ 内置测试秘钥这一支顺带证明「后门仍在且行为未变」—— 它是散落在路由里的字面量，
  第 6 段抽取时被显式化并钉住了。

用法（容器内）：python3 /app/tools/c3_send_message_link_check.py
"""
import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8090"
URL = BASE + "/send-message"


def post(body):
    data = json.dumps(body).encode()
    req = urllib.request.Request(URL, data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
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

    st, body = post({"api_key": "", "cookie_id": "TEST-NOPE", "chat_id": "TEST-NOPE",
                     "to_user_id": "TEST-NOPE", "message": "TEST-NOPE"})
    got = json.loads(body) if st == 200 else {}
    print("POST /send-message (空秘钥) -> %s %s" % (st, json.dumps(got, ensure_ascii=False)))
    check("空秘钥", st == 200 and got.get("success") is False
          and got.get("message") == "API秘钥不能为空", "逐字面比对")

    st, body = post({"api_key": "TEST-NOPE-KEY", "cookie_id": "TEST-NOPE", "chat_id": "TEST-NOPE",
                     "to_user_id": "TEST-NOPE", "message": "TEST-NOPE"})
    got = json.loads(body) if st == 200 else {}
    print("POST /send-message (错误秘钥) -> %s %s" % (st, json.dumps(got, ensure_ascii=False)))
    check("错误秘钥", st == 200 and got.get("success") is False
          and got.get("message") == "API秘钥验证失败", "逐字面比对（只查库，不发消息）")

    st, body = post({"api_key": "zhinina_test_key", "cookie_id": "TEST-NOPE", "chat_id": "TEST-NOPE",
                     "to_user_id": "TEST-NOPE", "message": "TEST-NOPE"})
    got = json.loads(body) if st == 200 else {}
    print("POST /send-message (内置测试秘钥) -> %s %s" % (st, json.dumps(got, ensure_ascii=False)))
    check("内置测试秘钥后门", st == 200 and got.get("success") is True
          and got.get("message") == "接口验证成功", "后门命中即返回，不查库不发消息")

    print("SKIPPED 真实秘钥 + 完整参数（会真的给买家发消息，绝不触发）")
    print("SKIPPED 必填参数顺序（后门在参数判定之前短路，需真实秘钥才能到达 —— 由单测双跑覆盖）")
    print("SKIPPED 实例不存在 / WebSocket 状态异常 / 未就绪 三分支（需真实秘钥 + 未连接的账号）")
    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
