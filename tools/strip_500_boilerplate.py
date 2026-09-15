"""统一异常处理：剥掉路由里"try 包全身 + except 抛 500"的样板（方案 C1）。

    旧：                          新：
        try:                          <body 原样>
            <body>                    （整体上移一层）
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

为什么等价：api/errors.py 注册了全局未捕获异常处理器，返回
{"detail": str(e)} + 500 —— 与手写的那行逐字节一致；而 except HTTPException: raise
本来就是"原样抛出去"。**任何非 500 的 except 分支都保留**。

★ 自校验（这个工具第一版把函数体缩进打到第 0 列，而 ast.parse 依然通过：
  def 只剩 docstring、逻辑变成模块级语句 —— 静默损坏。所以现在写入之前必须满足）
  三条：
    1) 每个被改动的路由函数，把 Try 外壳"展开"之后的语句类型序列，变换前后完全一致；
    2) 每个路由函数变换后仍有非 docstring 语句；
    3) 全文 ast.parse 通过。

用法：
    python tools/strip_500_boilerplate.py report
    python tools/strip_500_boilerplate.py apply
"""
import ast
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "reply_server.py")
METHODS = ("get", "post", "put", "patch", "delete")


def _is_docstring_expr(node):
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)


def is_reraise_http(handler):
    if handler.type is None or not isinstance(handler.type, ast.Name):
        return False
    if handler.type.id != "HTTPException":
        return False
    body = [n for n in handler.body if not _is_docstring_expr(n)]
    return len(body) == 1 and isinstance(body[0], ast.Raise) and body[0].exc is None


def is_generic_500(handler):
    if handler.type is not None:
        if not (isinstance(handler.type, ast.Name) and handler.type.id == "Exception"):
            return False
    body = [n for n in handler.body if not _is_docstring_expr(n)]
    if len(body) != 1 or not isinstance(body[0], ast.Raise):
        return False
    call = body[0].exc
    if not (isinstance(call, ast.Call) and getattr(call.func, "id", "") == "HTTPException"):
        return False
    codes = [k.value.value for k in call.keywords
             if k.arg == "status_code" and isinstance(k.value, ast.Constant)]
    return codes == [500]


def route_nodes(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                isinstance(d, ast.Call) and getattr(d.func, "attr", "") in METHODS
                for d in node.decorator_list):
            yield node


def safe_try(node):
    if not isinstance(node, ast.Try) or node.orelse or node.finalbody or not node.handlers:
        return False
    return all(is_reraise_http(h) or is_generic_500(h) for h in node.handlers)


def collect(func):
    found = [n for n in ast.walk(func) if safe_try(n)]
    found.sort(key=lambda n: (n.lineno, -n.end_lineno))
    picked = []
    for n in found:
        if any(p.lineno <= n.lineno and n.end_lineno <= p.end_lineno for p in picked):
            continue
        picked.append(n)
    return picked


def flattened_types(stmts):
    """把安全的 Try 外壳展开后的语句类型序列（用于变换前后比对）。"""
    out = []
    for s in stmts:
        if safe_try(s):
            out.extend(flattened_types(s.body))
        else:
            out.append(type(s).__name__)
    return out


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "report"
    src = io.open(SERVER, encoding="utf-8", newline="").read()
    lines = src.split("\n")
    def key_of(f):
        """用「方法 + 路径」做身份：减行会让行号漂移，行号不能当 key。"""
        for d in f.decorator_list:
            if isinstance(d, ast.Call) and getattr(d.func, "attr", "") in METHODS:
                path = d.args[0].value if d.args and isinstance(d.args[0], ast.Constant) else "?"
                return "%s %s" % (d.func.attr.upper(), path)
        return f.name

    before = {key_of(f): flattened_types(f.body) for f in route_nodes(ast.parse(src))}

    jobs = []
    for func in route_nodes(ast.parse(src)):
        for t in collect(func):
            jobs.append((func.name, t))
    saved = sum((t.end_lineno - t.lineno + 1) - (t.body[-1].end_lineno - t.body[0].lineno + 1)
                for _, t in jobs)
    print("路由总数 %d；可剥离的 try 块 %d 个（覆盖 %d 条路由）；预计减行 %d"
          % (len(before), len(jobs), len({n for n, _ in jobs}), saved))
    if mode != "apply":
        return 0

    jobs.sort(key=lambda x: x[1].lineno, reverse=True)
    for name, t in jobs:
        start = t.lineno - 1
        end = t.end_lineno
        try_indent = len(lines[start]) - len(lines[start].lstrip())
        body_indent = try_indent + 4
        body = lines[t.body[0].lineno - 1:t.body[-1].end_lineno]
        new_body = []
        for l in body:
            if not l.strip():
                new_body.append(l)
                continue
            if not l.startswith(" " * body_indent):
                raise AssertionError("%s: 第 %d 行缩进不符合预期（去掉 try 外壳只需上移 4 格）"
                                     % (name, t.lineno))
            new_body.append(l[4:])          # ★ 只上移一层（第一版错写成 l[body_indent:]）
        lines[start:end] = new_body

    out = "\n".join(lines)
    after_tree = ast.parse(out)

    # ---- 自校验 1：展开 try 后的语句类型序列必须逐条一致 ----
    after = {key_of(f): flattened_types(f.body) for f in route_nodes(after_tree)}
    if set(after) != set(before):
        raise AssertionError("路由集合变化: 少了 %s" % sorted(set(before) - set(after)))
    for name, seq in before.items():
        if after[name] != seq:
            raise AssertionError("%s: 语句序列变化 %s -> %s" % (name, seq, after[name]))
    # ---- 自校验 2：不能只剩 docstring ----
    for f in route_nodes(after_tree):
        real = [s for s in f.body if not _is_docstring_expr(s)]
        if not real:
            raise AssertionError("%s: 函数体被清空了（第一版就是这样静默损坏的）" % f.name)

    io.open(SERVER, "w", encoding="utf-8", newline="").write(out)
    print("已写回；行数 %d -> %d；自校验通过（%d 条路由语句序列一致）"
          % (len(src.split("\n")), len(out.split("\n")), len(before)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
