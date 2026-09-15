"""看门狗接线契约测试（S1-P3 / C-02）。

职责分工（本文件就是守这个分工的）：
  XianyuAutoAsync.message_stream_watchdog_loop  = 薄适配器
      只提供 probe / on_reconnect / should_stop 三个接口，不含任何判定逻辑
  conn.session.liveness_watchdog_loop           = 判定执行体
      负责「按节拍采样 -> 问策略 -> 该动手才动手」，其行为由
      tests/test_conn_watchdog_loop.py 用注入探针做完整覆盖

这里守的是「适配器没有再偷偷把旧判据写回来」，以及执行体确实把重连挡在策略判断之后。

之所以用源码契约而不是跑真实循环：跑 watchdog 需要拉起 XianyuLive
（连带 playwright / DrissionPage / DB），成本高且脆弱。
"""
import io
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "XianyuAutoAsync.py")
LOOP = os.path.join(ROOT, "conn", "session.py")


def code_only(path: str) -> str:
    """取出**可执行代码**：剥掉注释与所有字符串字面量（含 docstring）。

    必须剥字符串：旧判据的原文被写进新方法的 docstring 里做说明，
    只按子串搜索会把「文档里提到了它」误判成「代码里还在用它」。
    用 tokenize 而不是正则，因为 docstring 也是字符串，
    且正文里有大量含 # 的中文字符串。
    """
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


class TestAppAdapter(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = code_only(APP)

    def test_adapter_delegates_to_conn_loop(self):
        self.assertIn("liveness_watchdog_loop", self.app,
                      "应用没有接线到 conn.session.liveness_watchdog_loop")

    def test_adapter_supplies_probe_reconnect_stop(self):
        for name in ("_liveness_probe", "_watchdog_reconnect", "_watchdog_should_stop"):
            self.assertIn(name, self.app, "适配器缺少 " + name)

    def test_old_inverted_heartbeat_skip_is_gone(self):
        """旧代码：心跳失联反而 continue，把最危险的场景排除在检测之外。"""
        pattern = re.compile(r"if\s+heartbeat_age\s*>\s*heartbeat_stale_timeout\s*:\s*continue")
        self.assertIsNone(pattern.search(self.app), "旧的反向逻辑（心跳失联 -> continue）又回来了")

    def test_old_business_idle_self_kill_is_gone_from_code(self):
        """旧代码：业务空闲超过阈值就无条件掐连接（全天 28 次自伤）。"""
        self.assertNotIn("业务消息流长时间只有心跳", self.app,
                         "旧的自掐连接理由字符串又出现在可执行代码里")

    def test_business_idle_is_not_a_reconnect_trigger(self):
        pattern = re.compile(
            r"if\s+business_idle\s*<\s*self\.message_stream_watchdog_timeout\s*:\s*continue")
        self.assertIsNone(pattern.search(self.app), "业务空闲又变回重连触发条件了")

    def test_policy_and_metrics_initialised(self):
        # 注意：code_only() 用 tokenize 拼接 token，会变成 "self . _liveness_policy"，
        # 所以这里只搜标识符本身，不要带点。
        self.assertIn("_liveness_policy", self.app)
        self.assertIn("_session_metrics", self.app)


class TestLoopBody(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.loop = code_only(LOOP)

    def test_loop_uses_policy_evaluate(self):
        self.assertIn("evaluate", self.loop, "conn.session 的看门狗没有问策略")

    def test_reconnect_is_gated_by_policy(self):
        """on_reconnect 调用必须出现在 should_reconnect 判断**之后**。"""
        gate = self.loop.find("should_reconnect")
        call = self.loop.find("on_reconnect")
        if call < 0:
            call = self.loop.find("await on_reconnect")
        self.assertGreater(gate, 0, "conn.session 里找不到 should_reconnect 判断")
        self.assertGreater(call, 0, "conn.session 里找不到 on_reconnect 调用")
        self.assertGreater(call, gate, "重连必须在策略判断之后，不能无条件执行")

    def test_metrics_are_recorded(self):
        self.assertIn("note_reconnect", self.loop, "重连没有写进 SessionMetrics")
        self.assertIn("watchdog_ticks", self.loop)


class TestHeartbeatSingleEntry(unittest.TestCase):
    """★ C-06：心跳任务只能有一个创建入口。

    旧代码有三处 create_task(self.heartbeat_loop(...))，只有主循环那处有保护；
    另外两处在 _execute_cookie_refresh 里裸 cancel 后直接覆盖引用，
    与主循环交叉即可产生无人引用的孤儿心跳。
    """

    @classmethod
    def setUpClass(cls):
        cls.app = code_only(APP)
        with open(APP, "r", encoding="utf-8") as _fh:
            cls.raw = _fh.read()

    def test_only_one_raw_creation_site(self):
        """★ 本意：心跳只能有**一个**创建入口。

        原断言数的是 "asyncio.create_task(self.heartbeat_loop" 出现 1 次；
        C-13/C-15 接线后该入口改为 self._registry.ensure("heartbeat", ...)，
        裸 create_task 归零 —— 于是把守卫改成"数入口"，比数旧写法更贴近本意：
          · 裸 create_task(self.heartbeat_loop 必须为 0（任何地方都不许再直接起心跳）；
          · registry.ensure("heartbeat" 必须恰好 1 处（唯一入口仍只有一个）。
        """
        bare = self.app.count("asyncio . create_task ( self . heartbeat_loop")
        self.assertEqual(bare, 0,
                         "不允许再裸 create_task(self.heartbeat_loop(...))，实际 %d 处" % bare)
        # ★ 数入口必须用**原始源码**：code_only() 会剥掉字符串字面量，任务名就查不到了
        entry = len(re.findall(r'_registry\.ensure\(\s*"heartbeat"', self.raw))
        self.assertEqual(entry, 1,
                         "心跳的唯一入口 registry.ensure(\"heartbeat\") 应恰好 1 处，实际 %d 处" % entry)

    def test_ensure_heartbeat_exists_and_is_used(self):
        self.assertIn("ensure_heartbeat", self.app)
        self.assertIn("_pause_heartbeat", self.app)

    def test_pause_heartbeat_awaits_and_clears_reference(self):
        """暂停必须 cancel + await 并置 None —— 旧代码只 cancel，引用悬在退出的任务上。"""
        idx = self.app.find("_pause_heartbeat")
        self.assertGreater(idx, 0)
        body = self.app[idx: idx + 900]
        self.assertIn("cancel", body)
        self.assertIn("heartbeat_task = None", body, "暂停后必须把引用置 None")

    def test_cookie_refresh_does_not_touch_heartbeat_directly(self):
        """Cookie 刷新链路不得再直接操作 self.heartbeat_task。"""
        idx = self.app.find("async def _execute_cookie_refresh")
        self.assertGreater(idx, 0, "找不到 _execute_cookie_refresh")
        end = self.app.find("async def ", idx + 10)
        body = self.app[idx: end if end > 0 else idx + 12000]
        self.assertNotIn("self . heartbeat_task . cancel", body,
                         "_execute_cookie_refresh 里又出现裸 cancel")
        self.assertNotIn("self . heartbeat_task = asyncio . create_task", body,
                         "_execute_cookie_refresh 里又直接覆盖心跳任务引用")

if __name__ == "__main__":
    unittest.main(verbosity=2)
