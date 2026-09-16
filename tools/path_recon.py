# -*- coding: utf-8 -*-
"""迁移前侦察：找出**数据里写死的绝对路径**。

为什么要专门查：SQLite 行、Chrome profile、轨迹 JSON 里都可能存绝对路径。
直接 mv 目录会让这些引用静默失效（图片 404、浏览器 profile 报错），而且不会报错。
"""
import os, sqlite3, sys

DB = os.environ.get("DB_PATH", "/app/data/xianyu_data.db")
NEEDLES = ("xianyu-auto-reply-fix", "xianyu-l4", "/mnt/sda1/_NAS/_config")
SCAN_DIRS = ("/app/browser_data", "/app/trajectory_history", "/app/data")

def hit(text):
    return [n for n in NEEDLES if n in text]

print("=== 1. SQLite 全库文本列扫描 ===")
if not os.path.exists(DB):
    print("  数据库不存在:", DB)
else:
    con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    cur = con.cursor()
    tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type=?", ("table",))]
    found = 0
    for t in tables:
        try:
            cols = [r[1] for r in cur.execute("PRAGMA table_info(%s)" % t)]
        except Exception:
            continue
        for c in cols:
            try:
                rows = cur.execute("SELECT rowid, %s FROM %s WHERE %s LIKE ?" % (c, t, c),
                                   ("%/mnt/sda1/%",)).fetchall()
            except Exception:
                continue
            for rid, val in rows:
                if isinstance(val, str) and hit(val):
                    found += 1
                    if found <= 12:
                        print("  %s.%s rowid=%s: %s" % (t, c, rid, val[:150]))
    print("  命中 %d 处" % found)
    con.close()

print()
print("=== 2. 文件内容扫描（browser_data / trajectory_history / data）===")
files_hit = 0
scanned = 0
for root_dir in SCAN_DIRS:
    if not os.path.isdir(root_dir):
        print("  (无此目录) %s" % root_dir)
        continue
    for root, dirs, files in os.walk(root_dir):
        for f in files:
            p = os.path.join(root, f)
            try:
                if os.path.getsize(p) > 8 * 1024 * 1024:
                    continue
                scanned += 1
                with open(p, "rb") as fh:
                    blob = fh.read()
                txt = blob.decode("utf-8", "ignore")
                h = hit(txt)
                if h:
                    files_hit += 1
                    if files_hit <= 10:
                        print("  %s  <- %s" % (p, h))
            except Exception:
                pass
print("  扫描 %d 个文件，命中 %d 个" % (scanned, files_hit))
