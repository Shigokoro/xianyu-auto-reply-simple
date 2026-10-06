# -*- coding: utf-8 -*-
"""自动/人工链路优先级 + 本轮复审修复的守卫（2026-10-02）。

为什么会有这条用例
------------------
1) **优先级被写反过**：docs/恢复指引.md 写的是「VNC 无连接 → 自动模式：照旧自动拖滑块」，
   但 low_success_manual_required（近 24h 自动成功率 < 阈值）被**单独**当成人工判据，
   于是没人连 VNC 时连自动都不再尝试、直接停在「人工介入需先连接 VNC」——
   实测 2026-10-02 的 01:55 / 04:06 / 06:18 / 08:45 / 10:56 五轮全部如此。
   正确流程：默认优先自动；**自动失败**或**已有 VNC 连接**才进人工。
2) **人工链路两个假阳性**：处罚页上「站点已登录」被当成"人做完了"（0.67 秒即关窗）；
   「滑块容器消失」被当成验证通过（随后 Token 刷新仍失败）。
3) **U-2b / SEC-4**：CDP 挂住必须回收槽位；代理失败不得静默直连。
"""
import io
import os
import re
import sys
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def read(rel):
    with io.open(os.path.join(ROOT, rel), 'r', encoding='utf-8') as fh:
        return fh.read()


class TestAutoFirstPriority(unittest.TestCase):
    """默认优先自动链路；低成功率标志**单独**不得停掉自动。"""

    def _stub(self, auto_enabled, low_success):
        from kernel.slider_stealth import XianyuSliderStealth

        class _Stub:
            pass

        stub = _Stub()
        stub.auto_slider_enabled = auto_enabled
        stub.low_success_manual_required = low_success
        return XianyuSliderStealth, stub

    def test_low_success_flag_alone_is_not_manual(self):
        cls, stub = self._stub(auto_enabled=True, low_success=True)
        self.assertFalse(
            cls.manual_takeover_intended(stub),
            '★ 低成功率标志单独成立时也必须继续走自动链路（没人连 VNC 时不能干等人工）')

    def test_manual_when_auto_disabled(self):
        cls, stub = self._stub(auto_enabled=False, low_success=False)
        self.assertTrue(cls.manual_takeover_intended(stub),
                        '自动被关闭（VNC 在场 / 强制人工）时必须走人工链路')

    def test_run_gate_uses_the_single_predicate(self):
        src = read('kernel/slider_stealth.py')
        self.assertIn('_manual_intended = self.manual_takeover_intended()', src,
                      '★ run() 的入口闸门必须用同一个判据，不得再单独读 low_success_manual_required')
        gate = src[src.find('_manual_intended = self.manual_takeover_intended()'):]
        head = gate[:400]
        self.assertNotIn('low_success_manual_required', head,
                         '★ 入口闸门里不得再把低成功率标志当人工判据')

    def test_preflight_gate_not_skipped_by_low_success(self):
        src = read('kernel/slider_stealth.py')
        idx = src.find('def _evaluate_slider_preflight_risk')
        self.assertGreater(idx, 0)
        body = src[idx: idx + 1200]
        self.assertNotIn('low_success_manual_required', body,
                         '★ 低成功率不算人工接管：风险冷却门控必须照常生效，否则没人接管时会反复打风控')

    def test_recovery_doc_records_auto_first(self):
        doc = read('docs/恢复指引.md')
        self.assertIn('默认优先走自动链路', doc,
                      '★ 恢复指引必须写明"默认优先自动；自动失败或已有 VNC 才进人工"')


