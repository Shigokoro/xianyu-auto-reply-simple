"""方案 C3 第五刀·第 13 段：services/notification_send.py 的纯函数回归测试。

★ 本文件最重要的一组用例是**飞书签名的已知答案向量**（KAT）：
  飞书的算法是 hmac.new(key="时间戳\\n密钥", msg=b"")，不是常见的 hmac.new(key=密钥)。
  这种「看着别扭但确实是文档写的」协议细节，最容易被后人当成笔误「改对」而改坏，
  所以除了双跑对拍，还钉了三个写死的期望值（换实现就会当场红）。

其余为双跑对拍与形状断言：四种请求体、Bark URL 编码、八条失败文案、结果信封。
"""
import base64
import copy
import hashlib
import hmac
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import notification_send as ns      # noqa: E402


# ================= 原代码（原样抄写） =================

def original_feishu_sign(timestamp, secret):
    string_to_sign = '%s\n%s' % (timestamp, secret)
    hmac_code = hmac.new(
        string_to_sign.encode('utf-8'),
        ''.encode('utf-8'),
        digestmod=hashlib.sha256
    ).digest()
    return base64.b64encode(hmac_code).decode('utf-8')


def original_test_text(template):
    return f"【测试通知】\n\n{template}"


def original_webhook_payload(template, template_type):
    return {"title": "测试通知", "content": template, "type": template_type}


def original_bark_url(server_url, device_key, template):
    import urllib.parse
    return "%s/%s/测试通知/%s" % (server_url, device_key, urllib.parse.quote(template))


def original_parse_config(raw):
    return json.loads(raw) if isinstance(raw, str) else raw


# ★ 已知答案向量：由原实现算出后写死（换实现/改参数顺序都会红）
FEISHU_KAT = [
    ('1700000000', 'SECRET', '9st/5TeJu7lS2mv/qJq3skcz1M5+oBrSVM/mQRjuq8Q='),
    ('1700000000', '', 'DaBQacIHB6FCKocfPme7o5BIrwne87ibBLj7EYGUds0='),
    ('0', 'a', 'Tp8MNfpagxPJcttlh+SrLen5zPoTRDXb0y/HepnDrPA='),
]


class TestFeishuSign(unittest.TestCase):

    def test_known_answer_vectors(self):
        """★ 已知答案：飞书算法是 key=string_to_sign / msg=b''，别改成 key=secret。"""
        for ts, sec, want in FEISHU_KAT:
            self.assertEqual(ns.feishu_sign(ts, sec), want,
                             'timestamp=%r secret=%r' % (ts, sec))

    def test_double_run(self):
        for ts, sec, _ in FEISHU_KAT:
            self.assertEqual(ns.feishu_sign(ts, sec), original_feishu_sign(ts, sec))

    def test_the_naive_variant_differs(self):
        """★ 有区分度：把 key/msg 换成就地取材的写法会得到**不同**的值 ——
        证明上面那组向量确实能抓住「顺手改对」。"""
        ts, sec = '1700000000', 'SECRET'
        string_to_sign = '%s\n%s' % (ts, sec)
        naive = base64.b64encode(hmac.new(
            sec.encode('utf-8'), string_to_sign.encode('utf-8'),
            digestmod=hashlib.sha256).digest()).decode('utf-8')
        self.assertNotEqual(naive, ns.feishu_sign(ts, sec))
        self.assertEqual(ns.feishu_sign(ts, sec), FEISHU_KAT[0][2])

    def test_sign_is_base64_of_32_bytes(self):
        got = ns.feishu_sign('1', 'k')
        self.assertEqual(len(base64.b64decode(got)), 32)

    def test_secret_is_part_of_the_signature(self):
        self.assertNotEqual(ns.feishu_sign('1', 'a'), ns.feishu_sign('1', 'b'))
        self.assertNotEqual(ns.feishu_sign('1', 'a'), ns.feishu_sign('2', 'a'))


class TestTestText(unittest.TestCase):

    def test_double_run(self):
        for tpl in ('正文', '', 'a\nb', 123, None):
            self.assertEqual(ns.test_text(tpl), original_test_text(tpl), repr(tpl))

    def test_prefix_is_literal(self):
        self.assertEqual(ns.TEST_NOTICE_PREFIX, '【测试通知】\n\n')
        self.assertEqual(ns.test_text('X'), '【测试通知】\n\nX')
        self.assertEqual(ns.TEST_NOTICE_TITLE, '测试通知')


