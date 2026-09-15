"""S1 连接层：C-07 / C-08 自动 Cookie 刷新不得跨实例并发 回归测试。

C-07（P1）—— `_execute_cookie_refresh` 是 fire-and-forget
----------------------------------------------------------------
旧代码：
    asyncio.create_task(self._execute_cookie_refresh(current_time))   # 引用丢失
  * 只有 `self.cookie_refresh_task`（**调度循环**）被记进 `_cancel_background_tasks`，
    刷新子任务不在任何清单里 -> 实例停止/替换时永远取消不到它；
  * 实例被替换后，旧实例的刷新任务最长还能跑 180 秒（超时上限）仍在操作同一个账号的浏览器。

C-08（P1）—— 互斥用的是**实例级** asyncio.Lock
----------------------------------------------------------------
    elif self.cookie_refresh_lock.locked():   # 只挡得住同一个实例
  新实例拿到的是**另一个锁对象**，两把锁互不相识 -> 同一账号两个浏览器并发。
  平台把同账号并发会话当风险行为（F-1 已实证：回 RGV587_ERROR::被挤爆啦、踢主连接、Cookie 失效）。

修复
----
  * 类级 `_auto_refresh_inflight` + `threading.Lock`，按 cookie_id 做**跨实例**互斥；
  * token 用类级自增序号（不用 id(object())/time.time()：前者会被内存复用，
    后者在 Windows 上只有约 15ms 粒度）；释放时校验 token，迟到的 finally 清不掉后来者；
  * TTL 240 秒兜底：持有者异常消失也不会把账号的自动刷新永久锁死；
  * 刷新子任务存进 `self.cookie_refresh_exec_task` 并挂 done 回调，纳入 `_cancel_background_tasks`。

★ 内核（kernel/）未做任何改动：本缺陷全在编排层。
"""
import asyncio
import importlib.util
import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "XianyuAutoAsync.py")

HAS_LOGURU = importlib.util.find_spec("loguru") is not None


