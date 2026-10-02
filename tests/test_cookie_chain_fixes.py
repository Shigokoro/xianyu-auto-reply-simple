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

★ 2026-10-02 P2 扩面：F-1 的扫描范围从 `.py` 扩到 `.js/.yml/.yaml/.json`
  （旧守卫对 utils/gen_tfstk.js 与 global_config.yml **完全不设防**），
  豁免改成**逐条理由白名单**（每条都必须被真实命中，见
  test_whitelist_entries_are_all_exercised）。
"""
import ast
import io
import os
import warnings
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
            fresh_pass_cookie=True,
        )
        self.assertIn('x5sec=', stub.cookies_str)
        self.assertNotIn('x5secdata', stub.cookies_str, '★ 确知新取得 x5sec 时必须清掉挑战标记')
        self.assertNotIn('x5sectag', stub.cookies_str)

    def test_keeps_challenge_when_not_freshly_obtained(self):
        """★ SEC-2 fail-safe（2026-10-02 安全评审 A1）：默认不得清挑战标记。

        判据曾从"确实拿到新 x5sec"退化成"jar 里存在 x5sec"，而 x5sec 永不删
        （services/captcha_cookies 只清 x5secdata/x5sectag/x5step）⇒ 账号历史上过一次
        滑块之后，平台**新下发**的 x5secdata 会在任意写库路径上被删掉并落库
        （内存与库同时失去挑战上下文，重启也回不来）。
        """
        live_cls, stub = self._stub()
        # 关键前置：内存里**本来就有** x5sec=OLD（账号历史上过一次滑块后的常态）
        stub.cookies_str = 'unb=1; x5sec=OLD'
        live_cls._set_runtime_cookie_state(
            stub,
            cookies_dict={'unb': '1', 'x5sec': 'OLD', 'x5secdata': 'NEW', 'x5sectag': 'TG'},
            source='TEST-f2-not-fresh',
        )
        self.assertIn('x5secdata', stub.cookies_str,
                      '★ x5sec 未变化（不是本次新取得）时必须保留平台下发的挑战标记')
        self.assertIn('x5sectag', stub.cookies_str)

    def test_cleans_when_x5sec_value_actually_changes(self):
        """★ OPEN-1（验收评审）：fresh 判据默认由**差量**派生 ——
        全仓 15 个写入口只有 1 个显式传参，若默认写死 False 会把 F-2 的清理面缩到 1 条，
        browser_cookie_refresh / qr_login_refresh / stabilize_cookie_snapshot 这些
        确实会拿到新 x5sec 的路径就再也不会清挑战标记（退回 2.1 要修的状态）。"""
        live_cls, stub = self._stub()
        stub.cookies_str = 'unb=1; x5sec=OLD'
        live_cls._set_runtime_cookie_state(
            stub,
            cookies_dict={'unb': '1', 'x5sec': 'NEW', 'x5secdata': 'CH', 'x5sectag': 'TG'},
            source='TEST-f2-fresh-derived',
        )
        self.assertNotIn('x5secdata', stub.cookies_str,
                         '★ x5sec 值确实变了 ⇒ 视为本次新取得，必须清掉挑战标记')
        self.assertIn('x5sec=NEW', stub.cookies_str)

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

    def test_failed_probe_is_throttled_not_per_request(self):
        """★ B8 折中（2026-10-02 自查）：探测失败不得每请求重试。

        resolve_user_agent 在多个热路径被逐请求调用；若失败不留任何缓存，
        每次调用都会 spawn 一个 chromium --version 子进程（最坏每次 10s 超时）。
        正确行为：失败后 TTL 内直接返回空串，TTL 过后允许再探一次。
        """
        import time as _time
        from utils import browser_identity as bi

        bi._engine_version_cache.clear()
        original_candidates = bi.chromium_executable_candidates
        original_run = bi.subprocess.run
        calls = {'n': 0}

        def _fake_run(*args, **kwargs):
            calls['n'] += 1
            raise OSError('TEST-probe-failure')

        bi.chromium_executable_candidates = lambda: ['/nonexistent/chrome']
        bi.subprocess.run = _fake_run
        try:
            self.assertEqual(bi.detect_engine_version(), '')
            self.assertEqual(bi.detect_engine_version(), '')
            self.assertEqual(calls['n'], 1, '★ 失败后 TTL 内不得重复 spawn 子进程（热路径会被拖垮）')
            # TTL 过期后允许再探一次（失败不能被永久缓存）
            bi._engine_version_cache['failed_at'] = _time.monotonic() - 999
            self.assertEqual(bi.detect_engine_version(), '')
            self.assertEqual(calls['n'], 2, '★ TTL 过后必须允许重试（否则本进程永不自愈）')
        finally:
            bi.chromium_executable_candidates = original_candidates
            bi.subprocess.run = original_run
            bi._engine_version_cache.clear()

    def test_invalid_cache_is_ignored(self):
        from utils import browser_identity as bi

        with io.open(os.environ['XY_BROWSER_VERSION_CACHE'], 'w', encoding='utf-8') as fh:
            fh.write('not-a-version')
        self.assertEqual(bi._load_cached_engine_version(), '')


# ==========================================================================
# 2026-10-02 三方独立复审（架构 / 安全 / 验收）后的守卫升级
#
# 旧守卫的三个盲区（复审实测，不是推测）：
#   1) 文件名单只有 7 个业务文件 —— kernel/*、utils/build_cookies.py、
#      utils/qr_login_lite.py 全在名单外；
#   2) 正则只认 Chrome/1xx.0.0.0 这种占位形态 —— 真实四段版本
#      （如 147.0.7727.15）与 Client Hints 的 ;v="138" 都照不到；
#   3) 只有"不存在"断言、没有阳性对照 —— 名单写错时守卫会假绿。
# 现在改成"全仓扫 + 逐条写明理由的行级豁免 + 阳性/阴性对照"。
# ==========================================================================

UA_ANY_RE = re.compile(r'Chrome/\d+\.\d+\.\d+\.\d+')
CH_LITERAL_RE = re.compile(r'v="\d{2,3}"')

# 扫描范围：仓库根的 .py + 这 8 个源码目录。**刻意不扫** data/ logs/
# browser_data/ trajectory_history/ uploads/ backups/（生产数据，且是 bind 挂载）、
# docs/（文档里必然出现历史版本号）、tests/（夹具）。
SCAN_DIRS = ('api', 'conn', 'domain', 'kernel', 'modules', 'services', 'store', 'utils')
SCAN_SKIP_DIRNAMES = {'__pycache__', '.git'}


def _read_text(path):
    with io.open(path, 'r', encoding='utf-8', errors='ignore') as fh:
        return fh.read()


SCAN_EXTS = ('.py', '.js', '.yml', '.yaml', '.json')


def _docstring_lines(text):
    """返回源码里所有文档字符串占用的行号集合（AST 判定；非 .py 返回空集）。

    ★ 2026-10-02（P2 收口）：`utils/browser_identity.py` 原先**整文件豁免** ——
    只要有人在那个文件里写死一份身份（而不只是文档里引用历史版本号），守卫看不见。
    现在只豁免文档行，代码行一律照查。
    """
    try:
        with warnings.catch_warnings():
            # conn/locks.py 与 conn/session.py 的文档里写作 \\` （历史写法，转义无效），
            # 直接 ast.parse 会往门禁输出里刷 DeprecationWarning —— 与本次判定无关，就地静音。
            warnings.simplefilter('ignore')
            tree = ast.parse(text)
    except SyntaxError:
        return set()
    lines = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        body = getattr(node, 'body', None) or []
        if not body:
            continue
        first = body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                and isinstance(first.value.value, str):
            start = getattr(first.value, 'lineno', 0)
            end = getattr(first.value, 'end_lineno', start) or start
            lines.update(range(start, end + 1))
    return lines


def iter_scan_files():
    """产出 (仓库相对路径, 文本, 文档行号集合)。只扫源码，绝不进生产数据目录。

    ★ 2026-10-02 P2 扩面：范围 = 仓库根的 .py/.js/.yml/.yaml/.json +
    这 8 个源码目录下的同类文件。扩面的原因（实测）：`utils/gen_tfstk.js` 与
    `global_config.yml` 里同样可以写死身份，而旧扫描器对它们完全不设防 ——
    只能靠两条单独用例钉，覆盖面靠人记。
    刻意**不扫** static/（含第三方 vendored 库）与 docs/（文档必然出现历史版本号）。
    """
    for name in sorted(os.listdir(ROOT)):
        full = os.path.join(ROOT, name)
        if not (os.path.isfile(full) and name.lower().endswith(SCAN_EXTS)):
            continue
        text = _read_text(full)
        yield name, text, (_docstring_lines(text) if name.endswith('.py') else set())
    for dirname in SCAN_DIRS:
        base = os.path.join(ROOT, dirname)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SCAN_SKIP_DIRNAMES]
            for filename in sorted(filenames):
                if not filename.lower().endswith(SCAN_EXTS):
                    continue
                full = os.path.join(dirpath, filename)
                rel = os.path.relpath(full, ROOT).replace(os.sep, '/')
                text = _read_text(full)
                yield rel, text, (_docstring_lines(text) if filename.endswith('.py') else set())


# 逐条理由白名单：key = 规则标识，值 = 为什么这里可以有身份字面量。
# ★ 每条都必须写清理由，且由 test_whitelist_entries_are_all_exercised 钉住
#   "每条都被真实命中" —— 否则豁免会变成没人复查的死规则（旧的整文件豁免就是这么烂掉的）。
IDENTITY_EXEMPTION_REASONS = {
    'doc_lines': '文档字符串：仅作证据引用历史版本号，不参与运行（AST 逐行判定）',
    'slider_profile_pool': '滑块画像池 browser_profiles（下划线 user_agent 形态）：多画像机制，'
                           'profile_id 与持久化目录绑定，刻意不并入真源（见 browser_identity 模块头）',
    'dingtalk_im_ua': 'WS /reg 的钉钉 IM 客户端 ua，不是浏览器身份（见 browser_identity 模块头）',
    'config_defaults': 'global_config.yml 的 DEFAULT_HEADERS / WEBSOCKET_HEADERS 默认值：'
                       '三处消费点与 WS 握手均已收口到真源，分别由 '
                       'test_default_headers_consumers_apply_identity 与 '
                       'test_websocket_headers_use_identity_source 钉住',
    'tfstk_js_fallback': 'utils/gen_tfstk.js 的 TFSTK_UA 兜底默认值：正常运行由调用方经 '
                         'XY_TFSTK_UA 注入真源（utils/build_cookies.py），由 '
                         'test_tfstk_js_takes_ua_from_env 与 test_build_cookies_injects_identity_ua 钉住',
}


def identity_literal_exemption(rel, line, *, lineno=0, doc_lines=frozenset()):
    """返回 (规则标识, 理由)；不豁免时返回 None。

    比旧实现收紧的两处：
      (1) 真源模块不再整文件豁免，只有文档行豁免；
      (2) 钉钉 ua 的豁免从 `'"ua"' in line` 收紧为必须同时含 `DingTalk`。
    """
    if lineno and lineno in doc_lines:
        return 'doc_lines', IDENTITY_EXEMPTION_REASONS['doc_lines']
    if rel == 'XianyuAutoAsync.py' and '"ua"' in line and 'DingTalk' in line:
        return 'dingtalk_im_ua', IDENTITY_EXEMPTION_REASONS['dingtalk_im_ua']
    if rel == 'kernel/slider_stealth.py' and re.search(r"""['"]user_agent['"]\s*:""", line):
        return 'slider_profile_pool', IDENTITY_EXEMPTION_REASONS['slider_profile_pool']
    if rel == 'global_config.yml':
        return 'config_defaults', IDENTITY_EXEMPTION_REASONS['config_defaults']
    if rel == 'utils/gen_tfstk.js' and 'TFSTK_UA' in line:
        return 'tfstk_js_fallback', IDENTITY_EXEMPTION_REASONS['tfstk_js_fallback']
    return None


