# -*- coding: utf-8 -*-
"""cookies / token 全链路审计（2026-10-02）的修复守卫。

覆盖 5 项修复，每项都带阳性/阴性对照，防止后来者改回去：

  F-1 浏览器身份同源：业务请求（aiohttp 头 / Playwright new_context）不得再写死
      Chrome/120|133|138|139，一律走 utils.browser_identity.resolve_user_agent。
      刻意豁免并在注释里写明理由的两类：滑块画像池（kernel/slider_stealth 的
      browser_profiles，多画像机制、profile_id 与持久化目录绑定）、
      WS /reg 的钉钉 IM 客户端 ua（不是浏览器身份）。
  F-2 挑战标记清理下沉到唯一内存写入口：只要写入时同时存在 x5sec 与
      x5secdata/x5sectag/x5step 就清挑战标记；**没有 x5sec 时一个都不许删**。
  F-3 落库结果可见：update_config_cookies 必须返回 bool，写失败不得再谎报成功。
  F-4 四份「写内存」实现共享 services/cookie_state 的规整与序列化。
  F-5 解密失败必须显式失败：绝不再把 enc$… 当明文 Cookie/密码用。
"""
import io
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# F-1：这些文件是**业务面**（以账号身份直接对平台发请求），必须走唯一真源
BUSINESS_UA_FILES = (
    'XianyuAutoAsync.py',
    'utils/order_detail_fetcher.py',
    'utils/order_history_sync.py',
    'utils/qr_login.py',
    'utils/image_uploader.py',
    'utils/item_search.py',
    'secure_confirm_decrypted.py',
)
# 说明：secure_freeshipping_decrypted.py 本来就没有 UA 字面量（复用主实例的 session），
# 所以它既不在"不得写死 UA"名单里，也不在"必须调用真源"名单里 —— 这是审计结论，不是遗漏。

UA_LITERAL_RE = re.compile(r'Chrome/(?:11[0-9]|12[0-9]|13[0-9]|14[0-9])\.0\.0\.0')


def read(rel):
    with io.open(os.path.join(ROOT, rel), 'r', encoding='utf-8') as fh:
        return fh.read()


class TestBrowserIdentitySingleSource(unittest.TestCase):
    """F-1：业务面不得再写死浏览器版本。"""

    def test_business_files_have_no_hardcoded_ua(self):
        offenders = []
        for rel in BUSINESS_UA_FILES:
            for idx, line in enumerate(read(rel).splitlines(), 1):
                if UA_LITERAL_RE.search(line):
                    # 唯一豁免：XianyuAutoAsync 里 WS /reg 的钉钉客户端 ua（刻意保留）
                    if rel == 'XianyuAutoAsync.py' and '"ua"' in line:
                        continue
                    offenders.append('%s:%d' % (rel, idx))
        self.assertEqual(offenders, [],
                         '★ 这些业务请求又写死了浏览器版本，请改用 resolve_user_agent(): %s' % offenders)

    def test_reg_ua_is_the_only_exemption_and_is_documented(self):
        src = read('XianyuAutoAsync.py')
        hits = [l for l in src.splitlines() if UA_LITERAL_RE.search(l)]
        self.assertEqual(len(hits), 1,
                         'WS /reg 之外不该再留写死的 UA，实际 %d 处' % len(hits))
        self.assertIn('"ua"', hits[0], '唯一豁免必须是 /reg 的 ua 字段')

    def test_business_files_use_resolve_user_agent(self):
        for rel in BUSINESS_UA_FILES:
            src = read(rel)
            if rel == 'XianyuAutoAsync.py':
                self.assertIn('resolve_user_agent', src, rel)
            else:
                self.assertIn('resolve_user_agent', src,
                              '★ %s 应调用唯一真源 resolve_user_agent' % rel)


