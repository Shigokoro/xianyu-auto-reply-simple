# -*- coding: utf-8 -*-
"""P6 守卫（2026-10-13）：recent-orders 列表短 TTL 复用。

实测背景：`_platform_status_fallback` 为**每一单**调用 `fetch_platform_order_status`，
每次都新建浏览器 + 抓 2 页列表（≈12 秒/单），而对 30 笔以外的老单**注定查不到**
（日志：订单接口兜底未在前 30 笔订单中找到 …）。带详情的一次 4 单对账因此要 80 秒。

判据只取**非注释代码行**。
"""
import ast
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _fn(src, tree, name):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(src, node) or ''
    return ''


def _code_only(text):
    return '\n'.join(ln for ln in text.splitlines() if not ln.strip().startswith('#'))


class TestRecentOrdersCache(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with io.open(os.path.join(ROOT, 'XianyuAutoAsync.py'), encoding='utf-8') as handle:
            cls.src = handle.read()
        cls.tree = ast.parse(cls.src)

    def test_fallback_uses_cached_list_fetch(self):
        body = _code_only(_fn(self.src, self.tree, 'fetch_platform_order_status'))
        self.assertTrue(body, '缺少 fetch_platform_order_status')
        self.assertIn('fetch_recent_orders_cached(', body, '列表抓取必须走缓存版本')
        self.assertNotIn('OrderHistoryPageFetcher(', body,
                         '★ 不得在该函数内直接新建 fetcher（那就是"每单一个浏览器"的根因）')
        self.assertIn('订单接口兜底查询失败', body, '失败语义必须保持（仍要打这条告警）')

    def test_cache_helper_contract(self):
        body = _code_only(_fn(self.src, self.tree, 'fetch_recent_orders_cached'))
        self.assertTrue(body, '缺少 fetch_recent_orders_cached')
        self.assertIn('_RECENT_ORDERS_CACHE_TTL', body, '必须使用 TTL 常量')
        self.assertIn('_recent_orders_cache', body, '必须读写缓存')
        # 命中条件里必须比较 max_orders，避免用"更小的列表"回答"更大的请求"
        self.assertIn("cached.get('max_orders')", body, '命中条件必须比较 max_orders')
        # 缓存写入必须在抓取之后（不能先写空缓存，否则会把失败也缓存成"最近没订单"）
        self.assertLess(body.find('fetch_recent_orders(max_orders=safe_limit)'),
                        body.find("'result': result or {}"),
                        '必须先抓取成功再写缓存')
        self.assertIn('await fetcher.close()', body, '新建的 fetcher 必须关闭（否则泄漏浏览器）')

    def test_ttl_is_bounded_and_short(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if getattr(tgt, 'attr', '') == '_RECENT_ORDERS_CACHE_TTL' or getattr(tgt, 'id', '') == '_RECENT_ORDERS_CACHE_TTL':
                        ttl = ast.literal_eval(node.value)
                        self.assertGreater(ttl, 0)
                        self.assertLessEqual(ttl, 300.0,
                                             'TTL 必须短（列表是发货决策依据，不能长期陈旧）')
                        return
        self.fail('缺少 _RECENT_ORDERS_CACHE_TTL 常量')


if __name__ == '__main__':
    unittest.main()
