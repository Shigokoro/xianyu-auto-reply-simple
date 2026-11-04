# -*- coding: utf-8 -*-
"""发货发现延迟上限守卫（2026-11-04）。

背景（生产实测，见 XianyuAutoAsync._RECENT_ORDER_WATCHDOG_INTERVAL 注释）：
近期订单巡检是**唯一**的新订单发现路径（2026-11-04 当日 `检测到自动发货触发消息` = 0，
3 笔发货全部 `reason=recent_order_watchdog …`）。因此巡检间隔**就是**发货延迟上限：

  - 10-13 之前固定 900 秒：DB 实测 paid_at → sent_at 最大 14 分钟；
  - 10-13 上线 P5「空闲退避」(900→1800→3600)：10-29 48 分、11-01 46/59 分、11-04 49/50 分。

本用例钉死三条不变量，防止再次把「减负」做成「拖延发货」：
  1. 间隔必须是**常量**且 ≤ 900 秒（不允许按空闲/指纹退避）；
  2. 源码里不得再出现空闲计数 / 指纹状态（退避的载体）；
  3. 调用点窗口仍为 30（F10：10 单窗口会把延迟收货的单挤出视野）。
"""
import ast
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_INTERVAL_SECONDS = 900.0


def _code_only(text):
    return '\n'.join(ln for ln in text.splitlines() if not ln.strip().startswith('#'))


class TestWatchdogLatencyBudget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with io.open(os.path.join(ROOT, 'XianyuAutoAsync.py'), encoding='utf-8') as handle:
            cls.src = handle.read()
        cls.tree = ast.parse(cls.src)

    def _class(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ClassDef):
                return node
        raise AssertionError('找不到 XianyuAutoAsync 类')

    def _fn(self, name):
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                return node
        return None

    def test_interval_constant_within_budget(self):
        """间隔必须是常量字面量，且 ≤ 900 秒（它就是发货延迟上限）。"""
        value = None
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == '_RECENT_ORDER_WATCHDOG_INTERVAL':
                        value = ast.literal_eval(node.value)
        self.assertIsNotNone(value, '缺少 _RECENT_ORDER_WATCHDOG_INTERVAL 常量')
        self.assertLessEqual(
            float(value), MAX_INTERVAL_SECONDS,
            '★ 巡检间隔 %s 秒超过发货延迟上限 %s 秒' % (value, MAX_INTERVAL_SECONDS),
        )
        self.assertGreater(float(value), 0.0)

    def test_interval_helper_has_no_backoff_tiers(self):
        """间隔函数只返回常量，不得再出现 1800/3600 档位。"""
        node = self._fn('_recent_order_watchdog_interval')
        self.assertIsNotNone(node, '缺少 _recent_order_watchdog_interval')
        body = _code_only(ast.get_source_segment(self.src, node) or '')
        self.assertIn('_RECENT_ORDER_WATCHDOG_INTERVAL', body, '必须读取常量')
        for tier in ('1800.0', '3600.0', 'idle_cycles'):
            self.assertNotIn(tier, body, '★ 不得重新引入退避档位/空闲计数: %s' % tier)

    def test_no_idle_backoff_state_in_recovery(self):
        """巡检实现里不得再写入空闲计数或列表指纹。"""
        node = self._fn('_recover_recent_missing_orders')
        self.assertIsNotNone(node)
        body = _code_only(ast.get_source_segment(self.src, node) or '')
        for marker in ('_recent_order_watchdog_idle_cycles', '_recent_order_watchdog_last_fingerprint'):
            self.assertNotIn(marker, body, '★ 退避状态 %s 必须已被移除' % marker)

    def test_loop_throttle_uses_helper(self):
        """主循环节流必须走该间隔函数（单一来源），不得写死别的数值。"""
        hits = [ln for ln in _code_only(self.src).splitlines()
                if 'last_recent_order_recovery' in ln]
        self.assertTrue(hits, '找不到巡检节流判断')
        joined = '\n'.join(hits)
        self.assertIn('> self._recent_order_watchdog_interval()', joined,
                      '节流必须由 _recent_order_watchdog_interval() 决定')

    def test_call_site_keeps_30_window(self):
        self.assertIn('_recover_recent_missing_orders(max_orders=30)', self.src,
                      '调用点窗口必须保持 30（F10 实证：10 单窗口会把延迟收货的单挤出去）')


if __name__ == '__main__':
    unittest.main()
