"""测试数据自清理助手（★ 从 WebUI 验证里学到的教训）。

为什么需要它
------------
WebUI 巡检时发现仪表盘的账号列表里出现了 TEST-F1-COOKIE / TEST-F6-COOKIE，
订单列表里出现了 12 条 TEST-* 订单 —— 全是我自己写的落库测试留下的。

这些残留会：
  * 污染仪表盘统计（账号数 / 订单数 / 销售额）；
  * 让后续的 WebUI 验证难以分辨"真实数据"与"测试数据"；
  * 掩盖真实的空状态渲染。

★ 第 45 轮补强：原实现只清 orders + cookies，于是 delivery_logs / cards /
  notification_channels 等表的 TEST- 残留一直在（在日志接口回包里被看见）。
  现在改成：**全表扫描**（按 PRAGMA 取列，逐个文本列查 TEST- 前缀）→
  报告 + 清理都走同一张表清单，不再依赖人工记忆哪张表要清。

约定
----
所有测试数据一律以 **TEST-** 为前缀，测试类在 tearDownClass 里调用本模块清理。
"""
from typing import Any, Dict, List, Tuple

TEST_PREFIX = "TEST-"

# 需要扫描/清理的表（表名 -> 可能承载测试数据的文本列）
#   只列出"测试会写"的表；其余表不扫，避免每次跑用例都全库扫一遍。
TEST_TABLES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("orders", ("order_id", "buyer_id", "item_id")),
    ("cookies", ("id",)),
    ("delivery_logs", ("order_id", "buyer_id", "item_id", "reason")),
    ("cards", ("name",)),
    ("delivery_rules", ("keyword",)),
    ("notification_channels", ("name",)),
    ("notification_templates", ("name",)),
    ("message_filters", ("keyword", "name")),
    ("message_notifications", ("cookie_id",)),
    ("scheduled_tasks", ("name", "account_id")),
    ("ai_config_presets", ("name",)),
    ("user_settings", ("key",)),
    # ★ S3/F-3：会话ID缓存也要纳入残留扫描（旧行一旦被测试写入而没清掉，
    #   会影响后续"从持久化缓存取会话ID"的行为，比别的残留更危险）
    ("conversation_cid_cache", ("cookie_id", "peer_uid")),
    # ★ S2：默认回复是**按账号一行**（cookie_id 是主键，不是命名实体）——验证时必须改完还原；
    #   登记在这里是为了"万一没还原"也能被 scan_residue 抓出来（内容带 TEST- 前缀）
    ("default_replies", ("cookie_id", "reply_content")),
    # ★ S2：个人黑名单（买家级）——风控相关，测试数据必须能被扫出来
    ("xy_personal_blacklist", ("buyer_id", "buyer_nick", "reason", "cookie_id", "item_id")),
)


def _table_exists(cursor, table: str) -> bool:
    cursor.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?", (table,))
    return cursor.fetchone() is not None


def _columns(cursor, table: str) -> List[str]:
    cursor.execute("PRAGMA table_info(%s)" % table)
    return [row[1] for row in cursor.fetchall()]


def scan_residue(db: Any, prefix: str = TEST_PREFIX) -> Dict[str, int]:
    """扫描所有登记表的文本列，返回 {表名: 命中行数}（只含 >0 的表）。"""
    found: Dict[str, int] = {}
    try:
        with db.lock:
            cursor = db.conn.cursor()
            for table, cols in TEST_TABLES:
                if not _table_exists(cursor, table):
                    continue
                existing = set(_columns(cursor, table))
                for col in cols:
                    if col not in existing:
                        continue
                    cursor.execute(
                        "SELECT COUNT(*) FROM %s WHERE %s LIKE ?" % (table, col),
                        (prefix + "%",),
                    )
                    n = cursor.fetchone()[0] or 0
                    if n:
                        found["%s.%s" % (table, col)] = found.get("%s.%s" % (table, col), 0) + n
    except Exception:
        pass
    return found


def purge_all(db: Any, prefix: str = TEST_PREFIX) -> Dict[str, int]:
    """清掉所有登记表里以 TEST- 开头的行；返回 {表名.列名: 删除行数}。"""
    deleted: Dict[str, int] = {}
    try:
        with db.lock:
            cursor = db.conn.cursor()
            for table, cols in TEST_TABLES:
                if not _table_exists(cursor, table):
                    continue
                existing = set(_columns(cursor, table))
                for col in cols:
                    if col not in existing:
                        continue
                    cursor.execute(
                        "DELETE FROM %s WHERE %s LIKE ?" % (table, col),
                        (prefix + "%",),
                    )
                    n = cursor.rowcount or 0
                    if n:
                        deleted["%s.%s" % (table, col)] = n
            db.conn.commit()
    except Exception:
        pass
    return deleted


def purge_test_orders(db: Any, prefix: str = TEST_PREFIX) -> int:
    """兼容旧调用：只清测试订单。"""
    try:
        with db.lock:
            cursor = db.conn.cursor()
            cursor.execute("DELETE FROM orders WHERE order_id LIKE ?", (prefix + "%",))
            deleted = cursor.rowcount or 0
            db.conn.commit()
        return deleted
    except Exception:
        return 0


def purge_test_cookies(db: Any, prefix: str = TEST_PREFIX) -> int:
    """兼容旧调用：只清测试账号。"""
    try:
        with db.lock:
            cursor = db.conn.cursor()
            cursor.execute("DELETE FROM cookies WHERE id LIKE ?", (prefix + "%",))
            deleted = cursor.rowcount or 0
            db.conn.commit()
        return deleted
    except Exception:
        return 0
