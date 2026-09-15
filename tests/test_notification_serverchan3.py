"""B-1：Server酱³（SC3）通知渠道回归测试。

需求（用户第 45 轮追加）：推送三段式 —— **标题 / tag / 内容**。
接口事实来自官方文档（https://sc3.ft07.com/doc）：

    https://<uid>.push.ft07.com/send/<sendkey>.send
    title（必填）· desp（正文，支持 markdown）· tags（竖线分隔）· short（卡片摘要）
    SendKey 以 sctp 开头（形如 sctp<uid>T...），旧版 Turbo 是 SCT + sctapi.ftqq.com，**不兼容**

★ 官方文档**没有给响应体结构** —— 所以判定逻辑被写成可测的纯函数，
  并明确记录"非 JSON 的 2xx 暂按成功处理、原始响应始终留档"这一保守选择。
"""
import importlib.util
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

HAS_DEPS = (importlib.util.find_spec("aiohttp") is not None
            and importlib.util.find_spec("loguru") is not None)


@unittest.skipUnless(HAS_DEPS, "需要容器环境（aiohttp + loguru）")
class TestServerChan3(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from utils import notification_dispatcher as nd
        cls.nd = nd

    # ---------------- 类型归一化 ----------------
    def test_aliases_normalize_to_serverchan3(self):
        for alias in ("serverchan3", "ServerChan", "server_chan", "SC3", "sctp", "ft07", " SERVERCHAN3 "):
            self.assertEqual(self.nd.normalize_channel_type(alias), "serverchan3", alias)

    def test_other_types_are_untouched(self):
        self.assertEqual(self.nd.normalize_channel_type("bark"), "bark")
        self.assertEqual(self.nd.normalize_channel_type("ding_talk"), "dingtalk")

    # ---------------- uid 解析 ----------------
    def test_explicit_uid_wins(self):
        self.assertEqual(self.nd.resolve_serverchan3_uid({"uid": "123", "sendkey": "sctp999Tabc"}), "123")

    def test_uid_derived_from_sendkey(self):
        self.assertEqual(self.nd.resolve_serverchan3_uid({"sendkey": "sctp4567Txyz"}), "4567")
        self.assertEqual(self.nd.resolve_serverchan3_uid({"send_key": "SCTP88Tq"}), "88")

    def test_uid_missing(self):
        self.assertEqual(self.nd.resolve_serverchan3_uid({}), "")
        self.assertEqual(self.nd.resolve_serverchan3_uid({"sendkey": "abc"}), "")

    # ---------------- 请求装配 ----------------
    def test_missing_sendkey_is_reported(self):
        got = self.nd.build_serverchan3_request({}, "内容")
        self.assertFalse(got["ok"])
        self.assertIn("SendKey", got["error"])

    def test_turbo_sendkey_is_rejected_with_hint(self):
        got = self.nd.build_serverchan3_request({"sendkey": "SCT123abc", "uid": "1"}, "内容")
        self.assertFalse(got["ok"])
        self.assertIn("sctp", got["error"], "应提示旧版 Turbo 的 SCT 不兼容")

    def test_url_and_payload(self):
        got = self.nd.build_serverchan3_request(
            {"sendkey": "sctp4567Txyz", "tags": "订单|告警"}, "买家已付款", title="闲鱼通知")
        self.assertTrue(got["ok"], got["error"])
        self.assertEqual(got["url"], "https://4567.push.ft07.com/send/sctp4567Txyz.send")
        self.assertEqual(got["payload"]["title"], "闲鱼通知")
        self.assertEqual(got["payload"]["desp"], "买家已付款")
        self.assertEqual(got["payload"]["tags"], "订单|告警")
        self.assertNotIn("short", got["payload"], "未配置时不应带 short 键")

    def test_tags_list_is_joined_with_pipe(self):
        got = self.nd.build_serverchan3_request(
            {"uid": "1", "sendkey": "sctp1Tk", "tags": ["a", "b", "c"]}, "x")
        self.assertEqual(got["payload"]["tags"], "a|b|c")

    def test_title_fallbacks_and_short(self):
        got = self.nd.build_serverchan3_request({"uid": "1", "sendkey": "sctp1Tk"}, "x")
        self.assertEqual(got["payload"]["title"], "闲鱼管理系统通知")
        got = self.nd.build_serverchan3_request(
            {"uid": "1", "sendkey": "sctp1Tk", "title": "配置里的标题"}, "x", title="调用方的标题")
        self.assertEqual(got["payload"]["title"], "配置里的标题", "配置优先于调用方")
        got = self.nd.build_serverchan3_request(
            {"uid": "1", "sendkey": "sctp1Tk", "short": "摘要"}, "x")
        self.assertEqual(got["payload"]["short"], "摘要")

    # ---------------- 响应判定 ----------------
    def test_http_error_is_failure(self):
        got = self.nd.interpret_serverchan3_response(500, "boom")
        self.assertFalse(got["ok"])
        self.assertIn("HTTP 500", got["error"])

    def test_business_code_zero_is_success(self):
        self.assertTrue(self.nd.interpret_serverchan3_response(200, '{"code":0,"message":"ok"}')["ok"])
        self.assertTrue(self.nd.interpret_serverchan3_response(200, '{"code":"0"}')["ok"],
                        "code 为字符串 0 也应算成功")

    def test_business_code_nonzero_is_failure_with_message(self):
        got = self.nd.interpret_serverchan3_response(200, '{"code":40001,"message":"sendkey 无效"}')
        self.assertFalse(got["ok"])
        self.assertEqual(got["error"], "sendkey 无效")
        self.assertIn("40001", got["raw"], "原始响应必须留档")

    def test_non_json_2xx_is_accepted_but_raw_is_kept(self):
        got = self.nd.interpret_serverchan3_response(200, "ok")
        self.assertTrue(got["ok"])
        self.assertEqual(got["raw"], "ok")
        self.assertTrue(self.nd.interpret_serverchan3_response(200, "")["ok"])

    def test_json_without_code_is_accepted(self):
        self.assertTrue(self.nd.interpret_serverchan3_response(200, '{"data":1}')["ok"])

    # ---------------- 边界：不做旧版兼容 ----------------
    @staticmethod
    def _code_only(path: str) -> str:
        """★ 断言"某字符串不该出现"必须先去注释 —— 本项目在这个坑里踩过 5 次：
        解释性注释里提到旧接口，就会让断言假失败（本文件第一版正是如此）。
        """
        import re as _re
        with open(path, encoding="utf-8") as fh:
            return _re.sub(r"#[^\n]*", "", fh.read())

    def test_no_legacy_turbo_endpoint_in_source(self):
        src = self._code_only(os.path.join(ROOT, "utils", "notification_dispatcher.py"))
        self.assertNotIn("sctapi.ftqq.com", src, "只做 SC3，不要引入旧版 Turbo 接口")

    def test_dispatch_has_the_branch(self):
        src = open(os.path.join(ROOT, "utils", "notification_dispatcher.py"),
                   encoding="utf-8").read()
        self.assertIn("_send_serverchan3_notification(config_data, message, title=title", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