class TestManualChainNoFalsePositive(unittest.TestCase):
    """人工链路：假完成 / 假成功 / 假轮次。"""

    def test_manual_wait_requires_dwell_and_fresh_credential(self):
        src = read('kernel/slider_stealth.py')
        idx = src.find('def _manual_login_wait')
        self.assertGreater(idx, 0)
        # 2026-10-07：窗口 6000->9000（同一原因：该函数本轮新增「空闲计时」判据，判据整体后移）
        body = src[idx: idx + 9000]
        self.assertIn('_min_dwell', body, '★ 人工等待必须有最短驻留，否则"站点已登录"会 0.67 秒就关窗')
        self.assertIn('_changed_keys', body, '★ 判定"人做完了"必须要求新的通行凭据（tfstk/x5sec/_m_h5_tk 变化）')
        self.assertIn('XY_MANUAL_MIN_DWELL_SECONDS', body, '最短驻留必须可配（默认 60 秒）')

    def test_manual_slider_success_guarded_by_punish_state(self):
        src = read('kernel/slider_stealth.py')
        idx = src.find('已即时保存人工验证成功Cookie')
        self.assertGreater(idx, 0)
        head = src[max(0, idx - 3000): idx]  # 2026-10-07: 窗口 1400->2400 —— 被保护的代码块本次新增了「必须真拿到新 x5 才算完成」的判据与说明，守卫本身未动
        self.assertIn('_is_hard_block_page', head,
                      '★ 容器消失时若仍在处罚/验证页，不得判人工验证成功')
        self.assertIn('_has_pending_verification_frame', head,
                      '★ 同上：还在验证页就不算成功')

    def test_manual_wait_entry_snapshot_gate(self):
        """★ 自查修复：入口快照失败时不得把"凭据变化"判据退化成恒为真。"""
        src = read('kernel/slider_stealth.py')
        idx = src.find('def _manual_login_wait')
        self.assertGreater(idx, 0)
        # 2026-10-07：窗口 7000->9000 —— 该函数本轮新增了「空闲计时」判据（约 20 行），
        # 被检查的完成判定分支整体后移；**断言本身未动**，只调取样跨度。
        body = src[idx: idx + 9000]
        self.assertIn('_entry_snapshot_ok', body,
                      '入口快照失败必须显式记录，否则 _entry_pass={} 会让"变化"恒为真')
        self.assertIn('elif not _entry_snapshot_ok:', body,
                      '该分支必须真的参与完成判定')

    def test_manual_round_flag_requires_manual_takeover(self):
        """★ 自查修复：自动轮次的成功不得被记成"人工完成一轮"。"""
        src = read('XianyuAutoAsync.py')
        # ★ 2026-10-02 订正：原先按"第一个 self._manual_round_verified = "取窗口 ——
        #   OPEN-2 修复后在它之前新增了消费点的清零语句，窗口就取错了地方（守卫假红）。
        #   现在直接钉**置位表达式本身**必须带人工接管判定。
        setting = 'self._manual_round_verified = bool(self._is_manual_slider_takeover_active())'
        self.assertIn(setting, src,
                      '只有人工接管在场时才允许置位 _manual_round_verified')

    def test_manual_round_flag_is_cleared_outside_takeover_check(self):
        """★ OPEN-2（验收评审）：标志的读取与清零必须**无条件**执行。

        原先整段包在人工接管判定里：VNC 断开期间标志不被清零，用户重连后的一次假成功
        会消费掉旧的 True ⇒ 账号提前进 30 分钟人工冷却（把操作人挡在外面）。
        """
        src = read('XianyuAutoAsync.py')
        idx = src.find("_verified_last_round = bool(getattr(self, '_manual_round_verified', False))")
        self.assertGreater(idx, 0)
        takeover = src.find('if self._is_manual_slider_takeover_active():', idx)
        clear = src.find('self._manual_round_verified = False', idx)
        self.assertGreater(clear, idx, '必须清零')
        self.assertLess(clear, takeover if takeover > 0 else len(src),
                        '★ 清零必须发生在人工接管判定**之前**（否则 VNC 断开时会残留）')
        self.assertIn('_manual_round_verified_at', src,
                      '标志必须带时间戳（很久以前的成功不得算「上一轮」）')

    def test_manual_wait_retries_entry_baseline(self):
        """★ OPEN-3：入口快照失败时必须在等待循环里重试补基线（否则白占槽位到超时）。"""
        src = read('kernel/slider_stealth.py')
        idx = src.find('def _manual_login_wait')
        body = src[idx: idx + 7000]
        self.assertIn('_entry_retry_at', body, '入口基线必须可重试补齐')
        self.assertIn('入口 Cookie 基线已补齐', body)

    def test_manual_round_counter_requires_verified_round(self):
        src = read('XianyuAutoAsync.py')
        self.assertIn('_manual_round_verified', src,
                      '★ 人工轮次必须只统计"确实拿到新凭据"的轮次')
        idx = src.find('if _verified_last_round:')
        self.assertGreater(idx, 0, '★ 计数必须先判断上一轮是否已验证')


