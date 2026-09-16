"""方案 C3 第五刀·第 8 段：services/qr_login_flow.py 的纯函数回归测试。

双跑对拍：把原代码里那三处内联映射/信封原样抄进本文件逐字面比较。
重点钉住三处容易「顺手合并」而改行为的地方：
  1. processed_response 与 pending_response **形状不同**（后者以 status_info 为基底、
     不带 already_processed、account_info 缺省 {}）——合并就改契约；
  2. refresh-cookies 三处风控日志的公共 kwargs 与「只有异常分支截断 200」；
  3. duration_ms 的 max(0, ...) 时钟回拨保护。
"""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import qr_login_flow as qf        # noqa: E402


# ================= 原代码（原样抄写） =================

def original_processed_site_a(record):
    """进锁前那一处（6249-6265）。"""
    if record['processed']:
        if record.get('error'):
            return {'status': 'error', 'message': record['error']}
        account_info = record.get('account_info')
        if account_info:
            return {
                'status': 'success',
                'message': '扫码登录已完成',
                'account_info': account_info,
                'already_processed': True,
            }
        return {'status': 'already_processed', 'message': '该会话已处理完成'}
    return None


def original_pending_site_c(record, status_info):
    """末尾「后台处理是否已完成」那一处（6350-6360，就地改 status_info）。"""
    if record.get('processed') and not record.get('processing'):
        if record.get('error'):
            return {'status': 'error', 'message': record['error']}
        status_info['status'] = 'success'
        status_info['account_info'] = record.get('account_info', {})
        return status_info
    elif record.get('processing'):
        return {'status': 'confirmed', 'message': '已确认，正在获取Cookie...'}
    return None


def original_build_risk_event_meta(base=None, **extra_fields):
    """reply_server.py:4424 原样抄写。"""
    payload = {}
    if isinstance(base, dict):
        payload.update({key: value for key, value in base.items() if value is not None})
    payload.update({key: value for key, value in extra_fields.items() if value is not None})
    return payload or None


def original_risk_kwargs(session_id, cookie_id):
    return {
        'session_id': session_id,
        'trigger_scene': 'manual_qr_refresh',
        'event_meta': original_build_risk_event_meta({'account_id': cookie_id}),
    }


def original_duration_ms(started_at, now):
    return max(0, int((now - started_at) * 1000))


PROCESSED_RECORDS = [
    None,
    {},
    {'processed': False},
    {'processed': False, 'processing': True},
    {'processed': True},
    {'processed': True, 'account_info': {'account_id': 'a1'}},
    {'processed': True, 'account_info': {}},
    {'processed': True, 'account_info': None},
    {'processed': True, 'error': 'boom'},
    {'processed': True, 'error': 'boom', 'account_info': {'account_id': 'a1'}},
]

PENDING_RECORDS = PROCESSED_RECORDS + [
    {'processed': True, 'processing': True},
    {'processed': False, 'processing': True},
    {'processed': True, 'processing': False},
    {'processed': True, 'processing': False, 'account_info': {'account_id': 'a1'}},
    {'processed': True, 'processing': False, 'error': 'boom'},
]

STATUS_INFO = {'status': 'waiting', 'session_id': 'sid-1', 'qr_url': 'https://x/y'}


class TestProcessedResponse(unittest.TestCase):

    def test_double_run_matches_original(self):
        for rec in PROCESSED_RECORDS:
            if rec is None or 'processed' not in rec:
                # 原站点在 if session_id in qr_check_processed 之内，且直接取 record['processed']：
                # 无记录 / 记录里没有该键时根本进不去这个分支（进去就是 KeyError）
                self.assertIsNone(qf.processed_response(copy.deepcopy(rec)), 'record=%r' % (rec,))
                continue
            expected = original_processed_site_a(copy.deepcopy(rec))
            got = qf.processed_response(copy.deepcopy(rec))
            self.assertEqual(got, expected, 'record=%r' % (rec,))

    def test_success_envelope_keys_and_literals(self):
        got = qf.processed_response({'processed': True, 'account_info': {'account_id': 'a1'}})
        self.assertEqual(sorted(got.keys()),
                         ['account_info', 'already_processed', 'message', 'status'])
        self.assertEqual(got['message'], '扫码登录已完成')
        self.assertIs(got['already_processed'], True)

    def test_error_wins_over_account_info(self):
        """有 error 时先返回 error —— 与站点原顺序一致（该分支在 account_info 之前）。"""
        got = qf.processed_response({'processed': True, 'error': 'boom',
                                     'account_info': {'account_id': 'a1'}})
        self.assertEqual(got, {'status': 'error', 'message': 'boom'})


