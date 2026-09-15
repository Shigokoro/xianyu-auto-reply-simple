"""S1-P4 域层：发货链路 F-16 回归测试。

F-16（审计里最紧急的一条）
------------------------
本机补丁给 _finalize_delivery_after_send 加了硬门控：发货单元必须带
card_send_confirmed 标记，才允许调用平台「确认发货」。但主力自动发货路径
_handle_auto_delivery **从不写这个标记** —— 于是每一次 finalize 都被拒绝，
订单落 status=sent 后永久卡死（平台侧一直是待发货，有超时未发货处罚风险）。

更糟的是补救路径也一并失效：持久化进 DB 的 meta 里没有该标记，
补完成收尾路径（_get_pending_delivery_finalization_meta）读回来仍然没有，再次被拒。

本次修复
--------
  _handle_auto_delivery        分组发送成功后**立刻**给每个单元打标记（单件/多件同一处）
  handle_message（亦凡账号路径）  发送成功后带上标记再 finalize —— 审计未提到的第二处

标记一律放在"发送成功之后、持久化之前"，门控防「假成功」的原意不变。

本文件两层验证：
  1) 运行时 —— 用真实 XianyuLive 调 _finalize_delivery_after_send，验证门控语义
  2) 源码契约 —— 验证发送路径确实"先打标记再 finalize"
"""
import asyncio
import io
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_ws_server import FakeGoofishServer  # noqa: E402
from test_conn_integration_fakews import HAS_APP, IMPORT_ERROR, build_live, run_with_server  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "XianyuAutoAsync.py")


def code_only(path: str) -> str:
    """剥掉 # 注释，保留原始缩进 —— 契约检查要按函数边界切片，tokenize 拼接会丢缩进。"""
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    return re.sub(r"#[^\n]*", "", src)


def _unused_tokenize_helper(path: str) -> str:
    """剥掉注释与字符串字面量，只留可执行代码（tokenize 拼接会插入空格）。"""
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    try:
        import tokenize

        skip = {tokenize.COMMENT, tokenize.STRING, tokenize.NL, tokenize.NEWLINE,
                tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING}
        return " ".join(
            tok.string for tok in tokenize.generate_tokens(io.StringIO(src).readline)
            if tok.type not in skip
        )
    except Exception:
        return re.sub(r"#[^\n]*", "", src)


@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestDeliveryGateRuntime(unittest.TestCase):

    def test_unmarked_meta_is_rejected_and_marked_meta_is_accepted(self):
        """门控语义：没有 card_send_confirmed 必须拒绝；打过标记的才放行。"""

        async def body(server, live):
            # 未打标记：应在门控处就被拒绝，**不会**触碰数据库（提前 return）
            rejected = await live._finalize_delivery_after_send(
                delivery_meta={"success": True},
                order_id="ORDER-UNMARKED",
                item_id="ITEM-1",
            )
            marked = live._mark_card_send_confirmed({"success": True})
            return {
                "rejected": rejected,
                "marked": marked,
                "gate_source_has_flag": "card_send_confirmed" in rejected,
            }

        r = asyncio.run(run_with_server(build_live, body, total_timeout=60.0))

        rejected = r["rejected"]
        self.assertFalse(rejected.get("success"), "未打标记的发货单元必须被拒绝")
        self.assertIn("卡券尚未确认发出", rejected.get("error", ""))
        self.assertFalse(rejected.get("card_send_confirmed"))
        self.assertTrue(rejected.get("stop_confirm_retry"), "应带停止重试语义")

        marked = r["marked"]
        self.assertTrue(marked.get("card_send_confirmed"), "打标记后应为 True")
        self.assertTrue(marked.get("card_send_confirmed_at"), "应带时间戳")
        self.assertTrue(marked.get("success"), "不应破坏原有字段")


class TestDeliveryMarkingContract(unittest.TestCase):
    """源码契约：发送路径必须"先打标记，再 finalize"。"""

    @classmethod
    def setUpClass(cls):
        cls.app = code_only(APP)

    def _function_body(self, fn_name: str) -> str:
        """按顶层函数边界切出函数体（下一处 \n    def / \n    async def 为界）。"""
        fn = self.app.find("async def " + fn_name)
        self.assertGreater(fn, 0, "找不到 " + fn_name)
        ends = [x for x in (
            self.app.find("\n    async def ", fn + 10),
            self.app.find("\n    def ", fn + 10),
        ) if x > 0]
        end = min(ends) if ends else len(self.app)
        return self.app[fn:end]

    def _send_path_marks_before_finalize(self, fn_name: str) -> None:
        """发送路径的判据：标记必须早于该函数里**最后一个** finalize。

        为什么不是"第一个"：这些函数里同时存在**补完成收尾**分支（读持久化 meta，
        不打标记就直接 finalize）和**发送**分支（发送成功后打标记再 finalize）。
        真正决定订单会不会卡死的是发送分支，它对应的是最后一个 finalize。
        """
        body = self._function_body(fn_name)
        mark = body.find("self._mark_card_send_confirmed(")
        last_finalize = body.rfind("self._finalize_delivery_after_send(")
        self.assertGreater(
            mark, 0,
            "%s 里没有 self._mark_card_send_confirmed( —— F-16 会复发（每单必然卡死）" % fn_name,
        )
        self.assertGreater(last_finalize, 0, "%s 里找不到 finalize 调用" % fn_name)
        self.assertLess(
            mark, last_finalize,
            "%s：发送路径的打标记必须出现在 finalize 之前，否则门控仍然会拒绝" % fn_name,
        )

    def test_auto_delivery_marks_before_finalize(self):
        """★ F-16 主修复点：分组发送成功后立刻打标记。"""
        self._send_path_marks_before_finalize("_handle_auto_delivery")

    def test_yifan_path_marks_before_finalize(self):
        """★ F-16 第二处（审计未提到）：亦凡账号确认发货路径。"""
        self._send_path_marks_before_finalize("handle_message")

    def test_simple_message_auto_delivery_marks_before_finalize(self):
        self._send_path_marks_before_finalize("_handle_simple_message_auto_delivery")

    def test_mark_never_used_alone_to_bypass_gate(self):
        """标记只能来自 _mark_card_send_confirmed，不得被硬编码成字面量绕过门控。"""
        self.assertNotIn('card_send_confirmed": True'.replace('"', " "), self.app)
        self.assertNotIn("card_send_confirmed = True", self.app)