class TestSlotAndProxyHardening(unittest.TestCase):
    """U-2b（CDP 挂死回收槽位）与 SEC-4（代理失败不直连）。"""

    def test_cdp_send_runs_on_calling_thread(self):
        """★ A1（架构评审必修）：CDP send **必须**在调用线程执行。

        本模块用的是 Playwright **sync** API；第一版 _cdp_send_bounded 把 send 放进
        新 daemon 线程求超时，跨线程必抛 "Cannot switch to a different thread"
        （同仓 10130-10134 记录过同型事故）⇒ CDP Client Hints 覆盖静默失效，
        等于把 10-01 的"身份同源"修复合掉。
        """
        from kernel.slider_stealth import XianyuSliderStealth

        seen = {}

        class _Session:
            def send(self, method, params=None):
                seen['tid'] = threading.get_ident()
                return 'ok'

        class _Stub:
            pure_user_id = 'TEST-cdp-thread'

            def _force_kill_browser_process_tree(self, reason=''):
                raise AssertionError('不该走到 kill（send 没有超时）')

            def _release_concurrency_slot(self, reason=''):
                raise AssertionError('不该走到释放槽位（send 没有超时）')

        result = XianyuSliderStealth._cdp_send_bounded(_Stub(), _Session(), 'Network.enable', timeout=5)
        self.assertEqual(result, 'ok')
        self.assertEqual(seen.get('tid'), threading.get_ident(),
                         '★ CDP send 必须在调用线程执行（跨线程会抛 Cannot switch to a different thread）')

    def test_cdp_timeout_releases_slot_and_kills_browser(self):
        from kernel.slider_stealth import XianyuSliderStealth

        class _Stub:
            pure_user_id = 'TEST-cdp-timeout'

            def __init__(self):
                self.killed = []
                self.released = []
                self.unblock = threading.Event()

            def _force_kill_browser_process_tree(self, reason=''):
                self.killed.append(reason)
                self.unblock.set()  # 进程被杀 ⇒ 阻塞中的 send 立刻抛错（真实行为）
                return True

            def _release_concurrency_slot(self, reason=''):
                self.released.append(reason)
                return True

        stub = _Stub()

        class _Session:
            def send(self, method, params=None):
                stub.unblock.wait(5)
                raise RuntimeError('target closed')

        with self.assertRaises(TimeoutError):
            XianyuSliderStealth._cdp_send_bounded(stub, _Session(), 'Network.getAllCookies', timeout=1)
        self.assertEqual(len(stub.killed), 1, '★ CDP 超时必须回收浏览器进程树')
        self.assertEqual(len(stub.released), 1, '★ CDP 超时必须释放并发槽位（否则并发=1 时全局堵死）')

    def test_ws_proxy_failure_paths_raise_by_default(self):
        """★ SEC-4 守卫（安全评审 A2）：只测谓词不够 —— 把 raise 删掉用例照样绿。

        三个出口都必须：先问 _allow_direct_ws_fallback()，fail-closed 分支里真的 raise。
        出口 = ImportError（缺 python-socks）/ 连接异常 / 代理配置不完整。
        """
        src = read('XianyuAutoAsync.py')
        idx = src.find('async def _create_websocket_connection')
        self.assertGreater(idx, 0)
        body = src[idx: idx + 7000]
        positions = [m.start() for m in re.finditer(r'if not self\._allow_direct_ws_fallback\(\):', body)]
        self.assertEqual(len(positions), 3,
                         '三个代理失败出口都必须先问谓词（实际 %d 处）' % len(positions))
        for pos in positions:
            self.assertIn('raise', body[pos: pos + 700],
                          '★ fail-closed 分支里必须 raise（删掉 raise 就是 fail-open，真实 IP 出网）')

    def test_websocket_headers_use_identity_source(self):
        """★ A3a：WS 握手 UA 必须取唯一真源（global_config.yml 里仍是 Chrome/133）。"""
        src = read('XianyuAutoAsync.py')
        idx = src.find('def _build_websocket_headers')
        self.assertGreater(idx, 0)
        body = src[idx: idx + 900]
        self.assertIn('resolve_user_agent', body,
                      'WS 握手 UA 必须取 utils.browser_identity 真源，避免同进程 HTTP/WS 身份分裂')

    def test_cdp_fast_path_returns_value(self):
        from kernel.slider_stealth import XianyuSliderStealth

        class _Session:
            def send(self, method, params=None):
                return {'ok': method}

        class _Stub:
            pure_user_id = 'TEST-cdp-fast'

            def _force_kill_browser_process_tree(self, reason=''):
                raise AssertionError('不该走到这里')

            def _release_concurrency_slot(self, reason=''):
                raise AssertionError('不该走到这里')

        result = XianyuSliderStealth._cdp_send_bounded(_Stub(), _Session(), 'Network.enable', timeout=5)
        self.assertEqual(result, {'ok': 'Network.enable'})

    def test_ws_direct_fallback_is_opt_in(self):
        from XianyuAutoAsync import XianyuLive

        old = os.environ.pop('XY_WS_ALLOW_DIRECT_FALLBACK', None)
        try:
            self.assertFalse(XianyuLive._allow_direct_ws_fallback(object()),
                             '★ 默认不得允许"代理失败就直连"（会暴露真实 IP）')
            os.environ['XY_WS_ALLOW_DIRECT_FALLBACK'] = '1'
            self.assertTrue(XianyuLive._allow_direct_ws_fallback(object()),
                            '显式打开后应恢复旧行为')
        finally:
            os.environ.pop('XY_WS_ALLOW_DIRECT_FALLBACK', None)
            if old is not None:
                os.environ['XY_WS_ALLOW_DIRECT_FALLBACK'] = old

    def test_cdp_slow_success_is_not_killed(self):
        """★ P3（2026-10-02）：超过 timeout 但在宽限窗口内返回 = 慢成功，不得判挂死。

        旧实现到点直接回收进程树 + 释放槽位 —— 一个其实成功的调用被丢弃、
        浏览器被销毁只能重来（负载抖动 / GC / 首次 CDP 握手都会命中）。
        """
        from kernel.slider_stealth import XianyuSliderStealth

        class _Stub:
            pure_user_id = 'TEST-cdp-slow'

            def __init__(self):
                self.killed = []
                self.released = []

            def _force_kill_browser_process_tree(self, reason=''):
                self.killed.append(reason)
                return True

            def _release_concurrency_slot(self, reason=''):
                self.released.append(reason)
                return True

        class _Session:
            def send(self, method, params=None):
                # 定时器在 max(1.0, timeout)=1.0s 触发；这里 1.2s 返回 ⇒ 落在宽限窗口内
                time.sleep(1.2)
                return {'ok': method}

        old = os.environ.get('XY_CDP_TIMEOUT_GRACE_SECONDS')
        os.environ['XY_CDP_TIMEOUT_GRACE_SECONDS'] = '3'
        try:
            stub = _Stub()
            result = XianyuSliderStealth._cdp_send_bounded(
                stub, _Session(), 'Network.enable', timeout=0.2)
        finally:
            if old is None:
                os.environ.pop('XY_CDP_TIMEOUT_GRACE_SECONDS', None)
            else:
                os.environ['XY_CDP_TIMEOUT_GRACE_SECONDS'] = old

        self.assertEqual(result, {'ok': 'Network.enable'}, '慢成功必须返回真实结果')
        self.assertEqual(stub.killed, [], '★ 慢成功不得回收浏览器进程树')
        self.assertEqual(stub.released, [], '★ 慢成功不得释放并发槽位')

    def test_cdp_grace_zero_restores_immediate_reclaim(self):
        """宽限可关：XY_CDP_TIMEOUT_GRACE_SECONDS=0 时到点即回收（旧行为）。"""
        from kernel.slider_stealth import XianyuSliderStealth

        class _Stub:
            pure_user_id = 'TEST-cdp-grace0'

            def __init__(self):
                self.killed = []
                self.released = []
                self.unblock = threading.Event()

            def _force_kill_browser_process_tree(self, reason=''):
                self.killed.append(reason)
                self.unblock.set()
                return True

            def _release_concurrency_slot(self, reason=''):
                self.released.append(reason)
                return True

        stub = _Stub()

        class _Session:
            def send(self, method, params=None):
                stub.unblock.wait(5)
                raise RuntimeError('target closed')

        old = os.environ.get('XY_CDP_TIMEOUT_GRACE_SECONDS')
        os.environ['XY_CDP_TIMEOUT_GRACE_SECONDS'] = '0'
        try:
            with self.assertRaises(TimeoutError):
                XianyuSliderStealth._cdp_send_bounded(
                    stub, _Session(), 'Network.getAllCookies', timeout=1)
        finally:
            if old is None:
                os.environ.pop('XY_CDP_TIMEOUT_GRACE_SECONDS', None)
            else:
                os.environ['XY_CDP_TIMEOUT_GRACE_SECONDS'] = old

        self.assertEqual(len(stub.killed), 1, '真挂死仍必须回收进程树')
        self.assertEqual(len(stub.released), 1, '真挂死仍必须释放槽位')

    def test_headless_extra_headers_dead_code_is_gone(self):
        """★ P3：零调用点的死代码已删除 —— 不得再出现第二处 Client Hints 下发实现。

        AST 断言（不看注释）：函数定义必须不存在。
        """
        import ast

        path = os.path.join(ROOT, 'kernel', 'slider_stealth.py')
        with io.open(path, 'r', encoding='utf-8') as fh:
            tree = ast.parse(fh.read())
        names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        self.assertNotIn('_build_headless_extra_headers', names,
                         '死代码已删除；身份下发只允许 _apply_headless_network_fingerprint 一处')