class TestPendingResponse(unittest.TestCase):

    def test_double_run_matches_original(self):
        for rec in PENDING_RECORDS:
            if rec is None:
                self.assertIsNone(qf.pending_response(None, copy.deepcopy(STATUS_INFO)))
                continue
            expected = original_pending_site_c(copy.deepcopy(rec), copy.deepcopy(STATUS_INFO))
            got = qf.pending_response(copy.deepcopy(rec), copy.deepcopy(STATUS_INFO))
            if expected is None:
                self.assertIsNone(got, 'record=%r' % (rec,))
            else:
                self.assertEqual(got, expected, 'record=%r' % (rec,))

    def test_does_not_mutate_caller_status_info(self):
        info = copy.deepcopy(STATUS_INFO)
        qf.pending_response({'processed': True, 'processing': False}, info)
        self.assertEqual(info, STATUS_INFO, '不该就地改调用方的 status_info')

    def test_completed_branch_is_not_the_processed_response_shape(self):
        """★ 有区分度：两者在「无 account_info 的完成记录」上结果不同，合并即改契约。"""
        rec = {'processed': True, 'processing': False}
        pending = qf.pending_response(rec, copy.deepcopy(STATUS_INFO))
        processed_site = qf.processed_response(rec)
        self.assertEqual(processed_site, {'status': 'already_processed', 'message': '该会话已处理完成'})
        self.assertEqual(pending['status'], 'success')
        self.assertEqual(pending['account_info'], {})
        self.assertEqual(pending['session_id'], 'sid-1', '应保留 status_info 的其它字段')
        self.assertNotIn('already_processed', pending)
        self.assertNotEqual(pending, processed_site, '两者形状不同，本用例证明合并会改行为')

    def test_processing_branch(self):
        self.assertEqual(qf.pending_response({'processing': True}, copy.deepcopy(STATUS_INFO)),
                         {'status': 'confirmed', 'message': '已确认，正在获取Cookie...'})


class TestRefreshEnvelopes(unittest.TestCase):

    def test_literals(self):
        self.assertEqual(qf.missing_qr_cookies(), {'success': False, 'message': '缺少扫码登录cookie'})
        self.assertEqual(qf.missing_cookie_id(), {'success': False, 'message': '缺少cookie_id'})
        self.assertEqual(qf.refresh_ok('cid'),
                         {'success': True, 'message': '真实cookie获取并保存成功', 'cookie_id': 'cid'})
        self.assertEqual(qf.refresh_failed(), {'success': False, 'message': '获取真实cookie失败'})
        self.assertEqual(qf.refresh_exception(ValueError('x')),
                         {'success': False, 'message': '刷新cookie失败: x'})


class TestRiskLog(unittest.TestCase):

    def test_common_kwargs_double_run(self):
        for sid, cid in (('qrrefresh_abc', 'cid-1'), ('qrrefresh_abc', ''), ('s', None)):
            self.assertEqual(
                qf.risk_log_common_kwargs(sid, original_build_risk_event_meta({'account_id': cid})),
                original_risk_kwargs(sid, cid), 'sid=%r cid=%r' % (sid, cid))

    def test_common_kwargs_has_exactly_three_keys(self):
        """三处调用点除这三个 key 外各写各的，多一个就说明收口没收干净。"""
        self.assertEqual(sorted(qf.risk_log_common_kwargs('s', None).keys()),
                         ['event_meta', 'session_id', 'trigger_scene'])
        self.assertEqual(qf.risk_log_common_kwargs('s', None)['trigger_scene'], 'manual_qr_refresh')

    def test_duration_ms_double_run_and_rollback_guard(self):
        for started, now in ((1000.0, 1001.234), (1000.0, 1000.0), (1000.0, 999.5), (0.0, 0.0009)):
            self.assertEqual(qf.risk_log_duration_ms(started, now),
                             original_duration_ms(started, now), '%r %r' % (started, now))
        self.assertEqual(qf.risk_log_duration_ms(1000.0, 999.5), 0, '时钟回拨保护不能丢')

    def test_truncate_only_on_exception_path(self):
        self.assertEqual(qf.truncate_error_message('x' * 500), 'x' * 200)
        self.assertEqual(qf.truncate_error_message(ValueError('short')), 'short')
        self.assertEqual(qf.MAX_ERROR_MESSAGE_LEN, 200)
        # 失败分支写的是文案常量，不截断、不带异常
        self.assertEqual(qf.refresh_failed()['message'], qf.MSG_REFRESH_FAILED)

    def test_result_codes_are_distinct(self):
        codes = {qf.RESULT_CODE_REFRESH_STARTED, qf.RESULT_CODE_REFRESH_SUCCESS,
                 qf.RESULT_CODE_REFRESH_FAILED, qf.RESULT_CODE_REFRESH_EXCEPTION}
        self.assertEqual(len(codes), 4, '四个 result_code 必须互不相同')
        for c in codes:
            self.assertTrue(c.startswith('manual_qr_refresh'), c)


