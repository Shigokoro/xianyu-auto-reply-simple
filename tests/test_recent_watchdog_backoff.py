# -*- coding: utf-8 -*-
"""P5 守卫（2026-10-13）：近期订单巡检的**空闲退避**（减负，不是加频）。

背景：巡检每 15 分钟无条件拉一次平台订单列表（2 页浏览器），实测约 96 轮/天。
平台侧风控阈值不可知 ⇒ 目标只是**降低触达量**，且必须**优先保证发货时效**：
  只在"列表指纹与上轮完全相同 + 无 pending_ship 候选"时才退避（900 → 1800 → 3600 秒），
  任何变化或有单可发 ⇒ 立即回到 900 秒。
"""
import ast
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _code_only(text):
    return '\n'.join(ln for ln in text.splitlines() if not ln.strip().startswith('#'))


class TestWatchdogBackoffStructure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with io.open(os.path.join(ROOT, 'XianyuAutoAsync.py'), encoding='utf-8') as handle:
            cls.src = handle.read()
        cls.tree = ast.parse(cls.src)

    def _fn(self, name):
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                return ast.get_source_segment(self.src, node) or ''
        return ''

    def test_interval_helper_exists_with_three_tiers(self):
        body = _code_only(self._fn('_recent_order_watchdog_interval'))
        self.assertTrue(body, '缺少 _recent_order_watchdog_interval')
        for value in ('900.0', '1800.0', '3600.0'):
            self.assertIn(value, body, '缺少退避档位 %s' % value)
        self.assertIn('_recent_order_watchdog_idle_cycles', body, '必须以空闲计数为输入')

    def test_recover_updates_idle_cycles_conservatively(self):
        body = _code_only(self._fn('_recover_recent_missing_orders'))
        self.assertTrue(body)
        self.assertIn('has_pending_candidate', body, '必须识别"有 pending_ship 候选"')
        self.assertIn('_recent_order_watchdog_last_fingerprint', body, '必须存列表指纹')
        # 关键语义：有单可发 或 指纹变化 ⇒ 归零（不得退避）
        self.assertIn('if has_pending_candidate or fingerprint !=', body,
                      '★ 退避前提必须是「无单可发 且 列表无变化」')
        self.assertIn('self._recent_order_watchdog_idle_cycles = 0', body, '必须能归零')

    def test_loop_uses_helper_not_literal(self):
        hits = [ln for ln in _code_only(self.src).splitlines()
                if 'last_recent_order_recovery' in ln]
        self.assertTrue(hits, '找不到巡检节流判断')
        joined = '\n'.join(hits)
        self.assertIn('self._recent_order_watchdog_interval()', joined,
                      '★ 节流必须由空闲退避决定，不能再写死 900')
        self.assertNotIn('> 900:', joined, '不得再保留写死的 900 秒节流')
        # 调用点契约（既有用例也依赖）：窗口仍为 30
        self.assertIn('_recover_recent_missing_orders(max_orders=30)', self.src,
                      '调用点窗口必须保持 30（F10 实证：10 单窗口会把延迟收货的单挤出去）')


if __name__ == '__main__':
    unittest.main()
