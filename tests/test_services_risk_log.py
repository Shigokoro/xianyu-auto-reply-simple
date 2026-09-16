"""方案 C3 第五刀·第 9 段：services/risk_log.py 的纯函数回归测试。

双跑对拍：把原代码里那两处内联写法原样抄进本文件逐字面比较。
钉住三件事：
  1. duration_ms 的 max(0, ...) 时钟回拨保护（原实现就有，别在收口时丢了）；
  2. 场景常量是**写库字面量**，且同一条链路的开始/结束必须用同一个；
  3. qr_login_event_meta 与 _build_risk_event_meta 等价（只放非 None 键），
     否则「4 键形状」的第二处会多出/少掉 task_restarted。
"""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import risk_log as rl             # noqa: E402
from services import qr_login_flow as qf        # noqa: E402


# ================= 原代码（原样抄写） =================

def original_duration_ms(risk_log_started_at, now):
    return max(0, int((now - risk_log_started_at) * 1000))


def original_build_risk_event_meta(base=None, **extra_fields):
    """reply_server.py 的 _build_risk_event_meta（原样抄写）。"""
    payload = {}
    if isinstance(base, dict):
        payload.update({key: value for key, value in base.items() if value is not None})
    payload.update({key: value for key, value in extra_fields.items() if value is not None})
    return payload or None


class TestDurationMs(unittest.TestCase):

    def test_double_run(self):
        cases = [(1000.0, 1001.234), (1000.0, 1000.0), (1000.0, 999.5),
                 (0.0, 0.0009), (1.0, 1.000999), (5.0, 5.001)]
        for started, now in cases:
            self.assertEqual(rl.duration_ms(started, now),
                             original_duration_ms(started, now), '%r %r' % (started, now))

    def test_rollback_guard_is_kept(self):
        self.assertEqual(rl.duration_ms(1000.0, 999.5), 0)
        self.assertEqual(rl.duration_ms(1000.0, 999.5), original_duration_ms(1000.0, 999.5))
        # 阳性对照：去掉 max(0, ...) 会得到负数 —— 证明本用例有区分度
        self.assertLess(int((999.5 - 1000.0) * 1000), 0)

    def test_truncates_toward_zero_like_original(self):
        self.assertEqual(rl.duration_ms(0.0, 0.0019), 1)
        self.assertEqual(rl.duration_ms(0.0, 0.001), 1)


class TestCommonKwargs(unittest.TestCase):

    def test_exactly_three_keys(self):
        got = rl.common_kwargs('sess-1', rl.TRIGGER_SCENE_QR_LOGIN, {'a': 1})
        self.assertEqual(sorted(got.keys()), ['event_meta', 'session_id', 'trigger_scene'])
        self.assertEqual(got['session_id'], 'sess-1')
        self.assertEqual(got['trigger_scene'], 'qr_login')
        self.assertEqual(got['event_meta'], {'a': 1})

    def test_none_event_meta_passes_through(self):
        self.assertIsNone(rl.common_kwargs('s', rl.TRIGGER_SCENE_QR_LOGIN, None)['event_meta'])

    def test_trigger_scenes_are_literal_and_distinct(self):
        self.assertEqual(rl.TRIGGER_SCENE_QR_LOGIN, 'qr_login')
        self.assertEqual(rl.TRIGGER_SCENE_MANUAL_QR_REFRESH, 'manual_qr_refresh')
        self.assertEqual(rl.TRIGGER_SCENE_MANUAL_PASSWORD_REFRESH, 'manual_password_refresh')
        self.assertEqual(len({rl.TRIGGER_SCENE_QR_LOGIN, rl.TRIGGER_SCENE_MANUAL_QR_REFRESH,
                              rl.TRIGGER_SCENE_MANUAL_PASSWORD_REFRESH}), 3)


class TestQrLoginFlowReuse(unittest.TestCase):
    """第 9 段把公共件迁到 risk_log.py，qr_login_flow 的既有公开名必须原地可用。"""

    def test_forwarded_names_are_the_same_objects(self):
        self.assertIs(qf.risk_log_duration_ms, rl.duration_ms)
        self.assertEqual(qf.TRIGGER_SCENE_MANUAL_QR_REFRESH, rl.TRIGGER_SCENE_MANUAL_QR_REFRESH)
        self.assertEqual(qf.TRIGGER_SCENE_QR_LOGIN, rl.TRIGGER_SCENE_QR_LOGIN)

    def test_common_kwargs_defaults_to_manual_qr_refresh(self):
        self.assertEqual(qf.risk_log_common_kwargs('s', None)['trigger_scene'], 'manual_qr_refresh')
        self.assertEqual(
            qf.risk_log_common_kwargs('s', None, trigger_scene=qf.TRIGGER_SCENE_QR_LOGIN)['trigger_scene'],
            'qr_login')