class TestCaptchaChallengeCleanup(unittest.TestCase):
    """F-2：挑战标记清理必须在统一写入口生效，且不许误删。"""

    def _stub(self):
        from XianyuAutoAsync import XianyuLive

        class _Stub:
            cookie_id = 'TEST-cookie-chain'

            def __init__(self):
                self.cookies = {}
                self.cookies_str = ''
                self.myid = '1'
                self.device_id = 'd'

            def _serialize_cookies(self, d=None):
                return '; '.join('%s=%s' % (k, v) for k, v in (d or self.cookies).items() if k)

            def _sync_session_cookie_header(self):
                pass

        return XianyuLive, _Stub()

    def test_drops_challenge_when_pass_cookie_present(self):
        live_cls, stub = self._stub()
        live_cls._set_runtime_cookie_state(
            stub,
            cookies_dict={'unb': '1', 'x5sec': 'PASS', 'x5secdata': 'CH', 'x5sectag': 'TG'},
            source='TEST-f2',
        )
        self.assertIn('x5sec=', stub.cookies_str)
        self.assertNotIn('x5secdata', stub.cookies_str, '★ 有 x5sec 时必须清掉挑战标记')
        self.assertNotIn('x5sectag', stub.cookies_str)

    def test_keeps_challenge_without_pass_cookie(self):
        """阴性对照：没有 x5sec 时一个都不许删（否则会把"正在验证"的状态抹掉）。"""
        live_cls, stub = self._stub()
        live_cls._set_runtime_cookie_state(
            stub,
            cookies_dict={'unb': '1', 'x5secdata': 'CH', 'x5sectag': 'TG'},
            source='TEST-f2-negative',
        )
        self.assertIn('x5secdata', stub.cookies_str)
        self.assertIn('x5sectag', stub.cookies_str)


class TestPersistResultVisible(unittest.TestCase):
    """F-3：落库失败必须能被调用方看见。"""

    def test_update_config_cookies_returns_bool(self):
        src = read('XianyuAutoAsync.py')
        idx = src.find('async def update_config_cookies')
        self.assertGreater(idx, 0)
        body = src[idx: idx + 2200]
        self.assertIn('-> bool', body, '★ update_config_cookies 必须返回 bool')
        self.assertIn('return False', body, '★ 写失败分支必须显式 return False')

    def test_returns_false_when_db_write_fails(self):
        from XianyuAutoAsync import XianyuLive
        import db_manager as db_module

        calls = {}

        def _fake_update(cookie_id, cookie_value=None, user_id=None):
            calls['hit'] = True
            return False

        original = db_module.db_manager.update_cookie_account_info
        db_module.db_manager.update_cookie_account_info = _fake_update
        try:
            class _Stub:
                cookie_id = 'TEST-cookie-chain'
                cookies_str = 'unb=1'
                user_id = 1

                def _safe_str(self, obj):
                    return str(obj)

                async def send_token_refresh_notification(self, *a, **k):
                    return None

            import asyncio

            result = asyncio.run(XianyuLive.update_config_cookies(_Stub()))
        finally:
            db_module.db_manager.update_cookie_account_info = original

        self.assertTrue(calls.get('hit'), '测试桩未被调用，说明路径变了')
        self.assertFalse(result, '★ 写库失败必须返回 False，不许让上层以为成功')


class TestCookieStateSingleSource(unittest.TestCase):
    """F-4：四份实现共享同一套规整/序列化。"""

    def test_shared_module_used_by_all_implementations(self):
        for rel in ('XianyuAutoAsync.py', 'secure_confirm_decrypted.py',
                    'secure_freeshipping_decrypted.py', 'utils/order_history_sync.py'):
            self.assertIn('services.cookie_state', read(rel),
                          '★ %s 应委派 services/cookie_state（唯一真源）' % rel)

    def test_helper_semantics(self):
        from services.cookie_state import parse_and_normalize, serialize_cookie_dict

        d, s = parse_and_normalize(cookies_str='a=1; b=2')
        self.assertEqual(d, {'a': '1', 'b': '2'})
        self.assertEqual(s, 'a=1; b=2')
        # 空键名不输出；drop_none 保持 order_history_sync 的历史语义
        self.assertEqual(serialize_cookie_dict({'': 'x', 'a': '1'}), 'a=1')
        self.assertEqual(serialize_cookie_dict({'a': None}, drop_none=True), '')
        self.assertEqual(parse_and_normalize(cookies_str='')[0], {})

    def test_secure_confirm_syncs_session_header(self):
        """F-4 的真实缺陷：secure_confirm 此前漏了 session 头同步。"""
        src = read('secure_confirm_decrypted.py')
        idx = src.find('def _set_runtime_cookie_state')
        self.assertGreater(idx, 0)
        body = src[idx: idx + 900]
        self.assertIn('_sync_session_cookie_header()', body,
                      '★ 写内存后必须同步 aiohttp session 的 cookie 头')


