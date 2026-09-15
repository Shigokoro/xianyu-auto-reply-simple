"""S1-P4 域层：F2 超时未结算订单补偿刷新 回归测试。

F2（P1）—— 自我续期死循环 + 对陈年订单自动发货
--------------------------------------------
`_get_stale_unsettled_orders` 用 updated_at 判断"陈旧"（超过 10 分钟未更新），
但**刷新动作本身**会把 updated_at 写成 CURRENT_TIMESTAMP ——
10 分钟后又满足条件，于是同一订单被无限重试。

生产实证（2026-09-14 日志，同一订单 15 小时以上）：
    00:03:53 补偿刷新订单详情: order_id=3316981044035023495, status=processing
    22:28:16 ... updated_at=2026-09-14 14:18:11
    22:38:25 ... updated_at=2026-09-14 14:28:24     <- 每次恰好前移约 10 分钟
    22:48:38 ... updated_at=2026-09-14 14:38:33
当日"订单状态解析为 unknown" 计数 91 次（约等于每 10 分钟一次 x 15 小时）。

该订单在 DB 中的事实：created_at=2026-08-19（一个月前），
delivery_logs 0 条、delivery_finalization_states 0 条 ——
即一个陈年订单被每 10 分钟抓一次详情页（每次起一个无头浏览器），
且一旦解析出「待发货」就会给它补发卡券。

修复
----
  1) 尝试次数上限 + 指数退避（_stale_recovery_gate）
     首次 go，随后 base * 2^(n-1) 退避；达到上限后 exhausted，不再重试
  2) 陈年订单发货闸门（_is_recovery_delivery_too_old）
     超过 XY_STALE_RECOVERY_DELIVERY_MAX_AGE_DAYS（默认 7 天）不再自动补发

三者都可用环境变量调整：
  XY_STALE_RECOVERY_MAX_ATTEMPTS（默认 3）
  XY_STALE_RECOVERY_BACKOFF_SECONDS（默认 600，即 10 分钟起步）
  XY_STALE_RECOVERY_DELIVERY_MAX_AGE_DAYS（默认 7；0 = 关闭闸门）
"""
import asyncio
import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_conn_integration_fakews import HAS_APP, IMPORT_ERROR, build_live, run_with_server  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "XianyuAutoAsync.py")


def raw_code(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return re.sub(r"#[^\n]*", "", fh.read())


class TestStaleRecoveryContract(unittest.TestCase):
    """源码契约：闸门必须真的挡在动作前面。"""

    @classmethod
    def setUpClass(cls):
        cls.app = raw_code(APP)

    def _recover_body(self):
        start = self.app.find("async def _recover_stale_unsettled_orders")
        self.assertGreater(start, 0)
        end = self.app.find("\n    def ", start + 10)
        return self.app[start:end if end > start else start + 12000]

    def test_attempt_gate_precedes_refresh(self):
        body = self._recover_body()
        gate = body.find("_stale_recovery_gate")
        fetch = body.find("fetch_order_detail_info")
        self.assertGreater(gate, 0, "循环里必须有尝试次数闸门")
        self.assertGreater(fetch, 0)
        self.assertLess(gate, fetch, "闸门必须在抓取订单详情之前生效")

    def test_age_gate_precedes_recovery_delivery(self):
        body = self._recover_body()
        age = body.find("_is_recovery_delivery_too_old")
        deliver = body.find("_auto_deliver_recovered_pending_order")
        self.assertGreater(age, 0, "补发货之前必须有年龄闸门")
        self.assertGreater(deliver, 0)
        self.assertLess(age, deliver, "年龄闸门必须在补偿发货之前生效")

    def test_gate_has_three_outcomes(self):
        start = self.app.find("def _stale_recovery_gate")
        self.assertGreater(start, 0)
        body = self.app[start:start + 1800]
        for token in ("go", "backoff", "exhausted"):
            self.assertIn(token, body, "闸门应区分 " + token)

    def test_caps_are_configurable(self):
        self.assertIn("XY_STALE_RECOVERY_MAX_ATTEMPTS", self.app)
        self.assertIn("XY_STALE_RECOVERY_BACKOFF_SECONDS", self.app)
        self.assertIn("XY_STALE_RECOVERY_DELIVERY_MAX_AGE_DAYS", self.app)


@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestStaleRecoveryRuntime(unittest.TestCase):

    def test_parse_db_timestamp(self):
        async def body(server, live):
            return {
                "ok": live._parse_db_timestamp("2026-08-19 07:46:17"),
                "none_input": live._parse_db_timestamp(None),
                "empty": live._parse_db_timestamp(""),
                "junk": live._parse_db_timestamp("not-a-time"),
            }

        r = asyncio.run(run_with_server(build_live, body, total_timeout=60.0))
        self.assertIsNotNone(r["ok"], "应能解析 SQLite 的 CURRENT_TIMESTAMP 格式")
        self.assertIsNone(r["none_input"])
        self.assertIsNone(r["empty"])
        self.assertIsNone(r["junk"])

    def test_age_gate_blocks_ancient_orders(self):
        async def body(server, live):
            old = {"created_at": "2026-08-19 07:46:17"}
            recent = {"created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())}
            return {
                "old": live._is_recovery_delivery_too_old(old),
                "recent": live._is_recovery_delivery_too_old(recent),
                "missing": live._is_recovery_delivery_too_old({}),
                "none_input": live._is_recovery_delivery_too_old(None),
                "max_age": live._stale_recovery_delivery_max_age_days,
            }

        r = asyncio.run(run_with_server(build_live, body, total_timeout=60.0))
        self.assertEqual(r["max_age"], 7.0, "默认年龄闸门应为 7 天")
        self.assertTrue(r["old"], "一个月前的订单必须被闸门拦住")
        self.assertFalse(r["recent"], "刚创建的订单不应被拦")
        self.assertFalse(r["missing"], "取不到时间时按不知道年龄放行，不误伤")
        self.assertFalse(r["none_input"])

    def test_attempt_gate_go_backoff_exhausted(self):
        async def body(server, live):
            live._stale_recovery_backoff_base = 600.0
            live._stale_recovery_max_attempts = 3
            oid = "TEST-F2-GATE"
            seq = [live._stale_recovery_gate(oid) for _ in range(4)]
            # 每次调用前清掉退避时间，单独观察"次数上限"这一条
            more = []
            for _ in range(4):
                live._stale_recovery_attempts[oid]["next_at"] = 0
                more.append(live._stale_recovery_gate(oid))
            return {
                "seq": seq,
                "more": more,
                "attempts": live._stale_recovery_attempts[oid]["attempts"],
                "max": live._stale_recovery_max_attempts,
            }

        r = asyncio.run(run_with_server(build_live, body, total_timeout=60.0))
        self.assertEqual(r["seq"][0], "go", "首次应放行")
        self.assertEqual(r["seq"][1], "backoff", "紧接着必须退避，不能立刻再刷")
        self.assertEqual(r["seq"][2], "backoff")
        self.assertEqual(r["seq"][3], "backoff")
        self.assertEqual(r["more"][-1], "exhausted",
                         "达到次数上限后必须放弃（旧实现是无限重试）")
        self.assertEqual(r["more"][-2], "exhausted", "放弃之后不允许再放行")
        self.assertEqual(int(r["attempts"]), int(r["max"]),
                         "尝试次数应恰好停在 max_attempts")


if __name__ == "__main__":
    unittest.main(verbosity=2)
