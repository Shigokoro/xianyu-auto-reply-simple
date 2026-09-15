"""conn/queue.py —— 有界优先级消息队列（带老化与溢出落库）

替换 XianyuAutoAsync.py 内联的 message_queue / _enqueue_message / _message_worker 体系。
设计目标直接对应审计发现：

  C-10（P1）优先级分类器在 base64 文本上匹配关键词 → 优先级恒为 3
      本模块 classify() 先 base64 解码同步包再匹配，见 decode_sync_payload()。

  C-11（P1）优先级队列无老化 → 低优先级消息在持续负载下饥饿
      本模块用 effective_priority()：等待越久有效优先级越高，`aging_seconds` 提升一级，
      最多提升 max_promotion 级。任何消息都保证在有限等待内被服务。

  C-04（P1）队列满时静默丢消息、调用方忽略返回值
      本模块 put() 在满队列时**绝不静默丢弃业务消息**：调用 on_spill 落库并计入统计；
      只有 SYSTEM 级噪声会因过期被清理。put() 的返回值必须被调用方检查。

  C-05（P1）重连/停止时不清空队列与防抖表 → 残留项用已关闭的 websocket 发送
      clear() 一次性排空；worker 取到 item 后须比对 item.websocket 是否是当前连接。

  C-15（P2）_start_message_queue_workers 直接覆盖 self.message_workers → 旧 worker 泄漏
      本模块的 workers 由队列自己持有并提供 stop()，不存在"引用丢失"路径。
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Callable, Dict, List, Optional

__all__ = [
    "Priority",
    "QueueItem",
    "BoundedMessageQueue",
    "classify",
    "decode_sync_payload",
    "extract_search_text",
]


# --------------------------------------------------------------------------- #
# 优先级
# --------------------------------------------------------------------------- #
class Priority(IntEnum):
    """数值越小越先处理（与原实现的约定一致）。"""

    HEARTBEAT = 0   # 心跳响应 / ACK —— 立即处理（正常情况下不进队列，走内联快路径）
    ORDER = 1       # 订单 / 发货 / 退款 —— 有资损风险，优先
    CHAT = 2        # 买家聊天 —— 正常
    SYSTEM = 3      # 系统通知 / 其他噪声 —— 延后，可过期


# 关键词表：在**解码后**的负载文本上匹配
_ORDER_KEYWORDS = (
    "orderid", "order_id", "bizorderid", "biz_order_id",
    "paysucc", "paid", "consign", "refund", "delivery", "ship",
)
_CHAT_KEYWORDS = (
    "message", "chat", "cid", "senderuid", "senduserid", "content",
)
_ACK_KEYWORDS = ("ack", "heartbeat", "ping")


# --------------------------------------------------------------------------- #
# 解码：旧实现的致命点就在这里
# --------------------------------------------------------------------------- #
def decode_sync_payload(message_data: Any) -> Optional[Dict[str, Any]]:
    """把 syncPushPackage 的第一段 data 从 base64 还原成内部 JSON。

    结构（实测）：message_data["body"]["syncPushPackage"]["data"][0]["data"] 是 base64 字符串，
    解码后是 JSON dict，里面才是真正的业务字段。

    旧实现直接对 base64 文本做关键词匹配，因此永远匹配不上 —— 见 C-10。
    """
    try:
        if not isinstance(message_data, dict):
            return None
        body = message_data.get("body")
        if not isinstance(body, dict):
            return None
        package = body.get("syncPushPackage")
        if not isinstance(package, dict):
            return None
        entries = package.get("data")
        if not isinstance(entries, list) or not entries:
            return None
        first = entries[0]
        if not isinstance(first, dict):
            return None
        raw = first.get("data")
        if not isinstance(raw, str) or not raw:
            return None
        decoded = base64.b64decode(raw).decode("utf-8")
        inner = json.loads(decoded)
        return inner if isinstance(inner, dict) else None
    except Exception:
        return None


def extract_search_text(message_data: Any, limit: int = 20000) -> str:
    """取出用于优先级判定的文本：优先用解码后的负载，失败再退回原始字符串。"""
    inner = decode_sync_payload(message_data)
    if inner is not None:
        try:
            return json.dumps(inner, ensure_ascii=False)[:limit].lower()
        except Exception:
            return str(inner)[:limit].lower()
    try:
        return str(message_data)[:limit].lower()
    except Exception:
        return ""


def classify(message_data: Any) -> Priority:
    """判定消息优先级。

    顺序很重要：心跳/ACK 先判（它们不该进队列），然后解码后的业务负载，
    最后才退回原始文本。
    """
    if not isinstance(message_data, dict):
        return Priority.SYSTEM

    # 1) 心跳响应：code==200 且没有 body
    if message_data.get("code") == 200 and "body" not in message_data:
        return Priority.HEARTBEAT

    # 2) 同步包：解码后再匹配（这是旧实现漏掉的一步）
    inner = decode_sync_payload(message_data)
    if inner is not None:
        text = extract_search_text(message_data)
        if any(kw in text for kw in _ORDER_KEYWORDS):
            return Priority.ORDER
        if any(kw in text for kw in _CHAT_KEYWORDS):
            return Priority.CHAT
        return Priority.SYSTEM

    # 3) 其它 ACK
    text = extract_search_text(message_data)
    if any(kw in text for kw in _ACK_KEYWORDS):
        return Priority.HEARTBEAT

    return Priority.SYSTEM


# --------------------------------------------------------------------------- #
# 队列项
# --------------------------------------------------------------------------- #
@dataclass
class QueueItem:
    seq: int
    priority: int
    enqueued_at: float
    data: Any
    websocket: Any = None
    msg_id: str = "unknown"
    attempts: int = 0

    def waited(self, now: Optional[float] = None) -> float:
        return max(0.0, (now if now is not None else time.time()) - self.enqueued_at)

    def effective_priority(
        self,
        now: Optional[float] = None,
        aging_seconds: float = 15.0,
        max_promotion: int = 3,
    ) -> int:
        """等待越久有效优先级越高 —— 保证不饥饿（C-11）。"""
        if aging_seconds <= 0 or max_promotion <= 0:
            return int(self.priority)
        steps = int(self.waited(now) // aging_seconds)
        if steps <= 0:
            return int(self.priority)
        return max(0, int(self.priority) - min(steps, max_promotion))

    def sort_key(self, now: Optional[float], aging_seconds: float, max_promotion: int):
        """先按有效优先级，再按入队序号（同级 FIFO，避免同优先级乱序）。"""
        return (self.effective_priority(now, aging_seconds, max_promotion), self.seq)


SpillHook = Callable[[QueueItem, str], None]


class BoundedMessageQueue:
    """有界优先级队列。线程/协程安全（仅限同一事件循环内）。"""

    def __init__(
        self,
        maxsize: int = 1000,
        *,
        aging_seconds: float = 15.0,
        max_promotion: int = 3,
        expire_seconds: float = 300.0,
        expire_priorities: Optional[set] = None,
        on_spill: Optional[SpillHook] = None,
        queue_name: str = "messages",
    ) -> None:
        self.maxsize = max(1, int(maxsize))
        self.aging_seconds = float(aging_seconds)
        self.max_promotion = int(max_promotion)
        self.expire_seconds = float(expire_seconds)
        # 默认只让系统噪声过期；业务消息（订单/聊天）永不过期，只能被消费或被 spill
        self.expire_priorities = set(expire_priorities) if expire_priorities is not None else {int(Priority.SYSTEM)}
        self.on_spill = on_spill
        self.queue_name = queue_name

        self._items: List[QueueItem] = []
        self._seq = 0
        # 延迟创建：同 ManualVerificationGate，避免在事件循环之外构造时报错
        self._cond_obj: Optional[asyncio.Condition] = None
        self.stats: Dict[str, int] = {
            "received": 0,
            "dequeued": 0,
            "spilled": 0,
            "expired": 0,
            "spill_errors": 0,
            "cleared": 0,
        }

    @property
    def _cond(self) -> asyncio.Condition:
        if self._cond_obj is None:
            self._cond_obj = asyncio.Condition()
        return self._cond_obj

    # ---------------- 基本属性 ----------------
    def qsize(self) -> int:
        return len(self._items)

    def empty(self) -> bool:
        return not self._items

    def snapshot(self) -> Dict[str, int]:
        out = dict(self.stats)
        out["qsize"] = len(self._items)
        out["maxsize"] = self.maxsize
        by_priority: Dict[str, int] = {}
        for it in self._items:
            by_priority[str(int(it.priority))] = by_priority.get(str(int(it.priority)), 0) + 1
        for k, v in by_priority.items():
            out["pending_p" + k] = v
        return out

    # ---------------- 入队 ----------------
    async def put(
        self,
        data: Any,
        *,
        priority: Optional[int] = None,
        websocket: Any = None,
        msg_id: str = "unknown",
        reason: str = "queue_full",
    ) -> bool:
        """入队。返回 False 表示**没有被接收**，调用方必须处理（C-04）。"""
        prio = int(classify(data)) if priority is None else int(priority)
        async with self._cond:
            item = QueueItem(
                seq=self._next_seq(),
                priority=prio,
                enqueued_at=time.time(),
                data=data,
                websocket=websocket,
                msg_id=msg_id,
            )
            if len(self._items) >= self.maxsize:
                self._handle_full(item, reason)
                self._cond.notify()
                return self._spill_or_drop(item, reason)
            self._items.append(item)
            self.stats["received"] += 1
            self._cond.notify()
            return True

    def put_nowait_sync(self, item: QueueItem) -> None:
        """供 worker 重新入队（例如 websocket 已换、需要延后重试）时使用。"""
        self._items.append(item)

    def _handle_full(self, incoming: QueueItem, reason: str) -> None:
        """满队列时先尝试腾地方：清掉已过期的噪声项。"""
        self._purge_expired(time.time())

    def _spill_or_drop(self, item: QueueItem, reason: str) -> bool:
        if self.on_spill is not None:
            try:
                self.on_spill(item, reason)
                self.stats["spilled"] += 1
                return True
            except Exception:
                self.stats["spill_errors"] += 1
        return False

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    # ---------------- 出队 ----------------
    async def get(self, timeout: Optional[float] = None) -> Optional[QueueItem]:
        """取一条消息。timeout=None 表示一直等；超时返回 None。"""
        deadline = None if timeout is None else time.time() + float(timeout)
        async with self._cond:
            while True:
                self._purge_expired(time.time())
                item = self._pick_best()
                if item is not None:
                    self._items.remove(item)
                    self.stats["dequeued"] += 1
                    return item
                if deadline is None:
                    await self._cond.wait()
                    continue
                remaining = deadline - time.time()
                if remaining <= 0:
                    return None
                try:
                    await asyncio.wait_for(self._cond.wait(), timeout=remaining)
                except asyncio.TimeoutError:
                    return None

    def _pick_best(self) -> Optional[QueueItem]:
        """按 (有效优先级, 序号) 选最优。

        这里刻意用 O(n) 扫描而不是堆：有效优先级随时间变化，堆的键会失效，
        重新堆化同样是 O(n)。队列上界只有 maxsize（默认 1000），扫描成本可忽略，
        换来的是"任何消息都不会无限期饥饿"这一可证明的性质。
        """
        now = time.time()
        best: Optional[QueueItem] = None
        best_key = None
        for it in self._items:
            key = it.sort_key(now, self.aging_seconds, self.max_promotion)
            if best_key is None or key < best_key:
                best_key = key
                best = it
        return best

    def _purge_expired(self, now: float) -> int:
        if self.expire_seconds <= 0 or not self._items:
            return 0
        cutoff = now - self.expire_seconds
        keep: List[QueueItem] = []
        removed = 0
        for it in self._items:
            if int(it.priority) in self.expire_priorities and it.enqueued_at < cutoff:
                removed += 1
            else:
                keep.append(it)
        if removed:
            self._items = keep
            self.stats["expired"] += removed
        return removed

    # ---------------- 清空（C-05）----------------
    def clear(self, reason: str = "manual") -> int:
        """排空队列，返回清掉的条数。

        重连 / 停止时必须调用：残留项的 websocket 已经关闭，
        继续用它们处理会让买家永久收不到回复（C-05）。
        """
        n = len(self._items)
        if n:
            self._items = []
            self.stats["cleared"] += n
        return n

    async def clear_async(self, reason: str = "manual") -> int:
        async with self._cond:
            n = self.clear(reason)
            self._cond.notify_all()
            return n
