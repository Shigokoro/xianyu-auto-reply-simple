# -*- coding: utf-8 -*-
"""发货幂等（#12）源码守卫 —— 2026-10-12 用户批准，判据由用户给出。

用户原话：「需要获取订单状态，基于状态判定需不需要发货」。
为什么不能用自身的 sent/finalized 当唯一依据：sent 只代表"帧被平台接受"、不代表送达；
订单状态才是平台的权威事实。实测 order_status 分布：
  unknown 146 / completed 55 / shipped 13 / cancelled 8 / refunding 2 / pending_ship 1
⇒ unknown 占多数，所以必须有"回退到自身记录"的第二层，否则会误伤大量正常订单。

本用例钉三件事：① 判据用订单状态；② unknown 有回退；③ **判定必须在发送之前**。
"""
import ast
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DeliveryIdempotencyTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        path = os.path.join(ROOT, "XianyuAutoAsync.py")
        cls.src = io.open(path, encoding="utf-8").read()
        cls.tree = ast.parse(cls.src)

    def _fn(self, name):
        for n in ast.walk(self.tree):
            if isinstance(n, ast.FunctionDef) and n.name == name:
                return n
        return None

    def test_resolver_uses_order_status(self):
        fn = self._fn("_resolve_delivery_need")
        self.assertIsNotNone(fn, "缺少 _resolve_delivery_need（幂等判据）")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("get_order_by_id", body, "必须读订单真实状态，而不是只看自身记录")
        self.assertIn("order_status", body, "判据必须是 order_status")

    def test_no_send_statuses_cover_refund_and_shipped(self):
        cls_node = None
        for n in ast.walk(self.tree):
            if not isinstance(n, ast.Assign):
                continue
            if any(getattr(t, "id", "") == "_DELIVERY_STATUS_NO_SEND" for t in n.targets):
                cls_node = n
                break
        self.assertIsNotNone(cls_node, "缺少 _DELIVERY_STATUS_NO_SEND 常量")
        # ★ 形状无关地取字符串常量：值是 frozenset({...}) **调用**，不是集合字面量 ——
        #   第一版按 .elts 取，得到空列表而误报失败（又一次「测错形状」）。
        vals = [c.value for c in ast.walk(cls_node.value)
                if isinstance(c, ast.Constant) and isinstance(c.value, str)]
        for need in ("shipped", "completed", "cancelled", "refunding"):
            self.assertIn(need, vals, "「" + need + "」必须算作无需发货")

    def test_unknown_falls_back_to_own_record(self):
        fn = self._fn("_resolve_delivery_need")
        body = ast.get_source_segment(self.src, fn) or ""
        self.assertIn("get_delivery_finalization_state", body,
                      "unknown 占多数（146/225），必须有回退到自身记录的第二层，否则误伤正常订单")

    def test_check_happens_before_send(self):
        """★ 顺序即正确性：判定必须在 send_delivery_steps_once **之前**。"""
        fn = None
        for n in ast.walk(self.tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                seg = ast.get_source_segment(self.src, n) or ""
                if "send_delivery_steps_once(" in seg and "sent_ok = await" in seg:
                    fn = n
        self.assertIsNotNone(fn, "未找到调用 send_delivery_steps_once 的函数")
        seg = ast.get_source_segment(self.src, fn) or ""
        # 判定既可能直接调 _resolve_delivery_need，也可能经由共用门 _delivery_allowed_or_skip
        # （2026-10-12 抽 helper 后就是后者）—— 两者都算，取最早出现的那个。
        _cands = [p for p in (seg.find("_delivery_allowed_or_skip("),
                              seg.find("_resolve_delivery_need(")) if p != -1]
        pos_check = min(_cands) if _cands else -1
        pos_send = seg.find("sent_ok = await self.send_delivery_steps_once(")
        self.assertNotEqual(pos_check, -1, "该函数里没有幂等判定 —— 会重复发货")
        self.assertLess(pos_check, pos_send,
                        "幂等判定必须在发送之前 —— 发出去就撤不回来了")

    def test_all_send_paths_use_the_shared_helper(self):
        """★ 三条真实发送路径必须都过同一个门（_delivery_allowed_or_skip）。

        2026-10-12 实测：真实发货路径共 **3 条**，最初只覆盖 1 条 ⇒ **实时主路没有保护** ✗。
        本用例把"覆盖率"钉死；将来新增第 4 条路，这里会红（同 test_no_untracked_tasks 的思路）。
        """
        funcs = [n for n in ast.walk(self.tree)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        send_funcs = []
        for f in funcs:
            seg = ast.get_source_segment(self.src, f) or ""
            if ("_send_delivery_steps(" in seg or "send_delivery_steps_once(" in seg) \
                    and f.name not in ("_send_delivery_steps", "send_delivery_steps_once"):
                send_funcs.append((f.name, "_delivery_allowed_or_skip(" in seg))
        self.assertTrue(send_funcs, "未找到任何发送路径（结构变了请同步本用例）")
        missing = [n for n, ok in send_funcs if not ok]
        self.assertEqual(missing, [],
                         "这些发送路径没过幂等门（会重复发货）: %s" % missing)


if __name__ == "__main__":
    unittest.main(verbosity=2)