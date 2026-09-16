"""services/rate_batch.py —— 历史补评价批处理的判定与文案（方案 C3 第五刀·第 5 段）。

/api/auto-comment/batch-rate（212 行）主体是「逐账号拉待评价列表 → 逐单评价」的编排
（db + 网络，留在路由），但里面有几段**纯**且**容易写错**的东西：

  ① 账号 id 归一化：`cookie_ids` 为空时回退 `account_ids`，然后 strip + 丢空 + **保序去重**
     （用 dict.fromkeys）—— 顺序会影响日志与 details 的排列，去重语义影响"同一个账号被评两次"；
  ② 每页数量的钳制 `max(1, min(int(v or 100), 100))`；
  ③ **嵌套三目**的状态判定：already_rated > success > session_expired > failed；
  ④ stats / account_result 两个字典的**键集与键序**（它们直接进 API 响应与日志）；
  ⑤ 三条用户可见文案（单账号完成 / 批次汇总 / 列表失败原因）。

★ 逐字面保留原实现：stats 与 account_result 的键序原样（JSON 响应里看得见）。
★ `normalize_page_size` 对非数字输入仍会抛 ValueError（原代码也是如此：外层 except 兜成 500）。
"""
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

BATCH_ID_PREFIX = "manual_history_rate"
DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 100
UNKNOWN_LIST_ERROR = "未知错误"


def normalize_account_ids(cookie_ids: Optional[Sequence[Any]],
                          account_ids: Optional[Sequence[Any]]) -> List[str]:
    """cookie_ids 优先（非 None 即用它，空列表也算），否则回退 account_ids。

    与原实现一致：strip -> 丢空 -> **保序去重**。
    """
    raw_ids = cookie_ids if cookie_ids is not None else account_ids
    return list(dict.fromkeys(
        str(account_id or "").strip()
        for account_id in (raw_ids or [])
        if str(account_id or "").strip()
    ))


def normalize_page_size(value: Any, *, default: int = DEFAULT_PAGE_SIZE,
                        maximum: int = MAX_PAGE_SIZE) -> int:
    """每页数量钳制到 [1, maximum]（原代码 max(1, min(int(v or 100), 100))）。"""
    return max(1, min(int(value or default), maximum))


def new_stats(batch_id: str, total_accounts: int) -> Dict[str, Any]:
    """批次统计的初始形状（键序即响应顺序，原样保留）。"""
    return {
        "batch_id": batch_id,
        "total_accounts": total_accounts,
        "success_accounts": 0,
        "total_pending": 0,
        "total_rated": 0,
        "total_failed": 0,
        "total_skipped": 0,
    }


def new_account_result(account_id: str) -> Dict[str, Any]:
    """单账号结果的初始形状（键序即响应顺序，原样保留）。"""
    return {
        "account_id": account_id,
        "success": False,
        "rated_count": 0,
        "failed_count": 0,
        "skipped_count": 0,
        "total_pending": 0,
        "message": "",
    }


def list_failure_status(list_result: Mapping[str, Any]) -> str:
    """拉列表失败时的日志状态：会话过期单独归类，其余 failed。"""
    return "cookie_expired" if (list_result or {}).get("session_expired") else "failed"


def list_failure_message(list_result: Mapping[str, Any]) -> str:
    """拉列表失败时的用户可见原因。"""
    return "获取待评价列表失败: %s" % ((list_result or {}).get("message") or UNKNOWN_LIST_ERROR)


def rate_item_status(rate_result: Mapping[str, Any]) -> str:
    """单笔评价的日志状态。

    ★ 原代码是一处嵌套三目，优先级为：already_rated > success > cookie_expired > failed。
      （注意：already_rated 不看 success，只看它自己的标志。）
    """
    result = rate_result or {}
    if result.get("already_rated"):
        return "already_rated"
    if result.get("success"):
        return "success"
    if result.get("session_expired"):
        return "cookie_expired"
    return "failed"


def account_done_message(rated_count: int, failed_count: int) -> str:
    """单账号完成文案。"""
    return "评价完成: 成功 %s 笔，失败 %s 笔" % (rated_count, failed_count)


def batch_summary_message(stats: Mapping[str, Any]) -> str:
    """批次汇总文案（会写进操作日志 + 响应 message）。"""
    return ("历史补评价完成: %s/%s 个账号处理成功，共评价 %s 笔，失败 %s 笔"
            % (stats.get("success_accounts"), stats.get("total_accounts"),
               stats.get("total_rated"), stats.get("total_failed")))
