"""扫描 reply_server.py：按路径前缀分组，判断哪些家族能整体套用 CRUD 工厂。

用途（方案 C2）：迁移一个家族要写一份 spec，而 spec 只覆盖
list/get/create/update/delete 五种标准形状。哪些家族**整组**都能套用，
哪些家族夹着自定义操作（toggle/batch/export/upload/stats...），先扫出来再决定，
避免手工逐条去数。

用法：python tools/family_scan.py [最小路由数]
"""
import ast
import io
import os
import re
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "reply_server.py")
METHODS = ("get", "post", "put", "patch", "delete")
CUSTOM_HINT = re.compile(r"/(toggle|batch|export|import|upload|download|stats|test|check|sync|preview|clear|reset|refresh|apply|start|stop|enable|disable|copy|move|reorder|verify|send)", re.I)


def main():
    min_routes = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    src = io.open(SERVER, encoding="utf-8", newline="").read()
    tree = ast.parse(src)
    families = defaultdict(list)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for d in node.decorator_list:
            if not (isinstance(d, ast.Call) and getattr(d.func, "attr", "") in METHODS):
                continue
            path = d.args[0].value if d.args and isinstance(d.args[0], ast.Constant) else ""
            segs = [s for s in path.strip("/").split("/") if s]
            key = "/" + (segs[0] if segs else "")
            has_item = len(segs) > 1 and not segs[1].startswith("{") and not CUSTOM_HINT.search(path)
            is_item = len(segs) == 2 and segs[1].startswith("{")
            op = None
            m = d.func.attr.upper()
            if is_item:
                op = {"GET": "get", "PUT": "update", "PATCH": "update", "DELETE": "delete"}.get(m)
            elif len(segs) == 1:
                op = {"GET": "list", "POST": "create"}.get(m)
            shape = "custom" if (op is None or CUSTOM_HINT.search(path)) else "std"
            families[key].append({"op": op, "shape": shape, "method": m, "path": path,
                                  "name": node.name, "lines": node.end_lineno - node.lineno + 1,
                                  "line": node.lineno})

    fit, partial = [], []
    for key, rows in families.items():
        if len(rows) < min_routes:
            continue
        customs = [r for r in rows if r["shape"] == "custom"]
        stds = [r for r in rows if r["shape"] == "std"]
        saved = sum(r["lines"] + 1 for r in stds)
        (fit if not customs else partial).append((key, len(rows), len(customs), saved, rows))

    print("=== 整组都能套用工厂的家族（%d 个）===" % len(fit))
    for key, n, c, saved, rows in sorted(fit, key=lambda x: -x[3]):
        print("  %-34s %d 条路由 / 可省 %4d 行   ops=%s"
              % (key, n, saved, sorted({r["op"] for r in rows if r["op"]})))
    print()
    print("=== 夹带自定义操作的家族（%d 个，只能部分迁移）===" % len(partial))
    for key, n, c, saved, rows in sorted(partial, key=lambda x: -x[3])[:14]:
        names = [r["path"].split("/", 2)[-1] for r in rows if r["shape"] == "custom"]
        print("  %-34s %d 条（%d 自定义）/ 可省 %4d 行   自定义: %s"
              % (key, n, c, saved, ", ".join(names[:4])))
    tot_std = sum(r[3] for r in fit) + sum(r[3] for r in partial)
    print()
    print("理论上可迁移路由合计约 %d 行（按每家族 spec 约 45 行估，15 个家族）" % tot_std)


if __name__ == "__main__":
    main()