def raw_code(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return re.sub(r"#[^\n]*", "", fh.read())


class TestAutoRefreshMutexContract(unittest.TestCase):
    """源码级契约（本地也能跑）。"""

    @classmethod
    def setUpClass(cls):
        cls.app = raw_code(APP)

    def test_class_level_guard_exists(self):
        self.assertIn("_auto_refresh_inflight = {}", self.app)
        self.assertIn("_auto_refresh_lock = threading.Lock()", self.app)
        self.assertIn("_auto_refresh_ttl", self.app)
        self.assertIn("def try_acquire_auto_refresh(cls, cookie_id: str", self.app)
        self.assertIn("def release_auto_refresh(cls, cookie_id: str", self.app)

    def test_token_is_not_id_or_time_based(self):
        """token 必须是类级自增序号 —— id(object()) 会被复用、time.time() 在 Windows 只有 15ms 粒度。"""
        self.assertIn("cls._auto_refresh_seq += 1", self.app)
        self.assertNotIn("id(object())", self.app)

    def test_scheduler_no_longer_relies_on_instance_lock(self):
        self.assertIn("XianyuLive.try_acquire_auto_refresh(", self.app)
        self.assertNotIn("elif self.cookie_refresh_lock.locked():", self.app,
                         "实例级锁挡不住换实例，不能作为唯一的互斥判据")

    def test_dispatch_keeps_the_task_reference(self):
        self.assertNotIn("asyncio.create_task(self._execute_cookie_refresh(current_time))", self.app,
                         "fire-and-forget 的写法必须消失（引用丢失 = 取消不到）")
        # ★ 本意：刷新子任务必须**存进字段**（否则取消不到）。
        #   C-13/C-15 接线后创建方式从裸 create_task 改为 registry.ensure，
        #   字段引用这一点不变。
        self.assertIn("self.cookie_refresh_exec_task = self._registry.ensure(", self.app)
        self.assertIn("add_done_callback(", self.app)
        idx = self.app.find("async def _cancel_background_tasks")
        self.assertGreater(idx, 0)
        block = self.app[idx:idx + 4000]
        self.assertIn("Cookie刷新子任务", block, "刷新子任务必须纳入取消清单")

    def test_release_happens_before_heartbeat_restore(self):
        """归还刷新权必须在 finally 的**最前面**：

        下面的 ensure_heartbeat() 也可能抛 CancelledError，写在后面就会被跳过，
        账号的自动刷新要一直等到 TTL 到期才恢复。
        """
        idx = self.app.find("async def _execute_cookie_refresh(")
        self.assertGreater(idx, 0)
        body = self.app[idx:idx + 12000]
        release = body.find("XianyuLive.release_auto_refresh(self.cookie_id, refresh_token)")
        self.assertGreater(release, 0, "必须在 finally 里归还刷新权")
        finally_at = body.rfind("finally:", 0, release)
        self.assertGreater(finally_at, 0, "归还语句必须写在 finally 块里")
        self.assertGreater(
            body.find("async with self.cookie_refresh_lock:"), 0,
            "刷新体应仍在实例级锁内（跨实例互斥是它的补充，不是替代）",
        )
        heartbeat = body.find("await self.ensure_heartbeat()", finally_at)
        self.assertGreater(heartbeat, 0, "finally 里应当恢复心跳")
        self.assertLess(release, heartbeat, "归还必须排在心跳恢复之前（心跳恢复也可能抛取消）")


@unittest.skipUnless(HAS_LOGURU, "需要完整运行环境（容器内执行）")
class TestAutoRefreshMutexRuntime(unittest.TestCase):

    COOKIE = "TEST-C07-COOKIE"

    @classmethod
    def setUpClass(cls):
        import importlib
        cls.mod = importlib.import_module("XianyuAutoAsync")
        cls.cls = cls.mod.XianyuLive

    def setUp(self):
        self.cls.release_auto_refresh(self.COOKIE)
        self.cls.end_manual_refresh(self.COOKIE, source="test-setup")

    def tearDown(self):
        self.cls.end_manual_refresh(self.COOKIE, source="test-teardown")
        self.cls.release_auto_refresh(self.COOKIE)

    @staticmethod
    def _fake_instance(cookie_id, name="inst"):
        inst = object.__new__(TestAutoRefreshMutexRuntime.cls)
        inst.cookie_id = cookie_id
        inst.cookie_refresh_exec_task = None
        inst._name = name
        return inst

    def test_second_instance_is_rejected(self):
        a = self._fake_instance(self.COOKIE, "A")
        b = self._fake_instance(self.COOKIE, "B")
        token = self.cls.try_acquire_auto_refresh(a.cookie_id, owner="A")
        self.assertTrue(token, "第一个申请者应当成功")
        self.assertIsNone(
            self.cls.try_acquire_auto_refresh(b.cookie_id, owner="B"),
            "★ 换实例后仍必须被拒（旧实现的两把锁互不相识）",
        )

    def test_release_with_wrong_token_does_not_free(self):
        token = self.cls.try_acquire_auto_refresh(self.COOKIE, owner="A")
        self.cls.release_auto_refresh(self.COOKIE, "A:999999")
        self.assertIsNone(
            self.cls.try_acquire_auto_refresh(self.COOKIE, owner="B"),
            "迟到的 finally 不得清掉后来者的条目",
        )
        self.cls.release_auto_refresh(self.COOKIE, token)
        self.assertTrue(self.cls.try_acquire_auto_refresh(self.COOKIE, owner="C"))

    def test_ttl_self_heals(self):
        """持有者异常消失（进程被杀、任务被丢弃）不得把账号的刷新永久锁死。"""
        self.cls.try_acquire_auto_refresh(self.COOKIE, owner="A")
        with self.cls._auto_refresh_lock:
            self.cls._auto_refresh_inflight[self.COOKIE]["expires_at"] = time.time() - 1
        self.assertTrue(
            self.cls.try_acquire_auto_refresh(self.COOKIE, owner="B"),
            "★ TTL 到期后必须能重新申请（否则账号永远不再刷新 Cookie）",
        )

    def test_done_callback_clears_reference_and_swallows_cancel(self):
        inst = self._fake_instance(self.COOKIE)

        class _Task:
            def __init__(self, cancel=False, exc=None):
                self._cancel, self._exc = cancel, exc

            def exception(self):
                if self._cancel:
                    raise asyncio.CancelledError()
                return self._exc

        task = _Task(cancel=True)
        inst.cookie_refresh_exec_task = task
        inst._on_cookie_refresh_exec_done(task)          # 不得抛 CancelledError
        self.assertIsNone(inst.cookie_refresh_exec_task, "完成后必须清掉引用")

        other = _Task(cancel=False, exc=RuntimeError("boom"))
        inst.cookie_refresh_exec_task = self._fake_instance(self.COOKIE).cookie_refresh_exec_task
        inst.cookie_refresh_exec_task = _Task()          # 另一个任务
        inst._on_cookie_refresh_exec_done(other)         # 不是当前引用 -> 不动它
        self.assertIsNotNone(inst.cookie_refresh_exec_task)

    # ---------------- ★ S3：手动刷新 vs 自动刷新（反方向互斥） ----------------

    def test_manual_refresh_rejected_while_auto_inflight(self):
        """自动刷新的"名额"在飞时，手动刷新必须被拒 —— 否则两边同时换 Cookie。

        旧实现只让自动侧看手动侧（`is_manual_refresh_active` 那条判定），
        手动侧不看自动侧，于是这个窗口一直开着。
        """
        auto_token = self.cls.try_acquire_auto_refresh(self.COOKIE, owner="auto")
        self.assertTrue(auto_token, "前置条件：自动刷新在飞")

        state = self.cls.begin_manual_refresh(self.COOKIE, source="TEST-S3")
        self.assertFalse(state.get("started"), "自动刷新在飞时必须拒绝手动刷新")
        self.assertEqual(state.get("reason"), "auto_refresh_inflight")
        self.assertIsNone(
            self.cls.get_manual_refresh_state(self.COOKIE),
            "被拒时不得留下保护期状态（否则自动刷新会被永久跳过）",
        )

        # 自动刷新结束后，手动刷新应当可以正常进入
        self.cls.release_auto_refresh(self.COOKIE, auto_token)
        state = self.cls.begin_manual_refresh(self.COOKIE, source="TEST-S3")
        self.assertTrue(state.get("started"), "名额释放后应当允许手动刷新")
        self.assertTrue(self.cls.is_manual_refresh_active(self.COOKIE))
        self.assertTrue(self.cls.end_manual_refresh(self.COOKIE, source="TEST-S3"))

    def test_manual_refresh_holds_and_releases_shared_slot(self):
        """保护期占名额、结束时归还 —— 否则该账号的自动刷新会被锁到 TTL 到期。"""
        self.assertTrue(
            self.cls.begin_manual_refresh(self.COOKIE, source="TEST-S3").get("started")
        )
        self.assertIsNone(
            self.cls.try_acquire_auto_refresh(self.COOKIE, owner="auto"),
            "保护期内自动刷新必须抢不到名额",
        )

        self.assertTrue(self.cls.end_manual_refresh(self.COOKIE, source="TEST-S3"))
        self.assertTrue(
            self.cls.try_acquire_auto_refresh(self.COOKIE, owner="auto"),
            "保护期结束后名额必须已归还",
        )
        self.cls.release_auto_refresh(self.COOKIE)

    def test_repeat_manual_refresh_keeps_single_slot(self):
        """重复进入保护期走 already_active 分支，不得重复占名额/覆盖既有 token。"""
        self.assertTrue(
            self.cls.begin_manual_refresh(self.COOKIE, source="TEST-S3").get("started")
        )
        first = self.cls.get_manual_refresh_state(self.COOKIE).get("refresh_slot_token")
        again = self.cls.begin_manual_refresh(self.COOKIE, source="TEST-S3")
        self.assertTrue(again.get("already_active"))
        self.assertEqual(
            self.cls.get_manual_refresh_state(self.COOKIE).get("refresh_slot_token"), first,
            "重复进入不得换掉既有名额 token（否则原 token 归还时会变成 no-op 泄漏）",
        )
        self.cls.end_manual_refresh(self.COOKIE, source="TEST-S3")
        self.assertTrue(self.cls.try_acquire_auto_refresh(self.COOKIE, owner="auto"))
        self.cls.release_auto_refresh(self.COOKIE)


def tearDownModule():
    try:
        import importlib
        from l4_test_cleanup import purge_all
        purge_all(importlib.import_module("db_manager").db_manager)
    except Exception:
        pass


if __name__ == "__main__":
    unittest.main(verbosity=2)