class TestPayloads(unittest.TestCase):

    def test_feishu_payload_without_sign(self):
        p = ns.feishu_payload('T', '1700000000', '')
        self.assertEqual(p, {'msg_type': 'text', 'content': {'text': '【测试通知】\n\nT'},
                             'timestamp': '1700000000'})
        self.assertNotIn('sign', p, '★ sign 为空串时不带该字段')

    def test_feishu_payload_with_sign(self):
        p = ns.feishu_payload('T', '1', 'SIG')
        self.assertEqual(p['sign'], 'SIG')
        self.assertEqual(sorted(p.keys()), ['content', 'msg_type', 'sign', 'timestamp'])

    def test_dingtalk_payload(self):
        self.assertEqual(ns.dingtalk_payload('T'),
                         {'msgtype': 'text', 'text': {'content': '【测试通知】\n\nT'}})
        self.assertNotIn('timestamp', ns.dingtalk_payload('T'))

    def test_telegram(self):
        self.assertEqual(ns.telegram_payload('cid', 'T'),
                         {'chat_id': 'cid', 'text': '【测试通知】\n\nT'})
        self.assertEqual(ns.telegram_url('123:abc'),
                         'https://api.telegram.org/bot123:abc/sendMessage')

    def test_webhook_payload_double_run(self):
        for tpl, ttype in (('T', 'delivery'), ('', ''), ('多行\n正文', 'account_paused')):
            self.assertEqual(ns.webhook_payload(tpl, ttype),
                             original_webhook_payload(tpl, ttype), repr((tpl, ttype)))
        self.assertEqual(ns.webhook_payload('T', 'x')['title'], '测试通知',
                         '★ 通用 webhook 的 title 是裸的「测试通知」，不带【】前缀')

    def test_bark_url_double_run(self):
        # ★ 2026-09-17：含 "/" 的那个用例已移到 test_bark_url_encodes_slash_in_template ——
        #   旧实现 safe='/' 不编码 /，双跑对拍等于把 bug 钉住了。
        for srv, key, tpl in (('https://api.day.app', 'K', 'T'),
                              ('http://h:8080', 'K', '')):
            self.assertEqual(ns.bark_url(srv, key, tpl), original_bark_url(srv, key, tpl),
                             repr((srv, key, tpl)))

    def test_bark_url_encodes_slash_in_template(self):
        """★ 2026-09-17 修：quote 默认 safe='/'，正文里的 / 不会被编码，
        Bark 会把正文当成多级路径切开。这里钉住修复后的行为。"""
        url = ns.bark_url('https://api.day.app', 'K', '多行\n/斜杠 空格')
        self.assertTrue(url.startswith('https://api.day.app/K/测试通知/'), url)
        body = url.split('/测试通知/', 1)[1]
        self.assertNotIn('/', body, '正文里的 / 必须被百分号编码，否则 Bark 会当成多级路径')
        self.assertIn('%2F', body)

    def test_bark_url_does_not_escape_slash(self):
        """★★ 发现上报（未擅自修改）：urllib.parse.quote 的默认 safe='/'，
        所以正文里的 / **不会**被编码 —— 原实现就是这么写的。

        后果：正文含 / 时 Bark 路径多出一级（『测试通知/a/b』而不是『测试通知/a%2Fb』），
        Bark 会把多余的那级当成参数或返回 404。修法是一行（quote(tpl, safe='')），
        但那会改变线上行为，按「纯函数抽取不改行为」的规矩留在这里由用户拍板。

        本用例把**现状**钉住：将来有人改 safe='' 时，这里会红，提醒去看这条上报。
        """
        got = ns.bark_url('https://h', 'K', 'a/b')
        self.assertIn('/测试通知/a/b', got, '现状：/ 未被转义（quote 默认 safe 含 /）')
        self.assertNotIn('a%2Fb', got)
        # 有区分度：safe='' 才会得到 %2F，而那正是需要用户拍板的那个改动
        import urllib.parse
        self.assertIn('a%2Fb', urllib.parse.quote('a/b', safe=''))
        self.assertNotEqual(urllib.parse.quote('a/b'), urllib.parse.quote('a/b', safe=''))

    def test_bark_url_escapes_non_ascii_and_space(self):
        """中文与空格是编码的（这本来就该编）—— 只有 / 因为默认 safe 逃过了。"""
        got = ns.bark_url('https://h', 'K', '中文 空格')
        self.assertIn('%E4%B8%AD%E6%96%87%20', got)


class TestFailureTexts(unittest.TestCase):

    def test_channel_failed_shape(self):
        self.assertEqual(ns.channel_failed('飞书', '原因'), '飞书 (原因)')
        self.assertEqual(ns.channel_failed('x', ''), 'x ()')

    def test_reason_constants(self):
        self.assertEqual(ns.REASON_NO_WEBHOOK, '未配置webhook_url')
        self.assertEqual(ns.REASON_SC3_FAILED, 'Server酱³发送失败，详见日志')
        self.assertEqual(ns.REASON_EMAIL_UNSUPPORTED, '邮件测试暂不支持')
        self.assertEqual(ns.REASON_UNSUPPORTED_TYPE, '不支持的渠道类型')

    def test_http_reasons(self):
        self.assertEqual(ns.http_reason(500), 'HTTP 500')
        self.assertEqual(ns.http_reason_with_body(200, 'y' * 80), 'HTTP 200: ' + 'y' * 50)
        self.assertNotEqual(ns.http_reason(500), ns.http_reason_with_body(500, ''))
        self.assertEqual(ns.http_reason_with_body(1, 12345), 'HTTP 1: 12345')

    def test_feishu_reason(self):
        self.assertEqual(ns.feishu_reason({'msg': '签名不对'}, 'body'), '签名不对')
        self.assertEqual(ns.feishu_reason({}, 'z' * 80), 'z' * 50)
        # ★ .get 的默认值只在**键不存在**时生效：msg 存在但为空串时得到空串，不回退
        self.assertEqual(ns.feishu_reason({'msg': ''}, 'body'), '')
        self.assertNotEqual(ns.feishu_reason({'msg': ''}, 'body'),
                            ns.feishu_reason({}, 'body'),
                            '本用例要有区分度：键缺失 vs 键为空串，原实现结果不同')

    def test_exception_reason(self):
        self.assertEqual(ns.exception_reason(ValueError('boom')), 'boom')
        self.assertEqual(ns.exception_reason(TimeoutError()), 'TimeoutError',
                         '★ B-1 顺手修过的坑：str(e) 为空串时退回异常类名')
        self.assertEqual(ns.exception_reason(TimeoutError()), 'TimeoutError')
        self.assertNotEqual(ns.exception_reason(TimeoutError()), '')


