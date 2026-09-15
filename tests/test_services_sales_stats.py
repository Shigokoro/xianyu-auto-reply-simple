"""方案 C3 第五刀·第 2 段：services/sales_stats.py 的纯函数回归测试。

双跑对拍：把**原代码里那两段内联循环原样抄进本文件**（original_sales_by_date /
original_sales_windows），对同一批输入与抽出来的纯函数逐字面比较。

覆盖的坑：
  · 时间转换返回空值时**静默跳过**（不计入任何 skip 计数）—— 原代码就是 continue；
  · 总金额按**迭代顺序**累加（浮点加法不满足结合律）；
  · 按日期聚合先建 0 再累加、最后 round(…,2)；
  · 两个路由此前各写一遍过滤规则，迁移后必须**完全共用**（同一输入 skip 计数一致）。

★ 不需要 fastapi/db —— 本地毫秒级可跑。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import sales_stats as ss        # noqa: E402

ELIGIBLE = {"completed", "shipped"}


def is_eligible(status):
    return status in ELIGIBLE


def parse_amount(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def to_date(ts):
    return ts[:10] if isinstance(ts, str) and len(ts) >= 10 else None


def to_dt(ts):
    return ts if isinstance(ts, str) else None      # 字符串比较（ISO 日期可直接比）


# ---------------------------------------------------------------- 原实现（原样抄写）
def original_sales_by_date(orders):
    sales_by_date = {}
    total_sales = 0.0
    valid_count = 0
    skipped_invalid_amount = 0
    skipped_ineligible_status = 0
    for order in orders:
        amount_str = order[0]
        effective_sales_at = order[1]
        order_status = order[2]
        if not is_eligible(order_status):
            skipped_ineligible_status += 1
            continue
        amount = parse_amount(amount_str)
        if amount is None:
            skipped_invalid_amount += 1
            continue
        local_date = to_date(effective_sales_at)
        if not local_date:
            continue
        total_sales += amount
        valid_count += 1
        if local_date not in sales_by_date:
            sales_by_date[local_date] = 0
        sales_by_date[local_date] += amount
    formatted = [{"date": d, "amount": round(a, 2)} for d, a in sorted(sales_by_date.items())]
    return formatted, round(total_sales, 2), valid_count, skipped_invalid_amount, skipped_ineligible_status


def original_sales_windows(orders, month_start, week_start, today_start):
    today_sales = 0.0
    week_sales = 0.0
    month_sales = 0.0
    skipped_invalid_amount = 0
    skipped_ineligible_status = 0
    for order in orders:
        amount_str = order[0]
        effective_sales_at = order[1]
        order_status = order[2]
        if not is_eligible(order_status):
            skipped_ineligible_status += 1
            continue
        amount = parse_amount(amount_str)
        if amount is None:
            skipped_invalid_amount += 1
            continue
        local_dt = to_dt(effective_sales_at)
        if not local_dt:
            continue
        if local_dt >= month_start:
            month_sales += amount
        if local_dt >= week_start:
            week_sales += amount
        if local_dt >= today_start:
            today_sales += amount
    return (round(today_sales, 2), round(week_sales, 2), round(month_sales, 2),
            skipped_invalid_amount, skipped_ineligible_status)


ORDERS = [
    ("10.00", "2026-09-01 08:00:00", "completed"),
    ("0.10", "2026-09-01 09:00:00", "shipped"),
    ("0.20", "2026-09-02 09:00:00", "completed"),
    ("5.55", "2026-09-14 10:00:00", "completed"),
    ("7.00", "2026-09-15 10:00:00", "completed"),
    ("8.00", "2026-09-16 10:00:00", "completed"),
    ("3.00", "2026-09-16 11:00:00", "pending_ship"),      # 状态不合格
    ("abc", "2026-09-16 12:00:00", "completed"),          # 金额不合格
    ("", "2026-09-16 13:00:00", "completed"),             # 金额不合格
    ("9.00", None, "completed"),                          # 时间不合格 -> 静默跳过
    ("4.00", 12345, "completed"),                         # 时间不合格 -> 静默跳过
    ("1.11", "2026-08-20 10:00:00", "completed"),         # 早于本月起点
]


class TestDualRun(unittest.TestCase):

    def test_filter_matches_original_skip_counters(self):
        kept, inv, inelig = ss.filter_sales_rows(
            ORDERS, is_eligible_status=is_eligible, parse_amount=parse_amount, to_local=to_date)
        _f, _t, _c, o_inv, o_inelig = original_sales_by_date(ORDERS)
        self.assertEqual((inv, inelig), (o_inv, o_inelig))
        self.assertEqual(len(kept), _c, "kept 条数应等于原实现的 valid_count")

    def test_by_date_matches_original(self):
        kept, inv, inelig = ss.filter_sales_rows(
            ORDERS, is_eligible_status=is_eligible, parse_amount=parse_amount, to_local=to_date)
        got = ss.sales_by_date(kept)
        want = original_sales_by_date(ORDERS)
        self.assertEqual(got, want[:3])

    def test_windows_match_original(self):
        kept, inv, inelig = ss.filter_sales_rows(
            ORDERS, is_eligible_status=is_eligible, parse_amount=parse_amount, to_local=to_dt)
        got = ss.sales_windows(kept, month_start="2026-09-01", week_start="2026-09-14",
                               today_start="2026-09-16")
        t, w, m, o_inv, o_inelig = original_sales_windows(
            ORDERS, "2026-09-01", "2026-09-14", "2026-09-16")
        self.assertEqual((got["today_sales"], got["week_sales"], got["month_sales"]), (t, w, m))

    def test_both_routes_share_the_same_filter(self):
        """迁移前两个路由各写一遍过滤；迁移后必须是同一套（skip 计数逐字面相同）。"""
        a = ss.filter_sales_rows(ORDERS, is_eligible_status=is_eligible,
                                 parse_amount=parse_amount, to_local=to_date)
        b = ss.filter_sales_rows(ORDERS, is_eligible_status=is_eligible,
                                 parse_amount=parse_amount, to_local=to_dt)
        self.assertEqual((a[1], a[2]), (b[1], b[2]))
        self.assertEqual(len(a[0]), len(b[0]))


class TestEdgeCases(unittest.TestCase):

    def test_empty_input(self):
        kept, inv, inelig = ss.filter_sales_rows([], is_eligible_status=is_eligible,
                                                 parse_amount=parse_amount, to_local=to_date)
        self.assertEqual((kept, inv, inelig), ([], 0, 0))
        self.assertEqual(ss.sales_by_date([]), ([], 0.0, 0))

    def test_silent_skip_is_not_counted(self):
        """时间转换失败的原行不进任何 skip 计数（原代码就是 continue）。"""
        rows = [("5.00", None, "completed")]
        kept, inv, inelig = ss.filter_sales_rows(rows, is_eligible_status=is_eligible,
                                                 parse_amount=parse_amount, to_local=to_date)
        self.assertEqual((kept, inv, inelig), ([], 0, 0))

    def test_float_accumulation_order_is_preserved(self):
        """0.1 + 0.2 与 0.2 + 0.1 在浮点下不同 —— 顺序必须原样保留。"""
        rows = [("0.1", "2026-09-01 00:00:00", "completed"),
                ("0.2", "2026-09-01 01:00:00", "completed")]
        kept, _i, _e = ss.filter_sales_rows(rows, is_eligible_status=is_eligible,
                                            parse_amount=parse_amount, to_local=to_date)
        _f, total, count = ss.sales_by_date(kept)
        self.assertEqual((total, count), original_sales_by_date(rows)[1:3])
        self.assertEqual(total, round(0.1 + 0.2, 2))

    def test_rounding_applied_to_each_bucket_and_total(self):
        rows = [("1.005", "2026-09-01 00:00:00", "completed"),
                ("2.004", "2026-09-01 01:00:00", "completed"),
                ("3.333", "2026-09-02 00:00:00", "completed")]
        kept, _i, _e = ss.filter_sales_rows(rows, is_eligible_status=is_eligible,
                                            parse_amount=parse_amount, to_local=to_date)
        got = ss.sales_by_date(kept)
        self.assertEqual(got, original_sales_by_date(rows)[:3])


if __name__ == "__main__":
    unittest.main(verbosity=2)
