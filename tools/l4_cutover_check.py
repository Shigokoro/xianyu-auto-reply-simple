"""L4 生产切换前后一致性检查（只读，绝不写库）。

用法（容器内）：python3 /app/tools/l4_cutover_check.py
输出：库文件信息 / db_version / 关键表行数 / 账号启用态 / 通知渠道行。
设计为 schema 自适应（列名用 pragma 探测），避免表结构变动时脚本失效。
"""
import os
import sqlite3
import sys


def norm(cols, *wants):
    """按名字模糊匹配列（不区分大小写），找不到返回 None。"""
    low = [c.lower() for c in cols]
    for want in wants:
        for i, c in enumerate(low):
            if want in c:
                return cols[i]
    return None


def main():
    db = os.environ.get("DB_PATH", "/app/data/xianyu_data.db")
    print("db_path =", db)
    if not os.path.exists(db):
        print("db_missing = True")
        return 1
    print("db_bytes =", os.path.getsize(db))

    con = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    cur = con.cursor()

    def scalar(sql, args=()):
        try:
            row = cur.execute(sql, args).fetchone()
            return row[0] if row else None
        except Exception as exc:  # noqa: BLE001
            return "ERR:%s" % str(exc)[:70]

    print("tables =", scalar("select count(*) from sqlite_master where type='table'"))
    # 完整性（切换时旧容器是被 SIGKILL 停掉的，必须确认库没坏）
    print("integrity_check =", scalar("pragma integrity_check"))
    print("journal_mode =", scalar("pragma journal_mode"))
    print("page_count =", scalar("pragma page_count"))

    # db_version（system_settings 表，列名自适应）
    try:
        cols = [r[1] for r in cur.execute("pragma table_info(system_settings)")]
        kcol = norm(cols, "key", "name") or cols[0]
        vcol = norm(cols, "value", "val") or cols[-1]
        print("system_settings_cols =", cols)
        ver = scalar("select %s from system_settings where %s = ?" % (vcol, kcol), ("db_version",))
        print("db_version =", ver)
    except Exception as exc:  # noqa: BLE001
        print("db_version ERR:", exc)

    tables = [
        "users", "cookies", "cookie_status", "orders", "cards", "cards_new",
        "keywords", "delivery_rules", "xy_message_filter_rules", "xy_personal_blacklist",
        "default_replies", "conversation_cid_cache", "notification_channels",
        "notification_templates", "delivery_logs", "delivery_finalization_states",
        "chat_messages", "item_info", "risk_control_logs", "product_materials",
    ]
    for t in tables:
        print("count.%-30s = %s" % (t, scalar("select count(*) from " + t)))

    print("--- cookie_status（账号启用态）---")
    try:
        cols = [r[1] for r in cur.execute("pragma table_info(cookie_status)")]
        ccol = norm(cols, "cookie_id", "cookie") or cols[0]
        ecol = norm(cols, "enabled", "status") or cols[-1]
        for row in cur.execute("select %s, %s from cookie_status order by %s" % (ccol, ecol, ccol)):
            print("  cookie_status.", row[0], "=", row[1])
    except Exception as exc:  # noqa: BLE001
        print("  ERR:", exc)

    print("--- notification_channels ---")
    try:
        cols = [r[1] for r in cur.execute("pragma table_info(notification_channels)")]
        print("  cols =", cols)
        for row in cur.execute("select * from notification_channels order by id limit 10"):
            print("  row =", row)
    except Exception as exc:  # noqa: BLE001
        print("  ERR:", exc)

    print("--- cards 类型分布（只打类型，不打卡密/密钥）---")
    try:
        cols = [r[1] for r in cur.execute("pragma table_info(cards)")]
        print("  cols =", cols)
        tcol = norm(cols, "card_type", "type", "channel")
        if tcol:
            for row in cur.execute(
                "select %s, count(*) from cards group by %s order by 2 desc" % (tcol, tcol)
            ):
                print("  cards.type =", row)
        else:
            print("  未找到类型列")
    except Exception as exc:  # noqa: BLE001
        print("  ERR:", exc)

    print("--- delivery_rules 渠道字段概览（不含密钥）---")
    try:
        cols = [r[1] for r in cur.execute("pragma table_info(delivery_rules)")]
        print("  cols =", cols)
        pick = [c for c in cols if any(k in c.lower() for k in ("id", "type", "channel", "card", "enabled"))]
        pick = pick[:6] or cols[:4]
        sql = "select %s from delivery_rules limit 10" % ", ".join(pick)
        for row in cur.execute(sql):
            print("  rule =", row)
    except Exception as exc:  # noqa: BLE001
        print("  ERR:", exc)

    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
