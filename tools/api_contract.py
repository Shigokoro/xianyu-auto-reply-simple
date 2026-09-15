"""冻结回 reply_server.py 的 API 契约基线（方案 C 的门禁工具）。

方案 C 的前提是「一条能力都不删」：213 条被前端调用的路由必须
路径 / 方法 / 鉴权要求 / 请求体字段 / 响应结构逐条兼容。
所以在动第一行代码之前，先把现状**机器可读地**冻结下来，
之后每批重写完都跑一次 diff —— 任何一条路由消失或变形都必须让门禁变红。

用法：
    python tools/api_contract.py snapshot       # 写 docs/api-contract-baseline.json
    python tools/api_contract.py check          # 与基线比对（CI/收尾用）
    python tools/api_contract.py diff           # 打印差异明细
"""
import ast
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "reply_server.py")
BASELINE = os.path.join(ROOT, "docs", "api-contract-baseline.json")

METHODS = ("get", "post", "put", "patch", "delete")

# 复用剥离工具的判定，保证「什么算通用 500 样板」只有一处定义
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from strip_500_boilerplate import safe_try as _safe_try
except Exception:                                     # pragma: no cover
    _safe_try = None


def _generic500_wrapped(func) -> bool:
    """该路由是否带「try 包全身 + except 抛 500」样板。

    ★ 方案 C1 之后这类样板会被剥掉，于是 raises 里的 '500' 会消失 ——
      但那不是能力丢失：500 现在由 api/errors.py 的全局处理器提供，
      响应体逐字节相同。所以比对时对这类路由**豁免 500**，其余错误码照旧严格。
    """
    if _safe_try is None:
        return False
    return any(isinstance(n, ast.Try) and _safe_try(n) for n in ast.walk(func))


def _route_of(func):
    for d in func.decorator_list:
        if isinstance(d, ast.Call) and getattr(d.func, "attr", "") in METHODS:
            path = d.args[0].value if d.args and isinstance(d.args[0], ast.Constant) else ""
            kwargs = {k.arg: k.value for k in d.keywords if k.arg}
            response_model = ""
            if "response_model" in kwargs and isinstance(kwargs["response_model"], ast.Name):
                response_model = kwargs["response_model"].id
            return d.func.attr.upper(), path, response_model
    return None


def _request_model(func):
    """取第一个注解为 BaseModel 子类名的参数（请求体模型）。"""
    args = list(func.args.args) + list(func.args.kwonlyargs)
    for a in args:
        if isinstance(a.annotation, ast.Name) and a.annotation.id.endswith("Request"):
            return a.annotation.id
    return ""


def _has_auth(func):
    for a in list(func.args.args) + list(func.args.kwonlyargs):
        if isinstance(a.annotation, ast.Name) and a.annotation.id in ("Dict", "dict"):
            return True
        if a.arg in ("current_user", "admin_user", "user"):
            return True
    for node in ast.walk(func):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Depends":
            src = ast.unparse(node) if hasattr(ast, "unparse") else ""
            if "user" in src:
                return True
    return False


def _response_keys(func):
    """启发式取响应顶层键：dict 字面量的字符串键 + JSONResponse 的 content 变量名。"""
    keys = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Dict):
            for k in node.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    keys.add(k.value)
    return sorted(keys)


def _raises(func):
    codes = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "HTTPException":
            for k in node.keywords:
                if k.arg == "status_code" and isinstance(k.value, ast.Constant):
                    codes.add(str(k.value.value))
    return sorted(codes)


def snapshot(path: str = None):
    src = io.open(path or SERVER, encoding="utf-8", newline="").read()
    tree = ast.parse(src)
    out = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        r = _route_of(node)
        if not r:
            continue
        method, path, response_model = r
        key = "%s %s" % (method, path)
        out[key] = {
            "handler": node.name,
            "line": node.lineno,
            "body_lines": node.end_lineno - node.lineno + 1,
            "auth": _has_auth(node),
            "request_model": _request_model(node),
            "response_model": response_model,
            "response_keys": _response_keys(node),
            "raises": _raises(node),
            "generic500_wrapped": _generic500_wrapped(node),
        }
    return out


def load_baseline():
    if not os.path.exists(BASELINE):
        return {}
    return json.load(io.open(BASELINE, encoding="utf-8"))


