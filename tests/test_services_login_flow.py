"""方案 C3 第五刀·第 16 段：services/login_flow.py 的纯函数回归测试。

★ 本文件最要紧的一条是 **client_present=True 且三个来源全空时结果是空串、不是 'unknown'**：
  原表达式 `a or b or c if cond else d` 被 Python 解析成 `(a or b or c) if cond else d`
  （条件表达式优先级低于 or）。凭直觉写成 if/elif 链会在这里分叉 ——
  而这个串是所有防暴力破解计数的键，分叉了没有任何别的地方会发现。

双跑用的是**真实的假 request 对象**（headers.get / client.host），把原表达式整条抄下来跑，
而不是把我自己的实现换个写法再比一遍（那是循环论证）。
"""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import login_flow as lf        # noqa: E402


# ================= 原代码（原样抄写：真实的假 request） =================

class _Headers:
    def __init__(self, d):
        self._d = d

    def get(self, key, default=''):
        return self._d.get(key, default)


class _Client:
    def __init__(self, host):
        self.host = host


class _Request:
    def __init__(self, headers=None, client=None):
        self.headers = _Headers(headers or {})
        self.client = client


def original_client_ip(request):
    """原表达式逐字面抄写（含 \\ 续行与三目）。"""
    return request.headers.get('X-Forwarded-For', '').split(',')[0].strip() or \
           request.headers.get('X-Real-IP', '') or \
           request.client.host if request.client else 'unknown'


def call_site_args(request):
    """路由里的调用点怎么把 request 拆成四个参数（与 reply_server 的写法一致）。"""
    return (request.headers.get('X-Forwarded-For', ''),
            request.headers.get('X-Real-IP', ''),
            request.client.host if request.client else None,
            bool(request.client))


REQUESTS = [
    _Request({}, None),
    _Request({}, _Client('10.0.0.5')),
    _Request({'X-Forwarded-For': '203.0.113.7'}, _Client('10.0.0.5')),
    _Request({'X-Forwarded-For': '203.0.113.7, 10.0.0.1, 10.0.0.2'}, _Client('10.0.0.5')),
    _Request({'X-Forwarded-For': '  203.0.113.7  ,  10.0.0.1 '}, _Client('10.0.0.5')),
    _Request({'X-Forwarded-For': ''}, _Client('10.0.0.5')),
    _Request({'X-Forwarded-For': '   '}, _Client('10.0.0.5')),
    _Request({'X-Forwarded-For': ',10.0.0.1'}, _Client('10.0.0.5')),
    _Request({'X-Real-IP': '198.51.100.9'}, _Client('10.0.0.5')),
    _Request({'X-Forwarded-For': '', 'X-Real-IP': '198.51.100.9'}, _Client('10.0.0.5')),
    _Request({'X-Forwarded-For': '', 'X-Real-IP': ''}, _Client('')),
    _Request({'X-Forwarded-For': '1.2.3.4'}, _Client('')),
    _Request({'X-Real-IP': '198.51.100.9'}, None),
    _Request({'X-Forwarded-For': '203.0.113.7'}, None),
]


class TestClientIP(unittest.TestCase):

    def test_double_run(self):
        for req in REQUESTS:
            want = original_client_ip(copy.deepcopy(req))
            got = lf.client_ip(*call_site_args(copy.deepcopy(req)))
            self.assertEqual(got, want,
                             'headers=%r client=%r' % (req.headers._d, req.client and req.client.host))

    def test_empty_string_when_client_exists_but_all_sources_empty(self):
        """★ 关键边界：client 存在且三个来源全空 -> 空串，**不是** 'unknown'。

        原表达式是 (a or b or c) if cond else d，不是 a or b or (c if cond else d)。
        """
        req = _Request({'X-Forwarded-For': '', 'X-Real-IP': ''}, _Client(''))
        got = lf.client_ip(*call_site_args(req))
        self.assertEqual(got, '')
        self.assertNotEqual(got, lf.UNKNOWN_CLIENT_IP)
        self.assertEqual(got, original_client_ip(req), '双跑必须也得到空串')

    def test_unknown_only_when_no_client(self):
        for req in (_Request({}, None), _Request({'X-Forwarded-For': '1.2.3.4'}, None)):
            self.assertEqual(lf.client_ip(*call_site_args(req)), 'unknown')
            self.assertEqual(original_client_ip(req), 'unknown')

    def test_takes_the_first_hop(self):
        """★ 取 XFF 的**第一段**（最靠近客户端那一跳）。取最后一段 = 取到代理自己，
        所有客户端会被算成同一个 IP，封禁与限速一起失效。"""
        req = _Request({'X-Forwarded-For': '203.0.113.7, 10.0.0.1, 10.0.0.2'}, _Client('10.0.0.5'))
        self.assertEqual(lf.client_ip(*call_site_args(req)), '203.0.113.7')
        self.assertNotEqual(lf.client_ip(*call_site_args(req)), '10.0.0.2',
                            '本用例要有区分度：最后一段是代理自己')

    def test_strips_surrounding_whitespace(self):
        req = _Request({'X-Forwarded-For': '  203.0.113.7  ,  10.0.0.1 '}, _Client('10.0.0.5'))
        self.assertEqual(lf.client_ip(*call_site_args(req)), '203.0.113.7')

    def test_falls_back_in_order(self):
        self.assertEqual(lf.client_ip('', '198.51.100.9', '10.0.0.5', True), '198.51.100.9')
        self.assertEqual(lf.client_ip('', '', '10.0.0.5', True), '10.0.0.5')
        self.assertEqual(lf.client_ip('  ', '', '10.0.0.5', True), '10.0.0.5',
                         '空白 XFF 视为没有')
        self.assertEqual(lf.client_ip(',10.0.0.1', '', '10.0.0.5', True), '10.0.0.5',
                         '首段为空则继续回退')


