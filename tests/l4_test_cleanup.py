"""测试数据自清理助手（★ 从 WebUI 验证里学到的教训）。

为什么需要它
------------
WebUI 巡检时发现仪表盘的账号列表里出现了 TEST-F1-COOKIE / TEST-F6-COOKIE，
订单列表里出现了 12 条 TEST-* 订单 —— 全是我自己写的落库测试留下的。

这些残留会：
  * 污染仪表盘统计（账号数 / 订单数 / 销售额）；
  * 让后续的 WebUI 验证难以分辨"真实数据"与"测试数据"；
  * 掩盖真实的空状态渲染。

约定
----
所有测试数据一律以 **TEST-** 为前缀，测试类在 tearDownClass 里调用本模块清理。
"""
from typing import Any, Dict


TEST_PREFIX = "TEST-"


def purge_test_orders(db: Any, prefix: str = TEST_PREFIX) -> int:
    """删掉所有 order_id 以 prefix 开头的订单。返回删除行数。"""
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
    """删掉所有 cookie_id 以 prefix 开头的账号。返回删除行数。"""
    try:
        with db.lock:
            cursor = db.conn.cursor()
            cursor.execute("DELETE FROM cookies WHERE id LIKE ?", (prefix + "%",))
            deleted = cursor.rowcount or 0
            db.conn.commit()
        return deleted
    except Exception:
        return 0


def purge_all(db: Any, prefix: str = TEST_PREFIX) -> Dict[str, int]:
    """一次清掉测试订单 + 测试账号。"""
    return {
        "orders": purge_test_orders(db, prefix),
        "cookies": purge_test_cookies(db, prefix),
    }
