# -*- coding: utf-8 -*-
"""测试残留检查 / 清理 CLI（免掉 docker exec 里的多层引号地狱）。

用法（容器内，工作目录 /app）：

    python3 tools/check_residue.py            # 只报告
    python3 tools/check_residue.py --purge    # 报告 → 清理 → 再报告
    python3 tools/check_residue.py --json     # 机器可读输出（给脚本用）

想少看 SQL 噪声就带上 `-e SQL_LOG_ENABLED=false`：

    docker exec -e SQL_LOG_ENABLED=false -w /app xianyu-auto-reply-simple python3 tools/check_residue.py

为什么有这个文件：交接文档 §1 里原本给的是
    docker exec ... python3 -c 'import sys; sys.path.insert(0,"/app/tests"); ...'
这条命令要穿过 PowerShell → ssh → 容器 shell 三层，引号必被剥掉一层
（踩坑清单 §7-4），每次都要现场排错。落成文件后调用不带任何引号。

退出码：0 = 干净（或已清理干净）；1 = 有残留且未清理 —— 可直接当门禁用。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ROOT, os.path.join(ROOT, "tests")):
    if path not in sys.path:
        sys.path.insert(0, path)

from db_manager import db_manager  # noqa: E402  （需要 DB_PATH 环境变量或默认路径）
from l4_test_cleanup import purge_all, scan_residue  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="测试数据残留检查 / 清理")
    parser.add_argument("--purge", action="store_true", help="扫描后清理，再复扫一遍")
    parser.add_argument("--json", action="store_true", help="只输出 JSON")
    args = parser.parse_args()

    before = scan_residue(db_manager)

    deleted = {}
    after = before
    if args.purge and before:
        deleted = purge_all(db_manager)
        after = scan_residue(db_manager)

    if args.json:
        print(json.dumps({
            "db_path": getattr(db_manager, "db_path", ""),
            "residue": before,
            "deleted": deleted,
            "residue_after": after,
        }, ensure_ascii=False))
    else:
        print("DB: %s" % getattr(db_manager, "db_path", ""))
        print("残留扫描: %s" % (before if before else "{} (干净)"))
        if args.purge and before:
            print("已清理: %s" % deleted)
            print("清理后: %s" % (after if after else "{} (干净)"))

    return 0 if not after else 1


if __name__ == "__main__":
    sys.exit(main())
