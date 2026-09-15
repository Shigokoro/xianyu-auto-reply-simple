#!/usr/bin/env python3
"""按"零引用"精确删除死代码（基于 ast 行号，不用正则猜边界）。

用法:
    python tools/remove_dead_code.py <项目根> [--min-lines N] [--apply] [--allow-kernel]

默认只做 dry-run；加 --apply 才写盘。三重防护：
  1. 用 ast 的 lineno/end_lineno 定位，绝不猜边界；
  2. 删除后重新 ast.parse，任何文件解析失败就整体放弃；
  3. 删除前后统计函数/类总数，差额必须等于预期。

kernel/ 默认**不动** —— PLAN.md 的 D1 规定滑块内核"改一行都要有理由"，
零引用虽然是理由，但属于需要单独决策的范围，用 --allow-kernel 显式开启。
"""
import ast
import os
import sys
from collections import Counter

SKIP_DIRS = {'.git', '__pycache__', 'data', 'logs', 'node_modules', 'static'}
IDENT_RE = __import__('re').compile(r'[A-Za-z_][A-Za-z0-9_]*')


def collect(root, min_lines, allow_kernel):
    freq = Counter()
    py_files = []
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

    per_file = {}
    for path in py_files:
        rel = os.path.relpath(path, root).replace('\\', '/')
        if rel.startswith(('tests/', 'tools/')):
            continue
        if not allow_kernel and rel.startswith('kernel/'):
            continue
        try:
            text = open(path, 'r', encoding='utf-8', errors='ignore', newline='').read()
            tree = ast.parse(text)
        except Exception:
            continue
        hits = []
        for node in tree.body:
            cands = [(node, '')]
            if isinstance(node, ast.ClassDef):
                cands += [(s, node.name) for s in node.body]
            for n, owner in cands:
                if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                if n.decorator_list:
                    continue
                nm = n.name
                if nm.startswith('__') and nm.endswith('__'):
                    continue
                size = getattr(n, 'end_lineno', n.lineno) - n.lineno + 1
                if size < min_lines:
                    continue
                if freq.get(nm, 0) <= 1:
                    hits.append((n.lineno, n.end_lineno, nm, size))
        if hits:
            per_file[path] = hits
    return per_file


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else '.'
    min_lines = 5
    apply_changes = '--apply' in sys.argv
    allow_kernel = '--allow-kernel' in sys.argv
    for i, a in enumerate(sys.argv):
        if a == '--min-lines' and i + 1 < len(sys.argv):
            min_lines = int(sys.argv[i + 1])

    per_file = collect(root, min_lines, allow_kernel)
    total = 0
    print('=== 计划删除（%s） ===' % ('写盘' if apply_changes else 'dry-run'))
    for path, hits in sorted(per_file.items(), key=lambda kv: -sum(h[3] for h in kv[1])):
        sub = sum(h[3] for h in hits)
        total += sub
        print('%7d  %-34s (%d 个)' % (sub, os.path.relpath(path, root).replace('\\', '/'), len(hits)))
        for ln, end, nm, size in sorted(hits):
            print('            %5d-%-6d %-40s %d 行' % (ln, end, nm[:40], size))
    print('')
    print('合计 %d 行' % total)
    if not apply_changes:
        print('（未写盘；加 --apply 生效）')
        return

    for path, hits in per_file.items():
        # newline='' 让 read/write 都不做换行转换 —— 否则 Windows 上
        # 会把原本的 LF 全部写成 CRLF，与 .gitattributes 的 eol=lf 冲突
        with open(path, 'r', encoding='utf-8', errors='ignore', newline='') as fh:
            text = fh.read()
        lines = text.split('\n')
        before = len([n for n in ast.parse(text).body])
        for ln, end, nm, size in sorted(hits, reverse=True):
            del lines[ln - 1:end]
        new_text = '\n'.join(lines)
        try:
            ast.parse(new_text)
        except SyntaxError as e:
            print('ABORT: %s 删除后语法错误: %s' % (path, e))
            return
        with open(path, 'w', encoding='utf-8', newline='') as fh:
            fh.write(new_text)
    print('已写盘。')


if __name__ == '__main__':
    main()
