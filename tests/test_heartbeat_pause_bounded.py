# -*- coding: utf-8 -*-
"""心跳"暂停/替换"必须**有界** —— 无界 await 曾让自动 Cookie 刷新链路整体挂死。

实测背景（2026-10-02，全部可复现）：
  * 07:01:43 重启后 _execute_cookie_refresh 连续 65 次、每次卡满 240 秒
    （跨实例刷新权 _auto_refresh_ttl）才被 TaskRegistry.ensure(restart=True) 取消；
  * 那 240 秒里该任务**只**留下 3 行日志：14634（开始）与 14721/14729（finally）——
    _pause_heartbeat / _refresh_cookies_via_browser 一行都没有；
  * 同期 /proc/1/syscall 全程 epoll_wait（事件循环空闲，不是被同步调用阻塞）
    ⇒ 挂在 _pause_heartbeat 的 await 上；
  * 该链路一挂，"Cookie 定时刷新"彻底不跑：10-01 每约 3 小时成功一次 → 之后 0 次，
    而且**不会自愈**，只有重启容器才能重建（这就是用户看到的"只有重启才能刷新 cookie"）。

于是这里钉三条：
  1) 心跳任务**响应取消**：照旧 cancel + await + 置 None、返回 True（阳性对照，防改坏正常路径）；
  2) 心跳任务**吞掉取消**：必须在超时内返回 False、**保留引用**、留 WARNING —— 绝不允许调用方被挂住；
  3) 源码结构：两处等待都必须是有界的 asyncio.wait（不能用 wait_for/gather ——
     它们超时后会等取消真正完成，对吞取消的任务照样挂）；
     _execute_cookie_refresh 的 TimeoutError 分支必须打日志（它原来是静默的）。
"""
import asyncio
import io
import os
import re
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

APP = os.path.join(ROOT, 'XianyuAutoAsync.py')

try:
    from loguru import logger as _loguru
except Exception:  # pragma: no cover
    _loguru = None

try:
    from XianyuAutoAsync import XianyuLive  # noqa: E402

    HAS_APP = True
    IMPORT_ERROR = ''
except Exception as _exc:  # pragma: no cover - 本机（无 playwright）走这里
    XianyuLive = None  # type: ignore
    HAS_APP = False
    IMPORT_ERROR = repr(_exc)


def read_app():
    with io.open(APP, 'r', encoding='utf-8') as fh:
        return fh.read()


def function_body(source, name):
    """取某个 def 的源码段（到下一个同级 def 为止）。"""
    idx = source.find('async def %s(' % name)
    if idx < 0:
        idx = source.find('def %s(' % name)
    if idx < 0:
        return ''
    nxt = source.find('\n    async def ', idx + 10)
    nxt2 = source.find('\n    def ', idx + 10)
    ends = [e for e in (nxt, nxt2) if e > 0]
    end = min(ends) if ends else idx + 4000
    return source[idx:end]


class _CaptureLoguru:
    """临时挂一个 loguru sink 收 WARNING 文本（本模块用 loguru，不是 stdlib logging）。"""

    def __init__(self):
        self.messages = []
        self._sink_id = None

    def __enter__(self):
        if _loguru is not None:
            self._sink_id = _loguru.add(lambda m: self.messages.append(str(m)), level='INFO')
        return self

    def __exit__(self, *exc):
        if _loguru is not None and self._sink_id is not None:
            try:
                _loguru.remove(self._sink_id)
            except Exception:
                pass
        return False


def make_live(timeout=0.4):
    """跳过 __init__（不碰 DB / 网络），只装配本方法用到的属性。"""
    live = XianyuLive.__new__(XianyuLive)
    live.cookie_id = 'TEST-hb-pause'
    live.heartbeat_pause_timeout = timeout
    live.heartbeat_task = None
    return live


