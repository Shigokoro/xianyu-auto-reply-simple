"""services/delivery_result.py —— 手动发货的响应构造与进度文案（方案 C3 第二刀）。

与 delivery_preflight.py 同样的原则：**纯函数**，不碰数据库/网络/日志/状态。

为什么值得单独抽：这一带的每一条文案都会直接显示给操作者（"本次补发成功 N 个单元"、
"订单当前为部分发货（已完成 x/y，待补发 z）"…），而 `delivered` 这个布尔值还被前端用来
决定要不要刷新订单列表 —— 也就是说这里的**文本与判定都是对外契约**，
却在 627 行的 async 路由里没有任何测试保护。

文案与原代码逐字面一致（含全角逗号连接的规则）。
"""
from typing import Any, Dict, List, Optional, Sequence

# ---- 单条文案常量（原代码里散落的字面量，抽出来便于逐字面断言）----
MSG_NO_REMAINING_UNITS = "订单当前没有可补发的未完成单元"
MSG_ALL_UNITS_DONE = "订单所有发货单元都已完成，本次仅补完成未收尾记录"
MSG_EMPTY_PROGRESS = "订单当前没有可推进的发货单元"
MSG_RESTORE_SHIPPED = "补发未成功，订单状态已恢复为已发货"
MSG_DELIVERY_FAILED_PREFIX = "发货失败: "
MESSAGE_SEPARATOR = "，"           # 全角逗号（★ 别写成 "，", —— 那是元组，测试已钉死）


# ---------------------------------------------------------------- 响应信封
def fail(message: str) -> Dict[str, Any]:
    """失败信封（与前置判定用的是同一个形状）。"""
    return {"success": False, "delivered": False, "message": message}


def delivery_failed(exc: Any) -> Dict[str, Any]:
    """路由最外层 except 的响应：文案前缀固定为「发货失败: 」。"""
    return fail(MSG_DELIVERY_FAILED_PREFIX + str(exc))


def ok(delivered: bool, message_parts: Sequence[str]) -> Dict[str, Any]:
    """成功信封：message 用全角逗号连接，空列表时调用方会先补一条兜底文案。"""
    return {
        "success": True,
        "delivered": bool(delivered),
        "message": MESSAGE_SEPARATOR.join(message_parts),
    }


def no_remaining_units() -> Dict[str, Any]:
    return {"success": True, "delivered": True, "message": MSG_NO_REMAINING_UNITS}


def all_units_done() -> Dict[str, Any]:
    return {"success": True, "delivered": True, "message": MSG_ALL_UNITS_DONE}


# ---------------------------------------------------------------- 决策
def pending_finalize_indexes(progress_summary: Optional[Dict[str, Any]],
                            effective_send_only: bool) -> List[int]:
    """待补完成的单元下标；只补发卡券（send_only）时**不**做补完成收尾。"""
    if effective_send_only:
        return []
    return list((progress_summary or {}).get("pending_finalize_unit_indexes") or [])


def finalize_error_text(unit_index: Any, finalize_result: Optional[Dict[str, Any]]) -> str:
    """补完成收尾失败时的错误文案：优先用底层给的 error，否则用兜底句式。"""
    result = finalize_result or {}
    return result.get("error") or "检测到第 %s 个发货单元已发送记录，但补完成收尾失败" % unit_index


def delivered_flag(finalized_now: Sequence[Any], card_sent_now: Sequence[Any],
                   finalize_completed_units: int) -> bool:
    """本次是否真的发出去了东西（三个来源任一即为 True）。"""
    return bool(finalized_now or card_sent_now or finalize_completed_units > 0)


# ---------------------------------------------------------------- 进度文案
def unit_message_parts(finalize_completed_units: int,
                       unit_results: Sequence[Dict[str, Any]]) -> List[str]:
    """逐状态统计出的文案片段（顺序与原代码一致）。"""
    finalized_now = [r for r in unit_results if r.get("status") == "finalized"]
    card_sent_now = [r for r in unit_results if r.get("status") == "card_sent"]
    pending_finalize_now = [r for r in unit_results if r.get("status") == "pending_finalize"]
    waiting_session_now = [r for r in unit_results if r.get("status") == "waiting_session"]
    failed_now = [r for r in unit_results if r.get("status") == "failed"]

    parts: List[str] = []
    if finalize_completed_units > 0:
        parts.append("已补完成 %d 个未收尾单元" % finalize_completed_units)
    if card_sent_now:
        parts.append("仅补发卡券成功 %d 个单元（未调用平台确认发货）" % len(card_sent_now))
    if finalized_now:
        parts.append("本次补发成功 %d 个单元" % len(finalized_now))
    if pending_finalize_now:
        parts.append("仍有 %d 个单元待补确认" % len(pending_finalize_now))
    if waiting_session_now:
        parts.append("仍有 %d 个单元等待会话建立（未计为失败）" % len(waiting_session_now))
    if failed_now:
        parts.append("仍有 %d 个单元补发失败" % len(failed_now))
    return parts


def aggregate_status_message(progress_summary_after: Optional[Dict[str, Any]],
                             expected_quantity: int) -> Optional[str]:
    """按聚合状态补一条汇总文案；三种状态之外返回 None（调用方不追加）。"""
    summary = progress_summary_after or {}
    status = summary.get("aggregate_status")
    finalized = summary.get("finalized_count", 0)
    if status == "shipped":
        return "订单已全部完成（%s/%s）" % (finalized, expected_quantity)
    if status == "partial_pending_finalize":
        return ("订单当前为待补确认（已完成 %s/%s，待补确认 %s）"
                % (finalized, expected_quantity, summary.get("pending_finalize_count", 0)))
    if status == "partial_success":
        return ("订单当前为部分发货（已完成 %s/%s，待补发 %s）"
                % (finalized, expected_quantity, summary.get("remaining_count", 0)))
    return None
