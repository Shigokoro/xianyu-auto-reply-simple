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
import shutil
import tempfile
import unittest
from unittest import mock

from loguru import logger as _logger

from kernel.slider_stealth import XianyuSliderStealth


class _FakeFrame:
    def __init__(self, runs, url="https://h5api.m.goofish.com/_____tmd_____/punish?x5step=2"):
        self._runs = runs
        self.url = url
        self.evaluated = 0

    def evaluate(self, _js):
        self.evaluated += 1
        if self._runs is None:
            # 阴性对照：页面里没有记录器
            return None
        # ★ 2026-10-06：探针改为回 {runs, meta} —— 多回 total / harvested 两个计数，
        #   用于区分「页面从没记录到拖动」(total=0) 与「记录到但已被 harvest 消费」
        #   (harvested=total)。两者修法不同，原先只报「新 run N 条」分不清。
        return {"runs": self._runs, "meta": {"total": len(self._runs), "harvested": 0}}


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


class _TmpDirMixin:
    """2026-10-07：测试临时目录统一回收。

    原先 HarvestManualDragTest.setUp 写的是 addCleanup(lambda: None) —— **什么都不做**，
    于是每次跑门禁都往容器可写层漏下大量 /tmp/dragrec-* 目录（实测 docker diff 里
    4 个目录各 302 项、合计 1315/1316 条变更），最终把 NAS 的「容器详情页」撑到打不开。
    现在首次创建即登记回收，测试跑完自动 rmtree。
    """

    def _mkdtemp(self):
        if not hasattr(self, "_tmp_dirs"):
            self._tmp_dirs = []
            self.addCleanup(self._cleanup_tmp_dirs)
        d = tempfile.mkdtemp(prefix="dragrec-")
        self._tmp_dirs.append(d)
        return d

    def _cleanup_tmp_dirs(self):
        for d in getattr(self, "_tmp_dirs", []):
            shutil.rmtree(d, ignore_errors=True)

class HarvestManualDragTest(_TmpDirMixin, unittest.TestCase):
    def setUp(self):
        self.tmp = self._mkdtemp()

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


class RecorderStructureTest(_TmpDirMixin, unittest.TestCase):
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


