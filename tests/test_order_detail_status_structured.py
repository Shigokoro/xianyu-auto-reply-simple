# -*- coding: utf-8 -*-
"""P4 守卫（2026-10-13）：订单状态从**结构化响应**取，不再只靠 DOM。

实证背景（只读探针 `_xianyu-probe/p4_status_probe.py`，订单 3316802845065004668）：
    mtop.idle.web.trade.order.detail 响应体里平台**自带**状态：
        $.data.status                 = "4"
        $.data.utArgs.orderStatus     = "4"
        $.data.utArgs.orderStatusName = "买家已确认收货，交易成功"
    而同一页面 DOM 解析三条路全空：
        订单状态解析候选: selector=unknown (empty), button=unknown ([]), button_group=unknown
        → 无法获取订单状态
    ⇒ 平台明确给出的状态被丢掉，详情状态恒为 unknown（连带老单的平台兜底也救不回）。
    这份响应本来就被解析（金额/规格都取自它），状态只是顺手多取一个字段。

判据说明：断言源码时只取**非注释代码行**（注释里逐字引用旧写法曾把守卫判红）。
"""
import ast
import asyncio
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


# 探针实测到的响应形状（只保留与状态有关的字段，其余从略）
OBSERVED_PAYLOAD = {
    'api': 'mtop.idle.web.trade.order.detail',
    'ret': ['SUCCESS::调用成功'],
    'data': {
        'orderId': '3316802845065004668',
        'status': '4',
        'utArgs': {
            'orderStatus': '4',
            'orderStatusName': '买家已确认收货，交易成功',
        },
        'components': [{'data': {'priceInfo': {'amount': {'value': '6.00'}}}}],
    },
}


class TestPlatformStatusNameNormalization(unittest.TestCase):
    """名称→本地状态：只认保守关键字，未知一律 None。"""

    def test_known_names(self):
        from utils.order_history_sync import normalize_platform_status_name as normalize

        self.assertEqual(normalize('买家已确认收货，交易成功'), 'completed')
        self.assertEqual(normalize('交易成功'), 'completed')
        self.assertEqual(normalize('部分发货'), 'partial_success')
        self.assertEqual(normalize('退款撤销'), 'refund_cancelled')
        self.assertEqual(normalize('等待买家付款'), 'pending_payment')
        self.assertEqual(normalize('交易关闭'), 'cancelled')
        # 生产实测文案（2026-10-13 16:09 对账，订单 3316981044035023495）：
        #   捕获订单状态名称但未归一（保守跳过）: name=因交易超时，系统关闭了该笔交易
        # ⇒ 补 '关闭了该笔交易'（过去式、无歧义）。不补裸 '关闭'：'关闭倒计时' 之类会被误判。
        self.assertEqual(normalize('因交易超时，系统关闭了该笔交易'), 'cancelled')

    def test_bare_close_keyword_is_not_used(self):
        """裸 '关闭' 不得作为判据（会把“即将关闭”误判成已关闭）。"""
        from utils.order_history_sync import normalize_platform_status_name as normalize

        self.assertIsNone(normalize('剩余 12 小时自动关闭倒计时'))

    def test_unknown_names_stay_none(self):
        from utils.order_history_sync import normalize_platform_status_name as normalize

        # '退款成功' 与 '退款中' 是**两回事**：前者钱已退完，本函数不猜
        self.assertIsNone(normalize('退款成功'))
        # 平台换文案 → 必须保持 None（宁可不写，也不写错），并靠日志留痕
        self.assertIsNone(normalize('平台新文案ABC'))
        self.assertIsNone(normalize(''))
        self.assertIsNone(normalize(None))

    def test_alias_layer_unchanged_and_composite_now_works(self):
        from utils.order_history_sync import normalize_order_history_status as normalize

        # 原精确别名层不受影响
        self.assertEqual(normalize('已发货'), 'shipped')
        self.assertEqual(normalize('交易关闭'), 'cancelled')
        # 组合句此前一律 None，现由关键字层兜住
        self.assertEqual(normalize('买家已确认收货，交易成功'), 'completed')
        self.assertEqual(normalize('等待卖家发货'), 'pending_ship')


class _StubPage:
    async def query_selector(self, selector):
        return None


