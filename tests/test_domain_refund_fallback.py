"""S1-P4 域层：F6 退款撤销回退链 回归测试。

F6（P1）—— pre_refund_status 全为 NULL，订单永久停留在"退款中"
------------------------------------------------------------
写入条件（旧）：
    if new_status == 'refunding':
        if current_status and current_status not in ['refunding', 'refund_cancelled', 'unknown']:
            pre_refund_status_to_save = current_status     # 只有这一条路径会写

回退逻辑（旧）：
    if new_status == 'refund_cancelled':
        previous_status = self._get_previous_status(...)      # 内存历史
        if not previous_status:
            previous_status = db_manager.get_order_pre_refund_status(order_id)   # DB 兜底
        if previous_status:
            new_status = previous_status
        else:
            new_status = current_status    # <- 结果仍然是 refunding，永久卡住

为什么必然拿不到：
  1. 进入"退款中"的订单里 current_status 大量是 unknown（本机 146 行，见 F1），
     而 unknown 被显式排除 -> 根本没有落库；
  2. 内存历史 _order_status_history 不持久化，进程重启即归零。

生产实证：SELECT pre_refund_status, COUNT(*) FROM orders GROUP BY 1 -> [(None, 189)] 全空。

修复：入口一定落库 + 出口一定回退
------------------------------
  入口：当前状态不可用时，pre_refund_status 写入 PRE_REFUND_FALLBACK_STATUS
        （默认 completed —— VALID_TRANSITIONS['refunding'] 里注释写明
         completed 对应"退款中 -> 完成（取消退款）"）
  出口：拿不到上一次状态时回退到 PRE_REFUND_FALLBACK_STATUS，
        而不是保持 refunding（那正是永久卡住的原因）

  可用环境变量 ORDER_REFUND_CANCEL_FALLBACK_STATUS 覆盖。
"""
import asyncio
import importlib.util
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OSH = os.path.join(ROOT, "order_status_handler.py")


