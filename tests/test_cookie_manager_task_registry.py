"""C-13/C-15 接线（第 4 处）：cookie_manager 的账号级常驻任务改由 TaskRegistry 管理。

接线的是**账号级常驻任务**（每账号一个 _run_xianyu），命名 xianyu:<cookie_id>：
  · 三处创建（_add_cookie_async / update_cookie._update / 未运行循环的启动路径）统一走 registry.ensure(restart=True)；
  · self.tasks[cookie_id] 仍照旧维护 —— 对外行为不变，只是创建/取消多了一层名字管理；
  · 两条清理路径（_remove_cookie_async / _stop_cookie_task）都按名 cancel，名字不堆积。

★ 刻意**不接**的三处（写在这里防止后来者"顺手改干净"）：
  add_cookie / remove_cookie / update_cookie 里的 `self.loop.create_task(...)` 是
  **线程安全派发垫片**：同循环时直接 create_task 并把 task 返回给调用方，否则走
  run_coroutine_threadsafe。它们不是"有稳定名字的后台作业"—— 用 ensure 的
  "同名唯一"语义会把**并发的第二个 add/remove/update 请求直接丢掉**（返回旧任务、
  新请求静默不执行），那是真 bug。所以这三处必须保持裸 create_task。
"""
import io
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

SRC = os.path.join(ROOT, "cookie_manager.py")

# 允许保留的裸 create_task：三处派发垫片（见文件头说明）
ALLOWED_BARE = ["_add_cookie_async", "_remove_cookie_async", "_update()"]


class TestCookieManagerWiring(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(SRC, "r", encoding="utf-8") as fh:
            cls.raw = fh.read()
        cls.lines = cls.raw.splitlines()

    def test_registry_used_for_per_cookie_task(self):
        self.assertIn("TaskRegistry", self.raw)
        self.assertIn("self._registry.ensure(", self.raw)
        self.assertEqual(self.raw.count("self._registry.ensure("), 3,
                         "账号级任务的创建点应恰好 3 处走 registry")

    def test_naming_convention(self):
        self.assertIn('return "xianyu:" + cookie_id', self.raw)

    def test_both_cleanup_paths_cancel_by_name(self):
        self.assertEqual(self.raw.count("self._registry.cancel(self._task_name(cookie_id))"), 2,
                         "_remove_cookie_async 与 _stop_cookie_task 都要按名 cancel")

    def test_only_dispatch_shims_keep_bare_create_task(self):
        bare = [(i + 1, l.strip()) for i, l in enumerate(self.lines)
                if ".create_task(" in l and not l.strip().startswith("#")]
        self.assertEqual(len(bare), 3, "裸 create_task 应恰好剩 3 处派发垫片，实际: %s" % bare)
        for lineno, text in bare:
            self.assertTrue(any(k in text for k in ALLOWED_BARE),
                            "第 %d 行不是已登记的派发垫片: %s" % (lineno, text))

    def test_self_tasks_dict_still_maintained(self):
        """对外行为不变：self.tasks 仍被赋值（其它代码可能读它）。"""
        self.assertEqual(self.raw.count("self.tasks[cookie_id] = task"), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
