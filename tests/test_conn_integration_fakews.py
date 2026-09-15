"""连接层端到端验证：真实 XianyuLive x 假 WebSocket 服务端。

这是 S1-P3 唯一能证明「改完还对」的测试。前置事实（已实测）：
  * XianyuLive 可以用**合成 cookie** 构造成功（不需要真实账号）
  * init() 只发 /reg 与 ackDiff，不等待响应
  * 心跳是 {"lwp": "/!"}，服务端回 {"code": 200, "headers": {"mid": 同一个mid}} 即算应答

为了让测试快且**完全不出网**，这里打桩三处：
  * refresh_token      —— 本来要去 passport.goofish.com 换 token
  * token_refresh_loop / cookie_refresh_loop / pause_cleanup_loop —— 与本测试无关
其余（main / init / heartbeat_loop / 看门狗 / _force_websocket_reconnect）全是真代码。

本机（py3.9，无 playwright/DrissionPage）会自动 skip；在容器里执行才算数。
"""
import asyncio
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from conn.session import LivenessPolicy  # noqa: E402
from fake_ws_server import FakeGoofishServer, make_sync_package  # noqa: E402

try:
    from XianyuAutoAsync import XianyuLive  # noqa: E402

    HAS_APP = True
    IMPORT_ERROR = ""
except Exception as _exc:  # pragma: no cover - 本机必然走这里
    XianyuLive = None  # type: ignore
    HAS_APP = False
    IMPORT_ERROR = repr(_exc)


FAKE_COOKIE = "unb=3346603064; cookie2=fakecookie2; _m_h5_tk=faketoken1234_1700000000000; cna=fakecna"


def build_live(server, *, hb_interval=0.4, hb_timeout=1.0, grace=2.0, wd_interval=0.3,
               refresh_delay=0.0):
    live = XianyuLive(FAKE_COOKIE)
    live.base_url = server.url

    async def fake_refresh(*args, **kwargs):
        if refresh_delay:
            # 模拟"等人工介入"：refresh_token 会阻塞这么久
            await asyncio.sleep(refresh_delay)
        live.current_token = "FAKE_TOKEN"
        live.last_token_refresh_time = time.time()
        return None

    async def noop_loop(*args, **kwargs):
        while True:
            await asyncio.sleep(3600)

    live.refresh_token = fake_refresh
    live.token_refresh_loop = noop_loop
    live.cookie_refresh_loop = noop_loop
    live.pause_cleanup_loop = noop_loop
    live.message_queue_enabled = False          # 本测试只验证连接层

    live.heartbeat_interval = hb_interval
    live.heartbeat_timeout = hb_timeout
    live.stream_watchdog_check_interval = wd_interval
    live._liveness_policy = LivenessPolicy(
        heartbeat_interval=hb_interval, heartbeat_timeout=hb_timeout, grace_period=grace
    )
    return live


async def run_with_server(live_factory, body, *, total_timeout=90.0):
    server = await FakeGoofishServer().start()
    task = None
    try:
        live = live_factory(server)
        task = asyncio.create_task(live.main())
        return await asyncio.wait_for(body(server, live), timeout=total_timeout)
    finally:
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await server.stop()