class AutoDriveLabelingTest(_TmpDirMixin, unittest.TestCase):
    """★ 2026-10-04 追加：拖动样本必须能区分「自动化合成」与「真人」。

    动机（实测，非推测）：首份样本
    `言情诗心_verdict_failure_20261004_003400_058596.json` 里 3 条拖动 —— 第 1 条
    n=143 / dur=4889ms / y_span=459.1 是 `_perform_pre_drag_random_activity` 的机器轨迹，
    另两条（y_span 6 / 5，dt_med 16–17ms）才像人手。文件里**没有来源字段** ⇒ 只能靠指标猜，
    而 §11.4-1 要拿这批数据给 y(t) 建模 —— 猜错就会把机器轨迹当真人样本。

    做法：自动化驱动前后在页面打 `window.__dshAutoDrive`，记录器在 pointerdown 时快照它；
    只加字段，**不改任何判定口径**（记录器仍然只落盘）。
    """

    MINE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "kernel", "slider_stealth.py")

    def _src(self):
        with io.open(self.MINE, encoding="utf-8") as fh:
            return fh.read()

    def test_recorder_snapshots_auto_flag_on_pointerdown(self):
        """阳性：记录器脚本必须读标记，并把它写进每条 run。"""
        js = XianyuSliderStealth.__new__(XianyuSliderStealth)._drag_recorder_script()
        self.assertIn("__dshAutoDrive", js, "记录器必须读自动化驱动标记")
        self.assertIn("auto:", js, "每条 run 必须带 auto 字段")

    def test_mark_auto_drive_covers_pages_and_frames(self):
        """标记要打到 page 和它的 iframe 上（baxia 弹窗的滑块在 iframe 里）。"""
        frame = _FakeFrame([])
        page = _FakePage(runs=[], frames=[frame])
        slider = _slider(context=_FakeContext([page]), page=page)
        marked = slider._mark_auto_drive(True)
        self.assertGreaterEqual(marked, 2, "page + iframe 都要打标记，实测 %d" % marked)
        self.assertEqual(frame.evaluated, 1)

    def test_auto_drive_window_clears_flag_on_exception(self):
        """阴性对照：窗口内抛异常也必须清标记 —— 否则之后的真人拖动会被误标成 auto。"""
        page = _FakePage(runs=[], frames=[])
        slider = _slider(context=_FakeContext([page]), page=page)
        calls = []
        fake = lambda *a, **k: (calls.append(a[0]), 1)[1]
        with mock.patch.object(slider, "_mark_auto_drive", side_effect=fake):
            with self.assertRaises(RuntimeError):
                with slider._auto_drive_window():
                    raise RuntimeError("boom")
        self.assertEqual(calls, [True, False])

    def test_generated_payload_keeps_auto_field(self):
        """落盘的 run 必须原样带上 auto 字段（否则守卫等于白加）。"""
        run = _run(12)
        run["auto"] = True
        frame = _FakeFrame([run])
        page = _FakePage(runs=[], frames=[frame])
        slider = _slider(context=_FakeContext([page]))
        tmp = self._mkdtemp()
        with mock.patch.dict(os.environ, {"XY_TRAJECTORY_DIR": tmp}):
            self.assertEqual(slider._harvest_manual_drag_samples(outcome="verdict_failure"), 1)
        d = os.path.join(tmp, "manual_drags")
        with io.open(os.path.join(d, os.listdir(d)[0]), encoding="utf-8") as fh:
            payload = json.load(fh)
        self.assertIs(payload["frames"][0]["runs"][0]["auto"], True)
        self.assertIn("auto=true", payload["note"], "note 要写明 auto 字段的含义")

    def test_every_mouse_driver_is_instrumented_or_allowlisted(self):
        """结构守卫：所有会驱动鼠标的函数都必须被显式处置。

        `_auto_drive_window` 只包了「能产生 ≥8 点拖动」的那两个。其余只 move 或只 click
        （click 产生的 run 只有 1 个点，被 harvest 的 >=8 过滤掉）—— 但**必须在白名单里写明
        理由**：将来新增驱动器时这条会红，提醒先把它纳入标记，否则机器轨迹会被标成
        auto=false，也就是**伪装成真人**。
        """
        tree = ast.parse(self._src())
        drivers = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute)
                        and sub.func.attr in ("move", "down", "up", "click")
                        and isinstance(sub.func.value, ast.Attribute)
                        and sub.func.value.attr == "mouse"):
                    drivers.add(node.name)
        self.assertTrue(drivers, "扫描不到任何鼠标驱动 —— 守卫前提不成立（阳性对照）")
        allowlist = {
            "simulate_slide": "instrumented（唯一 down+move+up）",
            "_perform_pre_drag_random_activity": "instrumented（move+click，能造出长 run）",
            "click_to_reset_slider": "只 click ⇒ run 仅 1 点，被 >=8 过滤",
            "_click_first_activation_target": "只 click ⇒ run 仅 1 点",
            "_simulate_human_page_behavior": "只 move，无 pointerdown ⇒ 不产生 run",
            "_warmup_slider_context": "只 move，无 pointerdown ⇒ 不产生 run",
            "run": "只 move，无 pointerdown ⇒ 不产生 run",
        }
        unknown = sorted(drivers - set(allowlist))
        self.assertEqual(unknown, [],
                         "新增鼠标驱动未处置: %s（先纳入 _auto_drive_window，或写明为何不会产生 run）" % unknown)

    def test_drag_call_sites_are_inside_the_auto_drive_window(self):
        """结构守卫：拖动调用点必须在窗口内，否则标记永远打不上。"""
        src = self._src()
        self.assertGreaterEqual(src.count("with self._auto_drive_window():"), 3,
                                "至少 3 处调用点（solve_slider ×2、run ×1）要在窗口内")
        self.assertIn("_slide_ok = self.simulate_slide(", src)

