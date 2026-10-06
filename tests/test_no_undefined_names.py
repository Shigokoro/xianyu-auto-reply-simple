# -*- coding: utf-8 -*-
"""未定义名守卫（2026-10-06 新增）。

动机：20:15 扫码链路报出 `NameError: name 'browser_args' is not defined`，而 918 例门禁全绿 ——
因为异常落在宽 except 内被吃掉，**整体门禁照不到这类缺陷**（见交接文档 §16）。

本用例用纯 AST 扫描主要模块：函数里**被读取、却在该函数内从未被绑定、也不是模块全局/内建**的名字，
即为 NameError 高危点。零依赖、无副作用。
"""
import ast
import builtins
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGETS = [
    'XianyuAutoAsync.py',
    'reply_server.py',
    os.path.join('kernel', 'slider_stealth.py'),
]


def _walk_own(node):
    """只遍历 node **自身**的语句，不下钻到嵌套函数/lambda 体（它们的名字各归各的作用域）。"""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        yield child
        for sub in _walk_own(child):
            yield sub


def _bound_names(fn):
    out = set()
    for a in list(fn.args.args) + list(fn.args.kwonlyargs) + list(fn.args.posonlyargs):
        out.add(a.arg)
    if fn.args.vararg:
        out.add(fn.args.vararg.arg)
    if fn.args.kwarg:
        out.add(fn.args.kwarg.arg)
    for node in _walk_own(fn):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            out.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for al in node.names:
                out.add((al.asname or al.name).split(chr(46))[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            out.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            out.update(node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
    for node in ast.iter_child_nodes(fn):
        for sub in ast.walk(node):
            if isinstance(sub, ast.Lambda):
                for a in list(sub.args.args) + list(sub.args.kwonlyargs) + list(sub.args.posonlyargs):
                    out.add(a.arg)
    return out


def _uses(fn):
    out = []
    for node in _walk_own(fn):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            out.append((node.id, node.lineno))
    return out

class NoUndefinedNamesTest(unittest.TestCase):
    def test_no_undefined_names_in_core_modules(self):
        bad = []
        for rel in TARGETS:
            path = os.path.join(ROOT, rel)
            if not os.path.exists(path):
                continue
            src = io.open(path, encoding='utf-8').read()
            tree = ast.parse(src)
            module_names = set()
            for node in tree.body:
                for sub in ast.walk(node):
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                        module_names.add(getattr(sub, chr(110) + chr(97) + chr(109) + chr(101), chr(95)))
                    if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                        module_names.add(sub.id)
                    elif isinstance(sub, (ast.Import, ast.ImportFrom)):
                        for al in sub.names:
                            module_names.add((al.asname or al.name).split(chr(46))[0])
                    elif isinstance(sub, ast.ExceptHandler) and sub.name:
                        module_names.add(sub.name)
                    elif isinstance(sub, ast.Global):
                        module_names.update(sub.names)
            module_names.discard(chr(95))

            nested = set()
            for parent in ast.walk(tree):
                if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for sub in ast.iter_child_nodes(parent):
                        for deep in ast.walk(sub):
                            if isinstance(deep, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                nested.add(id(deep))
            for fn in ast.walk(tree):
                if id(fn) in nested:
                    continue
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                body_src = ast.get_source_segment(src, fn) or ''
                if 'locals()' in body_src or 'globals()' in body_src or 'exec(' in body_src or 'eval(' in body_src:
                    continue
                bound = _bound_names(fn)
                for (name, lineno) in _uses(fn):
                    if name in bound or name in module_names:
                        continue
                    if hasattr(builtins, name) or name in ('__file__', '__name__', '__doc__'):
                        continue
                    bad.append('%s:%d  %s() 里读取了未绑定名 %r' % (rel, lineno, fn.name, name))
        self.assertEqual([], bad, '发现疑似的未定义名（NameError 高危）：\n' + '\n'.join(bad[:40]))


if __name__ == '__main__':
    unittest.main()