class TestEnvelope(unittest.TestCase):

    def test_all_ok(self):
        got = ns.all_ok(['飞书', '钉钉'], ['邮件 (邮件测试暂不支持)'])
        self.assertEqual(got, {'success': True, 'message': '测试通知发送成功: 飞书, 钉钉',
                               'success_channels': ['飞书', '钉钉'],
                               'failed_channels': ['邮件 (邮件测试暂不支持)']})
        self.assertEqual(sorted(got.keys()),
                         ['failed_channels', 'message', 'success', 'success_channels'])

    def test_all_failed_message(self):
        self.assertEqual(ns.all_failed_message(['a (x)', 'b (y)']), '所有渠道发送失败: a (x), b (y)')
        self.assertEqual(ns.all_failed_message([]), '所有渠道发送失败: ')


class TestParseConfig(unittest.TestCase):

    def test_double_run(self):
        for raw in ('{"a": 1}', '{}', {'already': 'dict'}, 12345, None, ['x']):
            self.assertEqual(ns.parse_channel_config(copy.deepcopy(raw)),
                             original_parse_config(copy.deepcopy(raw)), repr(raw))

    def test_bad_json_raises_like_original(self):
        with self.assertRaises(json.JSONDecodeError):
            ns.parse_channel_config('{not json')


class TestReplyServerWiring(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, 'reply_server.py'), encoding='utf-8') as f:
            cls.src = f.read()
        start = cls.src.index('async def test_notification_template')
        body = cls.src[start:]
        try:
            end = body.index("\n@app.")
        except ValueError:
            end = body.index("\n@app.get")
        cls.seg = body[:end]

    def test_literals_moved_out(self):
        for lit in ('【测试通知】', '未配置webhook_url', '邮件测试暂不支持',
                    '不支持的渠道类型', 'Server酱³发送失败', '"msgtype"', '"msg_type"'):
            self.assertNotIn(lit, self.seg, lit)
        self.assertNotIn('import hmac', self.seg)
        self.assertNotIn('import hashlib', self.seg)

    def test_call_sites(self):
        """逐项断言调用点（总数含注释里提到的 notification_send.py 一次）。"""
        expected = {'channel_failed': 11, 'http_reason': 4,
                    'parse_channel_config': 1, 'feishu_sign': 1, 'feishu_payload': 1,
                    'feishu_reason': 1, 'dingtalk_payload': 1, 'bark_url': 1,
                    'telegram_url': 1, 'telegram_payload': 1, 'webhook_payload': 1,
                    'http_reason_with_body': 1, 'exception_reason': 1,
                    'all_ok': 1, 'all_failed_message': 1,
                    'REASON_NO_WEBHOOK': 1, 'REASON_SC3_FAILED': 1,
                    'REASON_EMAIL_UNSUPPORTED': 1, 'REASON_UNSUPPORTED_TYPE': 1,
                    # 注释里提到了 notification_send.py，正则会把 py 当成一次「调用」
                    'py': 1}
        import re
        got = {}
        for name in re.findall(r'notification_send\.(\w+)', self.seg):
            got[name] = got.get(name, 0) + 1
        self.assertEqual(got, expected)
        self.assertEqual(self.seg.count('notification_send.'), 33,
                         '32 次调用 + 注释里的 notification_send.py')

    def test_io_is_untouched(self):
        """★ 阳性对照：本段只搬纯逻辑，aiohttp 的五个渠道调用必须原样在。"""
        self.assertEqual(self.seg.count('aiohttp.ClientSession('), 5)
        self.assertEqual(self.seg.count('aiohttp.ClientTimeout(total=10)'), 5)

    def test_error_detail_stays_inline(self):
        """★ 阳性对照：400 的 detail 是**内联字面量**，受 error_details 门禁约束，不许搬。"""
        self.assertIn("detail='无效的模板类型'", self.seg)

    def test_sc3_still_reuses_the_shared_dispatcher(self):
        """★ 阳性对照：B-1 那处「测试链路复用真实链路单实现」不能被本段改掉。"""
        self.assertIn('from utils.notification_dispatcher import send_channel_notification', self.seg)
        self.assertIn('await send_channel_notification(', self.seg)


if __name__ == '__main__':
    unittest.main(verbosity=2)
