"""方案 C3 第五刀·第 10 段：services/password_login_flow.py 的纯函数回归测试。

双跑对拍：把原代码里那段过期判据、五分支状态映射与三处信封原样抄进本文件逐字面比较。
重点钉住四件事：
  1. 过期阈值是**严格大于**（300 / 3600 秒整不算过期）；
  2. 终态回退判据：改成**另一个**状态才拦，同状态重复写要放行（补字段靠它）；
  3. 五分支状态映射的键集各不相同，别顺手「统一」；
  4. failed 分支 message 与 error 是**同一个值**（前端两条路都要能取到）。
"""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import password_login_flow as plf      # noqa: E402


# ================= 原代码（原样抄写） =================

TERMINAL = {'success', 'failed', 'cancelled'}


def original_is_expired(session, current_time):
    return (
        session.get('completed_at') and current_time - session['completed_at'] > 300
    ) or current_time - session['timestamp'] > 3600


def original_status_response(session):
    status = session['status']
    if status == 'verification_required':
        screenshot_path = session.get('screenshot_path')
        verification_url = session.get('verification_url')
        verification_type = session.get('verification_type') or '身份验证'
        return {
            'status': 'verification_required',
            'verification_url': verification_url,
            'screenshot_path': screenshot_path,
            'qr_code_url': session.get('qr_code_url'),
            'verification_type': verification_type,
            'message': ('需要%s，请查看验证截图' % verification_type) if screenshot_path
                       else ('需要%s，请点击验证链接' % verification_type),
        }
    elif status == 'success':
        return {
            'status': 'success',
            'message': '账号 %s 登录成功' % session['account_id'],
            'account_id': session['account_id'],
            'is_new_account': session.get('is_new_account', False),
            'cookie_count': session.get('cookie_count', 0),
        }
    elif status == 'failed':
        error_msg = session.get('error', '登录失败')
        return {'status': 'failed', 'message': error_msg, 'error': error_msg}
    elif status == 'cancelled':
        return {'status': 'cancelled', 'message': session.get('error') or '登录已取消'}
    else:
        return {'status': 'processing', 'message': '登录处理中，请稍候...'}


def original_normalize(status):
    return str(status or '').strip().lower()


def original_terminal_rollback(current_status, next_status):
    return current_status in TERMINAL and next_status != current_status


def sess(**kw):
    base = {'timestamp': 1000.0, 'completed_at': None, 'status': 'processing'}
    base.update(kw)
    return base


class TestExpiry(unittest.TestCase):

    def test_double_run(self):
        cases = [
            sess(), sess(timestamp=0.0), sess(completed_at=1000.0),
            sess(completed_at=1000.0, timestamp=0.0),
        ]
        for now in (1000.0, 1300.0, 1300.001, 1299.999, 4600.0, 4600.001, 4599.999, 1e9):
            for s in cases:
                self.assertEqual(
                    plf.is_expired_session(copy.deepcopy(s), now),
                    bool(original_is_expired(copy.deepcopy(s), now)),
                    'now=%r session=%r' % (now, s))

    def test_thresholds_are_strictly_greater(self):
        """★ 300 / 3600 秒整不算过期（原实现是 > 不是 >=）。"""
        s = sess(completed_at=1000.0, timestamp=1000.0)
        self.assertFalse(plf.is_expired_session(s, 1300.0), '恰好 300 秒不该过期')
        self.assertTrue(plf.is_expired_session(s, 1300.001))
        s2 = sess(timestamp=1000.0)
        self.assertFalse(plf.is_expired_session(s2, 4600.0), '恰好 3600 秒不该过期')
        self.assertTrue(plf.is_expired_session(s2, 4600.001))

    def test_terminal_ttl_applies_only_after_completed_at(self):
        """没有 completed_at 的会话只看 3600 秒兜底，不受 300 秒影响。"""
        s = sess(completed_at=None, timestamp=1000.0)
        self.assertFalse(plf.is_expired_session(s, 1299.0))
        self.assertFalse(plf.is_expired_session(s, 1300.0))
        self.assertFalse(plf.is_expired_session(s, 4000.0))
        self.assertTrue(plf.is_expired_session(s, 4600.001))

    def test_none_session_is_not_expired(self):
        """helper 比原列表推导更宽容（原处不可能传 None）。"""
        self.assertFalse(plf.is_expired_session(None, 1e9))

    def test_constants(self):
        self.assertEqual(plf.TERMINAL_SESSION_TTL_SECONDS, 300)
        self.assertEqual(plf.SESSION_TTL_SECONDS, 3600)
        self.assertEqual(plf.TERMINAL_STATUSES, frozenset({'success', 'failed', 'cancelled'}))


