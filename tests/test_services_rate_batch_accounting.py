"""方案 C3 第五刀·第 15 段：services/rate_batch.py 的账号级记账回归测试。

双跑对拍：把路由里那 10 处内联记账原样抄进本文件逐字面比较。
重点钉住三件事：
  1. **跳过 vs 失败**的分类（skipped_count/total_skipped vs failed_count/total_failed）
     与日志 status（skipped / missing_template / cookie_expired）—— 它们决定运维在
     日志页看到的分类，写错没有任何测试会发现；
  2. 「没有待评价订单」那条的日志文案**没有**「跳过/失败」前缀（其余三条有），别统一；
  3. ★ 只有「没有待评价订单」会把 account_result['success'] 置 True，其余三条不置
     （原实现如此：success 的默认值是 None/False，路由靠 message 表达原因）。
"""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import rate_batch as rb        # noqa: E402


# ================= 原代码（原样抄写） =================

def original_blocks(reason):
    """路由里四种提前结束的原文（返回 (account_result 改动, stats 改动, log 参数)）。"""
    return {
        'auto_comment_off': (
            lambda ar, st: (ar.update({'message': '未开启自动好评'}), ar.__setitem__('skipped_count', ar['skipped_count'] + 1),
                            st.__setitem__('total_skipped', st['total_skipped'] + 1)),
            ('skipped', '历史补评价跳过：未开启自动好评')),
        'no_template': (
            lambda ar, st: (ar.update({'message': '未设置激活的好评模板'}), ar.__setitem__('skipped_count', ar['skipped_count'] + 1),
                            st.__setitem__('total_skipped', st['total_skipped'] + 1)),
            ('missing_template', '历史补评价跳过：未设置激活的好评模板')),
        'no_cookie': (
            lambda ar, st: (ar.update({'message': '账号 Cookie 为空或不存在'}), ar.__setitem__('failed_count', ar['failed_count'] + 1),
                            st.__setitem__('total_failed', st['total_failed'] + 1)),
            ('cookie_expired', '历史补评价失败：账号 Cookie 为空或不存在')),
        'no_pending': (
            lambda ar, st: (ar.update({'message': '没有待评价订单', 'success': True}),
                            ar.__setitem__('skipped_count', ar['skipped_count'] + 1),
                            st.__setitem__('total_skipped', st['total_skipped'] + 1)),
            ('skipped', '历史补评价：没有待评价订单')),
    }[reason]


REASONS = [rb.OUTCOME_AUTO_COMMENT_OFF, rb.OUTCOME_NO_TEMPLATE,
           rb.OUTCOME_NO_COOKIE, rb.OUTCOME_NO_PENDING]


class TestOutcomeTable(unittest.TestCase):

    def test_table_covers_four_reasons(self):
        self.assertEqual(sorted(rb.ACCOUNT_OUTCOMES.keys()), sorted(REASONS))
        self.assertEqual(len(REASONS), 4)

    def test_apply_outcome_double_run(self):
        for reason in REASONS:
            orig, (want_status, want_log) = original_blocks(reason)
            ar0, st0 = rb.new_account_result('acc-1'), rb.new_stats('b1', 1)
            ar1, st1 = copy.deepcopy(ar0), copy.deepcopy(st0)
            orig(ar0, st0)
            spec = rb.apply_outcome(ar1, st1, reason)
            self.assertEqual(ar1, ar0, reason)
            self.assertEqual(st1, st0, reason)
            self.assertEqual((spec.log_status, spec.log_message), (want_status, want_log), reason)
            self.assertEqual(spec.message, ar1['message'], reason)

    def test_log_status_values(self):
        self.assertEqual(rb.ACCOUNT_OUTCOMES[rb.OUTCOME_AUTO_COMMENT_OFF].log_status, 'skipped')
        self.assertEqual(rb.ACCOUNT_OUTCOMES[rb.OUTCOME_NO_TEMPLATE].log_status, 'missing_template')
        self.assertEqual(rb.ACCOUNT_OUTCOMES[rb.OUTCOME_NO_COOKIE].log_status, 'cookie_expired')
        self.assertEqual(rb.ACCOUNT_OUTCOMES[rb.OUTCOME_NO_PENDING].log_status, 'skipped')

    def test_counter_and_total_pairs(self):
        self.assertEqual(rb.ACCOUNT_OUTCOMES[rb.OUTCOME_NO_COOKIE].counter, 'failed_count')
        self.assertEqual(rb.ACCOUNT_OUTCOMES[rb.OUTCOME_NO_COOKIE].total, 'total_failed')
        for r in (rb.OUTCOME_AUTO_COMMENT_OFF, rb.OUTCOME_NO_TEMPLATE, rb.OUTCOME_NO_PENDING):
            self.assertEqual(rb.ACCOUNT_OUTCOMES[r].counter, 'skipped_count', r)
            self.assertEqual(rb.ACCOUNT_OUTCOMES[r].total, 'total_skipped', r)

    def test_prefix_quirk_preserved(self):
        """★ 只有 no_pending 的日志文案没有「跳过/失败」前缀。"""
        self.assertTrue(rb.ACCOUNT_OUTCOMES[rb.OUTCOME_NO_PENDING].log_message
                        .startswith('历史补评价：'))
        for r in (rb.OUTCOME_AUTO_COMMENT_OFF, rb.OUTCOME_NO_TEMPLATE):
            self.assertTrue(rb.ACCOUNT_OUTCOMES[r].log_message.startswith('历史补评价跳过：'), r)
        self.assertTrue(rb.ACCOUNT_OUTCOMES[rb.OUTCOME_NO_COOKIE].log_message
                        .startswith('历史补评价失败：'))

    def test_only_no_pending_sets_success(self):
        for reason in REASONS:
            ar, st = rb.new_account_result('a'), rb.new_stats('b', 1)
            rb.apply_outcome(ar, st, reason)
            if reason == rb.OUTCOME_NO_PENDING:
                self.assertIs(ar['success'], True, reason)
            else:
                self.assertIsNot(ar['success'], True, '不该置 success: %s' % reason)