class TestManualSuccessControlGroup(unittest.TestCase):
    """★ P3（2026-10-02，用户拍板方案 B）：人工接管成功写对照记录，但不进自动口径。

    事故面：三处人工成功点（solve_slider 人工分支 / VNC 人工等待 / 转人工等待）
    此前都只 return/break —— 成功历史里清一色只有自动样本，学习器拿不到对照。
    """

    def _slider(self, tmpdir):
        from kernel.slider_stealth import XianyuSliderStealth

        slider = XianyuSliderStealth.__new__(XianyuSliderStealth)
        slider.pure_user_id = 'TEST-manual-group'
        slider.success_history_file = os.path.join(tmpdir, 'TEST-manual-group_success.json')
        slider.failure_history_file = os.path.join(tmpdir, 'TEST-manual-group_failure.json')
        return slider

    def test_manual_record_is_written_without_trajectory_params(self):
        import json
        import shutil
        import tempfile

        tmp = tempfile.mkdtemp(prefix='TEST-manual-')
        try:
            slider = self._slider(tmp)
            self.assertTrue(slider._record_manual_takeover_success(note='unit'))
            with io.open(slider.success_history_file, 'r', encoding='utf-8') as fh:
                records = json.load(fh)
            self.assertEqual(len(records), 1)
            rec = records[0]
            self.assertEqual(rec['trigger_scene'], 'manual_takeover')
            self.assertTrue(rec['success'])
            for absent in ('distance', 'total_steps', 'random_params', 'slide_behavior'):
                self.assertNotIn(absent, rec, '人工记录不得携带轨迹参数（会污染学习池）')
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_manual_success_not_counted_as_auto_success(self):
        """★ 关键连带效应：人工成功若被算作自动成功，尝试次数会从 1 次放回 3 次。"""
        import json
        import shutil
        import tempfile

        tmp = tempfile.mkdtemp(prefix='TEST-manual-')
        try:
            slider = self._slider(tmp)
            now = time.time()
            with io.open(slider.failure_history_file, 'w', encoding='utf-8') as fh:
                json.dump([{'timestamp': now,
                            'verification_feedback': {'status': 'failure', 'message': '验证失败'}}] * 9, fh)
            with io.open(slider.success_history_file, 'w', encoding='utf-8') as fh:
                json.dump([{'timestamp': now, 'success': True, 'trigger_scene': 'manual_takeover'}], fh)

            fails, successes = slider._recent_slider_success_stats()
            self.assertEqual(fails, 9)
            self.assertEqual(successes, 0, '★ 人工成功不得计入自动成功率')
            is_low, _f, _s, _t = slider._low_success_verdict()
            self.assertTrue(is_low, '判定应仍为「成功率过低」')
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_manual_success_excluded_from_learning_pool(self):
        import json
        import shutil
        import tempfile

        tmp = tempfile.mkdtemp(prefix='TEST-manual-')
        try:
            slider = self._slider(tmp)
            slider.headless = False
            slider.profile_id = 'win_chrome_147_1600x900'
            now = time.time()
            with io.open(slider.success_history_file, 'w', encoding='utf-8') as fh:
                json.dump([
                    {'timestamp': now - 30, 'success': True,
                     'trigger_scene': 'token_refresh', 'distance': 258.0},
                    {'timestamp': now - 20, 'success': True,
                     'trigger_scene': 'token_refresh', 'distance': 258.0},
                    {'timestamp': now - 10, 'success': True, 'trigger_scene': 'manual_takeover'},
                ], fh)

            pool = slider._get_learning_history_with_fallback(reference_distance=258.0)
            self.assertEqual(len(pool), 2, '学习池只应含自动样本')
            self.assertTrue(all(r.get('trigger_scene') == 'token_refresh' for r in pool))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_preflight_keeps_counting_manual_success_on_purpose(self):
        """有意保留：风险冷却门控问的是「账号最近到底过没过」，人工过了就是过了。"""
        src = read('kernel/slider_stealth.py')
        idx = src.find('def _evaluate_slider_preflight_risk')
        self.assertGreater(idx, 0)
        body = src[idx: idx + 2600]
        self.assertNotIn('_is_auto_success_sample', body,
                         '★ 该门控有意统计任何成功（含人工）—— 要改先说明理由')

    def test_three_manual_success_points_record_control_sample(self):
        """结构：三处人工成功点都必须写对照记录（漏一处就没有对照）。"""
        import ast

        path = os.path.join(ROOT, 'kernel', 'slider_stealth.py')
        with io.open(path, 'r', encoding='utf-8') as fh:
            tree = ast.parse(fh.read())
        calls = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == '_record_manual_takeover_success':
                calls += 1
        self.assertEqual(calls, 3, '三处人工成功点都必须写对照记录（实际 %d 处）' % calls)