def find_identity_literals(rel, text, *, doc_lines=frozenset(), used_rules=None):
    """返回该文件里**未被豁免**的写死身份字面量位置清单。

    used_rules：可选 set；命中豁免时记录规则标识，供"每条豁免都被真实使用"的用例核对。
    """
    offenders = []
    for idx, line in enumerate(text.splitlines(), 1):
        if not (UA_ANY_RE.search(line) or CH_LITERAL_RE.search(line)):
            continue
        exempt = identity_literal_exemption(rel, line, lineno=idx, doc_lines=doc_lines)
        if exempt:
            if used_rules is not None:
                used_rules.add(exempt[0])
            continue
        offenders.append('%s:%d' % (rel, idx))
    return offenders


class TestBrowserIdentityRepoWideGuard(unittest.TestCase):
    """F-1 补漏：全仓（源码范围）不得再出现写死的浏览器身份。"""

    def test_no_hardcoded_identity_anywhere_in_source(self):
        offenders = []
        used = set()
        for rel, text, doc_lines in iter_scan_files():
            offenders.extend(find_identity_literals(rel, text, doc_lines=doc_lines,
                                                    used_rules=used))
        self.assertEqual(
            offenders, [],
            '这些位置又写死了浏览器身份（UA 或 sec-ch-ua），请改用 '
            'utils.browser_identity 的真源（apply_browser_identity / resolve_user_agent）: %s'
            % offenders)

    def test_scanner_positive_control(self):
        """阳性对照：守卫必须能抓到两种形态（旧正则两种都抓不到）。"""
        ua_sample = 'headers = {"user-agent": "Mozilla/5.0 ... Chrome/138.0.0.0 Safari/537.36"}'
        ch_sample = 'headers = {"sec-ch-ua": "Chromium";v="138"}'
        self.assertEqual(find_identity_literals('utils/order_detail_fetcher.py', ua_sample),
                         ['utils/order_detail_fetcher.py:1'],
                         '阳性对照失败：守卫抓不到四段真实版本号的 UA')
        self.assertEqual(find_identity_literals('utils/order_detail_fetcher.py', ch_sample),
                         ['utils/order_detail_fetcher.py:1'],
                         '阳性对照失败：守卫抓不到 Client Hints 的版本形态')

    def test_scanner_negative_control(self):
        """阴性对照：走真源的写法一个都不许报。"""
        clean = ("headers['user-agent'] = resolve_user_agent()\n"
                 "headers['sec-ch-ua'] = resolve_browser_identity()['secChUa']\n"
                 "target['sec-ch-ua-mobile'] = identity.get('secChUaMobile')\n")
        self.assertEqual(find_identity_literals('utils/order_detail_fetcher.py', clean), [])

    def test_default_headers_consumers_apply_identity(self):
        """DEFAULT_HEADERS（global_config.yml 写死 133）的三处消费点必须收口到真源。"""
        src = read('XianyuAutoAsync.py')
        copies = src.count('DEFAULT_HEADERS.copy()')
        applied = src.count('_apply_identity(headers)')
        self.assertEqual(copies, 3,
                         'DEFAULT_HEADERS.copy() 的消费点数目变了（现为 %d），请同步本用例' % copies)
        self.assertEqual(
            applied, copies,
            '有 %d 处 DEFAULT_HEADERS 没走 apply_browser_identity —— 会话创建 / 轻量保活 / '
            '通用 mtop 会继续发 Chrome/133，与 token 请求的 147 分裂' % (copies - applied))

    def test_probe_function_uses_identity_source(self):
        """打 token 端点的探针函数不得再自带一套身份。"""
        src = read('kernel/slider_stealth.py')
        idx = src.find('def probe_cookie_verification_from_cookie')
        self.assertGreater(idx, 0)
        body = src[idx: idx + 3000]
        self.assertIn('resolve_browser_identity', body,
                      'probe_cookie_verification_from_cookie 必须取唯一真源（它请求的是 token 端点）')
        self.assertEqual(find_identity_literals('kernel/slider_stealth.py', body), [],
                         '探针函数体内不得残留写死的浏览器身份')

    def test_tfstk_js_takes_ua_from_env(self):
        """★ A3b：node 补环境的 UA 必须可由调用方注入（.py 扫描器扫不到 .js）。"""
        js = read('utils/gen_tfstk.js')
        self.assertIn('process.env.XY_TFSTK_UA', js,
                      '补环境 UA 必须支持注入，否则同一条扫码链路里 JS 指纹与 HTTP 头分裂')
        self.assertIn('userAgent: TFSTK_UA', js)

    def test_build_cookies_injects_identity_ua(self):
        src = read('utils/build_cookies.py')
        self.assertIn("env['XY_TFSTK_UA'] = UA", src,
                      '★ build_cookies 必须把唯一真源 UA 注入 node 补环境')

    def test_business_modules_have_no_literal_identity(self):
        for rel in ('utils/order_detail_fetcher.py', 'utils/build_cookies.py',
                    'kernel/slider_fallback.py', 'utils/qr_login_lite.py'):
            self.assertEqual(find_identity_literals(rel, read(rel)), [],
                             '%s 仍有写死的浏览器身份' % rel)

    def test_scanner_covers_non_python_sources(self):
        """★ P2 正面对照：.js / .yml / .json 里的写死身份必须能被抓到。

        旧扫描器只认 .py —— utils/gen_tfstk.js 与 global_config.yml 完全不设防。
        对照一律用**不在白名单里**的路径，证明"没报"不是被豁免掉的。
        """
        ua_js = 'const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/147.0.7727.15";'
        self.assertEqual(find_identity_literals('utils/some_new_tool.js', ua_js),
                         ['utils/some_new_tool.js:1'], '守卫抓不到 .js 里的写死身份')
        ch_yml = 'sec-ch-ua: "Chromium";v="147"'
        self.assertEqual(find_identity_literals('config/new_defaults.yml', ch_yml),
                         ['config/new_defaults.yml:1'], '守卫抓不到 .yml 里的 Client Hints')
        ua_json = '{"user-agent": "Mozilla/5.0 Chrome/147.0.7727.15"}'
        self.assertEqual(find_identity_literals('config/some.json', ua_json),
                         ['config/some.json:1'], '守卫抓不到 .json 里的写死身份')

    def test_scanner_scope_includes_js_and_yaml(self):
        """范围守卫：扩面后这些文件真的在扫描范围内（否则上面的对照只是空转）。"""
        rels = {rel for rel, _text, _doc in iter_scan_files()}
        for rel in ('utils/gen_tfstk.js', 'global_config.yml', 'kernel/slider_stealth.py'):
            self.assertIn(rel, rels, '%s 不在扫描范围内' % rel)

    def test_whitelist_entries_are_all_exercised(self):
        """每条豁免都必须被真实命中 —— 否则就是没人复查的死规则。"""
        used = set()
        for rel, text, doc_lines in iter_scan_files():
            find_identity_literals(rel, text, doc_lines=doc_lines, used_rules=used)
        declared = set(IDENTITY_EXEMPTION_REASONS)
        self.assertEqual(declared - used, set(),
                         '这些豁免条目没有任何一行命中（应删除或修正）: %s' % sorted(declared - used))
        self.assertEqual(used - declared, set(),
                         '用了未登记的豁免规则: %s' % sorted(used - declared))

    def test_whitelist_reasons_are_substantive(self):
        for rule, reason in IDENTITY_EXEMPTION_REASONS.items():
            self.assertGreaterEqual(len(reason), 20, '%s 的豁免理由太短，等于没写' % rule)

    def test_browser_identity_exemption_is_documentation_only(self):
        """★ 真源模块不再是整文件豁免：代码行里的身份字面量必须被抓住。"""
        code_line = 'HARDCODED_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/147.0.7727.15"'
        self.assertEqual(find_identity_literals('utils/browser_identity.py', code_line),
                         ['utils/browser_identity.py:1'],
                         '真源模块的代码行不得再被整文件豁免')
        doc = read('utils/browser_identity.py')
        self.assertEqual(find_identity_literals('utils/browser_identity.py', doc,
                                                doc_lines=_docstring_lines(doc)),
                         [], '文档行里的历史版本号引用应被豁免（否则守卫会假红）')

    def test_dingtalk_exemption_requires_dingtalk(self):
        """★ 收紧的豁免：行内含 '"ua"' 已不够，必须同时是钉钉 IM 客户端那一行。"""
        line = '"ua": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/133.0.0.0"'
        self.assertEqual(find_identity_literals('XianyuAutoAsync.py', line),
                         ['XianyuAutoAsync.py:1'],
                         '不含 DingTalk 的 "ua" 行不得被豁免')
        ding = ('"ua": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/133.0.0.0 '
                'DingTalk(2.1.5) OS(Windows/10)"')
        self.assertEqual(find_identity_literals('XianyuAutoAsync.py', ding), [],
                         '钉钉 IM 客户端那一行仍应被豁免')


