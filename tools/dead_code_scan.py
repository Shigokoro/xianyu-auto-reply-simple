#!/usr/bin/env python3
"""死代码扫描器（O(n) 版）—— 按"全仓库引用数"找出没人调用的函数/类。

用法:
    python tools/dead_code_scan.py <项目根> [--min-lines 15] [--top 60] [--include-tests]

判据（保守，宁可漏报不可误报）:
  * 只用 ast 解析定位定义，不用正则找定义；
  * 带装饰器的定义一律跳过（路由/回调/属性，名字不会以普通方式出现）；
  * dunder 名字跳过；
  * 引用统计：**一次性**把全仓库 .py/.js/.html 切成标识符频次表，
    再按名字查表 —— 避免"每个名字跑一遍全文正则"的 O(n*m) 开销；
  * 定义自身所在文件贡献 1 次，所以 count<=1 即"只有定义本身"。
"""
import ast
import os
import re
import sys
from collections import Counter

SKIP_DIRS = {'.git', '__pycache__', 'data', 'logs', 'node_modules', 'static'}
IDENT_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else '.'
    min_lines, top = 15, 60
    include_tests = '--include-tests' in sys.argv
    for i, a in enumerate(sys.argv):
        if a == '--min-lines' and i + 1 < len(sys.argv):
            min_lines = int(sys.argv[i + 1])
        if a == '--top' and i + 1 < len(sys.argv):
            top = int(sys.argv[i + 1])

    py_files = []
    freq = Counter()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            p = os.path.join(dirpath, name)
            if not name.endswith(('.py', '.js', '.html')):
                continue
            try:
                text = open(p, 'r', encoding='utf-8', errors='ignore').read()
            except Exception:
                continue
            freq.update(IDENT_RE.findall(text))
            if name.endswith('.py'):
                py_files.append(p)

    findings = []
    for path in py_files:
        rel = os.path.relpath(path, root).replace('\\', '/')
        if not include_tests and rel.startswith('tests/'):
            continue
        try:
            text = open(path, 'r', encoding='utf-8', errors='ignore').read()
        except Exception:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        targets = []
        for node in tree.body:
            targets.append((node, ''))
            if isinstance(node, ast.ClassDef):
                for sub in node.body:
                    targets.append((sub, node.name))
        for node, owner in targets:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if node.decorator_list:
                continue
            nm = node.name
            if nm.startswith('__') and nm.endswith('__'):
                continue
            start = node.lineno
            end = getattr(node, 'end_lineno', start)
            size = end - start + 1
            if size < min_lines:
                continue
            if freq.get(nm, 0) <= 1:
                findings.append({'path': rel, 'owner': owner, 'name': nm,
                                 'start': start, 'end': end, 'size': size})

    findings.sort(key=lambda f: -f['size'])
    total = sum(f['size'] for f in findings)
    print('候选 %d 个 / 可删 %d 行（min-lines=%d，%s tests）' % (
        len(findings), total, min_lines, '含' if include_tests else '不含'))
    print('')
    for f in findings[:top]:
        label = (f['owner'] + '.' if f['owner'] else '') + f['name']
        print('%7d  %-30s %-38s %d-%d' % (f['size'], f['path'][:30], label[:38], f['start'], f['end']))
    print('')
    print('=== 按文件汇总 ===')
    agg = {}
    for f in findings:
        agg[f['path']] = agg.get(f['path'], 0) + f['size']
    for p, n in sorted(agg.items(), key=lambda kv: -kv[1]):
        print('%7d  %s' % (n, p))


if __name__ == '__main__':
    main()
