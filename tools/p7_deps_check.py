# -*- coding: utf-8 -*-
"""P7 依赖核对：L4 代码 import 的第三方包，镜像里是否都装得上。

为什么不是"比对 requirements.txt"：文本比对只能发现"清单不同"，发现不了
"代码 import 了但清单没写" 或 "清单写了但镜像没装"。这里用**镜像自己的 python**逐个真 import。

两段式（避免 dcoker exec 里的多层引号/heredoc 传输噪声）：

    # ① 本机：ast 解析仓库 → 候选清单落盘（不用正则：正则会把文档字符串里的示例
    #    代码也算进来，本工具第一版就这样报过 258 个假包名）
    python tools/p7_deps_check.py --scan

    # ② 同步候选文件到部署源（容器里 /app/tools/deps_candidates.json）
    Copy-Item tools\\deps_candidates.json Z:\\_NAS\\_config\\xianyu-l4\\tools\\ -Force

    # ③ 容器内真 import（命令里没有任何引号）
    docker exec -w /app xianyu-auto-reply-simple python3 tools/p7_deps_check.py --check

判据：FAIL 里的包要逐个判定 —— 受守卫的可选依赖（try/except ImportError + 默认不启用）
只是"能力缺失"，不是崩溃；无守卫的才是 P7 阻断项。退出码：--check 模式只要有 FAIL 就返回 1。
"""
import argparse
import ast
import io
import json
import os
import sys
from collections import OrderedDict

SKIP_DIRS = {'.git', 'node_modules', '__pycache__', 'docs', 'tests', 'static'}
CANDIDATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'deps_candidates.json')


def local_names(repo):
    """本仓库内的模块名（根 + tools + tests），容器侧据此排除，避免误报第三方。"""
    names = set()
    for entry in os.listdir(repo):
        p = os.path.join(repo, entry)
        if os.path.isdir(p) and entry not in SKIP_DIRS and not entry.startswith('.'):
            names.add(entry)
        elif entry.endswith('.py'):
            names.add(entry[:-3])
    for sub in ('tools', 'tests'):
        d = os.path.join(repo, sub)
        if os.path.isdir(d):
            for entry in os.listdir(d):
                if entry.endswith('.py'):
                    names.add(entry[:-3])
    return sorted(names)


def scan(repo):
    found, errors = OrderedDict(), []
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if not fn.endswith('.py'):
                continue
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, repo).replace('\\', '/')
            try:
                tree = ast.parse(io.open(path, 'r', encoding='utf-8', errors='ignore').read())
            except SyntaxError as exc:
                errors.append('%s: %s' % (rel, exc))
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    mods = [node.module] if (node.level == 0 and node.module) else []
                else:
                    continue
                for mod in mods:
                    top = mod.split('.')[0]
                    if top and not top.startswith('_'):
                        found.setdefault(top, rel)
    return found, errors


def do_scan(repo):
    found, errors = scan(repo)
    payload = {
        'repo': repo,
        'candidates': list(found.keys()),
        'first_seen': found,
        'local_modules': local_names(repo),
        'parse_errors': errors,
    }
    # ★ newline='\n'：Windows 上默认会把 \n 转成 CRLF，本仓库约定 CRLF=0
    #   （踩过一次：本文件第一版生成的 JSON 成了全仓唯一的 CRLF 文件）
    with io.open(CANDIDATES, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    print('顶层 import 候选 %d 个 → %s' % (len(found), CANDIDATES))
    print('解析失败文件 %d 个' % len(errors))
    print('下一步：把 tools/deps_candidates.json 同步到部署源，再在容器里跑 --check')
    return 0


def do_check():
    if not os.path.exists(CANDIDATES):
        print('找不到候选清单: %s（先在本机跑 --scan 并同步）' % CANDIDATES)
        return 2
    with io.open(CANDIDATES, 'r', encoding='utf-8') as fh:
        payload = json.load(fh)
    local = set(payload.get('local_modules') or [])
    stdlib = set(getattr(sys, 'stdlib_module_names', ()))
    third = [m for m in payload['candidates'] if m not in stdlib and m not in local]

    bad = []
    for mod in third:
        try:
            __import__(mod)
        except Exception as exc:
            bad.append((mod, type(exc).__name__, str(exc)[:80]))

    print('候选 %d 个 → 第三方 %d 个: ok=%d fail=%d'
          % (len(payload['candidates']), len(third), len(third) - len(bad), len(bad)))
    for mod, typ, err in bad:
        print('  FAIL %-22s %s: %s' % (mod, typ, err))
    if not bad:
        print('全部可 import ✓')
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scan', action='store_true', help='本机：扫描仓库并写出候选清单')
    ap.add_argument('--check', action='store_true', help='容器内：读候选清单并逐个 import')
    ap.add_argument('--repo', default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    args = ap.parse_args()
    if args.scan:
        return do_scan(args.repo)
    if args.check:
        return do_check()
    ap.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
