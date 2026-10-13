# -*- coding: utf-8 -*-
"""P1 守卫（2026-10-13）：历史订单详情抓取**批量复用同一只浏览器**。

实测：逐单新建并关闭整只浏览器 6–9 秒/单（按日对账 4 单 = 55 秒，占 73 秒的 75%）。
改法：`fetch_order_detail_simple` 支持传入 `reuse_fetcher`（复用时不在这里关闭）；
`fetch_order_detail_info` 支持 `detail_fetcher` 透传；同步作业整批建一只、整批结束关一次。

判据只取**非注释代码行** —— 注释里会引用旧写法说明来龙去脉，那不是判据。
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


def _code_only(segment):
    return '\n'.join(ln for ln in segment.splitlines() if not ln.strip().startswith('#'))


class TestBatchDetailFetchReuse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srcs = {}
        for name in ('XianyuAutoAsync.py', 'reply_server.py', 'utils/order_detail_fetcher.py'):
            with io.open(os.path.join(ROOT, name), encoding='utf-8') as handle:
                cls.srcs[name] = handle.read()

    def test_simple_fetcher_supports_reuse_without_closing_it(self):
        src = self.srcs['utils/order_detail_fetcher.py']
        fn = _fn_source(src, ast.parse(src), 'fetch_order_detail_simple')
        self.assertTrue(fn, '缺少 fetch_order_detail_simple')
        self.assertIn('reuse_fetcher', fn, '必须支持传入可复用的 fetcher')
        code = _code_only(fn)
        # 关闭必须只在「自己创建的那只」上发生 —— 否则复用方下一单会拿到已关闭的浏览器
        self.assertIn('owns_fetcher', code, '必须区分「自己创建」与「复用」')
        close_line = [ln for ln in code.splitlines() if 'await fetcher.close()' in ln]
        self.assertEqual(len(close_line), 1, '只允许一处关闭')
        guard_index = code.find('if owns_fetcher:')
        self.assertNotEqual(guard_index, -1, '关闭必须被 owns_fetcher 判定包住')
        self.assertLess(guard_index, code.find('await fetcher.close()'),
                        '关闭必须在 owns_fetcher 判定之内')

    def test_order_detail_info_passes_fetcher_through(self):
        src = self.srcs['XianyuAutoAsync.py']
        fn = _fn_source(src, ast.parse(src), 'fetch_order_detail_info')
        self.assertTrue(fn, '缺少 fetch_order_detail_info')
        self.assertIn('detail_fetcher=None', fn, '签名必须支持 detail_fetcher 注入')
        self.assertIn('reuse_fetcher=detail_fetcher', _code_only(fn),
                      '必须把注入的 fetcher 透传给 fetch_order_detail_simple')

    def test_sync_job_creates_one_fetcher_and_closes_once(self):
        src = self.srcs['reply_server.py']
        fn = _fn_source(src, ast.parse(src), '_run_order_history_sync_job')
        self.assertTrue(fn, '缺少 _run_order_history_sync_job')
        code = _code_only(fn)
        self.assertIn('batch_detail_fetcher = OrderDetailFetcher(', code,
                      '整批必须只建一只浏览器')
        self.assertIn('detail_fetcher=batch_detail_fetcher', code, '必须传给详情抓取')
        self.assertIn('await batch_detail_fetcher.close()', code, '整批结束必须关闭一次')
        # 建在候选循环之前、关在 finally 里
        self.assertLess(code.find('batch_detail_fetcher = OrderDetailFetcher('),
                        code.find('for candidate in candidates:'),
                        '必须在候选循环之前创建（否则等于逐单新建）')
        self.assertLess(code.find('for candidate in candidates:'),
                        code.find('await batch_detail_fetcher.close()'),
                        '必须在整批结束后才关闭')
        self.assertIn('except Exception as batch_fetcher_error', code,
                      '创建失败必须回退（不能让对账整体失败）')


if __name__ == '__main__':
    unittest.main()