class TestSecretDecryptFailsLoudly(unittest.TestCase):
    """F-5：解密失败必须显式失败，不能拿密文当明文。"""

    def test_decrypt_raises_on_invalid_token(self):
        from db_manager import DBManager, SecretDecryptError
        from cryptography.fernet import Fernet

        db = DBManager(db_path='/tmp/l4-cookie-chain-test.db')
        good = db.secret_fernet.encrypt(b'unb=1; x5sec=PASS').decode('utf-8')
        # 换一把密钥 ⇒ 密文解不开（模拟 data/.secret_encryption.key 被替换/丢失）
        db.secret_fernet = Fernet(Fernet.generate_key())
        with self.assertRaises(SecretDecryptError):
            db._decrypt_secret('enc$' + good)

    def test_get_cookie_returns_none_instead_of_ciphertext(self):
        from db_manager import DBManager, SecretDecryptError

        db = DBManager(db_path='/tmp/l4-cookie-chain-test2.db')
        original = db._decrypt_secret

        def _boom(_value):
            raise SecretDecryptError('boom')

        db._decrypt_secret = _boom
        try:
            db.save_cookie('TEST-cookie-chain', 'unb=1')
            self.assertIsNone(db.get_cookie('TEST-cookie-chain'),
                              '★ 解密失败必须返回 None（账号不可用），不能返回密文')
        finally:
            db._decrypt_secret = original


class TestEngineVersionFallback(unittest.TestCase):
    """U-1：引擎版本探测失败时必须用**上次成功值**，而不是写死的旧常量。

    否则会出现"token 请求说 Chrome/139、滑块浏览器实际是 147"的分裂 ——
    上游 bde458ac 花 22 处改动消灭、issue #62 判定为"验证通过却被拒"的那类成因。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        os.environ['XY_BROWSER_VERSION_CACHE'] = os.path.join(self._tmp.name, 'ver')

    def tearDown(self):
        os.environ.pop('XY_BROWSER_VERSION_CACHE', None)
        self._tmp.cleanup()

    def test_cache_roundtrip(self):
        from utils import browser_identity as bi

        bi._remember_engine_version('147.0.7727.15')
        self.assertEqual(bi._load_cached_engine_version(), '147.0.7727.15')

    def test_failed_detection_uses_cache_not_constant(self):
        from utils import browser_identity as bi

        bi._remember_engine_version('147.0.7727.15')
        original = bi.detect_engine_version
        bi.detect_engine_version = lambda force=False: ''
        bi._engine_version_cache.clear()
        try:
            identity = bi.resolve_browser_identity({})
        finally:
            bi.detect_engine_version = original
            bi._engine_version_cache.clear()

        self.assertEqual(identity['source'], 'cached_engine',
                         '★ 探测失败应回落到上次成功值，而不是 fallback 常量')
        self.assertIn('147.0.7727.15', identity['userAgent'])
        self.assertNotIn(bi.FALLBACK_VERSION, identity['userAgent'],
                         '★ 不允许悄悄退回写死的旧版本（那正是指纹分裂）')

    def test_invalid_cache_is_ignored(self):
        from utils import browser_identity as bi

        with io.open(os.environ['XY_BROWSER_VERSION_CACHE'], 'w', encoding='utf-8') as fh:
            fh.write('not-a-version')
        self.assertEqual(bi._load_cached_engine_version(), '')


if __name__ == '__main__':
    unittest.main(verbosity=2)
