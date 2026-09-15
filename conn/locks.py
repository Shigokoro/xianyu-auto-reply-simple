"""跨事件循环安全的异步互斥锁（★ F10）。

为什么需要它
------------
本进程里同时存在**两个事件循环**：
  * WS 客户端跑在主循环；
  * uvicorn（Web API）由 Start.py 在后台线程里启动，有自己的循环。

\`asyncio.Lock\` 会绑定到首次 await 时的那个循环，跨循环使用会抛
"got Future attached to a different loop"。旧代码的处理方式是：

    lock_loop = getattr(order_detail_lock, '_loop', None)
    if lock_loop is not None and lock_loop is not current_loop:
        order_detail_lock = asyncio.Lock()          # 直接换一把新锁
        self._order_detail_locks[order_id] = order_detail_lock

**换锁等于没有互斥**：WS 线程持有锁 A 抓详情的同一时刻，
API 线程拿着新建的锁 B 也在抓同一订单 ——
两个无头浏览器 + 两个 read-modify-write 周期。

实现
----
底层用 \`threading.Lock\`（天然跨线程、跨循环），但**不阻塞事件循环**：
拿不到就 \`await asyncio.sleep\` 轮询。

为什么不用 \`asyncio.to_thread(lock.acquire)\`：
那会占用线程池的一个工作线程，而持锁期间本来就在等无头浏览器
（本身也是 \`to_thread\` 出去的），容易把线程池耗尽。
轮询的代价是几十毫秒的延迟，相对于"抓一次订单详情"（数秒）可以忽略。
"""
import asyncio
import threading
from typing import Any, Optional

__all__ = ["CrossLoopLock"]


class CrossLoopLock:
    """跨事件循环安全的异步互斥锁（可重入性：否，与 asyncio.Lock 一致）。"""

    __slots__ = ("_lock", "_poll_interval", "acquire_count", "contend_count")

    def __init__(self, poll_interval: float = 0.05) -> None:
        self._lock = threading.Lock()
        self._poll_interval = max(0.005, float(poll_interval))
        self.acquire_count = 0
        self.contend_count = 0

    # ---------------- 观察 ----------------
    def locked(self) -> bool:
        """当前是否被持有 —— 清理逻辑必须用它避免删掉正在用的锁（★ F10 第二处）。"""
        return self._lock.locked()

    # ---------------- 异步上下文管理器 ----------------
    async def __aenter__(self) -> "CrossLoopLock":
        if not self._lock.acquire(blocking=False):
            self.contend_count += 1
            while not self._lock.acquire(blocking=False):
                await asyncio.sleep(self._poll_interval)
        self.acquire_count += 1
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        try:
            self._lock.release()
        except RuntimeError:
            # 未被持有（理论上不该发生）—— 不掩盖原始异常
            pass
        return False

    # ---------------- 同步用法（给非 async 场景/测试） ----------------
    def acquire_sync(self, timeout: Optional[float] = None) -> bool:
        return self._lock.acquire(timeout=timeout) if timeout is not None else self._lock.acquire(blocking=False)

    def release_sync(self) -> None:
        try:
            self._lock.release()
        except RuntimeError:
            pass