class TestHeartbeatPauseSourceGuards(unittest.TestCase):
    """结构守卫：改回无界 await 就红。"""

    @classmethod
    def setUpClass(cls):
        cls.src = read_app()

    def test_pause_heartbeat_uses_bounded_wait(self):
        body = function_body(self.src, '_pause_heartbeat')
        self.assertTrue(body, '找不到 _pause_heartbeat')
        self.assertIn('asyncio.wait(', body,
                      '★ 暂停心跳必须用有界的 asyncio.wait —— 无界 await 会挂死整条 Cookie 刷新链路')
        self.assertIn('heartbeat_pause_timeout', body, '超时必须可配（XY_HEARTBEAT_PAUSE_TIMEOUT）')
        self.assertNotIn('await asyncio.gather(task', body,
                         '★ 不允许再对心跳任务做无界 gather')

    def test_ensure_heartbeat_uses_bounded_wait(self):
        body = function_body(self.src, 'ensure_heartbeat')
        self.assertTrue(body, '找不到 ensure_heartbeat')
        self.assertIn('asyncio.wait(', body,
                      '★ 换心跳时对旧任务也必须有时限（这条 await 在 finally 里，挂死会连锁）')
        self.assertNotIn('await asyncio.gather(old', body,
                         '★ 不允许再对旧心跳任务做无界 gather')

    def test_cookie_refresh_timeout_branch_logs(self):
        body = function_body(self.src, '_execute_cookie_refresh')
        self.assertTrue(body, '找不到 _execute_cookie_refresh')
        idx = body.find('except asyncio.TimeoutError:')
        self.assertGreater(idx, 0, '找不到 _execute_cookie_refresh 的超时分支')
        branch = body[idx: idx + 400]
        self.assertIn('logger.warning', branch,
                      '★ 超时分支必须留日志 —— 它原来是静默的，65 次挂起一条痕迹都没留下')


class TestHeartbeatPauseBehavior(unittest.TestCase):
    """行为：真跑一遍（需要能 import XianyuAutoAsync）。"""

    def setUp(self):
        if not HAS_APP:
            self.skipTest('本机无法 import XianyuAutoAsync: %s' % IMPORT_ERROR)

    def test_cancellable_heartbeat_is_paused_and_reference_cleared(self):
        """阳性对照：正常心跳照旧被暂停、引用置 None、返回 True。"""

        async def scenario():
            live = make_live(timeout=1.0)

            async def hb():
                while True:
                    await asyncio.sleep(0.05)

            live.heartbeat_task = asyncio.create_task(hb())
            await asyncio.sleep(0.05)
            t0 = time.monotonic()
            ok = await live._pause_heartbeat()
            return ok, time.monotonic() - t0, live.heartbeat_task

        with _CaptureLoguru() as cap:
            ok, elapsed, ref = asyncio.run(scenario())

        self.assertTrue(ok, '正常心跳必须被判为"已暂停"')
        self.assertIsNone(ref, '暂停成功后必须把引用置 None（C-06 语义）')
        self.assertLess(elapsed, 1.0, '正常路径不该等到超时')
        self.assertTrue(any('已暂停心跳任务' in m for m in cap.messages),
                        '正常路径应留 INFO：%r' % cap.messages)

    def test_stubborn_heartbeat_does_not_wedge_caller(self):
        """★ 回归：心跳任务吞掉取消时，调用方必须在上限内返回，而不是被永久挂住。"""

        async def scenario():
            live = make_live(timeout=0.4)
            stop = asyncio.Event()

            async def stubborn():
                while not stop.is_set():
                    try:
                        await asyncio.sleep(0.05)
                    except asyncio.CancelledError:
                        continue  # 故意吞掉取消：模拟"不响应取消"的心跳任务

            task = asyncio.create_task(stubborn())
            live.heartbeat_task = task
            await asyncio.sleep(0.05)
            t0 = time.monotonic()
            ok = await live._pause_heartbeat()
            elapsed = time.monotonic() - t0
            kept = live.heartbeat_task is task
            stop.set()
            task.cancel()
            try:
                await task
            except BaseException:
                pass
            return ok, elapsed, kept

        with _CaptureLoguru() as cap:
            ok, elapsed, kept = asyncio.run(scenario())

        self.assertFalse(ok, '没真正停下来就不许返回 True（不许谎报"已暂停"）')
        self.assertLess(elapsed, 3.0,
                        '★ 必须在上限内返回；否则调用方（Cookie 刷新链路）会被永久挂住')
        self.assertTrue(kept, '未退出的心跳任务必须保留引用，交给 ensure_heartbeat 再收')
        self.assertTrue(any('放弃等待' in m for m in cap.messages),
                        '超时必须留下 WARNING（否则又是"静默挂死"）：%r' % cap.messages)


if __name__ == '__main__':
    unittest.main(verbosity=2)
