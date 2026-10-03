# -*- coding: utf-8 -*-
"""日志路径与滑块调试快照保留策略的回归测试（2026-09-17 新增）。

背景（都是审计实锤，不是推测）：
  · file_log_collector.py 用相对路径 "realtime.log"，落到进程 CWD —— 容器里 CWD=/app，
    也就是**代码目录**的 bind；loguru 又配了 rotation="10 MB"，实测一天在代码目录里
    轮转出 ~60 MB（已移入 backups/cleanup-20260917/）。
  · kernel/slider_stealth.py 的 _save_debug_snapshot 同样用相对路径 "logs/slider_debug"，
    且**没有任何自动清理** —— 实测堆到 9,285 文件 / 1.3 GB。
  · 用例跑在**生产容器**里，测试的 ERROR 会写进当天那本生产日志（实测约 7,500 行/天）。

现在这三件事都有了对策，本文件把它们钉住：
  ① 所有日志/快照目录走**绝对路径**，且都支持 XY_LOG_DIR 覆盖（测试期指到 /tmp）；
  ② slider_debug 有硬上限，超出按 mtime 从旧到新删；
  ③ 心跳那两条例行的在高频路径上不再是 WARNING。
"""
import importlib
import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from kernel import slider_stealth as ss  # noqa: E402


