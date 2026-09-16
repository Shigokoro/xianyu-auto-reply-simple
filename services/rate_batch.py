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
from typing import Any, Dict, Iterable, List, Mapping, NamedTuple, Optional, Sequence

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

# ---------------- 账号级结果的统一记账（第 15 段追加） ----------------
#
# 路由里 10 处「同一套动作」此前各写一遍：改 message、给某个计数器 +1、给批次累计 +1，
# 再加上写库/日志。散着写的问题不是啰嗦，而是**改一处忘一处**：
# 比如「跳过」到底是 skipped_count 还是 failed_count、日志 status 用 skipped 还是
# missing_template —— 这些决定了运维在日志页看到的分类，写错没有任何测试会发现。

class AccountOutcome(NamedTuple):
    """一种「账号提前结束」的完整规格。"""

    message: str        # account_result['message']
    log_status: str     # add_scheduled_rate_log 的 status（日志页按它分类）
    log_message: str    # add_scheduled_rate_log 的 message
    counter: str        # account_result 里哪个计数器 +1
    total: str          # stats 里哪个累计键 +1
    success: bool = False   # 是否把 account_result['success'] 置 True


OUTCOME_AUTO_COMMENT_OFF = "auto_comment_off"
OUTCOME_NO_TEMPLATE = "no_template"
OUTCOME_NO_COOKIE = "no_cookie"
OUTCOME_NO_PENDING = "no_pending"

ACCOUNT_OUTCOMES: Dict[str, AccountOutcome] = {
    OUTCOME_AUTO_COMMENT_OFF: AccountOutcome(
        "未开启自动好评", "skipped", "历史补评价跳过：未开启自动好评",
        "skipped_count", "total_skipped"),
    OUTCOME_NO_TEMPLATE: AccountOutcome(
        "未设置激活的好评模板", "missing_template", "历史补评价跳过：未设置激活的好评模板",
        "skipped_count", "total_skipped"),
    OUTCOME_NO_COOKIE: AccountOutcome(
        "账号 Cookie 为空或不存在", "cookie_expired", "历史补评价失败：账号 Cookie 为空或不存在",
        "failed_count", "total_failed"),
    # ★ 这一条的日志文案**没有**「跳过/失败」前缀（原实现如此），别顺手统一
    OUTCOME_NO_PENDING: AccountOutcome(
        "没有待评价订单", "skipped", "历史补评价：没有待评价订单",
        "skipped_count", "total_skipped", success=True),
}


def apply_outcome(account_result: Dict[str, Any], stats: Dict[str, Any],
                  reason: str) -> AccountOutcome:
    """把一种「账号提前结束」落到 account_result 与 stats 上，返回规格供调用方写库/日志。"""
    spec = ACCOUNT_OUTCOMES[reason]
    account_result["message"] = spec.message
    account_result[spec.counter] += 1
    stats[spec.total] += 1
    if spec.success:
        account_result["success"] = True
    return spec


def mark_account_failed(account_result: Dict[str, Any], stats: Dict[str, Any],
                        message: str) -> str:
    """账号级失败记账（列表拉取失败 / HTTPException / 未预期异常三条路径共用）。

    ★ 只动 message 与两个计数器 —— 写库的字段三条路径各不相同
      （列表失败带 raw_response），那部分留在路由里。
    """
    account_result["message"] = message
    account_result["failed_count"] += 1
    stats["total_failed"] += 1
    return message


def apply_item_result(account_result: Dict[str, Any], stats: Dict[str, Any],
                      ok: bool) -> None:
    """单条订单的评价结果记账（rated_count / failed_count + 批次累计）。

    ★ 不碰 mark_order_rated —— 原实现成功与失败调的**参数个数都不同**
      （成功两个参数、失败三个），那两处保持原样在路由里。
    """
    if ok:
        account_result["rated_count"] += 1
        stats["total_rated"] += 1
    else:
        account_result["failed_count"] += 1
        stats["total_failed"] += 1


def account_done(account_result: Dict[str, Any], stats: Dict[str, Any]) -> str:
    """一个账号跑完所有待评价项后的收尾，返回给 account_result['message'] 的文案。"""
    account_result["success"] = True
    account_result["message"] = account_done_message(
        account_result["rated_count"], account_result["failed_count"])
    stats["success_accounts"] += 1
    return account_result["message"]


def batch_response(message: str, stats: Mapping[str, Any],
                   details: List[Any]) -> Dict[str, Any]:
    """批次接口的成功信封（stats 的键**平铺**在 data 里，不是嵌套）。"""
    return {
        "success": True,
        "message": message,
        "data": {
            **stats,
            "details": details,
        },
    }
