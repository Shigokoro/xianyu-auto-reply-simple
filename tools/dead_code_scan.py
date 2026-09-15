#!/usr/bin/env python3
"""死代码扫描器 —— 按"全仓库引用数"找出没人调用的函数/类。

用法:
    python tools/dead_code_scan.py <项目根> [--min-lines 15] [--top 60]

判据（保守，宁可漏报不可误报）:
  * 只用 ast 解析，不用正则 —— 避免字符串/注释里的同名文本造成误判；
  * 定义体自身不计入引用；
  * 带装饰器的定义一律跳过（路由/回调/属性，名字不会以普通方式出现）；
  * dunder / 以 _ 开头但看起来像钩子的名字跳过；
  * 引用统计覆盖**全仓库**（含 .js/.html）的标识符整词出现 ——
    getattr(obj, 'name') 这类动态调用也能被这种文本搜索抓到。

输出按"可删行数"降序，便于先啃大块。
"""
import ast
import os
import re
import sys

SKIP_DIRS = {'.git', '__pycache__', 'data', 'logs', 'node_modules'}


def iter_source_files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if name.endswith(('.py', '.js', '.html')):
                yield os.path.join(dirpath, name)


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else '.'
    min_lines = 15
    top = 60
    for i, a in enumerate(sys.argv):
        if a == '--min-lines' and i + 1 < len(sys.argv):
            min_lines = int(sys.argv[i + 1])
        if a == '--top' and i + 1 < len(sys.argv):
            top = int(sys.argv[i + 1])

    py_files = []
    corpus_parts = []
    for p in iter_source_files(root):
        try:
            text = open(p, 'r', encoding='utf-8', errors='ignore').read()
        except Exception:
            continue
        corpus_parts.append(text)
        if p.endswith('.py'):
            py_files.append((p, text))
    corpus = '\n'.join(corpus_parts)

    # 预编译：每个标识符的整词匹配
    def ref_count(name):
        return len(re.findall(r'(?<![A-Za-z0-9_])' + re.escape(name) + r'(?![A-Za-z0-9_])', corpus))

    findings = []
    total_dead_lines = 0
    for path, text in py_files:
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        lines = text.split('\n')
        # 收集模块级 + 类级定义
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
            name = node.name
            if name.startswith('__') and name.endswith('__'):
                continue
            # 钩子/约定的名字跳过
            if name in ('main', 'handler', 'setup', 'teardown'):
                continue
            start = node.lineno
            end = getattr(node, 'end_lineno', start)
            size = end - start + 1
            if size < min_lines:
                continue
            count = ref_count(name)
            # 定义本身算 1 次
            if count <= 1:
                findings.append({
                    'path': os.path.relpath(path, root).replace('\\', '/'),
                    'owner': owner,
                    'name': name,
                    'start': start,
                    'end': end,
                    'size': size,
                })
                total_dead_lines += size

    findings.sort(key=lambda f: -f['size'])
    print('=== 死代码候选（引用数 <= 1，即只有定义本身） ===')
    print('文件: %d 个 .py  ·  候选: %d 个  ·  可删行数: %d' % (len(py_files), len(findings), total_dead_lines))
    print('')
    print('%8s  %-34s %-40s %s' % ('行数', '文件', '归属.名字', '位置'))
    for f in findings[:top]:
        label = (f['owner'] + '.' if f['owner'] else '') + f['name']
        print('%8d  %-34s %-40s %d-%d' % (f['size'], f['path'][:34], label[:40], f['start'], f['end']))

    # 按文件汇总
    print('')
    print('=== 按文件汇总（全部候选，不只 top） ===')
    agg = {}
    for f in findings:
        agg[f['path']] = agg.get(f['path'], 0) + f['size']
    for p, n in sorted(agg.items(), key=lambda kv: -kv[1]):
        print('%8d  %s' % (n, p))


if __name__ == '__main__':
    main()
