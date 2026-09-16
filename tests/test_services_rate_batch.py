"""方案 C3 第五刀·第 5 段：services/rate_batch.py 的纯函数回归测试。

双跑对拍：把原实现（账号 id 归一化 / 页大小钳制 / 嵌套三目 / 两条文案）原样抄进本文件，
对同一批输入逐字面比较。

重点钉住两处最容易写错的地方：
  ① 账号 id：cookie_ids 非 None 即优先（**空列表也算**，不回退），strip + 丢空 + **保序去重**；
  ② 单笔评价状态是**嵌套三目**，优先级 already_rated > success > cookie_expired > failed，
     且 already_rated 只看自己的标志、不看 success。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import rate_batch as rb        # noqa: E402


def original_normalize(cookie_ids, account_ids):
    """原代码（原样抄写）。"""
    raw_ids = cookie_ids if cookie_ids is not None else account_ids
    return list(dict.fromkeys(
        str(account_id or "").strip()
        for account_id in (raw_ids or [])
        if str(account_id or "").strip()
    ))


def original_status(rate_result):
    """原代码的嵌套三目（原样抄写）。"""
    return "already_rated" if rate_result.get("already_rated") else (
        "success" if rate_result.get("success") else (
            "cookie_expired" if rate_result.get("session_expired") else "failed"))


class TestAccountIdNormalization(unittest.TestCase):

    def test_dual_run_matrix(self):
        cases = [
            (None, ["a", "b"]),
            ([], ["a", "b"]),
            (["a", "b"], ["c"]),
            (["  a  ", "a", "", None, "b", "a"], None),
            ([123, "456"], None),
            (None, None),
            (None, []),
        ]
        for cookie_ids, account_ids in cases:
            self.assertEqual(
                rb.normalize_account_ids(cookie_ids, account_ids),
                original_normalize(cookie_ids, account_ids),
                "cookie_ids=%r account_ids=%r" % (cookie_ids, account_ids))

    def test_empty_cookie_ids_does_not_fall_back(self):
        """★ 非 None 的空列表**不**回退到 account_ids（原实现就是 is not None）。"""
        self.assertEqual(rb.normalize_account_ids([], ["x"]), [])

    def test_order_preserving_dedupe(self):
        self.assertEqual(rb.normalize_account_ids(["b", "a", "b", "c", "a"], None),
                         ["b", "a", "c"])

    def test_strips_and_drops_empty(self):
        self.assertEqual(rb.normalize_account_ids(["  a ", "", "   ", None, 0], None), ["a"])


class TestPageSize(unittest.TestCase):

    def test_dual_run(self):
        for value in (None, 0, 1, 50, 100, 101, 9999, "7", "0"):
            self.assertEqual(rb.normalize_page_size(value),
                             max(1, min(int(value or 100), 100)), "value=%r" % (value,))

    def test_non_numeric_raises_like_original(self):
        with self.assertRaises(ValueError):
            rb.normalize_page_size("abc")


class TestRateItemStatus(unittest.TestCase):

    def test_dual_run_priority_matrix(self):
        flags = [{}, {"success": True}, {"already_rated": True}, {"session_expired": True},
                 {"success": True, "already_rated": True},
                 {"session_expired": True, "success": True},
                 {"already_rated": True, "session_expired": True},
                 {"success": False, "session_expired": False}]
        for f in flags:
            self.assertEqual(rb.rate_item_status(f), original_status(f), "flags=%r" % (f,))

    def test_already_rated_wins_over_session_expired(self):
        self.assertEqual(rb.rate_item_status({"already_rated": True, "session_expired": True}),
                         "already_rated")


class TestShapesAndMessages(unittest.TestCase):

    def test_stats_key_order(self):
        got = rb.new_stats("b1", 3)
        self.assertEqual(list(got.keys()),
                         ["batch_id", "total_accounts", "success_accounts", "total_pending",
                          "total_rated", "total_failed", "total_skipped"])
        self.assertEqual(got["batch_id"], "b1")
        self.assertEqual(got["total_accounts"], 3)
        self.assertEqual(sum(v for k, v in got.items() if k.startswith("total_") or k == "success_accounts"), 3)

    def test_account_result_key_order(self):
        got = rb.new_account_result("cid")
        self.assertEqual(list(got.keys()),
                         ["account_id", "success", "rated_count", "failed_count",
                          "skipped_count", "total_pending", "message"])
        self.assertIs(got["success"], False)
        self.assertEqual(got["message"], "")

    def test_messages_match_original_expressions(self):
        self.assertEqual(rb.account_done_message(3, 2), "评价完成: 成功 3 笔，失败 2 笔")
        stats = {"success_accounts": 2, "total_accounts": 3, "total_rated": 9, "total_failed": 4}
        self.assertEqual(
            rb.batch_summary_message(stats),
            "历史补评价完成: 2/3 个账号处理成功，共评价 9 笔，失败 4 笔")

    def test_list_failure_texts(self):
        self.assertEqual(rb.list_failure_status({"session_expired": True}), "cookie_expired")
        self.assertEqual(rb.list_failure_status({}), "failed")
        self.assertEqual(rb.list_failure_message({"message": "boom"}),
                         "获取待评价列表失败: boom")
        self.assertEqual(rb.list_failure_message({}), "获取待评价列表失败: 未知错误")


if __name__ == "__main__":
    unittest.main(verbosity=2)