class TestStatusResponse(unittest.TestCase):

    SAMPLES = [
        {'status': 'verification_required', 'screenshot_path': '/a/b.png',
         'verification_url': 'https://x/y', 'verification_type': '人脸验证', 'qr_code_url': 'q'},
        {'status': 'verification_required', 'screenshot_path': None,
         'verification_url': 'https://x/y', 'verification_type': None},
        {'status': 'verification_required', 'screenshot_path': '',
         'verification_url': None, 'verification_type': '短信验证'},
        {'status': 'success', 'account_id': 'acc-1', 'is_new_account': True, 'cookie_count': 3},
        {'status': 'success', 'account_id': 'acc-2'},
        {'status': 'failed', 'error': '密码错误'},
        {'status': 'failed'},
        {'status': 'cancelled', 'error': '用户取消登录'},
        {'status': 'cancelled'},
        {'status': 'processing'},
        {'status': 'weird-unknown'},
    ]

    def test_double_run(self):
        for s in self.SAMPLES:
            self.assertEqual(plf.status_response(copy.deepcopy(s)),
                             original_status_response(copy.deepcopy(s)),
                             'session=%r' % (s,))

    def test_branch_key_sets_differ(self):
        """★ 五分支键集各不相同，别顺手统一。"""
        keys = {s['status']: sorted(plf.status_response(copy.deepcopy(s)).keys())
                for s in self.SAMPLES}
        self.assertEqual(keys['verification_required'],
                         ['message', 'qr_code_url', 'screenshot_path', 'status',
                          'verification_type', 'verification_url'])
        self.assertEqual(keys['success'],
                         ['account_id', 'cookie_count', 'is_new_account', 'message', 'status'])
        self.assertEqual(keys['failed'], ['error', 'message', 'status'])
        self.assertEqual(keys['cancelled'], ['message', 'status'])
        self.assertEqual(keys['weird-unknown'], ['message', 'status'])

    def test_screenshot_presence_picks_the_message(self):
        with_shot = plf.status_response({'status': 'verification_required',
                                         'screenshot_path': '/a.png',
                                         'verification_type': '人脸验证'})
        self.assertEqual(with_shot['message'], '需要人脸验证，请查看验证截图')
        without = plf.status_response({'status': 'verification_required',
                                       'screenshot_path': None,
                                       'verification_type': '人脸验证'})
        self.assertEqual(without['message'], '需要人脸验证，请点击验证链接')
        self.assertNotEqual(with_shot['message'], without['message'], '本用例要有区分度')

    def test_verification_type_falls_back(self):
        got = plf.status_response({'status': 'verification_required'})
        self.assertEqual(got['verification_type'], '身份验证')
        self.assertEqual(got['message'], '需要身份验证，请点击验证链接')

    def test_failed_carries_same_value_twice(self):
        got = plf.status_response({'status': 'failed', 'error': '密码错误'})
        self.assertEqual(got['message'], got['error'])
        self.assertEqual(got['message'], '密码错误')
        self.assertEqual(plf.status_response({'status': 'failed'})['message'], '登录失败')

    def test_success_message_uses_account_id(self):
        self.assertEqual(plf.status_response({'status': 'success', 'account_id': 'acc-9'})['message'],
                         '账号 acc-9 登录成功')
        self.assertIs(plf.status_response({'status': 'success', 'account_id': 'a'})['is_new_account'], False)
        self.assertEqual(plf.status_response({'status': 'success', 'account_id': 'a'})['cookie_count'], 0)

    def test_does_not_mutate_session(self):
        s = copy.deepcopy(self.SAMPLES[0])
        before = copy.deepcopy(s)
        plf.status_response(s)
        self.assertEqual(s, before)


class TestTerminalStatus(unittest.TestCase):

    def test_normalize_double_run(self):
        for v in (None, '', '  ', 'SUCCESS', ' Failed ', 'cancelled', 0, 1, 'processing'):
            self.assertEqual(plf.normalize_status(v), original_normalize(v), repr(v))

    def test_is_terminal(self):
        for v in ('success', 'failed', 'cancelled', 'SUCCESS', ' Failed ', ' cancelled '):
            self.assertTrue(plf.is_terminal(v), repr(v))
        for v in ('processing', 'verification_required', '', None, 'ok', 'failure'):
            self.assertFalse(plf.is_terminal(v), repr(v))

    def test_rollback_double_run(self):
        values = ['success', 'failed', 'cancelled', 'processing', 'verification_required',
                  'SUCCESS', '', None]
        for cur in values:
            for nxt in values:
                self.assertEqual(plf.is_terminal_rollback(cur, nxt),
                                 original_terminal_rollback(original_normalize(cur),
                                                            original_normalize(nxt)),
                                 '%r -> %r' % (cur, nxt))

    def test_same_status_rewrite_is_allowed(self):
        """★ 终态重复写同一个状态必须放行 —— 补字段（error/cookie_count）靠它。"""
        for st in ('success', 'failed', 'cancelled'):
            self.assertFalse(plf.is_terminal_rollback(st, st), st)
            self.assertFalse(plf.is_terminal_rollback(st.upper(), st), st)

    def test_terminal_to_other_is_blocked(self):
        self.assertTrue(plf.is_terminal_rollback('success', 'failed'))
        self.assertTrue(plf.is_terminal_rollback('failed', 'processing'))
        self.assertFalse(plf.is_terminal_rollback('processing', 'success'))


