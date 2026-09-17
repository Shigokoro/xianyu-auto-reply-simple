# -*- coding: utf-8 -*-
"""通知链路诊断（只读）：真实通知为什么没发出去。

对应 db_manager.get_account_notifications 的 SQL 三个条件：
  1. message_notifications 里有该账号的绑定行
  2. 渠道 enabled = 1
  3. 渠道的 user_id == 账号所属的 user_id
任何一条不成立，dispatch_account_notifications 都会走到「未配置消息通知，跳过发送」。
"""
import os, sqlite3

DB = os.environ.get("DB_PATH", "/app/data/xianyu_data.db")
con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
con.row_factory = sqlite3.Row
cur = con.cursor()

def dump(title, sql, args=()):
    print("=== %s" % title)
    try:
        rows = cur.execute(sql, args).fetchall()
    except Exception as e:
        print("   SQL 失败:", e); return []
    if not rows:
        print("   （0 行）"); return []
    for r in rows:
        print("   " + " | ".join("%s=%s" % (k, r[k]) for k in r.keys()))
    return rows

print("数据库:", DB)
print()
dump("cookies（账号）", "SELECT id, user_id, status_note FROM cookies")
print()
cols = [r[1] for r in cur.execute("PRAGMA table_info(notification_channels)")]
print("notification_channels 列:", cols)
has_uid = "user_id" in cols
dump("notification_channels",
     "SELECT id, %s name, type, enabled, substr(config,1,60) AS cfg FROM notification_channels"
     % ("user_id," if has_uid else ""))
print()
dump("message_notifications（账号-渠道绑定）",
     "SELECT id, cookie_id, channel_id, enabled FROM message_notifications")
print()
print("=== 用真实 SQL 复算（逐条件定位）===")
sql = """
SELECT mn.id AS bind_id, mn.cookie_id, mn.channel_id,
       mn.enabled AS bind_enabled, nc.name, nc.type, nc.enabled AS ch_enabled,
       %s AS ch_user_id, c.user_id AS cookie_user_id
FROM message_notifications mn
LEFT JOIN notification_channels nc ON mn.channel_id = nc.id
LEFT JOIN cookies c ON mn.cookie_id = c.id
""" % ("nc.user_id" if has_uid else "NULL")
for r in dump("LEFT JOIN 全貌（不设条件，看差在哪）", sql):
    reasons = []
    if not r["bind_enabled"]: reasons.append("绑定行 enabled=0")
    if r["ch_enabled"] != 1: reasons.append("渠道 enabled!=1")
    if has_uid and r["ch_user_id"] != r["cookie_user_id"]:
        reasons.append("user_id 不匹配 (渠道=%s 账号=%s)" % (r["ch_user_id"], r["cookie_user_id"]))
    print("      -> %s" % ("；".join(reasons) if reasons else "三个条件都满足（应该能发）"))
con.close()
