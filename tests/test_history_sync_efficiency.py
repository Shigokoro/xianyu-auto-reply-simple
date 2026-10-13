# -*- coding: utf-8 -*-
"""P2/P3 守卫（2026-10-13）：历史订单同步的**平台触达量**。

P2：列表翻页提前停止 —— 只要**本页扫描完**且出现"早于时间范围"的条目，范围即已越过，应停止翻页。
    旧条件要求整页全部早于范围（过严）：实测第 4 页是「2 单命中 + 18 单早于范围」，仍白抓第 5 页（3.8 秒）。
P3：默认**只对状态**不抓详情 —— 实测 73 秒里 55 秒（75%）花在逐单详情；显式 fetch_details=true 才抓。

判据只取**非注释代码行**。
"""
import ast
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _code_only(text):
    return '\n'.join(ln for ln in text.splitlines() if not ln.strip().startswith('#'))


class TestHistorySyncEfficiency(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with io.open(os.path.join(ROOT, 'utils/order_history_sync.py'), encoding='utf-8') as handle:
            cls.sync_src = handle.read()
        with io.open(os.path.join(ROOT, 'reply_server.py'), encoding='utf-8') as handle:
            cls.server_src = handle.read()
        cls.sync_tree = ast.parse(cls.sync_src)
        cls.server_tree = ast.parse(cls.server_src)

    def _fn(self, tree, src, name):
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                return ast.get_source_segment(src, node) or ''
        return ''

    def test_p2_early_stop_on_crossing_range(self):
        body = self._fn(self.sync_tree, self.sync_src, 'fetch_recent_orders')
        self.assertTrue(body, '缺少 fetch_recent_orders')
        code = _code_only(body)
        self.assertIn('stopped_by_range = True', code)
        # 旧条件必须消失：要求整页全部早于范围
        self.assertNotIn('page_before_count == page_scanned_count', code,
                         '★ 过严的停止条件必须去掉，否则会白抓已越过范围的下一页')
        # 新条件：出现 before 条目即停；unknown_anchor 存在时不提前停
        self.assertIn('page_before_count > 0', code, '必须出现"早于范围"即可停止')
        self.assertIn('page_unknown_count == 0', code,
                      '锚点时间未知时不得提前停止（否则可能漏单）')

    def test_p3_details_are_opt_in(self):
        tree = self.server_tree
        # 模型默认值
        default_false = False
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == 'OrderHistorySyncRequest':
                for stmt in node.body:
                    if isinstance(stmt, ast.AnnAssign) and getattr(stmt.target, 'id', '') == 'fetch_details':
                        default_false = isinstance(stmt.value, ast.Constant) and stmt.value.value is False
        self.assertTrue(default_false, '★ OrderHistorySyncRequest.fetch_details 默认必须为 False')
        code = _code_only(self.server_src)
        self.assertNotIn("request_data.get('fetch_details', True)", code,
                         '★ 不得再有默认 True 的兜底（会让"只对状态"失效）')
        self.assertGreaterEqual(code.count("request_data.get('fetch_details', False)"), 2,
                                '接口侧与作业侧兜底都必须默认 False')
        job = _code_only(self._fn(tree, self.server_src, '_run_order_history_sync_job'))
        self.assertIn('if fetch_details:', job, '详情抓取必须仍受开关控制（显式开启时行为不变）')


if __name__ == '__main__':
    unittest.main()
