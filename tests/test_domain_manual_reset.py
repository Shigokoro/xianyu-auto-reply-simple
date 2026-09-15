"""S1-P4 域层：F5 人工重置不得打开纠偏闸门 回归测试。

F5（P1）—— 手动重发删除"发货证据"，恰好打开"已发货→待发货"纠偏闸门
----------------------------------------------------------------
1) 纠偏闸门的放行条件之一就是"无发货证据"：

     def _should_accept_order_detail_status_correction(self, current_status, incoming_status,
                                                       incoming_source, *, force_refresh, order_id=None):
         if not force_refresh: return False
         if normalized_current != "shipped" or normalized_incoming != "pending_ship": return False
         if normalized_source not in {"selector", "button"}: return False
         if self._has_delivery_progress_evidence(order_id):   # 有证据就不纠偏
             return False
         return True

   证据 = 存在发货单元记录（state_count / finalized_count / pending_finalize_count > 0）

2) 手动重发会 DELETE 掉这些证据（本机新增函数）：
     reset_delivery_finalization_states -> DELETE FROM delivery_finalization_states WHERE order_id = ?
   而它被 /api/orders/{order_id}/deliver 在**每个 already_shipped 订单**上调用。

3) 补发失败时 reply_server 又把状态写回 shipped，但单元已经删了。

4) 15 分钟"近期订单巡检"会把平台侧待发货、本地非 shipped/completed/partial_* 的订单自动补发。

生产实证：11 条 shipped 订单里有 **4 条完全没有发货单元记录**（闸门是开着的）。

组合链路：手动发货 -> 单元被 DELETE -> 补发失败状态写回 shipped（证据仍为空）
          -> 任意一次强制刷新 + 页面解析出"待发货" -> 状态被改回待发货
          -> 15 分钟巡检或买家消息再次自动发货 -> **重复发卡**

修复
----
人工重置必须留下**持久化**痕迹，闸门才能区分"从没发过货"与"发过但被人工重置"：

  db_manager.MANUAL_RESET_REASON_MARKER = "MANUAL_RESET_FOR_RESEND"
  db_manager.has_manual_delivery_reset(order_id)   -> 查 delivery_logs 里有无该标记
  reset_delivery_state_for_resend  -> 重置时写一条带标记的 delivery_log
  _has_delivery_progress_evidence  -> 单元为空时再查该标记；有标记 = 有证据（闸门保持关闭）

查询失败时保守地按"有证据"处理 —— 宁可少纠偏，也不要重复发卡。
"""
import asyncio
import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_conn_integration_fakews import HAS_APP, IMPORT_ERROR, build_live, run_with_server  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "XianyuAutoAsync.py")
DBM = os.path.join(ROOT, "db_manager.py")


def raw_code(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return re.sub(r"#[^\n]*", "", fh.read())


class TestManualResetMarkerContract(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = raw_code(APP)
        cls.db = raw_code(DBM)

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
    def test_marker_constant_exists(self):
        self.assertIn("MANUAL_RESET_REASON_MARKER = " + chr(39) + "MANUAL_RESET_FOR_RESEND" + chr(39), self.db)

    def test_db_exposes_query(self):
        self.assertIn("def has_manual_delivery_reset(self, order_id: str) -> bool:", self.db)
        self.assertIn("FROM delivery_logs WHERE order_id = ? AND reason LIKE ?", self.db)

    def test_reset_writes_the_marker(self):
        start = self.app.find("def reset_delivery_state_for_resend")
        self.assertGreater(start, 0)
        end = self.app.find("\n    def ", start + 10)
        body = self.app[start:end if end > start else start + 7000]
        self.assertIn("MANUAL_RESET_REASON_MARKER", body,
                      "重置时必须写下人工重置标记，否则闸门无法区分两种「无证据」")

    def test_evidence_check_consults_the_marker(self):
        start = self.app.find("def _has_delivery_progress_evidence")
        self.assertGreater(start, 0)
        end = self.app.find("\n    def ", start + 10)
        body = self.app[start:end if end > start else start + 4000]
        self.assertIn("has_manual_delivery_reset", body,
                      "证据判定必须查询人工重置记录")

    def test_gate_uses_evidence_check(self):
        start = self.app.find("def _should_accept_order_detail_status_correction")
        self.assertGreater(start, 0, "找不到纠偏闸门")
        end = self.app.find("\n    def ", start + 10)
        body = self.app[start:end if end > start else start + 4000]
        self.assertIn("_has_delivery_progress_evidence", body,
                      "闸门应当仍以发货证据为依据（修复点在于证据判定本身）")


@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestManualResetMarkerRuntime(unittest.TestCase):

    def test_reset_keeps_the_correction_gate_closed(self):
        """★ F5 核心：重置掉全部发货单元之后，证据判定仍须为 True（闸门保持关闭）。"""

        async def body(server, live):
            import importlib
            db = importlib.import_module("db_manager").db_manager
            cookie_id = "default"
            try:
                db.save_cookie(cookie_id, "unb=1; cookie2=2")
            except Exception:
                pass
            # delivery_logs 是追加表、没有删除接口，所以用每轮唯一的订单号保证幂等
            order_id = "TEST-F5-RESET-" + str(int(time.time() * 1000))
            db.insert_or_update_order(
                order_id=order_id, item_id="ITEM-F5", buyer_id="555",
                order_status="shipped", cookie_id=cookie_id, amount="7.00",
            )
            before_reset = live._has_delivery_progress_evidence(order_id)
            has_marker_before = db.has_manual_delivery_reset(order_id)

            live.cookie_id = cookie_id
            reset_info = live.reset_delivery_state_for_resend(order_id, reason="F5 测试")

            has_marker_after = db.has_manual_delivery_reset(order_id)
            after_reset = live._has_delivery_progress_evidence(order_id)
            return {
                "before_reset": before_reset,
                "has_marker_before": has_marker_before,
                "has_marker_after": has_marker_after,
                "after_reset": after_reset,
                "reset_info": reset_info,
            }

        r = asyncio.run(run_with_server(build_live, body, total_timeout=90.0))
        self.assertFalse(r["has_marker_before"], "前置条件：重置前不应有标记")
        self.assertFalse(r["before_reset"], "前置条件：全新订单没有发货证据")
        self.assertTrue(r["has_marker_after"],
                        "★ 重置必须落下持久化的人工重置标记")
        self.assertTrue(r["after_reset"],
                        "★ 重置掉单元之后，证据判定仍须为 True —— 否则纠偏闸门会打开、导致重复发卡")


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
