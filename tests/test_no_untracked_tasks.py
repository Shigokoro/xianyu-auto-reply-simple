"""C-13/C-15 收口守卫：全仓**剩余**的裸 create_task 必须与登记表逐条对得上。

为什么要这个文件：把 create_task 换成 TaskRegistry.ensure 的过程里，
"还有哪些没接"是靠盘点说的（27 处 → 逐处处理）。盘点会过期，代码不会 ——
这里改成**可执行的对账**：任何新增的裸 create_task 都会让本文件变红，
任何一处豁免被删掉（比如后来者"顺手改干净"）同样会红。

每一处豁免都必须写清"为什么不能用 ensure" —— 豁免表本身就是设计说明。
"""
import io
import os
import sys
import tokenize
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 扫生产代码（不含 tests/tools/docs）
SKIP_DIRS = {"__pycache__", ".git", "_vis", "node_modules", "tests", "tools", "docs"}

# ★ 豁免登记表：文件 -> (处数, 说明, 必须同时出现的关键字)
EXEMPTIONS = {
    "cookie_manager.py": (3,
        "线程安全派发垫片：同循环直接 create_task 并把 task 交给调用方，否则走 "
        "run_coroutine_threadsafe。用 ensure 的同名唯一语义会把**并发的第二个** "
        "add/remove/update 请求静默丢掉（返回旧任务、新请求不执行）。",
        ["_add_cookie_async", "_remove_cookie_async", "_update()"]),
    "XianyuAutoAsync.py": (3,
        "_create_tracked_task 是多实例追踪机制本身（已改成取异常的 done 回调）；"
        "_delayed_lock_release 每 lock_key 一个实例、协程自身已有完整 try/except，"
        "且 _lock_hold_info 是无界字典（按 key 命名会让 registry 名字堆积）；"
        "close_task 是局部变量、当场 await wait_for，用完即弃。",
        ["asyncio.create_task(coro)", "self._delayed_lock_release(", "close_task = asyncio.create_task("]),
    "utils/order_detail_fetcher.py": (1,
        "每个响应一个解析任务（多实例）：本身已是 tracked set + done 回调（task.result() "
        "取异常并记录），C-13 已满足；用 ensure 会丢并发响应。",
        ["self._process_order_detail_response("]),
    "conn/session.py": (1,
        "TaskRegistry.ensure 的**实现本身** —— 这就是被接线的那台机器。",
        ["asyncio.create_task(factory(), name=name)"]),
}


def code_only(path):
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    skip = {tokenize.COMMENT, tokenize.STRING, tokenize.NL, tokenize.NEWLINE,
            tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING}
    return " ".join(tok.string for tok in tokenize.generate_tokens(io.StringIO(src).readline)
                    if tok.type not in skip)


def production_py_files():
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith(".py"):
                full = os.path.join(root, name)
                yield os.path.relpath(full, ROOT).replace("\\", "/"), full


class TestNoUntrackedTasks(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.counts = {}
        cls.raws = {}
        for rel, full in production_py_files():
            code = code_only(full)
            n = code.count("asyncio . create_task") + code.count("loop . create_task")
            if n:
                cls.counts[rel] = n
                with open(full, "r", encoding="utf-8") as fh:
                    cls.raws[rel] = fh.read()

    def test_every_remaining_site_is_registered(self):
        unregistered = sorted(set(self.counts) - set(EXEMPTIONS))
        self.assertEqual(unregistered, [],
                         "这些文件里还有**没登记**的裸 create_task，请接线或补豁免理由: %s" % unregistered)

    def test_counts_match_the_register(self):
        for rel, (want, _why, _needles) in EXEMPTIONS.items():
            got = self.counts.get(rel, 0)
            self.assertEqual(got, want,
                             "%s 的裸 create_task 数量变了：登记 %d 处，实际 %d 处" % (rel, want, got))

    def test_exemptions_still_have_their_reason(self):
        """豁免点必须仍然是"那一处" —— 关键字消失说明代码结构变了，理由要重写。"""
        for rel, (_want, _why, needles) in EXEMPTIONS.items():
            raw = self.raws[rel]
            for needle in needles:
                self.assertIn(needle, raw, "%s 里找不到已登记的豁免关键字: %s" % (rel, needle))

    def test_registry_is_actually_wired(self):
        """接线不是"删掉 create_task"就算完 —— 必须真的在用 TaskRegistry。"""
        wired = []
        for rel, full in production_py_files():
            with open(full, "r", encoding="utf-8") as fh:
                if "TaskRegistry" in fh.read():
                    wired.append(rel)
        for rel in ("reply_server.py", "cookie_manager.py", "utils/qr_login.py",
                    "XianyuAutoAsync.py", "conn/session.py"):
            self.assertIn(rel, wired, "%s 没有接线到 TaskRegistry" % rel)


if __name__ == "__main__":
    unittest.main(verbosity=2)