class TestLogDirIsAbsoluteAndOverridable(unittest.TestCase):

    def test_slider_stealth_log_dir_is_absolute(self):
        self.assertTrue(os.path.isabs(ss._LOG_DIR), ss._LOG_DIR)
        self.assertTrue(os.path.isabs(ss._SLIDER_DEBUG_DIR), ss._SLIDER_DEBUG_DIR)
        self.assertEqual(os.path.basename(ss._SLIDER_DEBUG_DIR), "slider_debug")

    def test_file_log_collector_log_dir_is_absolute(self):
        import file_log_collector as flc
        self.assertTrue(os.path.isabs(flc._LOG_DIR), flc._LOG_DIR)
        self.assertTrue(os.path.isabs(flc._REALTIME_LOG), flc._REALTIME_LOG)
        # 关键：绝不能在代码目录里写日志（原 bug 就是落到 /app 根下）
        self.assertNotEqual(os.path.dirname(flc._REALTIME_LOG), flc._PROJECT_ROOT)

    def test_xy_log_dir_overrides_file_log_collector(self):
        """file_log_collector 的日志目录必须能被 XY_LOG_DIR 覆盖 ——
        这正是「测试日志污染生产日志」的解法：跑用例时指到 /tmp。

        这里只重载这个小模块。**刻意不重载 kernel.slider_stealth** —— 它是 1.4 万行的大模块，
        重载会换掉模块对象、牵连同一进程里的其它用例（isinstance 之类）。它的这条判据用源码守卫。
        """
        import file_log_collector as flc
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("XY_LOG_DIR")
            os.environ["XY_LOG_DIR"] = d
            try:
                self.assertEqual(importlib.reload(flc)._LOG_DIR, d)
            finally:
                if old is None:
                    os.environ.pop("XY_LOG_DIR", None)
                else:
                    os.environ["XY_LOG_DIR"] = old
                importlib.reload(flc)

    def test_slider_stealth_consults_xy_log_dir(self):
        with open(os.path.join(PROJECT_ROOT, "kernel", "slider_stealth.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('os.environ.get("XY_LOG_DIR"', src,
                      "slider_stealth 也读 XY_LOG_DIR，保证测试期快照不落生产目录")


class TestSliderDebugRetention(unittest.TestCase):

    def test_prune_removes_oldest_beyond_file_cap(self):
        with tempfile.TemporaryDirectory() as d:
            for i in range(10):
                p = os.path.join(d, "s%02d.png" % i)
                with open(p, "wb") as fh:
                    fh.write(b"x")
                os.utime(p, (1000 + i, 1000 + i))  # 越旧 mtime 越小
            old_files, old_bytes = ss.SLIDER_DEBUG_MAX_FILES, ss.SLIDER_DEBUG_MAX_BYTES
            try:
                ss.SLIDER_DEBUG_MAX_FILES = 3
                ss.SLIDER_DEBUG_MAX_BYTES = 10 ** 9
                removed = ss.prune_slider_debug(d)
                self.assertEqual(removed, 7)
                left = sorted(os.listdir(d))
                self.assertEqual(left, ["s07.png", "s08.png", "s09.png"], "留下的必须是最新的 3 个")
            finally:
                ss.SLIDER_DEBUG_MAX_FILES, ss.SLIDER_DEBUG_MAX_BYTES = old_files, old_bytes

    def test_prune_removes_oldest_beyond_byte_cap(self):
        with tempfile.TemporaryDirectory() as d:
            for i in range(5):
                p = os.path.join(d, "b%02d.bin" % i)
                with open(p, "wb") as fh:
                    fh.write(b"x" * 100)
                os.utime(p, (2000 + i, 2000 + i))
            old_files, old_bytes = ss.SLIDER_DEBUG_MAX_FILES, ss.SLIDER_DEBUG_MAX_BYTES
            try:
                ss.SLIDER_DEBUG_MAX_FILES = 10 ** 6
                ss.SLIDER_DEBUG_MAX_BYTES = 250
                removed = ss.prune_slider_debug(d)
                self.assertEqual(removed, 3)
                self.assertEqual(sorted(os.listdir(d)), ["b03.bin", "b04.bin"])
            finally:
                ss.SLIDER_DEBUG_MAX_FILES, ss.SLIDER_DEBUG_MAX_BYTES = old_files, old_bytes

    def test_prune_is_a_noop_on_missing_dir(self):
        self.assertEqual(ss.prune_slider_debug(os.path.join(tempfile.gettempdir(), "no_such_dir_xyz")), 0)


class TestSourceGuards(unittest.TestCase):

    def _read(self, rel):
        with open(os.path.join(PROJECT_ROOT, rel), "r", encoding="utf-8") as fh:
            return fh.read()

    def test_slider_debug_snapshot_prunes_before_writing(self):
        src = self._read(os.path.join("kernel", "slider_stealth.py"))
        self.assertIn("prune_slider_debug(debug_dir)", src,
                      "写快照前必须先收敛 —— 否则又会堆到 1.3 GB")
        self.assertNotIn(os.path.join('"logs"', "slider_debug"), src,
                         "不得再用相对路径 logs/slider_debug")

    def test_heartbeat_routine_messages_are_not_warnings(self):
        src = self._read("XianyuAutoAsync.py")
        for text in ("心跳包已发送", "心跳响应正常"):
            hit = [ln for ln in src.splitlines() if text in ln and "logger." in ln]
            self.assertTrue(hit, text + " 的日志行不见了？")
            for ln in hit:
                self.assertIn("logger.debug", ln,
                              text + " 是例行高频日志，不该用 warning（实测 7,434 条/天，占日志 16.7%）")


class TestGateIsolatesProductionLogs(unittest.TestCase):
    """门禁不得把日志写进**生产日志目录**（2026-10-04 对照复现后钉住）。

    事故（实测，不是推测）：
      tools/gate.ps1 第 2 道在**生产容器**里跑
          python3 tools/api_contract.py runtime-check
      而该命令会 import reply_server（tools/api_contract.py:244）⇒ 模块级
      setup_file_logging()（reply_server.py:1187）把 loguru sink 挂到
      file_log_collector._LOG_DIR 的默认值 = /app/logs = 生产日志目录，
      于是每跑一次门禁，当天那本生产日志就多出 4 行 app 启动日志。
      对照复现：跑这条命令前命中数 2、跑完 3（新增 00:23:06.096）。
      第 3 道（容器用例）2026-09-17 就隔离了，第 2 道漏了。

    守卫的前提：tools/gate.ps1 必须同步到部署源（gate.ps1 的「部署源一致性」已把它
    纳入检查 —— 否则这里读的是过期副本，守卫形同虚设）。
    """
    GATE = "tools/gate.ps1"
    RUNTIME_CHECK = "tools/api_contract.py runtime-check"
    UNIT_TEST_CMD = "python3 -m unittest"

    @staticmethod
    def _isolates_logs(command: str) -> bool:
        """该 docker exec 命令是否把 XY_LOG_DIR 指到别处（= 不写生产日志目录）。"""
        return "-e XY_LOG_DIR=" in command

    def _gate_lines(self):
        with open(os.path.join(PROJECT_ROOT, self.GATE), encoding="utf-8") as fh:
            return fh.read().splitlines()

    def test_runtime_check_step_isolates_logs(self):
        hits = [ln for ln in self._gate_lines()
                if self.RUNTIME_CHECK in ln and "docker exec" in ln]
        self.assertEqual(1, len(hits), "运行时路由表那道应只有一条 docker exec 命令，实测 %d 条" % len(hits))
        self.assertTrue(bool(self._isolates_logs(hits[0])),
                        "第 2 道必须带 -e XY_LOG_DIR=<tmp>：runtime-check 会 import reply_server，"
                        "否则 4 行启动日志写进生产日志（已对照复现）")

    def test_suite_step_still_isolates_logs(self):
        """阳性对照：已知带隔离的第 3 道（2026-09-17 加）必须仍被判为「已隔离」。"""
        hits = [ln for ln in self._gate_lines()
                if self.UNIT_TEST_CMD in ln and "docker exec" in ln]
        self.assertTrue(bool(hits), "找不到容器用例那一道命令")
        self.assertTrue(all(bool(self._isolates_logs(ln)) for ln in hits),
                        "第 3 道的 XY_LOG_DIR 隔离不能丢")

    def test_detector_has_negative_control(self):
        """阴性对照：探针本身要能报「没隔离」—— 否则上面两条断言恒真，等于没测。"""
        self.assertFalse(self._isolates_logs(
            "docker exec -w /app c python3 tools/api_contract.py runtime-check"))
        self.assertTrue(self._isolates_logs(
            "docker exec -w /app -e XY_LOG_DIR=/tmp/l4-test-logs c python3 tools/api_contract.py runtime-check"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
