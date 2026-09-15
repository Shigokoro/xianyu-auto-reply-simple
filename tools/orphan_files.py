#!/usr/bin/env python3
"""文件级孤儿扫描 —— 找出整个模块都没人 import 的 .py 文件。

用法: python tools/orphan_files.py <项目根>

判据（保守）:
  * 模块名 = 相对路径去掉 .py，并把 / 换成 .（如 utils/slider_patch.py -> utils.slider_patch）；
  * 同时按"裸名"再查一次（from utils import slider_patch / import slider_patch）；
  * 入口文件（main/Start/reply_server/app/config/db_manager/__init__）视为已被引用；
  * 测试文件不算孤儿（它们由 unittest 发现）；
  * 引用统计覆盖全仓库 .py/.js/.html 的文本出现 —— 动态 import 也能抓到。
"""
import os
import re
import sys

SKIP_DIRS = {'.git', '__pycache__', 'data', 'logs', 'node_modules'}
ENTRY = {'main', 'start', 'reply_server', 'app', 'config', 'db_manager', '__init__'}


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else '.'
    files = []
    corpus = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            p = os.path.join(dirpath, name)
            # tools/ 是开发期脚本，它自己的文档里会提到被扫描的文件名，
            # 纳进语料会造成假阴性（slider_patch.py 就是这么被漏掉的）
            rel_dir = os.path.relpath(dirpath, root).replace('\\', '/')
            if rel_dir.split('/')[0] in ('tools', 'tests'):
                continue
            if name.endswith(('.py', '.js', '.html')):
                try:
                    corpus.append(open(p, 'r', encoding='utf-8', errors='ignore').read())
                except Exception:
                    pass
            if name.endswith('.py'):
                files.append(p)
    text = '\n'.join(corpus)

    orphans = []
    for p in files:
        rel = os.path.relpath(p, root).replace('\\', '/')
        if rel.startswith('tests/'):
            continue
        stem = rel[:-3]
        bare = os.path.basename(stem)
        if bare in ENTRY:
            continue
        dotted = stem.replace('/', '.')
        # 模块自身的文件内容里当然会出现自己的名字，所以要扣掉"自身文件"的贡献
        own = open(p, 'r', encoding='utf-8', errors='ignore').read()
        body = text.replace(own, '', 1)
        n_dotted = len(re.findall(r'(?<![A-Za-z0-9_.])' + re.escape(dotted) + r'(?![A-Za-z0-9_])', body))
        n_bare = len(re.findall(r'(?<![A-Za-z0-9_.])' + re.escape(bare) + r'(?![A-Za-z0-9_])', body))
        if n_dotted == 0 and n_bare == 0:
            lines = own.count('\n')
            orphans.append((lines, rel))

    orphans.sort(reverse=True)
    print('=== 文件级孤儿（整个模块无人引用） ===')
    total = 0
    for n, rel in orphans:
        total += n
        print('%8d  %s' % (n, rel))
    print('')
    print('合计 %d 个文件 / %d 行' % (len(orphans), total))


if __name__ == '__main__':
    main()
