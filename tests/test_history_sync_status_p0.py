# -*- coding: utf-8 -*-
"""P0 守卫（2026-10-13）：历史订单同步的**状态正确性**。

背景（实测）：按日期对账跑一次 73 秒、扫 100 单命中 4 单，但**状态字段一个都没更新** ——
因为 4 单的详情页状态解析全部 unknown（selector/button/body 三路候选全空），
而同步作业的写法是 `if not fetch_details or not detail_saved:` 才回写**列表候选** ——
详情"成功"就把列表里那份**带平台状态**的数据丢弃了。

本组断言把"列表候选必须一律落库""列表状态必须过状态机"钉死。
"""
import ast
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _fn_source(src, tree, name):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(src, node) or ''
    return ''


class TestHistorySyncStatusP0(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = os.path.join(ROOT, 'reply_server.py')
        with io.open(cls.path, encoding='utf-8') as handle:
            cls.src = handle.read()
        cls.tree = ast.parse(cls.src)

    def test_list_candidate_is_always_saved(self):
        """列表候选必须**无条件**落库（它带平台 order_status）。"""
        body = _fn_source(self.src, self.tree, '_run_order_history_sync_job')
        self.assertTrue(body, '缺少 _run_order_history_sync_job')
        # 只判**代码**行：注释里会（也应该）引用旧写法来说明来龙去脉，不能当判据。
        code = '\n'.join(ln for ln in body.splitlines() if not ln.strip().startswith('#'))
        self.assertIn('_save_history_order_candidate(', code, '必须回写列表候选')
        self.assertNotIn(
            'if not fetch_details or not detail_saved', code,
            '★ 不得再让"详情成功"跳过列表回写 —— 详情状态解析 unknown 时会导致状态零更新',
        )
        # 落库失败仍要有告警（保留原有可观测性）
        self.assertIn('基础信息写库失败', code)

    def test_candidate_status_goes_through_state_machine(self):
        """列表状态写库前必须过状态机（禁止把本地终态降级）。"""
        body = _fn_source(self.src, self.tree, '_save_history_order_candidate')
        self.assertTrue(body, '缺少 _save_history_order_candidate')
        self.assertIn('_is_valid_status_transition', body,
                      '★ 列表状态必须过状态机判定，否则可能把 completed/cancelled 降级回 shipped')
        self.assertLess(body.find('_is_valid_status_transition'), body.find('insert_or_update_order'),
                        '状态机校验必须在写库之前')
        self.assertIn('normalized_status = None', body,
                      '非法转移时应放弃写状态（保留本地状态，仅更新其它字段）')
        # ★ 同状态必须静默跳过：_is_valid_status_transition(current, current) 为 False，
        #   若直接走判定分支，会打出误导性的"状态机拒绝"告警（实测 2026-10-13 15:03 误报 3 条）。
        self.assertIn('current_status == normalized_status', body,
                      '必须先判「同状态」并静默跳过，再判状态机转移')
        self.assertLess(body.find('current_status == normalized_status'),
                        body.find('_is_valid_status_transition'),
                        '「同状态」判定必须在状态机判定之前')


if __name__ == '__main__':
    unittest.main()
