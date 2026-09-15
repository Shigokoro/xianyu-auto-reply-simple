"""services/sales_stats.py —— 销售额统计的过滤与聚合（方案 C3 第五刀·第 2 段）。

为什么切这里：/api/sales（119 行）与 /api/sales/summary（115 行）里**各写了一遍同一套过滤规则**：
  ① 订单状态必须计入销售额（is_sales_eligible_order_status）
  ② 金额必须能解析成数（parse_order_amount_value）
  ③ 生效时间必须能转成本地时间（utc_timestamp_to_local_date_string / _datetime）
两者的差异只在**聚合维度**：一个按日期分组，一个算今日/本周/本月三个累计。
而这段逻辑原本埋在 async 路由 + 数据库之间，**一个分支都测不了**。

本模块把「过滤 + 两种聚合」抽成纯函数：输入是 (amount, effective_sales_at, order_status)
三元组的序列，输出是聚合结果与"被跳过的原因计数"。不碰 db / 网络 / 日志 / 全局态。

★ 三个判据函数（状态白名单、金额解析、时间转换）由**调用方注入**，不在这里 import ——
  既避免 services 层反向依赖 kernel/utils，也让单测能替换它们。

★ 逐字面保持与原实现一致的三处细节（容易写错）：
  1. 时间转换返回空值时**静默跳过**，不计入任何 skip 计数（原代码就是 continue）；
  2. 总金额按**迭代顺序**累加（浮点加法不满足结合律，换顺序会改末位）；
  3. 按日期聚合时先建 0 再累加，最后 round(...,2)；总量单独 round(...,2)。
"""
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

SalesRow = Sequence[Any]


def filter_sales_rows(
    orders: Iterable[SalesRow],
    *,
    is_eligible_status: Callable[[Any], bool],
    parse_amount: Callable[[Any], Optional[float]],
    to_local: Callable[[Any], Any],
) -> Tuple[List[Tuple[Any, float]], int, int]:
    """过滤订单行。

    返回 (kept, skipped_invalid_amount, skipped_ineligible_status)：
      kept = [(本地时间值, 金额)]，**保持原顺序**（总金额按此顺序累加）。
    """
    kept: List[Tuple[Any, float]] = []
    skipped_invalid_amount = 0
    skipped_ineligible_status = 0
    for order in orders:
        amount_str = order[0]
        effective_sales_at = order[1]
        order_status = order[2]

        if not is_eligible_status(order_status):
            skipped_ineligible_status += 1
            continue

        amount = parse_amount(amount_str)
        if amount is None:
            skipped_invalid_amount += 1
            continue

        local_value = to_local(effective_sales_at)
        if not local_value:
            continue

        kept.append((local_value, amount))
    return kept, skipped_invalid_amount, skipped_ineligible_status


def sales_by_date(kept: Sequence[Tuple[Any, float]]) -> Tuple[List[Dict[str, Any]], float, int]:
    """按本地日期聚合（/api/sales 的聚合维度）。

    返回 (formatted_data, total, count)：
      formatted_data = [{"date": ..., "amount": round(v, 2)}, ...]（按日期升序）。
    """
    sales_by_date: Dict[Any, float] = {}
    total_sales = 0.0
    valid_count = 0
    for local_date, amount in kept:
        total_sales += amount
        valid_count += 1
        if local_date not in sales_by_date:
            sales_by_date[local_date] = 0
        sales_by_date[local_date] += amount
    formatted = [
        {"date": date, "amount": round(amount, 2)}
        for date, amount in sorted(sales_by_date.items())
    ]
    return formatted, round(total_sales, 2), valid_count


def sales_windows(
    kept: Sequence[Tuple[Any, float]],
    *,
    month_start: Any,
    week_start: Any,
    today_start: Any,
) -> Dict[str, float]:
    """今日/本周/本月三个累计（/api/sales/summary 的聚合维度）。"""
    today_sales = 0.0
    week_sales = 0.0
    month_sales = 0.0
    for local_dt, amount in kept:
        if local_dt >= month_start:
            month_sales += amount
        if local_dt >= week_start:
            week_sales += amount
        if local_dt >= today_start:
            today_sales += amount
    return {
        "today_sales": round(today_sales, 2),
        "week_sales": round(week_sales, 2),
        "month_sales": round(month_sales, 2),
    }