class TestEnvelopes(unittest.TestCase):

    def test_literals(self):
        self.assertEqual(plf.login_not_found('acc-1'), {'success': False, 'message': '未找到账号: acc-1'})
        self.assertEqual(plf.login_no_permission(), {'success': False, 'message': '无权操作此账号'})
        self.assertEqual(plf.login_no_credentials(),
                         {'success': False, 'message': '该账号未配置用户名和密码，无法刷新Cookie'})
        self.assertEqual(plf.login_manual_refresh_busy('acc-1'),
                         {'success': False, 'message': '账号 acc-1 正在执行手动刷新，请稍候再试'})
        self.assertEqual(plf.login_missing_fields(),
                         {'success': False, 'message': '账号ID、登录账号和密码不能为空'})
        self.assertEqual(plf.login_exception(ValueError('x')),
                         {'success': False, 'message': '登录失败: x'})
        self.assertEqual(plf.check_not_found(), {'status': 'not_found', 'message': '会话不存在或已过期'})
        self.assertEqual(plf.check_forbidden(), {'status': 'forbidden', 'message': '无权限访问该会话'})
        self.assertEqual(plf.check_error(ValueError('x')), {'status': 'error', 'message': 'x'})
        self.assertEqual(plf.cancel_not_found(),
                         {'success': False, 'status': 'not_found', 'message': '会话不存在或已过期'})
        self.assertEqual(plf.cancel_forbidden(),
                         {'success': False, 'status': 'forbidden', 'message': '无权限访问该会话'})
        self.assertEqual(plf.cancel_ok(),
                         {'success': True, 'status': 'cancelled', 'message': '登录已取消'})
        self.assertEqual(plf.cancel_error(ValueError('x')),
                         {'success': False, 'status': 'error', 'message': 'x'})

    def test_login_started_keeps_session_id_and_status(self):
        got = plf.login_started('sid-1')
        self.assertEqual(got, {'success': True, 'session_id': 'sid-1', 'status': 'processing',
                               'message': '登录任务已启动，请等待...'})

    def test_cancel_already_finished_prefers_session_error(self):
        self.assertEqual(plf.cancel_already_finished('failed', {'error': '密码错误'}),
                         {'success': True, 'status': 'failed', 'message': '密码错误'})
        self.assertEqual(plf.cancel_already_finished('cancelled', {}),
                         {'success': True, 'status': 'cancelled', 'message': '会话已结束'})
        self.assertEqual(plf.cancel_already_finished('success', {'error': None}),
                         {'success': True, 'status': 'success', 'message': '会话已结束'})


class TestReplyServerWiring(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, 'reply_server.py'), encoding='utf-8') as f:
            cls.src = f.read()

    def _seg(self, start, end):
        body = self.src[self.src.index(start):]
        return body[:body.index(end)]

    def test_check_route_literals_gone(self):
        seg = self._seg('async def check_password_login_status', '\n@app.')
        for lit in ("'会话不存在或已过期'", "'无权限访问该会话'", "'登录处理中，请稍候...'",
                    "'登录已取消'", "'身份验证'", '> 300', '> 3600'):
            self.assertNotIn(lit, seg, lit)
        self.assertEqual(seg.count('password_login_flow.status_response('), 1)
        self.assertEqual(seg.count('password_login_flow.is_expired_session('), 1)

    def test_login_route_literals_gone(self):
        seg = self._seg('async def password_login(', '\n@app.')
        for lit in ("'账号ID、登录账号和密码不能为空'", "'无权操作此账号'",
                    "'登录任务已启动，请等待...'", '未找到账号', '未配置用户名和密码'):
            self.assertNotIn(lit, seg, lit)
        for fn in ('login_not_found(', 'login_no_permission(', 'login_no_credentials(',
                   'login_manual_refresh_busy(', 'login_missing_fields(', 'login_started(',
                   'login_exception('):
            self.assertIn('password_login_flow.' + fn, seg, fn)

    def test_cancel_route_literals_gone(self):
        seg = self._seg('async def cancel_password_login', '\n# ====')
        for lit in ("'会话不存在或已过期'", "'登录已取消'", "'会话已结束'", "'用户取消登录'"):
            self.assertNotIn(lit, seg, lit)
        self.assertEqual(seg.count('password_login_flow.is_terminal('), 1)
        self.assertEqual(seg.count('password_login_flow.MSG_CANCEL_REASON'), 3,
                         '取消理由要三处一致（会话状态 + 会话风控日志 + 待验证风控日志）')

    def test_terminal_constant_has_single_source(self):
        self.assertNotIn("PASSWORD_LOGIN_TERMINAL_STATUSES = {'success'", self.src,
                         '常量真源已搬到 services/password_login_flow.py')
        self.assertNotIn('PASSWORD_LOGIN_TERMINAL_STATUSES', self.src,
                         '三处判据都改调 password_login_flow.is_terminal / is_terminal_rollback')

    def test_unrelated_route_literals_survive(self):
        """★ 阳性对照：手动导入 Cookie 那条路由有同名文案，不是本段契约，必须原样保留。"""
        self.assertIn("return {'status': 'not_found', 'message': '会话不存在或已过期'}", self.src)


if __name__ == '__main__':
    unittest.main(verbosity=2)