class TestNoPlaintextSessionSecrets(unittest.TestCase):
    """密钥卫生：被跟踪的源码里不得出现真实会话凭据长串。

    背景（2026-10-02 安全复审）：kernel/slider_fallback.py 曾有一行注释掉的
    真实 Cookie（unb / x5sec / x5secdata / x5sectag / tfstk / sgcookie / _m_h5_tk …），
    属"清理时漏掉的那一处"。删掉工作树里的行不等于凭据没泄露过，所以要有守卫。
    """

    SECRET_RE = re.compile(
        r'(?:x5sec|tfstk|sgcookie|_m_h5_tk|cookie2|havana_lgc2_77)'
        r'\s*=\s*[A-Za-z0-9%+/_=.-]{16,}'
    )

    def test_no_plaintext_session_secrets_in_source(self):
        offenders = []
        for rel, text, _doc_lines in iter_scan_files():
            for idx, line in enumerate(text.splitlines(), 1):
                if self.SECRET_RE.search(line):
                    offenders.append('%s:%d' % (rel, idx))
        self.assertEqual(offenders, [],
                         '源码里出现了真实会话凭据（应整行删除，而不是注释掉）: %s' % offenders)

    def test_secret_scanner_positive_control(self):
        sample = "ck = 'unb=TEST0000000001; tfstk=gBHndQwERtyuiopASDFGH12345; x5sec=7b22aa11bb'"
        self.assertTrue(self.SECRET_RE.search(sample),
                        '阳性对照失败：守卫认不出真实凭据形态')

    def test_secret_scanner_negative_control(self):
        clean = ("cookies = {'unb': '1', 'x5sec': 'PASS', 'tfstk': 'TEST-token'}\n"
                 "logger.info('已清除残留的验证挑战标记: x5sectag')\n")
        self.assertIsNone(self.SECRET_RE.search(clean),
                          '阴性对照失败：正常代码不该被误报')


if __name__ == '__main__':
    unittest.main(verbosity=2)
