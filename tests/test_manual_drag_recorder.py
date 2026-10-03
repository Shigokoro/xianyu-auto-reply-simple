# -*- coding: utf-8 -*-
"""★ 2026-10-04：人工拖动记录器守卫（用户指板「至少记录下来」）。

动机（本轮实测）：生产生成器的合成轨迹与真人 VNC 实测在三条指标上完全不重叠 ——
y_span 合成 200 次里 192 次恰好 5.0（±2.5 硬 clamp 撞顶）/ 每步纵向变化 0.53–1.01（真人 0.05–0.43）/
回退步数 100% ≥4（真人 0/5）。要按真人分布校正生成器，先得把真人拖动**录下来**。

红线（本文件同时钉住）：记录**只落盘** —— 不参与判定，也不进自动成功率口径。
"""
import ast
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from kernel.slider_stealth import XianyuSliderStealth


class _FakeFrame:
    def __init__(self, runs, url="https://h5api.m.goofish.com/_____tmd_____/punish?x5step=2"):
        self._runs = runs
        self.url = url
        self.evaluated = 0

    def evaluate(self, _js):
        self.evaluated += 1
        return self._runs


class _FakePage(_FakeFrame):
    def __init__(self, runs=None, frames=None, url="https://www.goofish.com/im"):
        super().__init__(runs, url)
        self.frames = frames or []


class _FakeContext:
    def __init__(self, pages):
        self.pages = pages


def _slider(context=None, page=None):
    slider = XianyuSliderStealth.__new__(XianyuSliderStealth)
    slider.pure_user_id = "unit_test_account"
    slider.context = context
    slider.page = page
    slider._drag_harvest_last_at = 0.0
    return slider


def _run(points=10, target="nc_1_n1z"):
    return {"t": target, "pts": [[float(i), 2.0, float(i) * 16.7] for i in range(points)]}


class HarvestManualDragTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dragrec-")
        self.addCleanup(lambda: None)

    def _hits(self):
        d = os.path.join(self.tmp, "manual_drags")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def test_writes_frame_runs_to_manual_drags(self):
        """阳性：frame 里的拖动样本落盘到 trajectory_dir()/manual_drags/。"""
        frame = _FakeFrame([_run(12)])
        page = _FakePage(runs=[], frames=[frame])
        slider = _slider(context=_FakeContext([page]))

        with mock.patch.dict(os.environ, {"XY_TRAJECTORY_DIR": self.tmp}):
            total = slider._harvest_manual_drag_samples(outcome="manual_success")

        self.assertEqual(total, 1)
        files = self._hits()
        self.assertEqual(len(files), 1)
        self.assertIn("manual_success", files[0])
        with io.open(os.path.join(self.tmp, "manual_drags", files[0]), encoding="utf-8") as fh:
            payload = json.load(fh)
        self.assertEqual(payload["outcome"], "manual_success")
        self.assertEqual(payload["user_id"], "unit_test_account")
        self.assertEqual(len(payload["frames"][0]["runs"][0]["pts"]), 12)
        self.assertIn("不参与判定", payload["note"])

    def test_no_recorder_is_a_silent_noop(self):
        """阴性对照：页面里没有记录器（evaluate 返回 None）⇒ 不写盘、不抛异常。"""
        frame = _FakeFrame(None)
        page = _FakePage(runs=None, frames=[frame])
        slider = _slider(context=_FakeContext([page]))

        with mock.patch.dict(os.environ, {"XY_TRAJECTORY_DIR": self.tmp}):
            self.assertEqual(slider._harvest_manual_drag_samples(outcome="verdict_failure"), 0)
        self.assertEqual(self._hits(), [])

    def test_short_runs_are_filtered_out(self):
        """阴性对照：点数 < 8 的摩擦点（误触/单击）不得入库。"""
        frame = _FakeFrame([_run(3), _run(20)])
        page = _FakePage(runs=None, frames=[frame])
        slider = _slider(context=_FakeContext([page]))

        with mock.patch.dict(os.environ, {"XY_TRAJECTORY_DIR": self.tmp}):
            total = slider._harvest_manual_drag_samples(outcome="verdict_failure")

        self.assertEqual(total, 1)

    def test_throttled_second_call_is_noop(self):
        """节流：5 秒内的第二次采集直接返回 0（失败提示会被反复检测）。"""
        frame = _FakeFrame([_run(12)])
        page = _FakePage(runs=None, frames=[frame])
        slider = _slider(context=_FakeContext([page]))

        with mock.patch.dict(os.environ, {"XY_TRAJECTORY_DIR": self.tmp}):
            self.assertEqual(slider._harvest_manual_drag_samples(outcome="verdict_failure"), 1)
            frame._runs = [_run(12, target="second")]
            self.assertEqual(slider._harvest_manual_drag_samples(outcome="verdict_failure"), 0)

    def test_prune_keeps_only_the_newest_files(self):
        d = os.path.join(self.tmp, "manual_drags")
        os.makedirs(d)
        for i in range(XianyuSliderStealth._DRAG_RECORDER_MAX_FILES + 5):
            with io.open(os.path.join(d, f"f{i:04d}.json"), "w", encoding="utf-8") as fh:
                fh.write("{}")
        _slider()._prune_drag_records(d)
        self.assertEqual(len(os.listdir(d)), XianyuSliderStealth._DRAG_RECORDER_MAX_FILES)

    def test_install_drag_recorder_targets_context_and_page(self):
        calls = []

        class _Ctx:
            def add_init_script(self, script):
                calls.append(("ctx", "platform" in script or "__dshDragRec" in script))

        class _Pg(_Ctx):
            context = None

        ctx = _Ctx()
        pg = _Pg()
        pg.context = ctx
        self.assertTrue(_slider()._install_drag_recorder(context=ctx, page=pg))
        self.assertEqual(len(calls), 2, "context 与 page 各挂一份")
        self.assertTrue(all(ok for _who, ok in calls))


class RecorderStructureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def _src_tree(self):
        rel = os.path.join("kernel", "slider_stealth.py")
        with io.open(os.path.join(self.root, rel), encoding="utf-8") as fh:
            source = fh.read()
        return source, ast.parse(source, rel)

    def _func(self, tree, name):
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return node
        return None

    def test_call_sites_install_and_harvest(self):
        _src, tree = self._src_tree()
        for fn_name in ("init_browser", "_launch_clean_cookie_seeded_context"):
            fn = self._func(tree, fn_name)
            self.assertIsNotNone(fn, fn_name)
            self.assertIn("_install_drag_recorder", ast.dump(fn), f"{fn_name} 必须挂记录器")
        manual = self._func(tree, "_record_manual_takeover_success")
        self.assertIn("_harvest_manual_drag_samples", ast.dump(manual), "人工成功必须落盘拖动样本")
        failure = self._func(tree, "check_verification_failure")
        self.assertIn("_harvest_manual_drag_samples", ast.dump(failure), "判定失败也应落盘（正反对照）")

    def test_recorder_never_enters_the_auto_success_rate_path(self):
        """红线：拖动记录不得被自动成功率 / 学习池读取。"""
        _src, tree = self._src_tree()
        for fn_name in ("_low_success_verdict", "_recent_slider_success_stats",
                        "_is_auto_success_sample", "_load_success_history"):
            fn = self._func(tree, fn_name)
            if fn is None:
                continue
            dump = ast.dump(fn)
            self.assertNotIn("manual_drags", dump, f"{fn_name} 不得读人工拖动记录")
            self.assertNotIn("_DRAG_RECORDER_DIRNAME", dump, f"{fn_name} 不得读人工拖动记录")

    def test_recorder_is_passive(self):
        """记录器脚本只监听事件，不得改写页面（无 preventDefault / 无 DOM 写入）。"""
        slider = _slider()
        script = slider._drag_recorder_script()
        for banned in ("preventDefault", "stopPropagation", "innerHTML", "appendChild", "document.body"):
            self.assertNotIn(banned, script, f"记录器不得出现 {banned}")


if __name__ == "__main__":
    unittest.main()