class TestQrLoginEventMeta(unittest.TestCase):

    def test_double_run_two_key_shape(self):
        for aid, isnew in (('acc-1', True), ('acc-2', False), ('', None)):
            self.assertEqual(
                qf.qr_login_event_meta(aid, isnew),
                original_build_risk_event_meta({'account_id': aid, 'is_new_account': isnew}),
                '%r %r' % (aid, isnew))

    def test_double_run_four_key_shape(self):
        for restarted in (True, False):
            self.assertEqual(
                qf.qr_login_event_meta('acc-1', True, task_restarted=restarted, token_prewarmed=False),
                original_build_risk_event_meta({'account_id': 'acc-1', 'is_new_account': True,
                                                'task_restarted': restarted, 'token_prewarmed': False}),
                'task_restarted=%r' % (restarted,))

    def test_fixed_keys_are_also_filtered(self):
        """★ 双跑对拍发现的坑：固定键 is_new_account=None 时原实现会删掉该键。"""
        self.assertEqual(qf.qr_login_event_meta('acc', None),
                         original_build_risk_event_meta({'account_id': 'acc', 'is_new_account': None}))
        self.assertEqual(qf.qr_login_event_meta('acc', None), {'account_id': 'acc'})
        self.assertEqual(qf.qr_login_event_meta(None, True), {'is_new_account': True})

    def test_none_fields_are_dropped_like_the_builder(self):
        """★ 少放一个键会让「4 键形状」退化成两键 —— 有区分度。"""
        got = qf.qr_login_event_meta('acc-1', True)
        self.assertEqual(sorted(got.keys()), ['account_id', 'is_new_account'])
        self.assertNotIn('task_restarted', got)
        self.assertNotIn('token_prewarmed', got)
        self.assertNotEqual(got, qf.qr_login_event_meta('acc-1', True, task_restarted=False,
                                                        token_prewarmed=False))

    def test_false_is_kept_not_dropped(self):
        """task_restarted=False / token_prewarmed=False 是**有效值**，不能当成 None 丢掉。"""
        got = qf.qr_login_event_meta('acc-1', True, task_restarted=False, token_prewarmed=False)
        self.assertIs(got['task_restarted'], False)
        self.assertIs(got['token_prewarmed'], False)


class TestReplyServerWiring(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, 'reply_server.py'), encoding='utf-8') as f:
            cls.src = f.read()
        start = cls.src.index('async def process_qr_login_cookies')
        body = cls.src[start:]
        end = body.index('\nasync def ')
        cls.seg = body[:end]

    def test_inline_idioms_are_gone(self):
        self.assertNotIn('max(0, int((time.time() - risk_log_started_at) * 1000))',
                         self.seg, '时长算式应改调 risk_log_duration_ms')
        self.assertNotIn("trigger_scene='qr_login'", self.seg,
                         '场景字符串应改用 TRIGGER_SCENE_QR_LOGIN')
        for c in ('qr_cookie_refresh_started', 'qr_cookie_refresh_success',
                  'qr_cookie_task_not_started', 'qr_cookie_missing_after_refresh',
                  'qr_cookie_refresh_failed', 'qr_cookie_refresh_exception'):
            self.assertNotIn("'%s'" % c, self.seg, c)

    def test_six_call_sites(self):
        self.assertEqual(self.seg.count('risk_log_common_kwargs('), 6,
                         '一处 add + 五处 update')
        self.assertEqual(self.seg.count('qr_login_event_meta('), 6)
        self.assertEqual(self.seg.count('db_manager.add_risk_control_log('), 1)
        self.assertEqual(self.seg.count('db_manager.update_risk_control_log('), 5)
        self.assertEqual(self.seg.count('TRIGGER_SCENE_QR_LOGIN'), 6)

    def test_builder_still_exists_for_other_families(self):
        """★ 阳性对照：收口只搬走了 qr_login 这六处，别的家族还在用 _build_risk_event_meta。"""
        self.assertIn('def _build_risk_event_meta(', self.src)
        other = self.src.replace(self.seg, '')
        self.assertIn('_build_risk_event_meta(', other,
                      '其它家族仍在用该构造函数，不能被一起清掉')


if __name__ == '__main__':
    unittest.main(verbosity=2)
