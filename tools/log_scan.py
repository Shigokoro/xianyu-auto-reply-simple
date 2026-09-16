# -*- coding: utf-8 -*-
"""运行日志体检（容器内跑，只读）。

为什么要落成脚本：这类排查要在 PowerShell -> ssh -> 容器 sh 三层里传带引号、带管道、
带中文的正则，试一次踩一次坑（`-Cmd` 里出现双引号会被 PowerShell 提前截断）。
写成脚本后调用不带引号，且能一次给出"按模板聚合 + 首次/末次出现"的完整视图。

用法（容器内）：python3 tools/log_scan.py [日志文件名，缺省=今天]
"""
import collections
import io
import os
import re
import sys
import time

LOG_DIR = "/app/logs"

# 把易变部分抹掉，才能按"模板"聚合
NORM = [
    (re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}"), "<TS>"),
    (re.compile(r"\[[^\]]{0,80}\]"), "[...]"),
    (re.compile(r"\d+"), "N"),
    (re.compile(r"0x[0-9a-f]+"), "0xX"),
]

RISK_WORDS = ("风控", "处罚页", "RGV587", "FAIL_SYS_USER_VALIDATE", "滑块", "验证失败",
              "人工滑块", "x5sec", "cookie", "Cookie")


def norm(line):
    s = line
    for pat, rep in NORM:
        s = pat.sub(rep, s)
    return s.strip()[:150]


# 测试会往同一个日志里写（用例现在跑在生产容器内），这些账号名是测试专用的 ——
# 统计生产健康度时必须把它们摘掉，否则会把测试噪声当成线上故障。
# ★ 只写**测试专用的完整标记**，不要写 "default" 这种常见子串 ——
#   第一版就踩了：它会连 "default-secret-key"、defaultdict 之类一起吃掉，统计随即失真。
#   第二版又踩了一次：日志里那个测试账号名用的是**非 ASCII 连字符**，
#   写成 "【TEST-CN-COOKIE】"（ASCII 连字符）匹配不上 —— grep 同一串也是零命中。
#   改成不含连字符的前缀 "【TEST"，两种连字符都盖住。
TEST_MARKERS = ("【unit_test_account】", "【token_refresh_captcha_scene_test】",
                "【token_refresh_persistent_profile_test】", "【TEST",
                "【fallback_user】", "【default】",
                "singleton_cleanup_", "GET /boom", "ORDER-UNMARKED")


def is_test_noise(line):
    return any(a in line for a in TEST_MARKERS)


def line_time(line):
    """行首的时间戳 HH:MM:SS；取不到返回 None。"""
    return line[11:19] if len(line) > 19 and line[4] == "-" and line[13] == ":" else None


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else time.strftime("xianyu_%Y-%m-%d.log")
    # argv[2] 支持两种过滤：since=HH:MM（只看这个时刻之后）/ account=xxx（只看某账号）
    # 「只看新版」就传 since=容器启动时刻 —— 比按账号名过滤可靠得多。
    only = sys.argv[2] if len(sys.argv) > 2 else None
    since = account = None
    if only and only.startswith("since="):
        since, only = only[6:], None
    elif only and only.startswith("account="):
        account, only = only[8:], None
    path = os.path.join(LOG_DIR, name)
    if not os.path.exists(path):
        print("日志不存在:", path)
        return 2
    lines = io.open(path, encoding="utf-8", errors="ignore").read().split("\n")
    total = len(lines)
    lines = [x for x in lines if not is_test_noise(x)]
    print("剔除测试噪声后: %d 行（原 %d）" % (len(lines), total))
    if since:
        lines = [x for x in lines if (line_time(x) or "") >= since]
        print("只看 %s 之后: %d 行（本次要回答的是「新版运行有没有问题」）" % (since, len(lines)))
    if account:
        lines = [x for x in lines if account in x]
        print("只看账号 %r: %d 行" % (account, len(lines)))
    print("文件: %s  行数: %d  大小: %.1f MB" % (name, len(lines), os.path.getsize(path) / 1048576.0))

    levels = collections.Counter()
    for ln in lines:
        m = re.search(r"\| (DEBUG|INFO|WARNING|ERROR|CRITICAL)\s*\|", ln)
        if m:
            levels[m.group(1)] += 1
    print("级别:", dict(levels))

    for lvl in ("CRITICAL", "ERROR"):
        picked = [ln for ln in lines if ("| %s " % lvl) in ln]
        if not picked:
            print("\n== %s: 无" % lvl)
            continue
        tmpl = collections.Counter(norm(x) for x in picked)
        print("\n== %s: %d 行 / %d 个模板" % (lvl, len(picked), len(tmpl)))
        for t, c in tmpl.most_common(12):
            first = next((x[:19] for x in picked if norm(x) == t), "?")
            last = next((x[:19] for x in reversed(picked) if norm(x) == t), "?")
            print("   x%-3d 首次 %s 末次 %s" % (c, first, last))
            print("        " + t[:140])

    warns = [ln for ln in lines if "| WARNING " in ln]
    tmpl = collections.Counter(norm(x) for x in warns)
    print("\n== WARNING: %d 行 / %d 个模板（前 12）" % (len(warns), len(tmpl)))
    for t, c in tmpl.most_common(12):
        last = next((x[:19] for x in reversed(warns) if norm(x) == t), "?")
        print("   x%-4d 末次 %s  %s" % (c, last, t[:120]))

    print("\n== 风控/验证相关（末 10 条原文）")
    risk = [ln for ln in lines if any(w in ln for w in RISK_WORDS)]
    print("   命中 %d 行；最近 10 条：" % len(risk))
    for ln in risk[-10:]:
        print("   " + ln[:190])
    return 0


if __name__ == "__main__":
    sys.exit(main())
