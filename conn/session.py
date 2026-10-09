"""conn/session.py —— 单连接生命周期：连接 / 注册 / 心跳 / 重连 / 退避

替换 XianyuAutoAsync.py 里散落的 main() + message_stream_watchdog_loop +
heartbeat_loop + 一堆 \`self.xxx_task\` 裸引用。设计目标对应审计发现：

  C-02（P0）业务流看门狗每 30 分钟**无条件**主动重连；而"心跳无响应"这一真正危险的
      场景反而被 \`if heartbeat_age > stale: continue\` 排除在检测之外。
      → LivenessPolicy.evaluate() 把判据彻底反过来：**业务空闲不重连，心跳失联必须重连**。

  C-01（P0）人工 VNC 等待在 init() 里 while+sleep 最长 3600 秒，期间 WS 已建立但
      未 /reg、无心跳、不消费消息。
      → ManualVerificationGate 把等待放进独立任务，连接主循环照常走。

  C-06（P1）取消心跳后不清引用、两处无保护覆盖 self.heartbeat_task → 心跳任务重复/孤儿。
      → TaskRegistry 以**名字**管理任务，set/restart/cancel 都是幂等的。

  C-13（P2）_create_tracked_task 只 discard 不取异常，异常被静默吞掉。
      → TaskRegistry 给每个任务挂 done-callback，异常进 on_task_error 回调并计数。

  C-15（P2）_start_message_queue_workers 直接 self.message_workers = [] → 旧 worker 泄漏。
      → registry.replace_group() 先停旧的再起新的，不存在引用丢失路径。

  C-07（P1）_execute_cookie_refresh fire-and-forget，实例重启后旧实例继续跑。
      → cancel_all() 覆盖 registry 里的**全部**任务，不依赖手写字段清单。

  F-1（P0）同一账号额外建 WebSocket（send_msg_once / send_delivery_steps_once /
      fetch_conversation_last_message），平台回 RGV587_ERROR::被挤爆啦。
      → ConnectionGuard：出站必须拿当前连接；拿不到就抛，绝不悄悄新建。
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Awaitable, Callable, Dict, List, Optional

__all__ = [
    "LandingWaiter",
    "ConnectionState",
    "LivenessVerdict",
    "LivenessPolicy",
    "TaskRegistry",
    "ConnectionGuard",
    "NoActiveConnection",
    "ManualVerificationGate",
    "SessionMetrics",
]


# --------------------------------------------------------------------------- #
class ConnectionState(Enum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"
    FAILED = "failed"


class LivenessVerdict(Enum):
    """看门狗结论。只有 RECONNECT / HEARTBEAT_STALE 会导致主动重连。"""

    HEALTHY = "healthy"                 # 心跳正常，业务空闲 —— 什么都不做
    IN_GRACE = "in_grace"               # 刚连上，还在宽限期
    NOT_CONNECTED = "not_connected"     # 没连上，交给主循环处理
    HEARTBEAT_STALE = "heartbeat_stale" # ★ 心跳真实失联 —— 必须重连（旧代码跳过了这里）
    RECONNECT = "reconnect"             # 显式要求重连


# --------------------------------------------------------------------------- #
@dataclass
class LivenessPolicy:
    """决定"是否需要主动重连"。

    ★ 这是 C-02 的修复点。旧逻辑：
        if heartbeat_age > heartbeat_stale_timeout: continue      # 心跳失联 -> 跳过检测
        if business_idle < 1800: continue
        reconnect("业务消息流长时间只有心跳，疑似假在线")            # 业务空闲 -> 掐连接
      两条都反了。新逻辑：
        业务空闲           -> HEALTHY（账号冷清是正常的，不是故障）
        心跳应答缺失       -> HEARTBEAT_STALE（这才是真正的假在线）
    """

    heartbeat_interval: float = 15.0
    heartbeat_timeout: float = 5.0
    grace_period: float = 60.0

    @property
    def heartbeat_stale_timeout(self) -> float:
        return max(self.heartbeat_timeout * 2.0, self.heartbeat_interval * 3.0)

    def evaluate(
        self,
        *,
        now: float,
        connected_at: Optional[float],
        last_heartbeat_response: Optional[float],
        explicit_reconnect: bool = False,
    ) -> LivenessVerdict:
        if explicit_reconnect:
            return LivenessVerdict.RECONNECT
        if not connected_at:
            return LivenessVerdict.NOT_CONNECTED
        connected_for = now - connected_at
        if connected_for < self.grace_period:
            return LivenessVerdict.IN_GRACE

        stale_after = self.heartbeat_stale_timeout
        if last_heartbeat_response is None:
            # 连上这么久了从没收到过心跳应答 -> 假在线
            if connected_for > stale_after:
                return LivenessVerdict.HEARTBEAT_STALE
            return LivenessVerdict.IN_GRACE
        if (now - last_heartbeat_response) > stale_after:
            return LivenessVerdict.HEARTBEAT_STALE

        # 心跳健康 —— 业务空闲不算故障，不动它。
        return LivenessVerdict.HEALTHY

    def should_reconnect(self, verdict: LivenessVerdict) -> bool:
        return verdict in (LivenessVerdict.RECONNECT, LivenessVerdict.HEARTBEAT_STALE)


# --------------------------------------------------------------------------- #
class KeepaliveAction(Enum):
    """一次轻量会话保活之后的处置结论。"""

    IDLE = "idle"                      # 一切正常，按常规间隔继续
    RETRY = "retry"                    # 保活失败但不必重型恢复，稍后重试保活
    HEAVY_RECOVERY = "heavy_recovery"  # 需要走 refresh_token()


# 保活返回这些状态 = 会话级失效，直接重型恢复（原有行为）
KEEPALIVE_RECOVERY_STATUSES = frozenset({"auth_failed"})
# 连续这么多次「非会话级」保活失败后，也升级为重型恢复（有界，避免风暴）
KEEPALIVE_API_FAILURE_RECOVERY_THRESHOLD = 3
# 令牌超过这个年龄且手上没有令牌 -> 认为必须去取（mtop token 有效期约 60 分钟）
DEFAULT_TOKEN_MAX_AGE_SECONDS = 3600.0


def decide_keepalive_action(
    *,
    keepalive_ok: bool,
    keepalive_status: Optional[str],
    has_token: bool,
    token_age_seconds: Optional[float],
    token_max_age_seconds: float = DEFAULT_TOKEN_MAX_AGE_SECONDS,
    consecutive_api_failures: int = 0,
    manual_takeover: bool = False,
) -> KeepaliveAction:
    """保活之后该怎么走。

    ★ B-5 修复点。**旧逻辑**（`XianyuAutoAsync.token_refresh_loop`）是：

        keepalive_ok = await self.keep_session_alive()
        if keepalive_ok:
            await sleep(60); continue          # 保活成功 -> 本轮结束
        if keepalive_status == "auth_failed":  # 只有这一条能走到 refresh_token()
            new_token = await self.refresh_token()

    后果：**一旦保活开始成功，`refresh_token()` 就再也不会被调用 —— 哪怕手上根本没有
    可用令牌**。2026-09-17 实测代价：账号在「连接正常、心跳正常、保活 success」的状态下
    4.4 小时没有业务令牌（`has_current_token=false`、`token_cached=false`），
    用户侧表现为"账号不工作"，而且全程没有任何告警。

    新规则（**保活成功 ≠ 有令牌**）：

      1. 保活成功 + 有令牌                    -> IDLE
      2. 保活成功 + 无令牌 + 令牌超龄/未知      -> HEAVY_RECOVERY   ← 本修复的核心
      3. 保活成功 + 无令牌 + 令牌还新鲜         -> IDLE（刚取过，别重复打接口）
      4. 保活失败 + status 属会话级失效        -> HEAVY_RECOVERY（原有行为）
      5. 保活失败 + 连续失败达阈值             -> HEAVY_RECOVERY（新增；由调用方的
         `_compute_token_retry_wait_seconds` 指数退避兜住频率，不会形成风暴）
      6. 其它保活失败                         -> RETRY
    """
    if keepalive_ok:
        # ★ 2026-10-09（用户拍板）：**人在 VNC 前（人工介入）+ 手上没令牌 ⇒ 主动去取一次**。
        #   背景：2026-10-08 把「保活成功就取令牌」去掉之后，续签只在**失败事件**时发生；
        #   实测 10-09：17:11 那次延后之后整整 3 小时没有任何续签尝试 ⇒
        #   用户实拍「token 按需获取的 VNC 例外似乎没有生效」——因为那道门根本轮不到执行。
        #   人在场时「反复撞风控」的顾虑不成立（人能把滑块过掉，且这正是拿到新 token 的途径），
        #   故此时允许主动触发一次续签，让滑块当场弹给人工。
        #   节流：本函数由保活节奏（effective_keepalive_interval，600s 量级）驱动，
        #   下游 _compute_token_retry_wait_seconds 还有指数退避 ⇒ 不会形成弹窗风暴。
        if manual_takeover and not has_token:
            return KeepaliveAction.HEAVY_RECOVERY
        # ★ 2026-10-08（用户拍板，废弃定时取 token）：**保活成功就不再为令牌打接口**。
        #   依据（已线上验证）：token 的唯一用途是建立 WebSocket 时 /reg 请求头里的鉴权
        #   字段（XianyuAutoAsync.py:14138-14151）；连接建好后收发消息、订单、发货都不依赖它。
        #   实测 2026-10-08 02:08：token 过期 5.8 小时内 ws=True / session=True，
        #   收消息 526、订单 115、发货 37，而**滑块流程 0 次** —— 完全正常。
        #   旧规则「保活成功 + 无令牌 + 超龄 ⇒ HEAVY_RECOVERY」正是**定时打 token 接口**的
        #   源头，会持续惊动平台风控（RGV587_ERROR::SM::哎哟喂,被挤爆啦），属于净负面。
        #   需要令牌时改由建连/重连路径 _ensure_token_before_connect 按需获取（不走本函数）。
        #   注：本函数保留 has_token/token_age_seconds 形参与「刚取过不重复打」的语义，
        #       以便将来若需恢复该策略时只改这里一处。
        return KeepaliveAction.IDLE

    if keepalive_status in KEEPALIVE_RECOVERY_STATUSES:
        return KeepaliveAction.HEAVY_RECOVERY
    if consecutive_api_failures >= KEEPALIVE_API_FAILURE_RECOVERY_THRESHOLD:
        return KeepaliveAction.HEAVY_RECOVERY
    return KeepaliveAction.RETRY


# --------------------------------------------------------------------------- #
TaskErrorHook = Callable[[str, BaseException], None]


class TaskRegistry:
    """按名字管理后台任务 —— 幂等启停，异常不丢（C-06 / C-13 / C-15）。"""

    def __init__(self, *, on_error: Optional[TaskErrorHook] = None, logger: Any = None) -> None:
        self._tasks: Dict[str, asyncio.Task] = {}
        self._on_error = on_error
        self._logger = logger
        self.error_count = 0
        self.started_count = 0
        self.cancelled_count = 0

    # ---------------- 查询 ----------------
    def names(self) -> List[str]:
        return sorted(self._tasks)

    def get(self, name: str) -> Optional[asyncio.Task]:
        return self._tasks.get(name)

    def is_running(self, name: str) -> bool:
        t = self._tasks.get(name)
        return t is not None and not t.done()

    def running_names(self) -> List[str]:
        return sorted(n for n, t in self._tasks.items() if not t.done())

    # ---------------- 启动 ----------------
    def ensure(self, name: str, factory: Callable[[], Awaitable[Any]], *, restart: bool = False) -> asyncio.Task:
        """幂等地保证名为 name 的任务在跑。

        restart=True 时先取消旧任务再起新的（心跳这类依赖具体 WebSocket 的任务用）。
        """
        existing = self._tasks.get(name)
        if existing is not None and not existing.done():
            if not restart:
                return existing
            existing.cancel()
        task = asyncio.create_task(factory(), name=name)
        self._tasks[name] = task
        self.started_count += 1
        task.add_done_callback(lambda t, _n=name: self._on_done(_n, t))
        return task

    def replace_group(self, prefix: str, factories: List[Callable[[], Awaitable[Any]]]) -> List[asyncio.Task]:
        """整组替换（如消息 worker）：先取消同前缀的旧任务，再起新的。

        避免旧实现里 \`self.message_workers = []\` 那样丢掉引用后旧 worker 变孤儿（C-15）。
        """
        self.cancel_prefix_sync(prefix)
        out = []
        for i, factory in enumerate(factories):
            out.append(self.ensure("%s%d" % (prefix, i), factory, restart=True))
        return out

    # ---------------- 结束回调 ----------------
    def _on_done(self, name: str, task: asyncio.Task) -> None:
        if task.cancelled():
            return
        exc = task.exception()
        if exc is None:
            return
        self.error_count += 1
        if self._on_error is not None:
            try:
                self._on_error(name, exc)
            except Exception:
                pass
        elif self._logger is not None:
            try:
                self._logger.error("后台任务 %s 异常退出: %r" % (name, exc))
            except Exception:
                pass

    # ---------------- 取消 ----------------
    def cancel(self, name: str) -> bool:
        t = self._tasks.get(name)
        if t is None:
            return False
        if not t.done():
            t.cancel()
            self.cancelled_count += 1
        self._tasks.pop(name, None)
        return True

    def cancel_prefix_sync(self, prefix: str) -> int:
        n = 0
        for name in [n for n in self._tasks if n.startswith(prefix)]:
            if self.cancel(name):
                n += 1
        return n

    async def cancel_all(self, *, timeout: float = 10.0) -> int:
        """取消全部任务并等它们真正结束。覆盖所有任务，不依赖手写字段清单（C-07）。"""
        names = list(self._tasks)
        tasks = [t for t in self._tasks.values() if not t.done()]
        for t in tasks:
            t.cancel()
        self._tasks.clear()
        self.cancelled_count += len(tasks)
        if tasks:
            try:
                await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=timeout)
            except asyncio.TimeoutError:
                if self._logger is not None:
                    try:
                        self._logger.warning("cancel_all 等待超时，仍有任务未结束: %s" % names)
                    except Exception:
                        pass
        return len(tasks)


# --------------------------------------------------------------------------- #
class NoActiveConnection(RuntimeError):
    """出站时没有可用连接。

    刻意设计成抛异常而不是"悄悄新建一条" —— 新建连接正是 F-1 的根因
    （平台回 RGV587_ERROR::被挤爆啦）。
    """


class ConnectionGuard:
    """单连接原则（F-1 红线）：所有出站只能走当前这一条 WebSocket。"""

    def __init__(self) -> None:
        self._ws: Any = None
        self.rejected_count = 0
        self.bound_count = 0

    def bind(self, ws: Any) -> None:
        self._ws = ws
        self.bound_count += 1

    def unbind(self, ws: Any = None) -> None:
        if ws is None or self._ws is ws:
            self._ws = None

    @property
    def bound(self) -> bool:
        return self._ws is not None

    def current(self) -> Any:
        return self._ws

    def require(self) -> Any:
        ws = self._ws
        if ws is None:
            self.rejected_count += 1
            raise NoActiveConnection(
                "当前没有可用的 WebSocket 连接；禁止为同一账号新建连接（单连接原则）"
            )
        return ws

    def is_current(self, ws: Any) -> bool:
        return ws is not None and ws is self._ws


# --------------------------------------------------------------------------- #
class ManualVerificationGate:
    """人工 VNC 验证等待 —— 独立任务，不阻塞连接主循环（C-01）。

    旧实现把等待写在 init() 的同步路径里（while + await sleep，最长 3600 秒），
    期间 WebSocket 虽然建立成功，却没有 /reg、没有心跳、不消费消息 —— 账号实际离线。

    新实现只维护闸门状态，**不持有任何 asyncio 原语**：
      open() / satisfy() / cancel() / remaining() / is_open 都是纯同步方法，
      可以从任意上下文（包括线程、同步回调）安全调用；
      wait() 用轮询实现，不绑定具体事件循环。
    这样既避免了 `asyncio.Event()` 在 loop 之外构造就抛
    RuntimeError("There is no current event loop") 的问题，也让调用方不必关心
    自己处在哪个 loop 里。
    """

    def __init__(
        self,
        *,
        default_timeout: float = 3600.0,
        poll_interval: float = 0.5,
        logger: Any = None,
    ) -> None:
        self.default_timeout = float(default_timeout)
        self.poll_interval = max(0.01, float(poll_interval))
        self._open = False
        self._opened_at: Optional[float] = None
        self._deadline: Optional[float] = None
        self._reason = ""
        self._logger = logger
        self.opened_count = 0
        self.timed_out_count = 0
        self.satisfied_count = 0

    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def reason(self) -> str:
        return self._reason

    def remaining(self, now: Optional[float] = None) -> float:
        if not self._open or self._deadline is None:
            return 0.0
        return max(0.0, self._deadline - (now if now is not None else time.time()))

    def open(self, reason: str = "manual_required", timeout: Optional[float] = None) -> None:
        """打开闸门。**纯同步、立即返回**，绝不阻塞连接主循环。"""
        self._open = True
        self._opened_at = time.time()
        self._deadline = self._opened_at + float(timeout if timeout is not None else self.default_timeout)
        self._reason = reason
        self.opened_count += 1

    def satisfy(self, reason: str = "vnc_connected") -> bool:
        """人工已完成（例如检测到 VNC 接入）。"""
        if not self._open:
            return False
        self._open = False
        self._deadline = None
        self._reason = reason
        self.satisfied_count += 1
        return True

    def cancel(self, reason: str = "cancelled") -> bool:
        return self.satisfy(reason)

    async def wait(self) -> bool:
        """供**独立任务**等待闸门关闭。True=人工满足，False=超时。"""
        if not self._open:
            return True
        while self._open:
            left = self.remaining()
            if left <= 0:
                self._open = False
                self._deadline = None
                self.timed_out_count += 1
                return False
            await asyncio.sleep(min(self.poll_interval, max(0.01, left)))
        return True


# --------------------------------------------------------------------------- #
@dataclass
class SessionMetrics:
    """连接层计数 —— 用来验证"连续 24h 无自掐重连"这条验收门。"""

    connects: int = 0
    disconnects: int = 0
    reconnects_self_inflicted: int = 0     # 由本进程主动断开引起的重连（旧代码 28 次/天）
    reconnects_heartbeat_stale: int = 0    # 心跳失联引起的重连（这是正常的）
    reconnects_external: int = 0           # 平台/网络断开
    watchdog_ticks: int = 0
    watchdog_idle_skips: int = 0           # 因"业务空闲但心跳正常"而未动作的次数
    guard_rejections: int = 0              # 单连接原则拒绝次数
    manual_gate_opens: int = 0
    manual_gate_timeouts: int = 0
    started_at: float = field(default_factory=time.time)
    reason_counts: Dict[str, int] = field(default_factory=dict)

    def note_reconnect(self, reason: str, *, self_inflicted: bool = False, heartbeat_stale: bool = False) -> None:
        if self_inflicted:
            self.reconnects_self_inflicted += 1
        elif heartbeat_stale:
            self.reconnects_heartbeat_stale += 1
        else:
            self.reconnects_external += 1
        self.reason_counts[reason] = self.reason_counts.get(reason, 0) + 1

    def snapshot(self) -> Dict[str, Any]:
        return {
            "connects": self.connects,
            "disconnects": self.disconnects,
            "reconnects_self_inflicted": self.reconnects_self_inflicted,
            "reconnects_heartbeat_stale": self.reconnects_heartbeat_stale,
            "reconnects_external": self.reconnects_external,
            "watchdog_ticks": self.watchdog_ticks,
            "watchdog_idle_skips": self.watchdog_idle_skips,
            "guard_rejections": self.guard_rejections,
            "manual_gate_opens": self.manual_gate_opens,
            "manual_gate_timeouts": self.manual_gate_timeouts,
            "uptime_seconds": round(time.time() - self.started_at, 1),
            "reason_counts": dict(self.reason_counts),
        }

    def assert_no_self_inflicted_reconnect(self) -> None:
        """验收门断言：不允许出现自掐重连。"""
        if self.reconnects_self_inflicted:
            raise AssertionError(
                "出现 %d 次自掐重连（应为 0）：%r"
                % (self.reconnects_self_inflicted, self.reason_counts)
            )


# --------------------------------------------------------------------------- #
# 看门狗循环本体 —— 放在 conn/ 里，脱离 XianyuLive 也能测
# --------------------------------------------------------------------------- #
@dataclass
class LivenessProbe:
    """一次探针采样的结果。由调用方（XianyuLive）负责填充。"""

    connected_at: Optional[float] = None
    last_heartbeat_response: Optional[float] = None
    is_connected: bool = True


ProbeFn = Callable[[], LivenessProbe]
ReconnectFn = Callable[[str], Awaitable[Any]]
StopFn = Callable[[], bool]
IdleFn = Callable[[], None]


async def liveness_watchdog_loop(
    *,
    policy: LivenessPolicy,
    metrics: SessionMetrics,
    probe: ProbeFn,
    on_reconnect: ReconnectFn,
    check_interval: float = 30.0,
    should_stop: Optional[StopFn] = None,
    on_idle: Optional[IdleFn] = None,
    on_heartbeat_stale: Optional[IdleFn] = None,
    sleep: Optional[Callable[[float], Awaitable[Any]]] = None,
    logger: Any = None,
) -> None:
    """连接存活看门狗。

    这是 C-02 修复的**执行体**：判据全部交给 LivenessPolicy，
    本函数只负责"按节拍采样 → 问策略 → 该动手才动手"。

    与旧实现（XianyuAutoAsync.py 原 1529-1598）的关键差别：
      * 业务空闲**不会**触发重连 —— 冷清账号不会被自掐
      * 心跳应答缺失**一定会**触发重连 —— 被顶号 / TCP 半死能被发现
      * 每次判定都写进 SessionMetrics，可事后核对"自掐重连 = 0"

    依赖注入（probe / on_reconnect / sleep / should_stop）让本函数无需
    XianyuLive、无需真实网络即可完整测试。
    """
    _sleep = sleep or asyncio.sleep
    while True:
        if should_stop is not None and should_stop():
            break
        await _sleep(check_interval)
        if should_stop is not None and should_stop():
            break

        try:
            snapshot = probe()
        except Exception as exc:  # 探针异常不应打断看门狗
            if logger is not None:
                try:
                    logger.error("看门狗探针异常: %r" % (exc,))
                except Exception:
                    pass
            continue

        if snapshot is None or not snapshot.is_connected:
            continue

        now = time.time()
        verdict = policy.evaluate(
            now=now,
            connected_at=snapshot.connected_at,
            last_heartbeat_response=snapshot.last_heartbeat_response,
        )
        metrics.watchdog_ticks += 1

        if not policy.should_reconnect(verdict):
            if verdict is LivenessVerdict.HEALTHY:
                metrics.watchdog_idle_skips += 1
                if on_idle is not None:
                    try:
                        on_idle()
                    except Exception:
                        pass
            continue

        if verdict is LivenessVerdict.HEARTBEAT_STALE:
            age = now - (snapshot.last_heartbeat_response or 0.0)
            reason = "心跳失联%.0f秒，连接已不可用" % age
            if on_heartbeat_stale is not None:
                try:
                    on_heartbeat_stale()
                except Exception:
                    pass
        else:
            reason = "看门狗要求重连"

        metrics.note_reconnect(reason, heartbeat_stale=(verdict is LivenessVerdict.HEARTBEAT_STALE))
        if logger is not None:
            try:
                logger.warning("看门狗判定需要重连: %s" % reason)
            except Exception:
                pass
        try:
            await on_reconnect(reason)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if logger is not None:
                try:
                    logger.error("看门狗重连失败: %r" % (exc,))
                except Exception:
                    pass


# --------------------------------------------------------------------------- #
# 落地校验（F-2）—— 由主循环喂帧，而不是旁路 recv()
# --------------------------------------------------------------------------- #
class LandingWaiter:
    """发送后确认「消息真正落进会话」。

    ★ 为什么不能像旧实现那样直接 \`await websocket.recv()\`：
      主连接的 \`async for message in websocket\` 循环正在消费**全部**入站帧。
      任何旁路 recv() 都会把帧从主循环手里偷走 —— 心跳、订单同步包、买家消息
      会随机丢失。这正是旧代码只在"额外建连"的 send_delivery_steps_once 里
      做落地校验、而主力自动发货路径**完全没有**落地校验的原因。

    ★ 正确做法：主循环每收到一帧就调用一次 feed()，由它去匹配等待中的探针。
      发送方只管 send + wait，不碰 socket。

    匹配规则与旧实现保持一致：报文中出现被发送内容的前 N 个字符即视为已落会话
    （平台回执里会带会话最新消息内容）。
    """

    def __init__(self, *, probe_chars: int = 24, max_pending: int = 64, logger: Any = None) -> None:
        self.probe_chars = max(4, int(probe_chars))
        self.max_pending = max(1, int(max_pending))
        self._logger = logger
        self._waiters: Dict[str, Dict[str, Any]] = {}
        self._seq = 0
        self.created_count = 0
        self.confirmed_count = 0
        self.timeout_count = 0
        self.dropped_count = 0

    # ---------------- 发送方 ----------------
    def create(self, probe_text: str) -> Dict[str, Any]:
        """登记一次等待。返回 {token, future, probe}。

        probe_text: 刚发送的文本内容（内部截取前 probe_chars 个字符做匹配）
        """
        self._seq += 1
        token = "land-%d-%d" % (int(time.time() * 1000), self._seq)
        probe = str(probe_text or "").strip()[: self.probe_chars]
        loop = asyncio.get_event_loop()
        future: asyncio.Future = loop.create_future()
        if len(self._waiters) >= self.max_pending:
            # 兜底：丢掉最老的一个，避免无界增长
            oldest = next(iter(self._waiters))
            self._fail(oldest, "overflow")
            self.dropped_count += 1
        self._waiters[token] = {"probe": probe, "future": future, "created_at": time.time()}
        self.created_count += 1
        return {"token": token, "future": future, "probe": probe}

    async def wait(self, handle: Dict[str, Any], timeout: float) -> bool:
        """等落地回执。超时返回 False（**不是**异常）。"""
        token = handle.get("token")
        future = handle.get("future")
        if future is None:
            return False
        if future.done():
            return bool(future.result())
        try:
            return bool(await asyncio.wait_for(future, timeout=max(0.1, float(timeout))))
        except asyncio.TimeoutError:
            self._waiters.pop(token, None)
            self.timeout_count += 1
            return False
        except Exception:
            self._waiters.pop(token, None)
            self.timeout_count += 1
            return False

    def forget(self, handle: Dict[str, Any]) -> None:
        token = (handle or {}).get("token")
        if token:
            self._waiters.pop(token, None)

    # ---------------- 主循环 ----------------
    def feed(self, frame_text: str) -> List[str]:
        """主循环每收到一帧调一次。返回本次被确认的 token 列表。"""
        if not self._waiters or not frame_text:
            return []
        confirmed: List[str] = []
        for token, entry in list(self._waiters.items()):
            probe = entry.get("probe") or ""
            if not probe:
                continue
            if probe in frame_text:
                future = entry.get("future")
                if future is not None and not future.done():
                    future.set_result(True)
                self._waiters.pop(token, None)
                self.confirmed_count += 1
                confirmed.append(token)
        return confirmed

    def pending(self) -> int:
        return len(self._waiters)

    def fail_all(self, reason: str = "reset") -> int:
        n = 0
        for token in list(self._waiters):
            self._fail(token, reason)
            n += 1
        return n

    def _fail(self, token: str, reason: str) -> None:
        entry = self._waiters.pop(token, None)
        if not entry:
            return
        future = entry.get("future")
        if future is not None and not future.done():
            future.set_result(False)