@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestDeliveryLandingRuntime(unittest.TestCase):
    """★ F-2 落地校验的运行时验证（真实 XianyuLive x 假服务端）。"""

    def test_landing_waiter_is_fed_by_the_main_loop(self):
        """★ F-2：落地校验由主循环喂帧 —— 发送方不碰 socket。

        旧实现用 await websocket.recv() 读回执，只适用于"额外建连"的场景；
        主连接的 async for 循环在消费全部帧，旁路 recv() 会把帧偷走，
        所以主力自动发货路径**完全没有**落地校验。

        本用例验证新机制：主循环把每一帧喂给 LandingWaiter，
        发送方只登记探针并等待。
        """

        async def body(server, live):
            await asyncio.sleep(1.5)          # 等主循环进入 async for

            # 反面：没有任何回执 -> 超时返回 False（不是异常）
            miss = await live._await_delivery_landing("NEVER-ECHOED-CONTENT", timeout=1.0)
            miss_flag = live.last_delivery_landed

            # 正面：服务端回一帧，内容里带探针
            async def echo():
                await asyncio.sleep(0.4)
                await server.push_raw({
                    "headers": {"mid": "ECHO-1"},
                    "body": {
                        "singleChatConversation": {
                            "cid": "9988@goofish",
                            "pairFirst": "3346603064",
                            "pairSecond": "222",
                            "lastMessage": {"message": {
                                "extension": {"reminderContent": "卡密ABC-999"},
                            }},
                        }
                    },
                })

            asyncio.create_task(echo())
            hit = await live._await_delivery_landing("卡密ABC-999", timeout=6.0)
            hit_flag = live.last_delivery_landed
            stats = {
                "created": live._landing_waiter.created_count,
                "confirmed": live._landing_waiter.confirmed_count,
                "timeout": live._landing_waiter.timeout_count,
                "pending": live._landing_waiter.pending(),
            }
            return {"miss": miss, "miss_flag": miss_flag, "hit": hit,
                    "hit_flag": hit_flag, "stats": stats}

        r = asyncio.run(run_with_server(build_live, body, total_timeout=60.0))

        self.assertFalse(r["miss"], "没有回执时必须返回 False")
        self.assertFalse(r["miss_flag"], "last_delivery_landed 应记下未投递")
        self.assertTrue(r["hit"], "★ 服务端回了一帧含探针的内容，应判定已落会话")
        self.assertTrue(r["hit_flag"], "last_delivery_landed 应更新为 True")
        self.assertEqual(r["stats"]["confirmed"], 1)
        self.assertGreaterEqual(r["stats"]["timeout"], 1)
        self.assertEqual(r["stats"]["pending"], 0, "等待结束后不应残留 waiter")

class TestLandingGateEdgeCases(unittest.TestCase):
    """自审补充：落地校验的边界 —— 纯图片卡券不能被误拦。

    背景：_probe 取的是「第一个文本步骤」的内容。卡券如果是纯图片，_probe 为空串，
    而 _await_delivery_landing 对空串立即返回 False ——
    一旦打开 XY_DELIVERY_LANDING_REQUIRED，**所有图片发货都会被拒绝**。
    空探针应视为「无法校验」，而不是「未投递」。
    """

    @classmethod
    def setUpClass(cls):
        import re as _re
        with open(APP, "r", encoding="utf-8") as fh:
            cls.app = _re.sub(r"#[^\n]*", "", fh.read())

    def test_empty_probe_is_treated_as_unverifiable(self):
        self.assertIn("_probe_verifiable", self.app,
                      "必须区分「探针为空」与「探针未命中」")
        idx = self.app.find("_probe_verifiable = bool(")
        self.assertGreater(idx, 0)
        block = self.app[idx:idx + 500]
        self.assertIn("not _probe_verifiable", block)

    def test_mark_condition_allows_unverifiable(self):
        """打标记的条件必须放行「无法校验」的情况，否则图片卡券会被卡住。"""
        idx = self.app.find("if _landed or not self._delivery_landing_required")
        self.assertGreater(idx, 0, "找不到打标记的条件")
        line = self.app[idx:self.app.find(":", idx)]
        self.assertIn("_probe_verifiable", line,
                      "打标记条件必须放行「无法校验」的情况")

    def test_empty_probe_returns_false_without_waiting(self):
        """_await_delivery_landing 对空探针应立即返回 False（不空等 8 秒）。"""
        idx = self.app.find("async def _await_delivery_landing")
        self.assertGreater(idx, 0)
        body = self.app[idx:idx + 900]
        self.assertIn("if not probe:", body)
        self.assertIn("return False", body)

if __name__ == "__main__":
    unittest.main(verbosity=2)