@unittest.skipUnless(HAS_APP, "需要完整运行环境（容器内执行）；本机缺依赖: " + IMPORT_ERROR[:150])
class TestConnectionLayerEndToEnd(unittest.TestCase):

    def test_connects_registers_and_keeps_heartbeat(self):
        """正常场景：连上 -> /reg -> 心跳应答持续 -> 不出现任何自掐重连。"""

        async def body(server, live):
            await asyncio.sleep(4.0)
            return {
                "connections": server.connections,
                "max_concurrent": server.max_concurrent,
                "reg": server.count_lwp("/reg"),
                "ackdiff": server.count_lwp("/r/SyncStatus/ackDiff"),
                "hb_answered": server.heartbeats_answered,
                "hb_ignored": server.heartbeats_ignored,
                "metrics": live._session_metrics.snapshot(),
                "ws_present": live.ws is not None,
            }

        r = asyncio.run(run_with_server(build_live, body))

        self.assertGreaterEqual(r["connections"], 1, "应当成功连上假服务端")
        self.assertGreaterEqual(r["reg"], 1, "init() 应发出 /reg")
        self.assertGreaterEqual(r["ackdiff"], 1, "init() 应发出 ackDiff")
        self.assertGreaterEqual(r["hb_answered"], 2, "心跳应被服务端应答至少两次")
        self.assertEqual(r["hb_ignored"], 0, "responsive 模式下不应有心跳被忽略")
        self.assertTrue(r["ws_present"], "连接应保持")

        m = r["metrics"]
        self.assertEqual(m["reconnects_self_inflicted"], 0, "★ 不应出现任何自掐重连")
        self.assertEqual(m["reconnects_heartbeat_stale"], 0, "心跳正常时不应判失联")
        self.assertGreater(m["watchdog_idle_skips"], 0, "看门狗应判定过 HEALTHY 并跳过动作")
        self.assertEqual(r["max_concurrent"], 1, "★ 单连接原则：任何时刻只应有一条连接")

    def test_server_goes_silent_triggers_heartbeat_stale_reconnect(self):
        """★ C-02 核心：服务端保留 TCP 但不回心跳 —— 看门狗必须发现并重连。

        旧代码在这个场景下是 continue（心跳失联反而跳过检测），永远发现不了。
        """

        async def body(server, live):
            deadline = time.time() + 8.0
            while time.time() < deadline and server.heartbeats_answered < 2:
                await asyncio.sleep(0.2)
            first_connections = server.connections
            answered_before = server.heartbeats_answered

            server.set_mode("silent")   # 保留 TCP，不回心跳

            deadline = time.time() + 15.0
            while time.time() < deadline:
                await asyncio.sleep(0.3)
                if live._session_metrics.reconnects_heartbeat_stale > 0:
                    break

            # 指标翻转只说明"看门狗决定重连了"；真正建立新连接还要等主循环
            # 取消并回收后台任务（_cancel_background_tasks 自身最长等 5 秒），
            # 所以这里单独给一个等待窗口 —— 否则断言会跑在重连完成之前。
            deadline = time.time() + 25.0
            while time.time() < deadline and server.connections <= first_connections:
                await asyncio.sleep(0.3)

            return {
                "answered_before": answered_before,
                "connections_before": first_connections,
                "connections_after": server.connections,
                "hb_ignored": server.heartbeats_ignored,
                "metrics": live._session_metrics.snapshot(),
            }

        r = asyncio.run(run_with_server(build_live, body))

        self.assertGreaterEqual(r["answered_before"], 2, "静默前应已有心跳应答")
        self.assertGreater(r["hb_ignored"], 0, "静默后服务端应开始忽略心跳")
        m = r["metrics"]
        self.assertGreaterEqual(m["reconnects_heartbeat_stale"], 1,
                                "★ 心跳失联必须触发重连（旧代码在这里 continue 跳过）")
        self.assertEqual(m["reconnects_self_inflicted"], 0, "不应被记成自掐重连")
        self.assertGreater(r["connections_after"], r["connections_before"],
                           "重连应当真的建立了新连接")

    def test_cold_but_healthy_does_not_reconnect(self):
        """反向守门：服务端正常应答但长期没有业务包时，绝不能因为冷清就重连。

        这正是旧代码每 30 分钟自掐一次的触发条件。
        """

        async def body(server, live):
            await asyncio.sleep(6.0)
            return {
                "hb_answered": server.heartbeats_answered,
                "connections": server.connections,
                "metrics": live._session_metrics.snapshot(),
            }

        r = asyncio.run(run_with_server(build_live, body))
        m = r["metrics"]
        self.assertGreaterEqual(r["hb_answered"], 3)
        self.assertEqual(r["connections"], 1, "★ 冷清但健康时不应重连（旧代码会掐断重连）")
        self.assertEqual(m["reconnects_self_inflicted"], 0)
        self.assertEqual(m["reconnects_heartbeat_stale"], 0)
        self.assertGreater(m["watchdog_idle_skips"], 0)


    def test_auth_wait_happens_before_any_connection(self):
        """★ C-01：人工鉴权等待期间，服务端不应看到任何 WebSocket。

        旧流程在 init() 里做鉴权，也就是连接**已经建立之后** —— 那段时间里
        WebSocket 处于"连上却从不 /reg、从不发心跳、不消费消息"的半开状态，
        账号实际离线，日志却只显示"重连中"。

        新流程把鉴权前置：等待期间服务端连接数必须恒为 0。
        """
        delay = 3.0

        async def body(server, live):
            # 鉴权还没完成（delay 秒），连接数必须是 0
            await asyncio.sleep(delay * 0.8)
            during_wait = server.connections
            regs_during_wait = server.count_lwp("/reg")
            heartbeats_during_wait = server.heartbeats_answered

            # 等鉴权完成 + 连接建立
            deadline = time.time() + 20.0
            while time.time() < deadline and server.count_lwp("/reg") < 1:
                await asyncio.sleep(0.2)

            return {
                "connections_during_wait": during_wait,
                "regs_during_wait": regs_during_wait,
                "heartbeats_during_wait": heartbeats_during_wait,
                "final_connections": server.connections,
                "final_regs": server.count_lwp("/reg"),
            }

        r = asyncio.run(
            run_with_server(lambda s: build_live(s, refresh_delay=delay), body, total_timeout=60.0)
        )

        self.assertEqual(r["connections_during_wait"], 0,
                         "★ 鉴权等待期间不应建立任何 WebSocket（半开连接）")
        self.assertEqual(r["regs_during_wait"], 0, "等待期间不应发出 /reg")
        self.assertEqual(r["heartbeats_during_wait"], 0, "等待期间不应有注册/心跳")
        self.assertGreaterEqual(r["final_connections"], 1, "鉴权完成后应正常建连")
        self.assertGreaterEqual(r["final_regs"], 1, "鉴权完成后应发出 /reg")

    def test_priority_classifier_decodes_base64(self):
        """★ C-10：应用里的分类器必须先 base64 解码。

        旧实现直接对 base64 文本做关键词匹配，真实负载是 base64(JSON)，
        所以永远匹配不上 —— 优先级恒为 3（最低）。
        """

        async def body(server, live):
            return {
                "order": live._get_message_priority(
                    json.loads(make_sync_package({"orderId": "3316849681105006567", "consign": "ok"}))
                ),
                "refund": live._get_message_priority(
                    json.loads(make_sync_package({"refund": "applied"}))
                ),
                "chat": live._get_message_priority(
                    json.loads(make_sync_package({"cid": "x@goofish", "content": "hi"}))
                ),
                "heartbeat": live._get_message_priority({"code": 200}),
                "junk": live._get_message_priority({"foo": 1}),
            }

        r = asyncio.run(run_with_server(build_live, body))
        self.assertEqual(r["order"], 1, "订单消息应判为 P1（旧代码恒为 P3）")
        self.assertEqual(r["refund"], 1, "退款消息应判为 P1")
        self.assertEqual(r["chat"], 2, "聊天消息应判为 P2")
        self.assertEqual(r["heartbeat"], 0, "心跳应答应判为 P0")
        self.assertEqual(r["junk"], 3, "无法识别的内容才落到 P3")

    def test_queued_sync_package_reaches_worker(self):
        """消息路径接通 conn.queue 后，服务端下发的同步包应被 worker 取出并处理。"""

        async def body(server, live):
            live.message_queue_enabled = True
            live.message_queue_workers = 1
            seen = []

            async def spy(message_data, websocket, msg_id="unknown"):
                seen.append(msg_id)
                return None

            live.handle_message = spy
            await asyncio.sleep(1.5)          # 等 worker 起来并完成 /reg
            pushed = await server.push_sync_package(
                {"orderId": "3316849681105006567", "consign": "ok"}, mid="PUSH-1"
            )
            deadline = time.time() + 10.0
            while time.time() < deadline and not seen:
                await asyncio.sleep(0.2)
            return {
                "pushed": pushed,
                "seen": list(seen),
                "qsize": live.message_queue.qsize(),
                "snapshot": live.message_queue.snapshot(),
            }

        r = asyncio.run(run_with_server(build_live, body, total_timeout=60.0))
        self.assertTrue(r["pushed"], "服务端应成功下发同步包")
        self.assertTrue(r["seen"], "同步包应被 worker 取出并交给 handle_message")
        self.assertIn("PUSH-1", r["seen"])
        self.assertEqual(r["snapshot"]["dequeued"], len(r["seen"]))

    def test_reconnect_clears_stale_queue(self):
        """★ C-05：重连时排空队列，旧连接的残留消息不得留给新连接。

        旧实现重连/停止都不清队列，残留项带着**已关闭的 websocket** 被新 worker 处理，
        买家永久收不到回复。
        """

        async def body(server, live):
            live.message_queue_enabled = True
            await asyncio.sleep(1.0)

            # 人为塞入一条"属于旧连接"的消息
            await live.message_queue.put(
                {"body": {"syncPushPackage": {"data": [{"data": ""}]}}},
                priority=3, websocket=object(), msg_id="STALE-1",
            )
            before = live.message_queue.qsize()

            # 重连路径会再调一次 _start_message_queue_workers
            await live._start_message_queue_workers()
            after = live.message_queue.qsize()
            return {"before": before, "after": after, "cleared": live.message_queue.stats["cleared"]}

        r = asyncio.run(run_with_server(build_live, body, total_timeout=60.0))
        self.assertGreaterEqual(r["before"], 1, "应有一条残留消息")
        self.assertEqual(r["after"], 0, "★ 重连后队列必须为空")
        self.assertGreaterEqual(r["cleared"], 1, "应记录到清空动作")

    def test_no_orphan_heartbeat_after_pause_resume_cycles(self):
        """★ C-06：反复走"暂停-恢复"后，同一条连接上只能有一个心跳循环。

        旧代码在 _execute_cookie_refresh 里裸 cancel（不 await、不置 None）后直接
        create_task 覆盖 self.heartbeat_task；与主循环的创建点交叉即可产生孤儿 ——
        孤儿绑定的正是当前活跃连接，会一直发心跳。

        两重断言：
          1) 存活的心跳任务数必须恰好为 1（直接数协程，最硬的证据）
          2) 服务端观察到的心跳频率必须约等于 1/interval（两个循环会翻倍）
        """

        def live_heartbeat_tasks():
            out = []
            for t in asyncio.all_tasks():
                if t.done():
                    continue
                coro = getattr(t, "get_coro", lambda: None)()
                name = getattr(coro, "__qualname__", "") or ""
                if "heartbeat_loop" in name:
                    out.append(t)
            return out

        async def body(server, live):
            await asyncio.sleep(2.0)
            tasks_after_connect = len(live_heartbeat_tasks())

            # 模拟 Cookie 刷新的暂停-恢复循环（旧代码正是在这里覆盖引用）
            for _ in range(3):
                await live._pause_heartbeat()
                await asyncio.sleep(0.1)
                await live.ensure_heartbeat()
            await asyncio.sleep(0.5)

            tasks_after_cycles = len(live_heartbeat_tasks())
            ref_alive = live.heartbeat_task is not None and not live.heartbeat_task.done()

            mark = server.heartbeats_answered
            window = 3.0
            await asyncio.sleep(window)
            burst = server.heartbeats_answered - mark

            return {
                "tasks_after_connect": tasks_after_connect,
                "tasks_after_cycles": tasks_after_cycles,
                "ref_alive": ref_alive,
                "burst": burst,
                "window": window,
                "interval": live.heartbeat_interval,
            }

        r = asyncio.run(run_with_server(build_live, body, total_timeout=60.0))

        self.assertEqual(r["tasks_after_connect"], 1, "连接建立后应恰好有一个心跳任务")
        self.assertEqual(r["tasks_after_cycles"], 1,
                         "★ 暂停-恢复 3 轮后仍应只有一个心跳任务（旧代码会产生孤儿）")
        self.assertTrue(r["ref_alive"], "self.heartbeat_task 应指向存活任务")

        expected = r["window"] / r["interval"]          # 单个心跳循环的预期条数
        self.assertLess(
            r["burst"], expected * 1.7,
            "★ 心跳频率 %.1f/s 明显高于单循环的 %.1f/s —— 说明同一条连接上有多个心跳在跑"
            % (r["burst"] / r["window"], 1.0 / r["interval"]),
        )
        self.assertGreater(r["burst"], expected * 0.4, "心跳不应完全停掉")

    def test_conversation_message_is_cache_only(self):
        """conn.router 判定：纯会话报文只更新 cid 缓存，不进业务处理。

        这类报文是发货链路拿到 cid 的关键来源（避免额外建连，F-1），
        但它本身没有业务内容，不该占用 worker。
        """

        async def body(server, live):
            live.message_queue_enabled = True
            live.message_queue_workers = 1
            handled = []
            cached = []

            async def spy_handle(message_data, websocket, msg_id="unknown"):
                handled.append(msg_id)
                return None

            original_cache = live._cache_conversation_cid_from_message

            def spy_cache(message_data):
                cached.append(message_data)
                return original_cache(message_data)

            live.handle_message = spy_handle
            live._cache_conversation_cid_from_message = spy_cache
            await asyncio.sleep(1.5)

            conv = {
                "headers": {"mid": "CONV-1"},
                "body": {
                    "singleChatConversation": {
                        "cid": "9988@goofish",
                        "pairFirst": "3346603064",      # = 假 cookie 里的 myid
                        "pairSecond": "222",
                    }
                },
            }
            pushed = await server.push_raw(conv)
            await asyncio.sleep(2.0)
            return {
                "pushed": pushed,
                "cached": len(cached),
                "handled": list(handled),
                "cid_cache": dict(getattr(live, "_conversation_cid_cache", {})),
            }

        r = asyncio.run(run_with_server(build_live, body, total_timeout=60.0))
        self.assertTrue(r["pushed"], "应成功下发会话报文")
        self.assertGreaterEqual(r["cached"], 1, "会话报文应触发 cid 缓存更新")
        self.assertEqual(r["handled"], [], "★ 纯会话报文不应进入业务处理（应判 CACHE_ONLY）")
        self.assertEqual(r["cid_cache"].get("222"), "9988", "cid 应以买家 uid 为键缓存")

if __name__ == "__main__":
    unittest.main(verbosity=2)