class TestHeadlessStableProfileReachability(unittest.TestCase):
    """★ 2026-10-02（P3 记账②）：无头稳定画像判据与其下游分支的**可达条件**。

    为什么要钉住：P0 把画像池从 6 条改成 4 条后，旧索引 4/5（mac）的账号按 mod 4 重算
    ⇒ _use_headless_stable_profile() 的取值会变；它一变，下面 4 处行为跟着变：
      · 无头第 1 次尝试的 headless_stable 冷启动参数（slider_stealth 7641）
      · 本地成功样本 <3 时是否拉全局样本（2877）
      · 学习画像分组是否放宽（1741）
      · docker 保守分支（2193 → 7514/7534/7596）
    上一棒交接曾写它"永远为假 ⇒ 两分支生产不可达"，属**过宽**：旧池 idx 3 本来就是
    1600x900，索引 3 的账号在无头下本来就可能为真。本类把真实条件钉住。
    """

    def _slider(self, *, headless, profile_id, docker=True, backend='playwright',
                local_info=None, executable=None):
        from kernel.slider_stealth import XianyuSliderStealth

        slider = XianyuSliderStealth.__new__(XianyuSliderStealth)
        slider.pure_user_id = 'TEST-headless-stable'
        slider.headless = headless
        slider.profile_id = profile_id
        slider.is_docker_env = docker
        slider.automation_backend = backend
        slider.local_browser_info = dict(local_info or {})
        slider.executable_path = executable
        return slider

    def test_stable_profile_requires_headless_and_1600x900(self):
        self.assertTrue(self._slider(
            headless=True, profile_id='win_chrome_147_1600x900')._use_headless_stable_profile())
        self.assertFalse(self._slider(
            headless=False, profile_id='win_chrome_147_1600x900')._use_headless_stable_profile())
        self.assertFalse(self._slider(
            headless=True, profile_id='win_chrome_147_1920x1200')._use_headless_stable_profile())
        self.assertFalse(self._slider(
            headless=True, profile_id='mac_chrome_120_pro_2560x1440')._use_headless_stable_profile())

    def test_docker_conservative_unreachable_in_container_shape(self):
        """容器现状（DOCKER_ENV=true / 无本机浏览器 / 未设 XY_SLIDER_BROWSER_PATH）：
        第 5 条为假 ⇒ 分支仍不可达。钉住这个事实，避免被当成"已生效"。"""
        slider = self._slider(headless=True, profile_id='win_chrome_147_1600x900')
        self.assertFalse(slider._should_prefer_docker_conservative_profile(has_learning=False))
        self.assertFalse(slider._should_force_docker_cold_start_conservative(1, False))

    def test_docker_conservative_reachable_when_browser_path_known(self):
        """要它生效：无头 + docker + playwright + 1600x900 且认识浏览器可执行文件。"""
        slider = self._slider(headless=True, profile_id='win_chrome_147_1600x900',
                              executable='/ms-playwright/chromium-1217/chrome-linux/chrome')
        self.assertTrue(slider._should_prefer_docker_conservative_profile(has_learning=False))
        self.assertTrue(slider._should_force_docker_cold_start_conservative(1, False))
        self.assertFalse(slider._should_force_docker_cold_start_conservative(2, False),
                         '只有第 1 次尝试走保守分支')

    def test_local_browser_info_also_enables(self):
        slider = self._slider(headless=True, profile_id='win_chrome_147_1600x900',
                              local_info={'source': 'project_playwright_cache'})
        self.assertTrue(slider._should_prefer_docker_conservative_profile(has_learning=False))

    def test_has_learning_and_non_playwright_disable_it(self):
        with_browser = dict(executable='/x/chrome')
        self.assertFalse(self._slider(headless=True, profile_id='win_chrome_147_1600x900',
                                      **with_browser)._should_prefer_docker_conservative_profile(
            has_learning=True), '有学习样本时不用保守冷启动')
        self.assertFalse(self._slider(headless=True, profile_id='win_chrome_147_1600x900',
                                      backend='patchright',
                                      **with_browser)._should_prefer_docker_conservative_profile(
            has_learning=False), '非 playwright 后端不走这条')