def raw_code(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return re.sub(r"#[^\n]*", "", fh.read())


HAS_LOGURU = importlib.util.find_spec("loguru") is not None


class TestRefundFallbackContract(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.osh = raw_code(OSH)

    def test_pre_refund_fallback_constant_exists(self):
        self.assertIn("PRE_REFUND_FALLBACK_STATUS = os.environ.get(", self.osh)
        self.assertIn("ORDER_REFUND_CANCEL_FALLBACK_STATUS", self.osh)

    def test_entering_refunding_always_saves_something(self):
        start = self.osh.find("if new_status == " + chr(39) + "refunding" + chr(39) + ":")
        self.assertGreater(start, 0, "找不到进入退款中的分支")
        block = self.osh[start:start + 1400]
        self.assertIn("else:", block, "必须有 else 兜底，否则当前状态不可用时就什么都不写")
        self.assertIn("pre_refund_status_to_save = self._resolve_refund_fallback_status(current_status)", block)

    def test_refund_cancel_does_not_keep_refunding(self):
        start = self.osh.find("if new_status == " + chr(39) + "refund_cancelled" + chr(39) + ":")
        self.assertGreater(start, 0)
        block = self.osh[start:start + 1600]
        self.assertIn("new_status = fallback_status", block)
        self.assertIn("fallback_status = self._resolve_refund_fallback_status(current_status)", block)
        self.assertNotIn("new_status = current_status", block,
                         "旧行为（保持 refunding）必须已移除")

    def test_fallback_targets_go_through_the_resolver(self):
        """★ F6 自检：两处兜底都必须经过收敛函数，不能让环境变量直写订单状态。

        背景：ORDER_REFUND_CANCEL_FALLBACK_STATUS 配成未映射值（如 'paid'）时，
        该值会被直接写进 order_status —— 正是 F9 在外部同步路径上拦下的东西。
        """
        self.assertIn("def _resolve_refund_fallback_status(", self.osh)
        self.assertEqual(
            self.osh.count("self._resolve_refund_fallback_status(current_status)"), 2,
            "入口（写 pre_refund_status）与出口（写 order_status）都必须收敛",
        )


@unittest.skipUnless(HAS_LOGURU, "需要完整运行环境（容器内执行）")
class TestRefundFallbackRuntime(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        import importlib
        cls.mod = importlib.import_module("order_status_handler")
        cls.handler = cls.mod.order_status_handler
        cls.db = importlib.import_module("db_manager").db_manager
        cls.cookie_id = "TEST-F6-COOKIE"
        try:
            cls.db.save_cookie(cls.cookie_id, "unb=1; cookie2=2")
        except Exception:
            pass

    @classmethod
    def tearDownClass(cls):
        """清掉本类建出来的测试 cookie（订单由模块级 tearDownModule 统一清理）。

        ★ 清理钩子必须挂在**真正建数据的类**上：旧代码把它写在了 Contract 类上，
        而且写了两遍（后一个覆盖前一个 -> purge_all 成了死代码）。
        """
        try:
            cls.db.delete_cookie(cls.cookie_id)
        except Exception:
            pass

    def test_fallback_status_is_a_legal_transition_target(self):
        fallback = self.handler.PRE_REFUND_FALLBACK_STATUS
        self.assertEqual(fallback, "completed", "默认应为 completed")
        self.assertTrue(
            self.handler._is_valid_status_transition("refunding", fallback),
            "回退目标必须是 VALID_TRANSITIONS 认可的转换（refunding -> %s）" % fallback,
        )

    def test_fallback_allowed_set_matches_db_known_statuses(self):
        """收敛白名单必须与 db_manager.KNOWN_ORDER_STATUSES 一致（防两处漂移）。"""
        self.assertEqual(
            set(self.handler.REFUND_FALLBACK_ALLOWED_STATUSES),
            set(self.db.KNOWN_ORDER_STATUSES),
            "★ 白名单与 KNOWN_ORDER_STATUSES 漂移会让 F9 的守卫被旁路",
        )

    def test_invalid_env_override_is_clamped(self):
        original = self.handler.PRE_REFUND_FALLBACK_STATUS
        try:
            self.handler.PRE_REFUND_FALLBACK_STATUS = "paid"
            self.assertEqual(
                self.handler._resolve_refund_fallback_status("refunding"), "completed",
                "★ 未映射的回退目标必须被收敛（'paid' 正是 F9 要拦下的值）",
            )
            self.handler.PRE_REFUND_FALLBACK_STATUS = ""
            self.assertEqual(self.handler._resolve_refund_fallback_status("refunding"), "completed")
            self.handler.PRE_REFUND_FALLBACK_STATUS = "pending_ship"
            self.assertEqual(
                self.handler._resolve_refund_fallback_status("refunding"), "pending_ship",
                "已映射的运维配置要尊重（收敛只针对非法值，不越权改写）",
            )
        finally:
            self.handler.PRE_REFUND_FALLBACK_STATUS = original

    def test_unknown_status_order_still_records_pre_refund(self):
        order_id = "TEST-F6-UNKNOWN-0001"
        # 测试库跨轮次持久化，先清掉上一次留下的 pre_refund_status 保证幂等
        self.db.insert_or_update_order(
            order_id=order_id, item_id="ITEM-F6", buyer_id="222",
            order_status="unknown", cookie_id=self.cookie_id, amount="7.00",
            clear_pre_refund_status=True,
        )
        before = self.db.get_order_pre_refund_status(order_id)
        self.assertFalse(before, "前置条件：初始应为空")
        ok = self.handler.update_order_status(order_id, "refunding", self.cookie_id, context="F6 测试")
        after = self.db.get_order_pre_refund_status(order_id)
        row = self.db.get_order_by_id(order_id) or {}
        self.assertTrue(ok, "状态更新应成功")
        self.assertEqual(row.get("order_status"), "refunding")
        self.assertTrue(after,
                        "★ 当前状态不可用时也必须写 pre_refund_status（旧代码在此处什么都不写）")
        self.assertEqual(after, self.handler.PRE_REFUND_FALLBACK_STATUS)

    def test_valid_status_order_records_its_real_status(self):
        order_id = "TEST-F6-NORMAL-0001"
        self.db.insert_or_update_order(
            order_id=order_id, item_id="ITEM-F6", buyer_id="333",
            order_status="shipped", cookie_id=self.cookie_id, amount="7.00",
        )
        self.handler.update_order_status(order_id, "refunding", self.cookie_id, context="F6 测试")
        self.assertEqual(self.db.get_order_pre_refund_status(order_id), "shipped",
                         "正常路径应记录真实的退款前状态，而不是兜底值")

    def test_refund_cancel_escapes_refunding_without_history(self):
        order_id = "TEST-F6-CANCEL-0001"
        # 同样先清空 pre_refund_status，确保走的是"拿不到上一次状态"的分支
        self.db.insert_or_update_order(
            order_id=order_id, item_id="ITEM-F6", buyer_id="444",
            order_status="refunding", cookie_id=self.cookie_id, amount="7.00",
            clear_pre_refund_status=True,
        )
        self.handler.update_order_status(order_id, "refund_cancelled", self.cookie_id, context="F6 测试")
        row = self.db.get_order_by_id(order_id) or {}
        final_status = row.get("order_status")
        self.assertNotEqual(final_status, "refunding",
                            "★ 退款撤销后不得仍停留在 refunding（旧行为就是这样卡死的）")
        self.assertEqual(final_status, self.handler.PRE_REFUND_FALLBACK_STATUS)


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
