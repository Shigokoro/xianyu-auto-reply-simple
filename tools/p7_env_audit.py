# -*- coding: utf-8 -*-
"""P7 部署差异核对：L4 代码要读的 env / 配置键，生产容器是否提供（只读）。

为什么需要它：上线最常见的事故不是逻辑错，而是"代码读一个生产没提供的键"。
但直接比对"代码读过哪些键 ↔ compose 里写了哪些"会得到**一堆假警报**，所以本工具：

  1. 对照物用**生产容器实际生效的 env**（docker inspect 导出），不用 compose 文本 ——
     compose 里有注释掉的键、也有 ${VAR:-default} 形式，文本比对必误判；
  2. 按「有没有默认值」分层：无 default 才是风险，有 default 的只是信息；
  3. 排除**索引赋值**（`os.environ['X'] = ...`）—— 那是写不是读。
     （这个坑吃过一次：PYTHONIOENCODING 被误报成"缺了就 KeyError"，实际是 Start.py 在赋值。）

准备对照物（只读，安全）：

    & 'C:\\Users\\Shigokoro\\dsh-work\\rsh.ps1' -Cmd "docker inspect xianyu-auto-reply-fix --format '{{range .Config.Env}}{{println .}}{{end}}'" | Out-File prod_env.txt -Encoding ascii

用法：

    python tools/p7_env_audit.py --prod-env prod_env.txt
    python tools/p7_env_audit.py --prod-env prod_env.txt --repo <L4 仓库根>

退出码：0 = 无 A 类风险；1 = 存在「无默认值且生产未提供」的 A 类键（需人工处理）。
"""
import argparse
import io
import os
import re
import sys

SKIP_DIRS = {'.git', 'node_modules', '__pycache__', 'docs', 'tests', 'static'}

RE_WITH_DEFAULT = [
    re.compile(r"os\.getenv\(\s*['\"]([A-Z0-9_]+)['\"]\s*,"),
    re.compile(r"os\.environ\.get\(\s*['\"]([A-Z0-9_]+)['\"]\s*,"),
]
RE_NO_DEFAULT = [
    re.compile(r"os\.getenv\(\s*['\"]([A-Z0-9_]+)['\"]\s*\)"),
    re.compile(r"os\.environ\.get\(\s*['\"]([A-Z0-9_]+)['\"]\s*\)"),
]
RE_INDEX_READ = re.compile(r"os\.environ\[\s*['\"]([A-Z0-9_]+)['\"]\s*\]")


def scan(repo):
    with_default, no_default, indexed = {}, {}, {}
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if not fn.endswith('.py'):
                continue
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, repo).replace('\\', '/')
            try:
                text = io.open(path, 'r', encoding='utf-8', errors='ignore').read()
            except Exception:
                continue
            for pat in RE_WITH_DEFAULT:
                for m in pat.finditer(text):
                    with_default.setdefault(m.group(1), set()).add(rel)
            for pat in RE_NO_DEFAULT:
                for m in pat.finditer(text):
                    no_default.setdefault(m.group(1), set()).add(rel)
            for m in RE_INDEX_READ.finditer(text):
                # 排除索引赋值：os.environ['X'] = ...
                line_end = text.find('\n', m.end())
                tail = text[m.end(): line_end if line_end > 0 else len(text)]
                if re.match(r"\s*=[^=]", tail):
                    continue
                indexed.setdefault(m.group(1), set()).add(rel)
    return with_default, no_default, indexed


def load_env_dump(path):
    keys = set()
    for line in io.open(path, 'r', encoding='utf-8', errors='ignore'):
        line = line.strip()
        if '=' in line:
            keys.add(line.split('=', 1)[0].strip())
    return keys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--prod-env', required=True, help='生产容器 env 导出文件')
    ap.add_argument('--repo', default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    help='L4 仓库根（默认取本脚本所在仓库）')
    args = ap.parse_args()

    if not os.path.exists(args.prod_env):
        print('找不到生产 env 导出文件: %s' % args.prod_env)
        return 2

    with_default, no_default, indexed = scan(args.repo)
    prod = load_env_dump(args.prod_env)
    allkeys = set(with_default) | set(no_default) | set(indexed)

    print('仓库: %s' % args.repo)
    print('L4 代码读取 env 键: %d 个；生产容器实际提供: %d 个' % (len(allkeys), len(prod)))
    print()

    risk = sorted(k for k in indexed if k not in prod)
    print('=== A. 无默认值且按下标读取（缺了直接 KeyError）→ 风险 ===')
    for k in risk:
        print('  [RISK] %-34s %s' % (k, ', '.join(sorted(indexed[k])[:3])))
    print('  ' + ('（无）' if not risk else '共 %d 个，必须处理' % len(risk)))
    print()

    review = sorted(k for k in no_default if k not in prod and k not in indexed)
    print('=== B. 无默认值（需人工确认 None 处理）→ 复核 ===')
    for k in review:
        print('  [REVIEW] %-32s %s' % (k, ', '.join(sorted(no_default[k])[:3])))
    print('  ' + ('（无）' if not review else '共 %d 个' % len(review)))
    print()

    safe = sorted(k for k in with_default if k not in prod)
    print('=== C. 有默认值（生产未设 → 走默认，安全）===')
    print('  %d 个' % len(safe))
    print()

    aligned = sorted(k for k in allkeys if k in prod)
    print('=== D. 生产提供且代码也读（对齐）===')
    print('  %d 个: %s' % (len(aligned), ', '.join(aligned)))
    return 1 if risk else 0


if __name__ == '__main__':
    sys.exit(main())