class TestBaxiaStageProbe(unittest.TestCase):
    """★ 2026-10-02 取证探针：见到阿里 baxia 弹窗时留存现场（只取证、不改行为）。

    背景（本棒排查证据）：自动链路 103 份快照**全部**停在闲鱼段
    （#nocaptcha/.nc-container 在、#nc_1_n1t 消失、文案 error:XXXX），
    而人工窗口里真正拿到 x5sec 的是 #baxia-dialog-content 出现之后那一下
    （16:58:04 检测到 → 16:58:08「已拿到 x5sec 风控Cookie」）。
    """

    def setUp(self):
        import tempfile

        from kernel import slider_stealth as ss

        self.ss = ss
        self.tmp = tempfile.mkdtemp(prefix='TEST-baxia-')
        self._orig_dir = ss._SLIDER_DEBUG_DIR
        ss._SLIDER_DEBUG_DIR = self.tmp

    def tearDown(self):
        import shutil

        self.ss._SLIDER_DEBUG_DIR = self._orig_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _slider(self):
        from kernel.slider_stealth import XianyuSliderStealth

        slider = XianyuSliderStealth.__new__(XianyuSliderStealth)
        slider.pure_user_id = 'TEST-baxia'
        slider.profile_id = 'win_chrome_147_1600x900'
        slider.headless = False
        slider.automation_backend = 'playwright'
        slider.active_stealth_mode = 'full'
        slider.local_browser_info = {}
        slider.last_verification_feedback = {}
        return slider

    class _El:
        def __init__(self, text='', src=''):
            self._text = text
            self._src = src

        def is_visible(self):
            return True

        def inner_text(self):
            return self._text

        def get_attribute(self, name):
            return self._src if name == 'src' else None

    def _frame(self, elements=None, iframes=()):
        elements = elements or {}
        iframe_list = list(iframes)

        class _FakeFrame:
            url = 'https://h5api.m.goofish.com//h5/mtop.taobao.idlemessage.pc.login.token/1.0/_____tmd_____/punish'

            def query_selector(self, selector):
                return elements.get(selector)

            def query_selector_all(self, selector):
                return iframe_list if selector == 'iframe' else []

        return _FakeFrame()

    def test_inventory_written_with_baxia_selectors(self):
        import json

        slider = self._slider()
        frame = self._frame(
            {
                '#baxia-dialog-content': self._El('请完成验证'),
                '.nc-container': self._El('拖动滑块'),
                '#nc_1_n1z': self._El(''),
            },
            iframes=[self._El('', 'https://x.alibaba.com/captcha')],
        )
        self.assertTrue(slider._probe_baxia_stage(frame))

        names = [f for f in os.listdir(self.tmp) if 'baxia_inventory' in f]
        self.assertEqual(len(names), 1, '探针必须留下清单文件')
        with io.open(os.path.join(self.tmp, names[0]), 'r', encoding='utf-8') as fh:
            data = json.load(fh)
        self.assertEqual(data['reason'], 'baxia_stage_probe')
        self.assertEqual(data['user_id'], 'TEST-baxia')
        inv = data['inventory']
        self.assertTrue(inv['selectors']['#baxia-dialog-content'])
        self.assertTrue(inv['selectors']['#nc_1_n1z'], '同一 frame 里有没有 nc 滑块按钮必须记下来')
        self.assertFalse(inv['selectors']['#nc_1_n1t'], '轨道是否存在（区分「滑块已消失」态）')
        self.assertEqual(inv['iframes'][0]['src'], 'https://x.alibaba.com/captcha')
        self.assertIn('#baxia-dialog-content', inv['texts'])

    def test_probe_is_throttled_to_one_per_minute(self):
        slider = self._slider()
        frame = self._frame({'#baxia-dialog-content': self._El('x')})
        self.assertTrue(slider._probe_baxia_stage(frame))
        self.assertFalse(slider._probe_baxia_stage(frame), '60 秒内不得重复留档')
        names = [f for f in os.listdir(self.tmp) if 'baxia_inventory' in f]
        self.assertEqual(len(names), 1)

    def test_probe_survives_broken_frame(self):
        """探针绝不得因为 DOM 取不到而影响主链路：全 None 也要留档。"""
        class _Broken:
            url = ''

            def query_selector(self, selector):
                raise RuntimeError('boom')

            def query_selector_all(self, selector):
                raise RuntimeError('boom')

        slider = self._slider()
        slider._probe_baxia_stage(_Broken())
        names = [f for f in os.listdir(self.tmp) if f.endswith('.json')]
        self.assertTrue(names, '即使 DOM 全取不到，也必须留下（全 None 的）清单')

    def test_page_has_slider_hooks_the_probe(self):
        """结构守卫：baxia 命中点必须接上探针（否则永远收不到该阶段证据）。"""
        import ast
        import io as _io

        with _io.open(os.path.join(ROOT, 'kernel', 'slider_stealth.py'), 'r', encoding='utf-8') as fh:
            tree = ast.parse(fh.read())
        funcs = [n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name == '_page_has_slider']
        self.assertEqual(len(funcs), 1, '_page_has_slider 应只有一份定义')
        dump = ast.dump(funcs[0])
        self.assertIn('_probe_baxia_stage', dump, 'baxia 命中点必须调用取证探针')
        self.assertIn('baxia-dialog-content', dump)


if __name__ == '__main__':
    unittest.main(verbosity=2)