def diff(cur, base):
    problems = []
    for key, b in sorted(base.items()):
        c = cur.get(key)
        if not c:
            problems.append("路由消失: " + key)
            continue
        if c["auth"] != b["auth"]:
            problems.append("鉴权要求变化: %s (%s -> %s)" % (key, b["auth"], c["auth"]))
        if c["request_model"] != b["request_model"]:
            problems.append("请求模型变化: %s (%s -> %s)" % (key, b["request_model"], c["request_model"]))
        if c["response_model"] != b["response_model"]:
            problems.append("响应模型变化: %s (%s -> %s)" % (key, b["response_model"], c["response_model"]))
        lost = set(b["response_keys"]) - set(c["response_keys"])
        if lost:
            problems.append("响应键丢失: %s (少了 %s)" % (key, sorted(lost)))
        expected_codes = set(b["raises"])
        if b.get("generic500_wrapped"):
            # 通用 500 样板被剥离是**预期**的：500 由全局处理器提供，响应体不变
            expected_codes.discard("500")
        lost_codes = expected_codes - set(c["raises"])
        if lost_codes:
            problems.append("错误码丢失: %s (少了 %s)" % (key, sorted(lost_codes)))
    return problems


RUNTIME_BASELINE = os.path.join(ROOT, "docs", "api-contract-runtime.json")
_SKIP_PREFIX = ("/docs", "/redoc", "/openapi.json")


def runtime_routes():
    """★ 运行时路由表：直接读 FastAPI 上真正注册的路由。

    为什么必须有这一路：方案 C2 之后部分路由由工厂（api/crud.py）在运行时注册，
    AST 里根本没有 @app. 装饰器 —— 只靠源码扫描会把这些路由误判成"消失"。
    运行时路由表是 HTTP 面上的**权威事实**，容器内执行（需要 fastapi）。
    """
    # 按路径执行脚本时 sys.path[0] 是 tools/，项目根不在里面 —— 显式补上
    for p in (ROOT, os.getcwd()):
        if p not in sys.path:
            sys.path.insert(0, p)
    import reply_server                                    # noqa: F401
    app = reply_server.app
    out = {}
    for r in app.routes:
        path = getattr(r, "path", None)
        methods = getattr(r, "methods", None) or set()
        if not path or not methods or path.startswith(_SKIP_PREFIX):
            continue
        for m in sorted(methods):
            if m in ("HEAD", "OPTIONS"):
                continue
            out["%s %s" % (m, path)] = {"name": getattr(r, "name", "")}
    return out


def runtime_main(mode):
    cur = runtime_routes()
    if mode == "runtime-snapshot":
        io.open(RUNTIME_BASELINE, "w", encoding="utf-8", newline="").write(
            json.dumps(cur, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
        print("已写入运行时基线: %s（%d 条）" % (RUNTIME_BASELINE, len(cur)))
        return 0
    if not os.path.exists(RUNTIME_BASELINE):
        print("没有运行时基线，先跑 runtime-snapshot")
        return 2
    base = json.load(io.open(RUNTIME_BASELINE, encoding="utf-8"))
    missing = sorted(set(base) - set(cur))
    added = sorted(set(cur) - set(base))
    print("运行时基线 %d 条 / 当前 %d 条" % (len(base), len(cur)))
    if missing:
        print("路由消失 %d 条:" % len(missing))
        for k in missing[:40]:
            print("  - " + k)
    if added:
        print("新增路由 %d 条（不算违规，但要人工确认）:" % len(added))
        for k in added[:20]:
            print("  + " + k)
    return 1 if missing else 0


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    if mode in ("runtime-snapshot", "runtime-check"):
        return runtime_main(mode)
    cur = snapshot()
    if mode == "snapshot":
        src_path = sys.argv[2] if len(sys.argv) > 2 else None
        base = snapshot(src_path) if src_path else cur
        io.open(BASELINE, "w", encoding="utf-8", newline="").write(
            json.dumps(base, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
        print("已写入基线: %s（来源 %s）" % (BASELINE, src_path or SERVER))
        print("路由数: %d" % len(base))
        return 0
    base = load_baseline()
    if not base:
        print("没有基线，先跑 snapshot")
        return 2
    problems = diff(cur, base)
    print("基线 %d 条 / 当前 %d 条" % (len(base), len(cur)))
    if problems:
        print("契约违规 %d 条:" % len(problems))
        for p in problems[:60]:
            print("  - " + p)
        return 1
    print("契约一致 ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())
