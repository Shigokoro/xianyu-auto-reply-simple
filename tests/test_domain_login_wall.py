"""S1 域层：F8 登录墙被误判为「订单详情获取成功」 回归测试。

F8（P1）
--------
登录态失效时，订单详情页会渲染成登录页，状态解析必然失败返回 unknown。
旧代码只把它当成「状态没解析出来」，随后仍打印「订单详情获取成功」，
上层据此继续把金额/数量/规格写库，既不告警、也不触发 Cookie 刷新或登录恢复。

生产实证（2026-09-14，当日 91 次同一模式）：
    _get_order_status - 订单状态解析候选: selector=unknown (empty),
                        button=unknown (含「立即登录」), button_group=unknown
    _get_order_status - WARNING 无法获取订单状态
    fetch_order_detail - 订单详情获取成功: 3316981044035023495   <- 照常报成功
    XianyuAutoAsync - 订单状态解析为unknown，跳过状态字段写库
    XianyuAutoAsync - 订单金额: 7.00 ...                          <- 照常写库
该状态自 2026-07-21 持续到 09-14，期间订单状态只能靠 WS 消息与人工刷新获得。

修复
----
新增 `_detect_login_wall(button_texts, body_text)`：命中登录墙特征词时
  * `_get_order_status` 置 `_last_login_wall_detected = True`；
  * `fetch_order_detail` 读到该标记就**整体返回 None**，并打 error 级日志 +
    结构化解析事件 —— 上层 `if result:` 分支会按失败处理，不再写库。
"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ODF = os.path.join(ROOT, "utils", "order_detail_fetcher.py")


def raw_code(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return re.sub(r"#[^\n]*", "", fh.read())


class TestLoginWallContract(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.odf = raw_code(ODF)

    def test_markers_include_the_observed_button_text(self):
        self.assertIn("_LOGIN_WALL_MARKERS", self.odf)
        start = self.odf.find("_LOGIN_WALL_MARKERS = (")
        block = self.odf[start:start + 400]
        self.assertIn("立即登录", block, "实证里按钮文本就是「立即登录」，特征词必须包含它")

    def test_detector_exists_and_scans_buttons_and_body(self):
        start = self.odf.find("def _detect_login_wall(self, button_texts")
        self.assertGreater(start, 0, "找不到 _detect_login_wall")
        end = self.odf.find("\n    def ", start + 10)
        body = self.odf[start:end if end > start else start + 1600]
        self.assertIn("button_texts", body)
        self.assertIn("body_text", body)
        self.assertIn("return True", body)

    def test_status_parser_sets_the_flag(self):
        self.assertIn("self._last_login_wall_detected = True", self.odf)

    def test_fetch_returns_none_on_login_wall(self):
        marker = "if getattr(self, " + chr(39) + "_last_login_wall_detected" + chr(39) + ", False):"
        start = self.odf.find(marker)
        self.assertGreater(start, 0, "fetch_order_detail 里没有登录墙判定")
        block = self.odf[start:start + 1200]
        self.assertIn("return None", block, "登录墙时必须返回 None（上层 if result: 会按失败处理）")
        self.assertIn("订单详情获取失败（登录墙）", block, "必须有明确的 error 级日志")
        self.assertIn("_log_order_detail_parse_event", block, "应留下结构化解析事件")

    def test_none_return_is_handled_upstream(self):
        app = raw_code(os.path.join(ROOT, "XianyuAutoAsync.py"))
        idx = app.find("fetch_order_detail_simple(")
        self.assertGreater(idx, 0)
        after = app[idx:idx + 900]
        self.assertIn("if result:", after, "调用方必须以 if result: 判空，否则返回 None 会炸")


HAS_MODULE = True
try:
    import importlib
    importlib.import_module("utils.order_detail_fetcher")
except Exception:
    HAS_MODULE = False


@unittest.skipUnless(HAS_MODULE, "order_detail_fetcher 依赖未满足")
class TestLoginWallRuntime(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        import importlib
        cls.fetcher = importlib.import_module("utils.order_detail_fetcher").OrderDetailFetcher(
            cookie_string=None, headless=True, cookie_id_for_log="test"
        )

    def test_observed_case_is_detected(self):
        self.assertTrue(self.fetcher._detect_login_wall(["立即登录"], ""))

    def test_marker_in_body_text_is_detected(self):
        self.assertTrue(self.fetcher._detect_login_wall([], "请先登录后查看订单详情"))

    def test_qr_login_and_password_markers(self):
        self.assertTrue(self.fetcher._detect_login_wall(["扫码登录"], ""))
        self.assertTrue(self.fetcher._detect_login_wall(["密码登录"], ""))

    def test_normal_order_page_is_not_a_login_wall(self):
        self.assertFalse(self.fetcher._detect_login_wall(["确认收货", "联系卖家"], "订单详情 待发货"))
        self.assertFalse(self.fetcher._detect_login_wall([], "交易成功"))
        self.assertFalse(self.fetcher._detect_login_wall(None, ""))

    def test_none_and_empty_inputs_are_safe(self):
        self.assertFalse(self.fetcher._detect_login_wall([], ""))
        self.assertFalse(self.fetcher._detect_login_wall(None, None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
