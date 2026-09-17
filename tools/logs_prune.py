# -*- coding: utf-8 -*-
"""清理旧版本的运行日志与滑块调试快照（容器内跑）。

**默认干跑**（只统计不删），加 --apply 才真删。生产数据，不做"看一眼就删"。

规则（cutoff 默认 = 新版容器启动时刻）：
  1. xianyu_*.log.zip          —— 轮转归档，全部清（都是旧版）
  2. xianyu_YYYY-MM-DD.log     —— 只清**今天之前**的；当天那个含新版的日志，必须留
  3. manual_taobao_login.log   —— 早于 cutoff 就清
  4. slider_debug/**           —— 早于 cutoff 的调试快照（png/html/json）
  5. captcha_verification.txt  —— **不动**（还在写）

★ 为什么要写这个：slider_debug 由 kernel/slider_stealth.py 每次滑块尝试写 4 个文件，
  却**没有任何自动清理机制**（本文件就是那份清理工具，但它默认干跑、要手动加 --apply）——
  实测已堆到 9,285 个文件 / 1.3 GB。真正的修法是给 slider_stealth 加保留策略（待办），
  在那之前只能靠这里手工清。
  （订正：原docstring写「全仓没有任何清理代码」——那就是本文件自己，属自相矛盾。）

用法：python3 tools/logs_prune.py [--apply] [--cutoff YYYY-MM-DDTHH:MM]
"""
import os
import sys
import time

LOG_DIR = "/app/logs"
DEBUG_DIR = os.path.join(LOG_DIR, "slider_debug")


def parse_cutoff(text):
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return time.mktime(time.strptime(text, fmt))
        except ValueError:
            continue
    raise SystemExit("cutoff 解析失败: %s" % text)


def main():
    apply = "--apply" in sys.argv
    cutoff_text = None
    for i, a in enumerate(sys.argv):
        if a == "--cutoff" and i + 1 < len(sys.argv):
            cutoff_text = sys.argv[i + 1]
    # 缺省 cutoff = 今天 00:00（即"只清今天之前的"）
    cutoff = parse_cutoff(cutoff_text) if cutoff_text else time.mktime(
        time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
    today = time.strftime("%Y-%m-%d")
    print("模式: %s   cutoff: %s   今天: %s" % ("APPLY（真删）" if apply else "DRY-RUN（只看）",
                                              time.strftime("%Y-%m-%d %H:%M", time.localtime(cutoff)), today))

    victims = []   # (path, size)
    if os.path.isdir(LOG_DIR):
        for name in sorted(os.listdir(LOG_DIR)):
            full = os.path.join(LOG_DIR, name)
            if not os.path.isfile(full):
                continue
            if name.endswith(".log.zip"):
                victims.append((full, os.path.getsize(full)))
            elif name.startswith("xianyu_") and name.endswith(".log"):
                dated = name[len("xianyu_"):-len(".log")]
                if dated < today:
                    victims.append((full, os.path.getsize(full)))
            elif name == "manual_taobao_login.log" and os.path.getmtime(full) < cutoff:
                victims.append((full, os.path.getsize(full)))
            elif name == "captcha_verification.txt":
                print("  保留（仍在写）: %s" % name)

    debug_count = debug_bytes = 0
    if os.path.isdir(DEBUG_DIR):
        for root, _dirs, files in os.walk(DEBUG_DIR):
            for f in files:
                full = os.path.join(root, f)
                try:
                    if os.path.getmtime(full) < cutoff:
                        debug_count += 1
                        debug_bytes += os.path.getsize(full)
                except OSError:
                    pass

    total = sum(s for _p, s in victims) + debug_bytes
    print("\n将删除：")
    for p, s in victims:
        print("   %10.1f KB  %s" % (s / 1024.0, os.path.basename(p)))
    print("   %10.1f MB  slider_debug/ 下 %d 个早于 cutoff 的调试文件" % (debug_bytes / 1048576.0, debug_count))
    print("   —— 合计 %.1f MB" % (total / 1048576.0))

    if not apply:
        print("\nDRY-RUN 结束，未删除任何文件。加 --apply 执行。")
        return 0

    removed = freed = 0
    for p, s in victims:
        try:
            os.remove(p); removed += 1; freed += s
        except OSError as e:
            print("   删除失败 %s: %s" % (p, e))
    for root, _dirs, files in os.walk(DEBUG_DIR):
        for f in files:
            full = os.path.join(root, f)
            try:
                if os.path.getmtime(full) < cutoff:
                    sz = os.path.getsize(full)
                    os.remove(full); removed += 1; freed += sz
            except OSError:
                pass
    print("\n已删除 %d 个文件，释放 %.1f MB" % (removed, freed / 1048576.0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
