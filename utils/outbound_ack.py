"""出站消息回执分类（P2 · 先 shadow 只观测）。

为什么单独一层：send_msg / send_image_msg 现在都是 `await ws.send(...)` 就返回，
平台有没有收下、是业务拒绝、还是 token/限流，全靠下一条消息的副作用猜。
这一层不改变发送行为，只把回执归类，供 shadow 日志与后续"同 uuid 重放"策略使用。

分类输入复用 utils.lwp_result.LwpResult / classify_lwp_result，避免再写一套
code / 空 body / token marker 判断。
"""
from typing import Optional

from utils.lwp_result import (
    LwpResult,
    classify_lwp_result,
    LWP_OK,
    LWP_TOKEN_SUSPECT,
    LWP_TOKEN_DEAD,
    LWP_RATE_LIMIT,
    LWP_SESSION_MISSING,
    LWP_TRANSIENT,
    LWP_BUSINESS,
    LWP_EMPTY,
)

# 回执语义（不是 HTTP code；一个结果只归一类）
ACK_OK = "ok"
ACK_TOKEN = "token"
ACK_RETRYABLE = "retryable"
ACK_RATE_LIMIT = "rate_limit"
ACK_SESSION_MISSING = "session_missing"
ACK_BUSINESS = "business"
ACK_UNKNOWN = "unknown"

ALL_ACK_STATUSES = (
    ACK_OK,
    ACK_TOKEN,
    ACK_RETRYABLE,
    ACK_RATE_LIMIT,
    ACK_SESSION_MISSING,
    ACK_BUSINESS,
    ACK_UNKNOWN,
)

# 只有这些类别值得在"同 uuid 重放"时再试；业务拒绝重放只会重复被拒。
_REPLAYABLE = {
    ACK_TOKEN,
    ACK_RETRYABLE,
    ACK_RATE_LIMIT,
}


def classify_outbound_ack(result: Optional[LwpResult]) -> str:
    """把一次 LWP 回执归成出站语义。"""
    if result is None:
        return ACK_UNKNOWN
    kind = classify_lwp_result(result)
    if kind == LWP_OK:
        return ACK_OK
    if kind in (LWP_TOKEN_SUSPECT, LWP_TOKEN_DEAD):
        return ACK_TOKEN
    if kind == LWP_RATE_LIMIT:
        return ACK_RATE_LIMIT
    if kind == LWP_TRANSIENT:
        return ACK_RETRYABLE
    if kind == LWP_SESSION_MISSING:
        return ACK_SESSION_MISSING
    if kind == LWP_BUSINESS:
        return ACK_BUSINESS
    if kind == LWP_EMPTY:
        return ACK_RETRYABLE
    return ACK_UNKNOWN


def should_replay_after_ack(status: str) -> bool:
    """该回执是否允许用同一个 uuid 重放一次。"""
    return str(status or "") in _REPLAYABLE


def ack_log_level(status: str) -> str:
    """shadow 日志级别：成功用 info，其余用 warning。"""
    return "info" if str(status or "") == ACK_OK else "warning"