class TestAccounting(unittest.TestCase):

    def test_mark_account_failed_double_run(self):
        for msg in ('拉取失败', '', '处理异常: boom'):
            ar0, st0 = rb.new_account_result('a'), rb.new_stats('b', 2)
            ar1, st1 = copy.deepcopy(ar0), copy.deepcopy(st0)
            # 原代码（三处逐字面相同）
            ar0['message'] = msg
            ar0['failed_count'] += 1
            st0['total_failed'] += 1
            self.assertEqual(rb.mark_account_failed(ar1, st1, msg), msg)
            self.assertEqual((ar1, st1), (ar0, st0), msg)

    def test_apply_item_result(self):
        ar, st = rb.new_account_result('a'), rb.new_stats('b', 1)
        rb.apply_item_result(ar, st, True)
        self.assertEqual((ar['rated_count'], st['total_rated']), (1, 1))
        self.assertEqual((ar['failed_count'], st['total_failed']), (0, 0))
        rb.apply_item_result(ar, st, False)
        self.assertEqual((ar['failed_count'], st['total_failed']), (1, 1))

    def test_apply_item_result_does_not_touch_success(self):
        ar, st = rb.new_account_result('a'), rb.new_stats('b', 1)
        rb.apply_item_result(ar, st, True)
        self.assertIsNot(ar['success'], True, '单条成功不等于账号成功')

    def test_account_done_double_run(self):
        ar0, st0 = rb.new_account_result('a'), rb.new_stats('b', 3)
        ar1, st1 = copy.deepcopy(ar0), copy.deepcopy(st0)
        ar0['rated_count'], ar0['failed_count'] = 4, 2
        ar0['success'] = True
        ar0['message'] = rb.account_done_message(4, 2)
        st0['success_accounts'] += 1
        ar1['rated_count'], ar1['failed_count'] = 4, 2
        got = rb.account_done(ar1, st1)
        self.assertEqual((ar1, st1), (ar0, st0))
        self.assertEqual(got, ar0['message'])


class TestEnvelope(unittest.TestCase):

    def test_batch_response_flattens_stats(self):
        stats = rb.new_stats('b1', 2)
        got = rb.batch_response('汇总', stats, [{'a': 1}])
        self.assertEqual(sorted(got.keys()), ['data', 'message', 'success'])
        self.assertIs(got['success'], True)
        self.assertEqual(got['message'], '汇总')
        self.assertEqual(got['data']['details'], [{'a': 1}])
        for k, v in stats.items():
            self.assertEqual(got['data'][k], v, 'stats 的键是**平铺**在 data 里的: %s' % k)
        self.assertNotIn('stats', got['data'])


class TestReplyServerWiring(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, 'reply_server.py'), encoding='utf-8') as f:
            cls.src = f.read()
        start = cls.src.index('async def batch_rate_historical_orders')
        body = cls.src[start:]
        cls.seg = body[:body.index('\n@app.')]

    def test_inline_accounting_is_gone(self):
        for lit in ("'未开启自动好评'", "'未设置激活的好评模板'", "'账号 Cookie 为空或不存在'",
                    "'没有待评价订单'", "'历史补评价跳过：", "'历史补评价失败：'"):
            self.assertNotIn(lit, self.seg, lit)
        self.assertNotIn("account_result['failed_count'] += 1", self.seg)
        self.assertNotIn("stats['total_failed'] += 1", self.seg)
        self.assertNotIn("account_result['rated_count'] += 1", self.seg)
        self.assertNotIn("stats['total_rated'] += 1", self.seg)

    def test_call_sites(self):
        self.assertEqual(self.seg.count('rate_batch.apply_outcome('), 4)
        self.assertEqual(self.seg.count('rate_batch.mark_account_failed('), 3)
        # 三处：order_id 缺失、单条评价成功、单条评价失败
        self.assertEqual(self.seg.count('rate_batch.apply_item_result('), 3)
        self.assertEqual(self.seg.count('rate_batch.account_done('), 1)
        self.assertEqual(self.seg.count('rate_batch.batch_response('), 1)

    def test_db_calls_survive(self):
        """★ 阳性对照：本段只搬记账，写库调用一个都不能少。"""
        # 八处：自动好评关 / 无模板 / 无 Cookie / 列表失败 / 无待评价 /
        #        order_id 缺失 / 单条评价结果 / 未预期异常兜底
        self.assertEqual(self.seg.count('db_manager.add_scheduled_rate_log('), 8)
        self.assertEqual(self.seg.count('db_manager.mark_order_rated('), 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