class HarvestZeroResultDiagnosticTest(_TmpDirMixin, unittest.TestCase):
    """★ 2026-10-05：采不到样本时，必须能说清是哪一种原因。

    实测事故：22:02:50 人工拖动**确认发生**（用户口述，10-05 22:38），_record_manual_takeover_success
    也确实调了 _harvest_manual_drag_samples，却**一份样本都没落**。而旧代码把三种完全不同的
    原因 —— ① 记录器没注入到该 frame ② 记录器在但没有新 run ③ 新 run 都因 <8 点被丢 ——
    **共用同一个静默 `return 0`** ⇒ 事后无法判定，只能猜。

    2026-10-05 之后 harvest 采空时会落一行 INFO，把三者分开报出来。
    """

    def _capture(self, slider, env_dir):
        messages = []
        sink_id = _logger.add(lambda m: messages.append(str(m)), level="INFO")
        try:
            with mock.patch.dict(os.environ, {"XY_TRAJECTORY_DIR": env_dir}):
                total = slider._harvest_manual_drag_samples(outcome="manual_success")
        finally:
            _logger.remove(sink_id)
        return total, "".join(messages)

    def test_reports_recorder_missing(self):
        """① 记录器缺失 —— 必须能看出「有记录器 0 个」。"""
        page = _FakePage(runs=None, frames=[_FakeFrame(None)])
        slider = _slider(context=_FakeContext([page]))
        total, log = self._capture(slider, self._mkdtemp())
        self.assertEqual(total, 0)
        self.assertIn("拖动样本落盘=0", log)
        self.assertIn("有记录器 0 个", log)

    def test_reports_short_runs_separately(self):
        """③ 有新 run 但点数不足 —— 必须能看出「新 run 1 条」「丢弃 1 条」。"""
        page = _FakePage(runs=[_run(3)], frames=[])
        slider = _slider(context=_FakeContext([page]))
        total, log = self._capture(slider, self._mkdtemp())
        self.assertEqual(total, 0)
        self.assertIn("新 run 1 条", log)
        self.assertIn("丢弃 1 条", log)

    def test_reports_each_frame_with_and_without_recorder(self):
        """★ 逐 frame 报出：哪几个 frame 有记录器、哪几个没有、各自 URL。

        实测（2026-10-05 23:04:37）：诊断给出「探测 frame 5 个 / 其中有记录器 3 个 / 新 run 0 条」
        ⇒ 不是注入失败，而是**有记录器的那几个 frame 里根本没发生指针事件**；而 5 个里有 2 个
        **没有记录器** —— 必须知道滑块所在的 frame 属于哪一类，所以要把 URL 一并报出来。
        """
        with_rec = _FakeFrame([], url="https://h5api.m.goofish.com/_____tmd_____/punish?x5step=2")
        without = _FakeFrame(None, url="https://example.com/other")
        page = _FakePage(runs=None, frames=[with_rec, without])
        slider = _slider(context=_FakeContext([page]))
        total, log = self._capture(slider, self._mkdtemp())
        self.assertEqual(total, 0)
        self.assertIn("逐 frame:", log)
        self.assertIn("无记录器|", log)
        # ★ 2026-10-06：格式由「有记录器(新run N)」扩展为「有记录器(总A/已取B/新C)」，
        #   断言同时加强 —— 本用例的意图（逐 frame 报出记录器有无 + URL）不变。
        self.assertIn("有记录器(总0/已取0/新0)", log)
        self.assertIn("punish", log, "必须带 URL —— 否则定位不到滑块到底在哪个 frame")
    def test_no_diagnostic_when_a_run_is_written(self):
        """阴性对照：真写盘时**不得**打这行（否则日志被稀释、判据失效）。"""
        page = _FakePage(runs=[_run(12)], frames=[])
        slider = _slider(context=_FakeContext([page]))
        total, log = self._capture(slider, self._mkdtemp())
        self.assertEqual(total, 1)
        self.assertNotIn("拖动样本落盘=0", log)

if __name__ == "__main__":
    unittest.main()
