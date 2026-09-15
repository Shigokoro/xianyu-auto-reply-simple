"""S1-P4 域层：订单状态机 F1 回归测试。

F1（P0）—— unknown 被当成合法状态落库
------------------------------------
三个互相叠加的缺陷：
  1. db_manager 的 insert/update 分支把"没有状态"写成字符串 unknown
     （normalized_order_status or 'unknown'）
     -> update 分支尤其致命：解析失败会把已知的 completed/shipped **降级**成 unknown
  2. unknown 不在 VALID_TRANSITIONS 里，而校验器对"不在表里的当前状态"一律放行
  3. 优先级表里 unknown 无定义（get 默认 0），守卫语义完全靠巧合

生产实证（2026-09-14 只读查询）：orders 表 146 行 unknown
（2026-07-21 -> 113，07-22 -> 32，07-26 -> 1），
这些订单销售额统计与自动评价会永久跳过。

修复
----
  db_manager    update 分支：本次没有有效状态时**保留原值不覆盖**（并告警）
                insert 分支：仍落 unknown（列默认值也是它），但显式告警
  order_status_handler  unknown 显式写进 VALID_TRANSITIONS 与 priority_map(-1)；
                并新增规则：不允许把已知状态转成 unknown
"""
import importlib.util
import io
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DBM = os.path.join(ROOT, "db_manager.py")
OSH = os.path.join(ROOT, "order_status_handler.py")
APP = os.path.join(ROOT, "XianyuAutoAsync.py")


