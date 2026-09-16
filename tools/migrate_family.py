"""按"迁移计划"把若干条装饰器路由替换成工厂注册调用（方案 C2 的可复用步骤）。

为什么要工具化：后面还有十几个家族要走同一条路，手写脚本每次都要重新数行号，
而数错行号 = 静默删错代码。本工具用 AST 定位函数节点（不靠行号猜），并且：

  1) 每条待删路由都要核对「方法 + 路径」与计划一致，不一致就整体放弃；
  2) 删完 + 插入后必须 ast.parse 通过；
  3) 自动把新迁移的路由追加进 docs/api-generated-routes.json（AST 门禁据此放行，
     存在性由 runtime-check 证明）。

用法：python tools/migrate_family.py <plan.json>

plan.json 结构：
{
  "replace_at": "get_delivery_rules",          // 在哪条路由的位置插入注册代码
  "remove": [{"name": "...", "method": "GET", "path": "/delivery-rules"}, ...],
  "insert": ["# 注释", "try:", "    ...", ""],  // 插入的源码行（相对顶格）
  "generated": ["GET /delivery-rules", ...]     // 追加进白名单的路由
}
"""
import ast
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "reply_server.py")
GENERATED = os.path.join(ROOT, "docs", "contract", "api-generated-routes.json")
METHODS = ("get", "post", "put", "patch", "delete")


def route_of(func):
    for d in func.decorator_list:
        if isinstance(d, ast.Call) and getattr(d.func, "attr", "") in METHODS:
            path = d.args[0].value if d.args and isinstance(d.args[0], ast.Constant) else ""
            return d.func.attr.upper(), path
    return None, None


def main():
    plan_path = sys.argv[1]
    plan = json.load(io.open(plan_path, encoding="utf-8"))
    src = io.open(SERVER, encoding="utf-8", newline="").read()
    assert "\r\n" not in src, "CRLF"
    lines = src.split("\n")
    tree = ast.parse(src)

    by_name = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            by_name.setdefault(node.name, node)

    def start_of(node):
        """函数（含装饰器与紧邻注释）的起始行号，0-based。"""
        start = min([d.lineno for d in node.decorator_list] or [node.lineno])
        while start - 2 >= 0 and lines[start - 2].lstrip().startswith("#"):
            start -= 1
        return start - 1

    # ---- 1) 核对 ----
    edits = []
    for item in plan["remove"]:
        node = by_name.get(item["name"])
        assert node is not None, "找不到函数: " + item["name"]
        method, path = route_of(node)
        assert method == item["method"] and path == item["path"], \
            "路由不匹配: %s 实际 %s %s，计划 %s %s" % (item["name"], method, path,
                                                     item["method"], item["path"])
        edits.append([start_of(node), node.end_lineno, [], item["name"]])

    # ★ 插入点 = **最后一条**被删路由的位置，不是第一条。
    #   原因（真实踩过）：delivery-rules 家族里 /delivery-rules/stats 是保留的自定义路由，
    #   原本注册在 /delivery-rules/{rule_id} **之前**；若把工厂注册块插在第一条路由的位置，
    #   工厂的 {rule_id} 会先注册，FastAPI 按注册顺序匹配 -> /stats 被当成 rule_id -> 422。
    #   插在最后一条被删路由处，所有保留下来的兄弟路由仍然排在工厂之前。
    last_start = max(e[0] for e in edits)
    for e in edits:
        if e[0] == last_start:
            e[2] = list(plan["insert"])
            break

    # ---- 2) 从后往前替换 ----
    edits.sort(key=lambda e: e[0], reverse=True)
    removed = 0
    for start, end, repl, name in edits:
        removed += end - start
        lines[start:end] = repl
    out = "\n".join(lines)
    ast.parse(out)
    io.open(SERVER, "w", encoding="utf-8", newline="").write(out)

    # ---- 3) 更新白名单 ----
    gen = []
    if os.path.exists(GENERATED):
        gen = json.load(io.open(GENERATED, encoding="utf-8"))
    for key in plan.get("generated", []):
        if key not in gen:
            gen.append(key)
    io.open(GENERATED, "w", encoding="utf-8", newline="").write(
        json.dumps(sorted(gen), ensure_ascii=False, indent=1) + "\n")

    print("已迁移 %d 条路由（删除 %d 行）" % (len(plan["remove"]), removed))
    print("reply_server.py: %d -> %d 行" % (len(src.split(chr(10))), len(out.split(chr(10)))))
    print("白名单现有 %d 条" % len(gen))
    return 0


if __name__ == "__main__":
    sys.exit(main())