class TestCaptchaEnabled(unittest.TestCase):

    def test_double_run(self):
        for v in (None, 'true', 'false', '', 'True', 'TRUE', '1', 1, 0, False):
            want = True if v is None else (v == 'true')
            self.assertEqual(lf.captcha_enabled(v), want, repr(v))

    def test_missing_setting_defaults_to_enabled(self):
        """★ 安全默认：没配过 = 开启。改成默认关闭会让登录页静默失去验证码。"""
        self.assertIs(lf.captcha_enabled(None), True)

    def test_only_the_literal_true_enables(self):
        self.assertIs(lf.captcha_enabled('true'), True)
        for v in ('false', '', 'True', 'TRUE', 'yes', '1', 1, True, False, 0):
            self.assertIs(lf.captcha_enabled(v), False, repr(v))

    def test_returns_real_bool(self):
        for v in (None, 'true', 'x'):
            self.assertIsInstance(lf.captcha_enabled(v), bool, repr(v))


class TestFailureMessages(unittest.TestCase):

    def test_literals(self):
        self.assertEqual(lf.MSG_BAD_CREDENTIALS, '用户名或密码错误')
        self.assertEqual(lf.MSG_BAD_EMAIL_CREDENTIALS, '邮箱或密码错误')
        self.assertEqual(lf.MSG_BAD_VERIFICATION_CODE, '验证码错误或已过期')
        self.assertEqual(lf.MSG_USER_NOT_FOUND, '用户不存在')
        self.assertEqual(lf.MSG_INVALID_LOGIN_INFO, '请提供有效的登录信息')

    def test_credential_messages_do_not_leak_account_existence(self):
        """★ 前两条刻意不区分「用户不存在」与「密码错误」——避免账号枚举。
        别为了"提示更友好"把它们拆开。"""
        for msg in (lf.MSG_BAD_CREDENTIALS, lf.MSG_BAD_EMAIL_CREDENTIALS):
            self.assertNotIn('不存在', msg, msg)
            self.assertNotIn('用户', msg.replace('用户名', ''), msg)
        self.assertIn('不存在', lf.MSG_USER_NOT_FOUND, '验证码路径那条确实会说明用户不存在')


class TestReplyServerWiring(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, 'reply_server.py'), encoding='utf-8') as f:
            cls.src = f.read()

    def test_ip_expression_gone_everywhere(self):
        self.assertNotIn("split(',')[0].strip() or \\", self.src)
        # ★ 只断言**旧形式**（结尾是 else 'unknown'）消失：
        #   新调用点里必然还有 `request.client.host if request.client else None`
        #   （那是把 request 拆成四个参数），一起断言掉会误报。
        self.assertNotIn("request.client.host if request.client else 'unknown'", self.src)
        self.assertEqual(self.src.count("else 'unknown'"), 0)
        self.assertEqual(self.src.count('login_flow.client_ip('), 3,
                         '三个入口：/captcha/generate、/captcha/check-required、/login')

    def test_captcha_rule_gone_everywhere(self):
        self.assertNotIn("== 'true' if", self.src)
        self.assertEqual(self.src.count('login_flow.captcha_enabled('), 3,
                         '三个站点：/login、/login-captcha-settings、/api/login-captcha-enabled')

    def test_brute_force_chain_untouched(self):
        """★ 阳性对照：防暴力破解的执行链一字不动（本段只搬纯规则）。"""
        for token in ('cleanup_login_trackers()', 'check_ip_blocked(client_ip)',
                      'record_login_failure(client_ip', 'get_response_delay(client_ip)',
                      'is_captcha_required(client_ip)', 'await asyncio.sleep(delay)'):
            self.assertIn(token, self.src, token)

    def test_failure_literals_gone(self):
        for lit in ('"用户名或密码错误"', '"邮箱或密码错误"', '"验证码错误或已过期"',
                    '"请提供有效的登录信息"'):
            self.assertNotIn(lit, self.src, lit)


if __name__ == '__main__':
    unittest.main(verbosity=2)
