# -*- coding: utf-8 -*-
"""SC3（Server酱³）真机推送验收工具 —— 第 ⑤ 项的可复现入口。

为什么要单独一个工具：
  SC3 的"成功"**不能**用 HTTP 200 判定 —— 接口在鉴权失败时同样回 200，只有 body 里的
  code 才是业务结论（见 utils/notification_dispatcher.py::interpret_serverchan3_response）。
  所以本工具把 **HTTP 层**与**业务层**分开打印，并原样回显服务端响应。

另外：旧版 Turbo 的 SendKey 以 SCT 开头、走 sctapi.ftqq.com，与 SC3 **不兼容**
（dispatcher 里刻意不做兼容）。本工具会先做前缀体检，不合格直接拒绝，不浪费一次真机调用。

用法（容器内）：
    python3 tools/sc3_push_check.py precheck <admin密码>
    python3 tools/sc3_push_check.py push <sctp开头的SendKey> [uid] [标题] [内容]

★ 输出里对 SendKey 做脱敏（只留首 4 / 末 2 位与长度），避免密钥进日志。
"""
import asyncio
import json
import os
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8090"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def mask(secret):
    s = str(secret or "")
    if len(s) <= 8:
        return "***(len=%d)" % len(s)
    return "%s...%s(len=%d)" % (s[:4], s[-2:], len(s))


def api(method, path, token=None, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    hdr = {"Content-Type": "application/json"} if data else {}
    if token:
        hdr["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=data, headers=hdr, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")
    except Exception as e:  # noqa: BLE001
        return -1, str(e)[:200]


def login(pw):
    st, body = api("POST", "/login", body={"username": "admin", "password": pw})
    if st != 200:
        print("LOGIN_FAIL %s %s" % (st, body[:120]))
        return None
    try:
        return json.loads(body).get("token")
    except Exception:
        return None


def precheck(pw):
    tok = login(pw)
    if not tok:
        return 2
    print("=== 账号启用态（cookie_status）===")
    st, body = api("GET", "/cookies", token=tok)
    print("GET /cookies -> %s" % st)
    try:
        data = json.loads(body)
        if isinstance(data, dict):
            for key in ("data", "cookies", "items", "list"):
                if isinstance(data.get(key), list):
                    data = data[key]
                    break
        if isinstance(data, dict):
            data = [{"id": k, "cookie_status": v} for k, v in data.items()]
        for item in (data or []):
            if isinstance(item, dict):
                print("  id=%s status=%s enabled=%s paused=%s" % (
                    item.get("id") or item.get("cookie_id"),
                    item.get("status") if item.get("status") is not None else item.get("cookie_status"),
                    item.get("enabled"), item.get("paused")))
            else:
                print("  %r" % (item,))
    except Exception as exc:  # noqa: BLE001
        print("  (解析失败 %r) %s" % (exc, body[:300]))

    print("=== 通知渠道（类型 + 配置键名，值脱敏）===")
    st, body = api("GET", "/notification-channels", token=tok)
    print("GET /notification-channels -> %s" % st)
    try:
        for ch in json.loads(body):
            if not isinstance(ch, dict):
                continue
            cfg = ch.get("config")
            try:
                cfg = json.loads(cfg) if isinstance(cfg, str) else (cfg or {})
            except Exception:
                cfg = {}
            safe = {}
            for k, v in cfg.items():
                if any(t in k.lower() for t in ("key", "token", "secret", "pass")):
                    safe[k] = mask(v)
                elif k.lower() == "url":
                    safe[k] = str(v)[:60]
                else:
                    safe[k] = v
            print("  id=%s type=%s enabled=%s config=%s" % (
                ch.get("id"), ch.get("type"), ch.get("enabled"),
                json.dumps(safe, ensure_ascii=False)))
    except Exception as exc:  # noqa: BLE001
        print("  (解析失败 %r) %s" % (exc, body[:300]))

    print("=== SC3 前置体检 ===")
    from utils import notification_dispatcher as nd
    print("  SC3_HOST_SUFFIX=%s SC3_SENDKEY_PREFIX=%s" % (nd.SC3_HOST_SUFFIX, nd.SC3_SENDKEY_PREFIX))
    for bad in ("SCT110534TA-ESLjLKSM07jhYRUO3yedbJE1",):
        got = nd.build_serverchan3_request({"sendkey": bad, "uid": "1"}, "x")
        print("  旧版 Turbo key 会被拒绝: ok=%s error=%s" % (got["ok"], got.get("error")))
    print("  说明：旧版 Turbo（SCT + sctapi.ftqq.com）与 SC3 不兼容，需要 sctp 开头的 SendKey")
    return 0


async def real_push(sendkey, uid, title, content):
    from utils import notification_dispatcher as nd
    cfg = {"sendkey": sendkey}
    if uid:
        cfg["uid"] = uid
    req = nd.build_serverchan3_request(cfg, content, title=title)
    print("SC3_REQUEST ok=%s url=%s" % (req["ok"], req.get("url", "").replace(sendkey, mask(sendkey))))
    if not req["ok"]:
        print("SC3_ABORT %s" % req.get("error"))
        return 2
    import httpx
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(req["url"], json=req["payload"])
    body = resp.text or ""
    verdict = nd.interpret_serverchan3_response(resp.status_code, body)
    print("SC3_HTTP status=%s" % resp.status_code)
    print("SC3_RAW_BODY %s" % body[:600])
    print("SC3_BUSINESS_VERDICT %s" % json.dumps(verdict, ensure_ascii=False))
    print("SC3_RESULT %s" % ("PASS" if verdict.get("ok") else "FAIL"))
    return 0 if verdict.get("ok") else 1


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    mode = sys.argv[1]
    if mode == "precheck":
        return precheck(sys.argv[2])
    if mode == "push":
        sendkey = sys.argv[2]
        uid = sys.argv[3] if len(sys.argv) > 3 else ""
        title = sys.argv[4] if len(sys.argv) > 4 else "闲鱼助手 SC3 验收"
        content = sys.argv[5] if len(sys.argv) > 5 else "这是一条 TEST- 前缀的 SC3 验收消息"
        print("SENDKEY %s uid=%s" % (mask(sendkey), uid or "(从 SendKey 推导)"))
        return asyncio.run(real_push(sendkey, uid, title, content))
    print("unknown mode: " + mode)
    return 2


if __name__ == "__main__":
    sys.exit(main())