def raw_code(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return re.sub(r"#[^\n]*", "", fh.read())


class TestUnknownStatusContract(unittest.TestCase):
    """源码契约：unknown 必须是显式状态，且 update 不得降级。"""

    @classmethod
    def setUpClass(cls):
        cls.db = raw_code(DBM)
        cls.osh = raw_code(OSH)

    @classmethod
    def tearDownClass(cls):
        """清掉本类建出来的测试订单/账号（★ 否则会出现在 WebUI 里污染统计）。"""
        try:
            from l4_test_cleanup import purge_all
            db = getattr(cls, "db", None)
            if db is None:
                import importlib
                db = importlib.import_module("db_manager").db_manager
            purge_all(db)
        except Exception:
            pass
    def test_unknown_is_explicit_in_valid_transitions(self):
        # 在 VALID_TRANSITIONS 字典块内必须出现 'unknown': [
        start = self.osh.find("VALID_TRANSITIONS = {")
        self.assertGreater(start, 0)
        end = self.osh.find("\n    }", start)
        block = self.osh[start:end]
        self.assertIn("'unknown': [", block,
                      "unknown 必须显式列进 VALID_TRANSITIONS，不能靠\"不在表里就放行\"")

    def test_unknown_has_explicit_priority(self):
        start = self.osh.find("def _get_status_priority")
        self.assertGreater(start, 0)
        block = self.osh[start:start + 900]
        self.assertIn("'unknown': -1", block,
                      "unknown 的优先级必须显式定义（最低），不能再靠 get(status, 0)")

    def test_cannot_downgrade_known_status_to_unknown(self):
        start = self.osh.find("def _is_valid_status_transition")
        end = self.osh.find("def _get_allowed_transitions", start)
        block = self.osh[start:end if end > start else start + 2000]
        self.assertRegex(block, r"new_status == .unknown.",
                      "必须显式拒绝把已知状态转成 unknown")
        self.assertIn("return False", block)

    def test_update_branch_never_fabricates_unknown(self):
        """★ 核心：update 分支不得把 unknown 写进 order_status。"""
        start = self.db.find("def insert_or_update_order")
        end = self.db.find("def ", self.db.find("else:", start) + 10)
        body = self.db[start:start + 30000]
        # 定位 update 分支里的 order_status 赋值
        upd = body.find('update_fields.append("order_status = ?")')
        self.assertGreater(upd, 0, "找不到 update 分支的状态赋值")
        window = body[upd - 400: upd + 300]
        self.assertNotIn("or \"unknown\"", window)
        self.assertNotIn("or 'unknown'", window)
        self.assertIn("if normalized_order_status", window,
                      "update 分支必须先判断归一化结果有效，无效就不覆盖")

    def test_update_preserves_existing_status_on_empty_input(self):
        start = self.db.find("def insert_or_update_order")
        body = self.db[start:start + 30000]
        self.assertIn("保留数据库中的原状态不覆盖", body,
                      "空状态输入时必须保留原值并告警")


@unittest.skipUnless(
    importlib.util.find_spec("loguru") is not None,
    "需要完整运行环境（容器内执行）",
)
class TestUnknownStatusRuntime(unittest.TestCase):
    """运行时：状态机语义 + 真落库验证。"""

    @classmethod
    def setUpClass(cls):
        import importlib
        cls.mod = importlib.import_module("order_status_handler")
        handler = getattr(cls.mod, "order_status_handler", None)
        if handler is None:
            cls.handler = getattr(cls.mod, "OrderStatusHandler")()
        else:
            cls.handler = handler
        # insert_or_update_order 会校验 cookie_id 必须存在于 cookies 表，
        # 所以先确保测试用 cookie 行存在（测试容器的库是空的）。
        cls.db = importlib.import_module("db_manager").db_manager
        cls.cookie_id = "TEST-F1-COOKIE"
        try:
            cls.db.save_cookie(cls.cookie_id, "unb=1; cookie2=2")
        except Exception as cookie_error:
            print("save_cookie 失败（可能已存在）:", cookie_error)

    def test_unknown_can_advance_to_any_real_status(self):
        for target in ("processing", "pending_ship", "shipped", "completed", "cancelled"):
            self.assertTrue(
                self.handler._is_valid_status_transition("unknown", target),
                "unknown 应允许推进到 " + target,
            )

    def test_known_status_cannot_fall_back_to_unknown(self):
        for cur in ("completed", "shipped", "pending_ship"):
            self.assertFalse(
                self.handler._is_valid_status_transition(cur, "unknown"),
                "★ %s 不得被降级成 unknown" % cur,
            )

    def test_unknown_priority_is_lowest(self):
        self.assertEqual(self.handler._get_status_priority("unknown"), -1)
        self.assertLess(self.handler._get_status_priority("unknown"),
                        self.handler._get_status_priority("processing"))

    def test_existing_rules_still_hold(self):
        self.assertFalse(self.handler._is_valid_status_transition("completed", "processing"))
        self.assertTrue(self.handler._is_valid_status_transition("pending_ship", "shipped"))
        self.assertFalse(self.handler._is_valid_status_transition("shipped", "pending_ship"))

    def test_db_update_does_not_downgrade_a_known_status(self):
        """★ 真落库：先建 completed，再用空状态更新，状态必须保持 completed。"""
        db = self.db
        order_id = "TEST-F1-DOWNGRADE-0001"
        db.insert_or_update_order(
            order_id=order_id, item_id="ITEM-F1", buyer_id="222",
            order_status="completed", cookie_id=self.cookie_id, amount="7.00",
        )
        before = self._status_of(db, order_id)
        db.insert_or_update_order(
            order_id=order_id, item_id="ITEM-F1", order_status="",
            cookie_id=self.cookie_id, amount="7.00",
        )
        after = self._status_of(db, order_id)
        self.assertEqual(before, "completed", "前置条件：应先建成 completed")
        self.assertEqual(after, "completed",
                         "★ 空状态更新不得把 completed 降级成 unknown")

    def test_db_update_still_accepts_a_real_status(self):
        db = self.db
        order_id = "TEST-F1-ADVANCE-0001"
        db.insert_or_update_order(
            order_id=order_id, item_id="ITEM-F1", buyer_id="333",
            order_status="pending_ship", cookie_id=self.cookie_id, amount="7.00",
        )
        db.insert_or_update_order(
            order_id=order_id, item_id="ITEM-F1", order_status="shipped",
            cookie_id=self.cookie_id, amount="7.00",
        )
        self.assertEqual(self._status_of(db, order_id), "shipped",
                         "有效状态更新必须照常生效（不能修过头）")

    @classmethod
    def tearDownClass(cls):
        """清掉本类建出来的测试 cookie —— 否则它会出现在仪表盘的账号列表里（实测踩过）。"""
        try:
            cls.db.delete_cookie(cls.cookie_id)
        except Exception:
            pass

    @staticmethod
    def _status_of(db, order_id):
        row = db.get_order_by_id(order_id)
        if isinstance(row, dict):
            return row.get("order_status")
        if isinstance(row, (list, tuple)) and row:
            return None
        return getattr(row, "order_status", None)


class TestDeliveryProgressSync(unittest.TestCase):
    """F3：发货进度同步不得覆盖已关闭/已完成的订单。

    旧实现的两个缺陷：
      1) previous_status 是函数开头抓的快照，与真正写入之间隔着多次 DB 读，
         而 WS 线程 / 定时任务 / API 线程并发写同一张 orders 表；
      2) handle_auto_delivery_order_status 的返回值被丢弃，状态机判定"不允许"
         并不能阻止随后的直写。
    后果：cancelled（交易关闭）/ completed（买家确认收货）会被覆盖回 shipped；
    completed 被覆盖后 get_pending_auto_comment_orders 永远查不到该订单，
    自动评价/求小红花永久丢失。
    """

    @classmethod
    def setUpClass(cls):
        cls.app = raw_code(APP)

    def _sync_body(self):
        start = self.app.find("def _sync_order_delivery_progress")
        self.assertGreater(start, 0, "找不到 _sync_order_delivery_progress")
        end = self.app.find("\n    def ", start + 10)
        return self.app[start:end if end > start else start + 8000]

    def test_rereads_status_before_writing(self):
        body = self._sync_body()
        writes = body.find("insert_or_update_order(")
        self.assertGreater(writes, 0)
        # 写入之前必须再读一次订单（fresh_status），不能只用开头的快照
        before = body[:writes]
        self.assertIn("fresh_status", before,
                      "★ 写入前必须重新读取当前状态（旧代码只用函数开头的快照）")
        self.assertIn("get_order_by_id", before, "重新读取要用 get_order_by_id")

    def test_write_is_gated_by_state_machine(self):
        body = self._sync_body()
        writes = body.find("insert_or_update_order(")
        before = body[:writes]
        self.assertIn("_is_valid_status_transition", before,
                      "★ 直写前必须过一遍状态机（旧代码只把状态机当通知，返回值丢弃）")
        self.assertIn("if allowed:", body, "写入必须受 allowed 门控")

    def test_rejection_is_logged_not_silent(self):
        body = self._sync_body()
        self.assertIn("拒绝用发货进度覆盖订单状态", body, "拒绝时必须留下明确日志")


class TestNoInvalidOrderStatus(unittest.TestCase):
    """F4：不得把未映射/非法状态写进 orders 表。"""

    @classmethod
    def setUpClass(cls):
        cls.app = raw_code(APP)

    def test_paid_status_is_gone(self):
        """"paid" 不在 status_map 里，会被按原值保存成非法状态。"""
        self.assertNotIn("order_status='paid'", self.app)
        self.assertNotIn('order_status="paid"', self.app)

    def test_reset_returns_to_pending_ship(self):
        start = self.app.find("def reset_delivery_state_for_resend")
        self.assertGreater(start, 0)
        self.assertIn("order_status='pending_ship'", self.app[start:start + 6000],
                      "强制重发重置应退回内部状态 pending_ship（注释意图即为待发货）")


@unittest.skipUnless(
    importlib.util.find_spec("loguru") is not None,
    "需要完整运行环境（容器内执行）",
)
class TestTerminalStatusProtected(unittest.TestCase):
    """运行时：终态订单不会被发货进度拉回去。"""

    @classmethod
    def setUpClass(cls):
        import importlib
        cls.mod = importlib.import_module("order_status_handler")
        handler = getattr(cls.mod, "order_status_handler", None)
        cls.handler = handler if handler is not None else getattr(cls.mod, "OrderStatusHandler")()

    def test_cancelled_order_cannot_be_marked_shipped(self):
        """★ F3 的核心场景：交易已关闭，发货进度不得把它改回已发货。"""
        for target in ("shipped", "partial_success", "partial_pending_finalize", "completed"):
            self.assertFalse(
                self.handler._is_valid_status_transition("cancelled", target),
                "cancelled 不应能转成 " + target,
            )

    def test_completed_order_cannot_be_pulled_back_to_shipped(self):
        """★ completed 被覆盖成 shipped 会让自动评价永久查不到该订单。"""
        self.assertFalse(
            self.handler._is_valid_status_transition("completed", "shipped"),
            "completed 不得被拉回 shipped",
        )

    def test_normal_progress_still_works(self):
        self.assertTrue(self.handler._is_valid_status_transition("pending_ship", "shipped"))
        self.assertTrue(self.handler._is_valid_status_transition("pending_ship", "partial_success"))
        self.assertTrue(self.handler._is_valid_status_transition("shipped", "completed"))

def tearDownModule():
    """模块级清理 —— 放在这里而不是某个类的 tearDownClass 里。

    原因：这些文件里往往有多个测试类，只有其中一部分会写库；
    按类插入时容易装到"不写库的那个类"上（实测踩过：清理装在 Contract 类，
    而建订单的是 Runtime 类，于是订单残留）。模块级钩子无论类结构如何都必然执行。
    """
    try:
        import importlib
        from l4_test_cleanup import purge_all
        purge_all(importlib.import_module("db_manager").db_manager)
    except Exception:
        pass

if __name__ == "__main__":
    unittest.main(verbosity=2)
