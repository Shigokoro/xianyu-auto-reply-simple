# -*- coding: utf-8 -*-
"""C2 第 3 个家族（/cards）的真实链路验收：逐条打印 HTTP 状态与原始响应体。

为什么必须做：工厂把 5 条路由压成一份 spec 后，**源码里再也看不到响应键与错误码**，
AST 门禁对这些路由直接跳过（它们在 docs/api-generated-routes.json 白名单里）。
所以只有真实链路 + tests/test_api_family_specs.py 两道能钉住行为。

用法（容器内）：python3 /app/tools/c2_cards_link_check.py <admin密码>
测试数据一律 TEST- 前缀，脚本自己负责删除。
"""
import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8090"
PW = sys.argv[1] if len(sys.argv) > 1 else ""
NAME = "TEST-C2-CARD"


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


def show(tag, method, path, body=None, token=None):
    st, b = call(method, path, token=token, body=body)
    print("%-26s %-6s %-22s -> %s  %s" % (tag, method, path, st, b[:150].replace("\n", " ")))
    return st, b


def main():
    fails = []
    st, body = call("POST", "/login", body={"username": "admin", "password": PW})
    tok = json.loads(body).get("token") if st == 200 else None
    print("LOGIN %s token=%s" % (st, "yes" if tok else "no"))
    if not tok:
        return 2

    st, b = show("create", "POST", "/cards",
                 {"name": NAME, "type": "text", "text_content": "TEST-C2-content"}, tok)
    if st != 200:
        fails.append("create=%s" % st)
    card_id = json.loads(b).get("id") if st == 200 else None
    print("  创建响应键 = %s（期望 id+message）" % sorted(json.loads(b).keys()) if st == 200 else "")

    st, b = show("list", "GET", "/cards", None, tok)
    if st != 200 or (card_id is not None and str(card_id) not in b):
        fails.append("list=%s/未命中" % st)

    if card_id is not None:
        st, _ = show("get", "GET", "/cards/%s" % card_id, None, tok)
        if st != 200:
            fails.append("get=%s" % st)
        st, b = show("update", "PUT", "/cards/%s" % card_id,
                     {"name": NAME + "-U", "type": "text", "text_content": "TEST-C2-u"}, tok)
        if st != 200 or "message" not in b:
            fails.append("update=%s" % st)

    st, b = show("multi-spec 400", "POST", "/cards", {"name": NAME + "-MS", "is_multi_spec": True}, tok)
    if st != 400 or "多规格卡券必须提供规格名称和规格值" not in b:
        fails.append("multi_spec_400=%s %s" % (st, b[:60]))

    st, b = show("missing 404", "GET", "/cards/99999999", None, tok)
    if st != 404 or "卡券不存在" not in b:
        fails.append("missing404=%s" % st)

    if card_id is not None:
        st, b = show("delete", "DELETE", "/cards/%s" % card_id, None, tok)
        if st != 200 or "message" not in b:
            fails.append("delete=%s" % st)
        st, _ = show("deleted 404", "GET", "/cards/%s" % card_id, None, tok)
        if st != 404:
            fails.append("after_delete=%s" % st)

    st, b = show("image 路由仍在", "GET", "/cards/99999999", None, tok)
    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
