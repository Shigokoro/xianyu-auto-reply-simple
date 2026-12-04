"""LWP 响应结果对象与失败分类（2026-12-04）。

背景：生产实测 /reg 后 token 在约 4 小时失效，平台对
/r/SingleChatConversation/create 与 /r/Conversation/listNewestPagination
返回顶层 code=400、body 为空；旧实现只把 body 交给调用方，code 被丢掉，
发货链路因此拿不到会话 ID，把「token 暂时失效」误判成「订单需要人工补发」。

本模块只做纯数据与纯分类，不 import aiohttp / XianyuAutoAsync，便于在
精简 Python 环境（本机 3.9）里直接单测。
"""

from dataclasses import dataclass
from typing import Any, Optional
import json

LWP_OK = "ok"
LWP_TOKEN_SUSPECT = "token_suspect"
LWP_TOKEN_DEAD = "token_dead"
LWP_RATE_LIMIT = "rate_limit"
LWP_SESSION_MISSING = "session_missing"
LWP_TRANSIENT = "transient"
LWP_BUSINESS = "business"
LWP_EMPTY = "empty"

# 平台明确的 token / 会话失效信号。大小写与拼写按上游实际返回保留，
# 其中 EXOIRED 是平台真实出现过的拼写错误，不能「修正」掉。
TOKEN_DEAD_MARKERS = (
    "FAIL_SYS_SESSION_EXPIRED",
    "FAIL_SYS_TOKEN_EXPIRED",
    "FAIL_SYS_TOKEN_EXOIRED",
    "Session过期",
    "SESSION_EXPIRED",
    "session expired",
    "令牌过期",
    "token expired",
    "token失效",
    "保活 auth_failed",
)

_EMPTY_PAYLOAD_KEYS = frozenset(("code", "errorCode", "error_code"))


@dataclass(frozen=True)
class LwpResult:
    """一次 LWP RPC 的完整结果（顶层 code + body + 传输耗时）。"""

    lwp: str
    code: Any = None
    body: Any = None
    transport_error: Optional[str] = None
    elapsed: float = 0.0
    token_age: Optional[float] = None

    @property
    def code_text(self) -> str:
        if self.code is None:
            return ""
        return str(self.code).strip()

    @property
    def body_empty(self) -> bool:
        return _body_is_empty(self.body)

    @property
    def payload(self) -> Any:
        """调用方需要的业务载荷：没有 body 时返回空 dict。"""
        return self.body if self.body is not None else {}

    @property
    def is_ok(self) -> bool:
        return classify_lwp_result(self) == LWP_OK


def _body_is_empty(body: Any) -> bool:
    if body is None:
        return True
    if isinstance(body, (dict, list, tuple, str, bytes)):
        if len(body) == 0:
            return True
    if isinstance(body, dict):
        # 只有错误码、没有业务字段，等同于空 body（生产 400 的实际形状）
        return set(body.keys()).issubset(_EMPTY_PAYLOAD_KEYS)
    return False


def _payload_code(body: Any) -> Any:
    if not isinstance(body, dict):
        return None
    for key in ("code", "errorCode", "error_code"):
        value = body.get(key)
        if value is not None and str(value).strip() != "":
            return value
    return None


def _as_debug_text(result: LwpResult) -> str:
    try:
        body_text = json.dumps(result.body, ensure_ascii=False, default=str)
    except Exception:
        body_text = str(result.body)
    return (result.code_text + " " + body_text)[:2000]


def classify_lwp_result(result: LwpResult) -> str:
    """把一次 LWP 结果归入稳定的失败类别（纯函数）。"""
    if result.transport_error:
        low = str(result.transport_error).lower()
        if "not_connected" in low or "session_missing" in low:
            return LWP_SESSION_MISSING
        return LWP_TRANSIENT

    top_code = result.code_text
    top_low = top_code.lower()
    if top_low == "not_connected":
        return LWP_SESSION_MISSING
    if top_low in ("timeout", "request_failed", "transport_error"):
        return LWP_TRANSIENT

    debug_text = _as_debug_text(result)
    debug_low = debug_text.lower()
    for marker in TOKEN_DEAD_MARKERS:
        if marker.lower() in debug_low:
            return LWP_TOKEN_DEAD

    body = result.body
    effective = _payload_code(body)
    effective_text = str(effective).strip() if effective is not None else top_code

    if effective_text == "400600001":
        return LWP_RATE_LIMIT

    if effective_text in ("200", "201", "0"):
        return LWP_OK

    if effective_text in ("400", "401"):
        if _body_is_empty(body):
            return LWP_TOKEN_SUSPECT
        return LWP_BUSINESS

    if not effective_text:
        if _body_is_empty(body):
            return LWP_EMPTY
        return LWP_OK

    return LWP_BUSINESS