def _seg(src, start, end):
    """取源码里从 start 到 end 之间的一段（不含 end）。end 缺失时断言失败。"""
    assert start in src, '未找到起始锚点: %s' % start
    body = src[src.index(start):]
    assert end in body, '未找到结束锚点: %s' % end
    return body[:body.index(end)]


class TestReplyServerWiring(unittest.TestCase):
    """源码级守卫：**按函数分段**断言两处内联重复真的消失、调用点还在。

    ★ 分段而不是全文计数：'扫码登录已完成' 与 '已确认，正在获取Cookie…'
      （注意是省略号 U+2026）在隔壁 qr-login-lite 路由里是**另一条**契约，
      全文计数会把它一起算进来，守卫就会写成错的。
    """

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, 'reply_server.py'), encoding='utf-8') as f:
            cls.src = f.read()
        cls.check_seg = _seg(cls.src, 'async def check_qr_code_status',
                             '# ========================= 轻量扫码登录(qr_login_lite)')
        cls.refresh_seg = _seg(cls.src, 'async def refresh_cookies_from_qr_login', '\n@app.')

    def test_check_handler_literals_are_gone(self):
        for lit in ("'该会话已处理完成'", "'已确认，正在获取Cookie...'", "'扫码登录已完成'"):
            self.assertEqual(self.check_seg.count(lit), 0,
                             '%s 应只由 services/qr_login_flow.py 提供' % lit)

    def test_check_handler_call_sites(self):
        self.assertEqual(self.check_seg.count('qr_login_flow.processed_response('), 2,
                         '进锁前与拿到锁后的双重检查两处都要改调服务')
        self.assertEqual(self.check_seg.count('qr_login_flow.pending_response('), 1)
        self.assertEqual(self.check_seg.count('qr_login_flow.MSG_QR_CONFIRMED'), 2,
                         '两处「已确认」也要用同一常量')

    def test_refresh_handler_literals_are_gone(self):
        for lit in ("'缺少扫码登录cookie'", "'缺少cookie_id'", "'真实cookie获取并保存成功'",
                    "'获取真实cookie失败'", "'manual_qr_refresh_started'",
                    "'manual_qr_refresh_success'", "'manual_qr_refresh_failed'",
                    "'manual_qr_refresh_exception'"):
            self.assertEqual(self.refresh_seg.count(lit), 0, lit)
        self.assertNotIn('max(0, int((time.time() - risk_log_started_at) * 1000))',
                         self.refresh_seg, '时长计算应改调 risk_log_duration_ms')
        self.assertNotIn('str(e)[:200]', self.refresh_seg, '截断应改调 truncate_error_message')

    def test_refresh_handler_call_sites(self):
        self.assertEqual(self.refresh_seg.count('qr_login_flow.risk_log_common_kwargs('), 4,
                         '一处 add + 三处 update 的公共 kwargs 都收口')
        self.assertEqual(self.refresh_seg.count('qr_login_flow.risk_log_duration_ms('), 3,
                         '三处 update 各有 duration_ms，add 没有该参数')
        self.assertEqual(self.refresh_seg.count('qr_login_flow.truncate_error_message('), 1,
                         '只有异常分支截断 200')

    def test_risk_log_calls_still_present(self):
        """收口公共 kwargs 不等于删调用点：三处 update + 一处 add 必须都还在。"""
        self.assertEqual(self.refresh_seg.count('db_manager.update_risk_control_log('), 3)
        self.assertEqual(self.refresh_seg.count('db_manager.add_risk_control_log('), 1)

    def test_lite_route_literals_survive(self):
        """★ 阳性对照：隔壁 qr-login-lite 的同名文案不是本次契约，必须原样保留 ——
        证明确实是「分段」断言，而不是把整份文件里的同名文案都误当成重复清掉。"""
        self.assertIn("'扫码登录已完成'", self.src,
                      'qr-login-lite 的 success 文案不该被动到')
        self.assertIn("'已确认，正在获取Cookie…'", self.src,
                      'qr-login-lite 用的是省略号 U+2026，与本次抽走的三点号版本不同')


if __name__ == '__main__':
    unittest.main(verbosity=2)
