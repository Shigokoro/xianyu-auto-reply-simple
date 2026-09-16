# -*- coding: utf-8 -*-
r"""部署源全量对账：git 跟踪的**运行时**文件 vs 部署目录（默认 Z:\_NAS\_config\xianyu-auto-reply-simple）。

为什么需要它：四道门禁里的「部署源一致」只检查**最近一次提交**改过的文件，
所以「很久以前推漏了一个文件」它永远看不见。本工具是全量对账，补齐这个盲区。

用法（仓库根目录）：
    python tools/deploy_reconcile.py                 # 对账并给结论
    python tools/deploy_reconcile.py --root X:\path # 换部署目录（Z: 掉盘时）

退出码：0 = 除已知豁免外全部一致；1 = 有未预期的差异或缺失。

★ 豁免必须写在这里、逐条带理由，而不是「反正差几个文件无所谓」：
  豁免清单本身就是要被审的东西 —— 新增一条豁免等于放宽一次门禁。
"""
import argparse
import hashlib
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DEPLOY = r"Z:\_NAS\_config\xianyu-auto-reply-simple"

# 不参与容器运行、且**刻意不同步**的文件（键 = 仓库相对路径，值 = 理由）
# ★ 归置（2026-09-16）后**已经没有差异项**：docker-compose-cn.yml 等历史编排已删除，
#   .gitignore 也已同步。留一个空字典 + 自检，比留一堆"历史原因"的豁免更可信 ——
#   真出现豁免时，它会和「过期豁免」自检一起逼着你写清楚理由。
EXEMPT_DIFF = {}
EXEMPT_MISSING = {
    "tools/dead_code_scan.py": "开发期一次性扫描工具，容器不执行",
    "tools/family_scan.py": "同上",
    "tools/normalize_eol.py": "同上",
    "tools/orphan_files.py": "同上",
    "tools/remove_dead_code.py": "同上（破坏性工具，刻意不放部署目录）",
    "tools/remove_routes.js": "同上",
    "tools/route_inventory.js": "同上",
}


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def runtime_files():
    """git 跟踪的文件里，去掉 docs/ 与 *.ps1（与门禁口径一致）。

    ★ 用 -z + 按字节切分：git 默认会把非 ASCII 路径**八进制转义**成
      "\345\220\257..." 这样的串（core.quotepath），拿它跟磁盘上的真名比对
      必然对不上 —— 中文名文件会被误报成「缺失」。-z 输出的是原始字节，不转义。
    """
    out = subprocess.check_output(["git", "ls-files", "-z"], cwd=REPO)
    names = [n.decode("utf-8") for n in out.split(b"\0") if n]
    # ★ docs/ 里**只有 contract/ 是测试夹具**（容器用例会读那四份 JSON）—— 必须同步；
    #   其余文档不进部署目录。这条区分是被一次「假绿」逼出来的：把契约 JSON 挪进
    #   docs/contract/ 后忘了同步，容器用例报 FileNotFoundError，而门禁在此之前
    #   一直显示绿色（因为它跑的是部署目录里的**旧**测试代码）。
    return [f for f in names
            if not (f.startswith("docs/") and not f.startswith("docs/contract/"))
            and not f.endswith(".ps1")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=DEFAULT_DEPLOY, help="部署目录")
    args = ap.parse_args()

    if not os.path.isdir(args.root):
        print("部署目录不可达: %s" % args.root)
        return 2

    files = runtime_files()
    print("git 跟踪的运行时文件: %d   部署目录: %s" % (len(files), args.root))

    same, diff, missing = 0, [], []
    for f in files:
        a = os.path.join(REPO, f.replace("/", os.sep))
        b = os.path.join(args.root, f.replace("/", os.sep))
        if not os.path.exists(b):
            missing.append(f)
        elif md5(a) != md5(b):
            diff.append(f)
        else:
            same += 1

    unexpected_diff = [f for f in diff if f not in EXEMPT_DIFF]
    unexpected_missing = [f for f in missing if f not in EXEMPT_MISSING]
    stale_exempt = [f for f in list(EXEMPT_DIFF) + list(EXEMPT_MISSING)
                    if f not in diff and f not in missing]

    print("一致: %d   不同: %d（豁免 %d）   缺失: %d（豁免 %d）" % (
        same, len(diff), len(diff) - len(unexpected_diff),
        len(missing), len(missing) - len(unexpected_missing)))
    for f in unexpected_diff:
        print("  !! 未预期差异: %s" % f)
    for f in unexpected_missing:
        print("  !! 未预期缺失: %s" % f)
    for f in stale_exempt:
        print("  ?? 豁免清单里但实际已一致（该删掉这条豁免了）: %s" % f)

    ok = not unexpected_diff and not unexpected_missing and not stale_exempt
    print("VERDICT=%s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