class TestStructuredStatusFallback(unittest.TestCase):
    """DOM 全 unknown 时，_get_order_status 回落到结构化响应状态。"""

    def _make_fetcher(self):
        from utils.order_detail_fetcher import OrderDetailFetcher

        fetcher = OrderDetailFetcher(cookie_string='unb=1; _m_h5_tk=test', headless=True, cookie_id_for_log='test')

        async def _browser_ok():
            return True

        async def _no_texts(*args, **kwargs):
            return []

        async def _no_body():
            return ''

        async def _no_wait(timeout=0.0):
            return None

        fetcher._check_browser_status = _browser_ok
        fetcher._collect_texts_by_selectors = _no_texts
        fetcher._get_page_text = _no_body
        fetcher._wait_for_response_capture_tasks = _no_wait
        fetcher.page = _StubPage()
        return fetcher

    @staticmethod
    def _candidates(*items):
        return list(items)

    def test_falls_back_to_structured_status(self):
        fetcher = self._make_fetcher()
        fetcher._captured_status_candidates = self._candidates(
            {'key': 'status', 'status': 'unknown', 'status_code': '4', 'status_name': '',
             'score': 30, 'path': '$.data.status'},
            {'key': 'orderStatusName', 'status': 'completed', 'status_code': '',
             'status_name': '买家已确认收货，交易成功', 'score': 120,
             'path': '$.data.utArgs.orderStatusName'},
        )
        status = asyncio.run(fetcher._get_order_status())
        self.assertEqual(status, 'completed')
        self.assertEqual(fetcher._last_order_status_source, 'structured_response')

    def test_unmapped_name_is_not_guessed(self):
        """只有数字码 / 未归一名称时不写库：仍返回 unknown，且不得误判成登录墙。"""
        fetcher = self._make_fetcher()
        fetcher._captured_status_candidates = self._candidates(
            {'key': 'status', 'status': 'unknown', 'status_code': '4', 'status_name': '',
             'score': 30, 'path': '$.data.status'},
            {'key': 'orderStatusName', 'status': 'unknown', 'status_code': '',
             'status_name': '平台新文案ABC', 'score': 120, 'path': '$.data.utArgs.orderStatusName'},
        )
        status = asyncio.run(fetcher._get_order_status())
        self.assertEqual(status, 'unknown')
        self.assertNotEqual(fetcher._last_order_status_source, 'structured_response')

    def test_no_candidates_keeps_previous_behaviour(self):
        fetcher = self._make_fetcher()
        fetcher._captured_status_candidates = []
        status = asyncio.run(fetcher._get_order_status())
        self.assertEqual(status, 'unknown')

    def test_payload_extraction_matches_observed_shape(self):
        fetcher = self._make_fetcher()
        candidates = fetcher._extract_status_candidates_from_payload(
            OBSERVED_PAYLOAD,
            path='response[https://h5api.m.goofish.com/h5/mtop.idle.web.trade.order.detail/1.0/]',
        )
        self.assertTrue(candidates, '实测载荷必须能抽到状态候选')
        by_key = {}
        for candidate in candidates:
            by_key.setdefault(candidate['key'], candidate)
        # 数字码：只留档，不当状态用
        self.assertEqual(by_key['status']['status_code'], '4')
        self.assertEqual(by_key['status']['status'], 'unknown')
        self.assertEqual(by_key['orderStatus']['status_code'], '4')
        # 名称：归一成 completed，且 utArgs 路径加权高于 data.status
        self.assertEqual(by_key['orderStatusName']['status'], 'completed')
        self.assertGreater(by_key['orderStatusName']['score'], by_key['status']['score'])
        # 最佳候选即 completed
        fetcher._captured_status_candidates.extend(candidates)
        self.assertEqual(fetcher._get_best_captured_status(), 'completed')

    def test_extraction_is_bounded_and_safe(self):
        fetcher = self._make_fetcher()
        deep = current = {}
        for _ in range(30):
            current['nest'] = {}
            current = current['nest']
        current['orderStatus'] = '已发货'
        # 深到超过遍历深度上限 ⇒ 不抽取（不得递归爆栈）
        self.assertEqual(
            fetcher._extract_status_candidates_from_payload(deep, path='response[deep]'),
            [],
        )
        self.assertEqual(fetcher._extract_status_candidates_from_payload(None, path='response[none]'), [])


class TestStructuredStatusWiring(unittest.TestCase):
    """code-only 守卫：采集与回落必须挂在**真正跑的那条路**上。"""

    @classmethod
    def setUpClass(cls):
        with io.open(os.path.join(ROOT, 'utils', 'order_detail_fetcher.py'), encoding='utf-8') as handle:
            cls.src = handle.read()
        cls.tree = ast.parse(cls.src)

    def test_response_handler_captures_status(self):
        body = _code_only(_fn(self.src, self.tree, '_process_order_detail_response'))
        self.assertTrue(body, '缺少 _process_order_detail_response')
        self.assertIn('_extract_status_candidates_from_payload(', body,
                      '响应处理里必须采集状态候选（该响应本来就被解析）')

    def test_get_order_status_uses_fallback_before_giving_up(self):
        body = _code_only(_fn(self.src, self.tree, '_get_order_status'))
        self.assertTrue(body, '缺少 _get_order_status')
        fallback_at = body.find('_get_best_captured_status(')
        self.assertGreaterEqual(fallback_at, 0, '状态解析必须回落到结构化响应')
        # 锚点别选“无法获取订单状态”的**首次**出现：函数开头就有一句
        # `浏览器状态异常，无法获取订单状态`（浏览器不可用时返回），拿它当判据会错判。
        # 真正要守住的是：回落必须早于“判定登录墙 / 彻底放弃”这两条放弃路径。
        self.assertLess(
            fallback_at,
            body.find('_detect_login_wall('),
            '回落必须发生在登录墙判定之前（拿到过该订单响应就不是登录墙）',
        )
        self.assertLess(
            fallback_at,
            body.rfind('无法获取订单状态'),
            '回落必须发生在“彻底放弃”之前',
        )

    def test_candidates_cleared_per_order(self):
        body = _code_only(_fn(self.src, self.tree, '_reset_amount_capture'))
        self.assertIn('_captured_status_candidates = []', body,
                      '切换订单必须清空状态候选，否则会把上一单的状态带过来')

    def test_no_second_copy_of_status_extraction(self):
        """同名定义只允许一份（工作区 §11：改错被覆盖的那份等于没改）。"""
        names = [
            node.name for node in ast.walk(self.tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        for name in ('_extract_status_candidates_from_payload', '_get_best_captured_status', '_get_order_status'):
            self.assertEqual(names.count(name), 1, f'{name} 必须只有一份定义')


if __name__ == '__main__':
    unittest.main()
