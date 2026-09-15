# -*- coding: utf-8 -*-
"""C-03 另一半：滑块 worker（裸线程）的生命周期回归。

背景
----
`kernel/slider_stealth.py` 的 `_run_sync_method_on_fresh_thread()` 用**裸 daemon 线程**跑同步
Playwright，而 **Python 无法强杀线程** —— 调用方被取消/超时之后，线程与它开的浏览器仍会存活。
旧实现里这既不可观测、也不可等待（连 pending future 都会泄漏）。

修复（用户授权改 kernel）做了三件事，且**默认行为不变**：
  ① 登记表 `_SLIDER_WORKERS`（含起点时间），线程结束自动摘除 → **可观测**
  ② `XY_SLIDER_THREAD_TIMEOUT>0` 才启用超时（默认 0=不启用，避免误杀人工滑块的正常等待）→ **有界**
  ③ 取消/超时时标记 `orphaned` + WARNING，并提供 `wait_for_slider_workers()` → **可等待收尾**

本文件用假实例直接驱动那个方法（不需要真浏览器），把上面三条都钉死。
"""
import asyncio
import importlib.util
import io
import os
import re
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
APP = os.path.join(ROOT, "kernel", "slider_stealth.py")

HAS_DEPS = importlib.util.find_spec("playwright") is not None


def raw_code(path: str) -> str:
    """剥掉 # 注释（断言"某写法存在/不存在"时先去掉解释性注释 —— 本项目踩过 5 次）。"""
    with io.open(path, "r", encoding="utf-8") as fh:
        return re.sub(r"#[^\n]*", "", fh.read())


class TestSliderWorkerSource(unittest.TestCase):
    """源码契约：修复的关键要素不能被无声改掉。"""

    @classmethod
    def setUpClass(cls):
        cls.src = raw_code(APP)

    def test_registry_exists(self):
        self.assertIn("_SLIDER_WORKERS:", self.src)
        self.assertIn("_SLIDER_WORKERS_LOCK = threading.Lock()", self.src)

    def test_observability_helpers_exist(self):
        self.assertIn("def slider_workers_snapshot(cls)", self.src)
        self.assertIn("def wait_for_slider_workers(cls, timeout", self.src)

    def test_timeout_is_opt_in_via_env(self):
        self.assertIn("XY_SLIDER_THREAD_TIMEOUT", self.src)
        self.assertIn("asyncio.wait_for", self.src)
        self.assertIn("asyncio.shield", self.src, "超时只能中断等待，不能顺手取消 future")

    def test_cancel_path_marks_orphan_and_cancels_future(self):
        body = self.src[self.src.find("async def _run_sync_method_on_fresh_thread"):]
        self.assertIn("except asyncio.CancelledError:", body)
        self.assertIn("result_future.cancel()", body, "取消时必须显式 cancel，否则 pending future 泄漏")
        self.assertIn("_mark_orphaned", body)

    def test_loop_closed_is_tolerated(self):
        """线程可能比事件循环活得久：call_soon_threadsafe 必须兜 RuntimeError。"""
        body = self.src[self.src.find("async def _run_sync_method_on_fresh_thread"):]
        self.assertIn("except RuntimeError", body)


@unittest.skipUnless(HAS_DEPS, "需要容器环境（playwright 已安装）")
class TestSliderWorkerRuntime(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        import importlib
        cls.mod = importlib.import_module("kernel.slider_stealth")
        cls.cls = cls.mod.XianyuSliderStealth

    def setUp(self):
        self._before = {w['key'] for w in self.cls.slider_workers_snapshot()}

    def tearDown(self):
        # 只等我们这轮留下的 worker，别影响别的测试
        self.cls.wait_for_slider_workers(timeout=5.0)

    def _fake_slider(self):
        inst = object.__new__(self.cls)
        inst.pure_user_id = 'TEST-C03'
        return inst

    def _ours(self):
        return [w for w in self.cls.slider_workers_snapshot() if w['key'] not in self._before]

    # ---------------------------------------------------------------- ① 正常路径
    def test_normal_completion(self):
        async def main():
            inst = self._fake_slider()
            return await inst._run_sync_method_on_fresh_thread(lambda a, b=0: a + b, 40, b=2)

        self.assertEqual(asyncio.run(main()), 42)
        for _ in range(20):
            if not [w for w in self._ours() if w['alive']]:
                break
            time.sleep(0.05)
        self.assertEqual([w for w in self._ours() if w['alive']], [],
                         "线程结束后必须从登记表摘除（否则登记表会一直涨）")

    # ---------------------------------------------------------------- ② 取消 = orphan
    def test_cancel_marks_orphan_then_drains(self):
        async def main():
            inst = self._fake_slider()
            task = asyncio.create_task(
                inst._run_sync_method_on_fresh_thread(lambda: (time.sleep(1.5), 'late')[1])
            )
            await asyncio.sleep(0.3)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                return True
            return False

        self.assertTrue(asyncio.run(main()), "取消必须原样抛出 CancelledError（不能吞）")
        ours = self._ours()
        self.assertTrue(ours, "被取消时线程仍在跑 —— 必须能在登记表里看到它")
        self.assertTrue(all(w['orphaned'] for w in ours), "被取消的 worker 必须标记 orphaned")
        self.assertTrue(any(w['alive'] for w in ours), "此刻线程应当还活着（Python 无法强杀）")
        self.assertEqual(self.cls.wait_for_slider_workers(timeout=5.0), [],
                         "★ 有界等待之后必须能收干净（否则就是永久泄漏）")

    # ---------------------------------------------------------------- ③ 超时（可选、有界）
    def test_timeout_is_opt_in_and_bounded(self):
        os.environ['XY_SLIDER_THREAD_TIMEOUT'] = '1'
        try:
            async def main():
                inst = self._fake_slider()
                started = time.time()
                try:
                    await inst._run_sync_method_on_fresh_thread(
                        lambda: (time.sleep(3.0), 'nope')[1]
                    )
                except asyncio.TimeoutError:
                    return time.time() - started
                return None

            elapsed = asyncio.run(main())
            self.assertIsNotNone(elapsed, "超过 XY_SLIDER_THREAD_TIMEOUT 必须抛 TimeoutError")
            self.assertLess(elapsed, 2.5, "必须在超时值附近返回，而不是等到线程跑完")
            ours = self._ours()
            self.assertTrue(any(w['orphaned'] for w in ours), "超时的 worker 也必须被标记 orphaned")
        finally:
            os.environ.pop('XY_SLIDER_THREAD_TIMEOUT', None)
        self.assertEqual(self.cls.wait_for_slider_workers(timeout=6.0), [])

    def test_snapshot_fields(self):
        async def main():
            inst = self._fake_slider()
            return await inst._run_sync_method_on_fresh_thread(lambda: 'x')

        asyncio.run(main())
        for w in self.cls.slider_workers_snapshot():
            for field in ('key', 'name', 'ident', 'alive', 'orphaned', 'age_seconds'):
                self.assertIn(field, w)


if __name__ == '__main__':
    unittest.main(verbosity=2)
