"""conn/router.py —— 入站消息分类与分发

把 XianyuAutoAsync.py 主循环 `async for message in websocket` 里那一大段
"提取 msg_id / 判断预览 / 判心跳 / 判同步包 / 判 LWP 回执 / 决定入队还是内联"
的顺序判断逻辑抽出来，做成**纯函数 + 可单测**的模块。

对应审计发现：
  C-10（P1）优先级判定——分类结果直接喂给 conn.queue.classify，不再散落在主循环里。
  C-05（P1）重连时残留消息——Router 不持有状态，状态由 session/queue 管，便于整体清空。
  C-16（P2）self.ws 在 init 之前赋值——连接归属由 session.ConnectionGuard 统一管，
       Router 只做"这条报文该走哪条路"的判断，不碰连接。

设计原则：inspect() 与 decide() 都是**无副作用**的纯函数，方便回归测试。
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional

from conn.queue import Priority, classify, decode_sync_payload

__all__ = [
    "InboundKind",
    "InboundMessage",
    "RoutingDecision",
    "inspect",
    "decide",
    "extract_msg_id",
    "extract_cid_from_conversation",
]


class InboundKind(Enum):
    HEARTBEAT_RESPONSE = "heartbeat_response"          # code==200 且无 body
    LWP_RESPONSE = "lwp_response"                      # 某个 send 的等待回执
    ACK = "ack"                                        # 其它确认帧
    SYNC_PACKAGE = "sync_package"                      # 业务同步包（base64 负载）
    SINGLE_CHAT_CONVERSATION = "single_chat_conversation"  # 会话报文，用来学 cid
    UNKNOWN = "unknown"


class RoutingDecision(Enum):
    INLINE_FAST = "inline_fast"   # 主循环内联处理，**不进队列**（心跳/回执，进队列只会增加延迟）
    CACHE_ONLY = "cache_only"     # 只用于更新缓存（如会话报文），不需要业务处理
    QUEUE = "queue"               # 交给有界优先级队列 + worker 处理
    DROP = "drop"


@dataclass
class InboundMessage:
    kind: InboundKind
    msg_id: str = "unknown"
    preview: str = ""
    is_sync_package: bool = False
    priority: int = int(Priority.SYSTEM)
    payload: Optional[Dict[str, Any]] = None      # 解码后的业务负载（若有）
    cid: Optional[str] = None                     # 从会话报文里学到的会话ID
    peer_uid: Optional[str] = None                # 会话报文里的对方 uid
    raw: Any = None
    notes: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_business(self) -> bool:
        return self.kind in (InboundKind.SYNC_PACKAGE, InboundKind.SINGLE_CHAT_CONVERSATION)


# --------------------------------------------------------------------------- #
def extract_msg_id(message_data: Any) -> str:
    """从 headers.mid 提取消息ID（旧主循环同款路径）。"""
    try:
        if isinstance(message_data, dict):
            headers = message_data.get("headers")
            if isinstance(headers, dict):
                mid = headers.get("mid")
                if mid:
                    return str(mid)
    except Exception:
        pass
    return "unknown"


def extract_preview(message_data: Any) -> str:
    """给日志用的短标记（旧主循环同款）。"""
    try:
        if isinstance(message_data, dict):
            body = message_data.get("body")
            if isinstance(body, dict):
                if "syncPushPackage" in body:
                    return "[同步包]"
            if "ack" in str(message_data.get("body", "")).lower():
                return "[确认]"
    except Exception:
        pass
    return ""


def extract_cid_from_conversation(message_data: Any, my_id: Optional[str] = None):
    """从 body.singleChatConversation 里取出 (cid, peer_uid)。

    会话报文形如 {cid, pairFirst, pairSecond}，pairFirst/pairSecond 一方是自己(myid)，
    另一方即对方 uid。返回 (cid, peer_uid)，取不到给 (None, None)。
    """
    try:
        if not isinstance(message_data, dict):
            return None, None
        body = message_data.get("body")
        if not isinstance(body, dict):
            return None, None
        conv = body.get("singleChatConversation")
        if not isinstance(conv, dict):
            return None, None
        cid = str(conv.get("cid") or "").strip()
        if not cid:
            return None, None
        cid = cid.split("@")[0]
        my = str(my_id or "").strip()
        for key in ("pairFirst", "pairSecond"):
            other = str(conv.get(key) or "").split("@")[0].strip()
            if other and other != my:
                return cid, other
        return cid, None
    except Exception:
        return None, None


# --------------------------------------------------------------------------- #
def _looks_like_lwp_response(message_data: Any) -> bool:
    """LWP 回执的最小特征：带 headers.mid 且 body 里没有 syncPushPackage。

    真正"是不是某个等待中的回执"由调用方用自己的 waiter 表判断
    （见 XianyuAutoAsync._resolve_lwp_response_waiter），这里只做廉价预筛。
    """
    try:
        if not isinstance(message_data, dict):
            return False
        headers = message_data.get("headers")
        if not isinstance(headers, dict) or not headers.get("mid"):
            return False
        body = message_data.get("body")
        if isinstance(body, dict) and "syncPushPackage" in body:
            return False
        return True
    except Exception:
        return False


def inspect(message_data: Any, my_id: Optional[str] = None) -> InboundMessage:
    """把一条原始报文解析成结构化的 InboundMessage。纯函数，无副作用。"""
    msg = InboundMessage(kind=InboundKind.UNKNOWN, raw=message_data)
    msg.msg_id = extract_msg_id(message_data)
    msg.preview = extract_preview(message_data)

    if not isinstance(message_data, dict):
        return msg

    # 心跳应答：code==200 且没有 body
    if message_data.get("code") == 200 and "body" not in message_data:
        msg.kind = InboundKind.HEARTBEAT_RESPONSE
        msg.priority = int(Priority.HEARTBEAT)
        return msg

    # 会话报文：用于学 cid
    cid, peer = extract_cid_from_conversation(message_data, my_id=my_id)
    if cid:
        msg.cid = cid
        msg.peer_uid = peer
        msg.kind = InboundKind.SINGLE_CHAT_CONVERSATION
        msg.priority = classify(message_data)
        msg.payload = decode_sync_payload(message_data)
        return msg

    # 业务同步包
    payload = decode_sync_payload(message_data)
    if payload is not None:
        msg.kind = InboundKind.SYNC_PACKAGE
        msg.is_sync_package = True
        msg.payload = payload
        msg.priority = int(classify(message_data))
        return msg

    # LWP 等待回执 / 其它确认
    if _looks_like_lwp_response(message_data):
        msg.kind = InboundKind.LWP_RESPONSE
        msg.priority = int(classify(message_data))
        return msg

    msg.priority = int(classify(message_data))
    if msg.priority == int(Priority.HEARTBEAT):
        msg.kind = InboundKind.ACK
    return msg


def decide(msg: InboundMessage, *, has_pending_lwp: bool = False) -> RoutingDecision:
    """决定这条报文该怎么走。

    内联快路径只留给"必须立刻处理、且处理极轻"的帧：
      - 心跳应答：晚了会被误判为失联（见 conn.session.LivenessPolicy）
      - LWP 回执：有协程正 await 它，进队列会引入无谓延迟甚至超时
    其余一律进队列，由 worker 按优先级处理。
    """
    if msg.kind == InboundKind.HEARTBEAT_RESPONSE:
        return RoutingDecision.INLINE_FAST
    if msg.kind == InboundKind.LWP_RESPONSE and has_pending_lwp:
        return RoutingDecision.INLINE_FAST
    if msg.kind == InboundKind.SINGLE_CHAT_CONVERSATION and msg.payload is None:
        # 纯会话报文：只更新 cid 缓存，没有业务内容
        return RoutingDecision.CACHE_ONLY
    if msg.kind in (InboundKind.SYNC_PACKAGE, InboundKind.SINGLE_CHAT_CONVERSATION, InboundKind.LWP_RESPONSE):
        return RoutingDecision.QUEUE
    if msg.kind == InboundKind.ACK:
        return RoutingDecision.INLINE_FAST
    return RoutingDecision.QUEUE
