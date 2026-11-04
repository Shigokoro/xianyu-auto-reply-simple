"""假 goofish WebSocket 服务端 —— 连接层端到端验证用。

为什么需要它
------------
测试容器刻意不带任何真实闲鱼账号 cookie，因此 main() / init() / heartbeat_loop /
看门狗这条链路平时根本跑不起来，改了也无法验证。本模块提供一个**可控**的服务端，
让真实的客户端代码连上来跑。

已探明的协议最小集（全部来自 XianyuAutoAsync.py 实测）
----------------------------------------------------
客户端连上后依次发：
  1. {"lwp": "/reg", "headers": {...}}              —— init() 不等响应
  2. {"lwp": "/r/SyncStatus/ackDiff", ...}          —— 同样不等响应
  3. 心跳 {"lwp": "/!", "headers": {"mid": MID}}
     服务端必须回 {"code": 200, "headers": {"mid": MID}}，
     且**不能**带 body.syncPushPackage（那会被 is_sync_package 判成业务包）。
     否则 handle_heartbeat_response 返回 False，last_heartbeat_response 不更新，
     看门狗会把连接判成假在线。

业务消息（可选下发）：
  {"headers": {"mid": ...}, "body": {"syncPushPackage": {"data": [{"data": base64(JSON)}]}}}

模式
----
  responsive : 正常回应心跳（默认）
  silent     : 保留 TCP 但**不回**心跳应答 —— 用来触发 C-02 的"心跳失联"分支
               （旧代码在这个场景反而 continue 跳过检测）
  drop       : 收到下一条消息就断开连接

统计（用于断言）
----------------
  connections      累计接受连接数
  max_concurrent   同时存在的最大连接数 —— 单连接原则（F-1）的守门指标
  lwp_seen         收到的 lwp 指令序列
  heartbeats_answered / heartbeats_ignored
"""
from __future__ import annotations

import asyncio
import base64
import json
import socket
import time
from typing import Any, Dict, List, Optional


def free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])
    finally:
        s.close()


def make_sync_package(inner: Dict[str, Any], mid: str = "SRV-1") -> str:
    raw = base64.b64encode(json.dumps(inner, ensure_ascii=False).encode("utf-8")).decode("ascii")
    payload = {"headers": {"mid": mid}, "body": {"syncPushPackage": {"data": [{"data": raw}]}}}
    return json.dumps(payload)


class FakeGoofishServer:
    """可控的假 goofish WebSocket 服务端。"""

    def __init__(self, host: str = "127.0.0.1", port: Optional[int] = None) -> None:
        self.host = host
        self.port = int(port or free_port())
        self.mode = "responsive"
        self._server = None
        self._clients: List[Any] = []
        self._stopping = False

        # 统计
        self.connections = 0
        self.max_concurrent = 0
        self.lwp_seen: List[str] = []
        self.raw_seen: List[str] = []
        self.heartbeats_answered = 0
        self.heartbeats_ignored = 0
        self.events: List[Dict[str, Any]] = []
        # ★ 2026-11-05：`/reg` 应答（真实服务端会回 {code, headers.mid}）。
        #   reg_code 可改成非 200 以覆盖「注册被拒」的分支。
        self.reg_code = 200
        self.reg_acks_sent = 0
        self.reg_acks_enabled = True
        self.default_heartbeat_mid: Optional[str] = None

    # ---------------- 生命周期 ----------------
    @property
    def url(self) -> str:
        return "ws://%s:%d" % (self.host, self.port)

    async def start(self) -> "FakeGoofishServer":
        import websockets

        self._server = await websockets.serve(self._handler, self.host, self.port)
        self._note("server_started", url=self.url)
        return self

    async def stop(self) -> None:
        self._stopping = True
        for ws in list(self._clients):
            try:
                await ws.close()
            except Exception:
                pass
        self._clients.clear()
        if self._server is not None:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass
            self._server = None
        self._note("server_stopped")

    def set_mode(self, mode: str) -> None:
        if mode not in ("responsive", "silent", "drop"):
            raise ValueError("unknown mode: %s" % mode)
        self.mode = mode
        self._note("mode_changed", mode=mode)

    # ---------------- 统计辅助 ----------------
    def _note(self, event: str, **extra: Any) -> None:
        row = {"t": time.time(), "event": event}
        row.update(extra)
        self.events.append(row)

    def count_lwp(self, lwp: str) -> int:
        return sum(1 for x in self.lwp_seen if x == lwp)

    # ---------------- 处理 ----------------
    async def _handler(self, websocket, *args) -> None:
        self._clients.append(websocket)
        self.connections += 1
        self.max_concurrent = max(self.max_concurrent, len(self._clients))
        self._note("client_connected", n=self.connections)
        try:
            async for raw in websocket:
                try:
                    msg = json.loads(raw)
                except Exception:
                    self._note("bad_frame", raw=str(raw)[:120])
                    continue
                self.raw_seen.append(raw if isinstance(raw, str) else str(raw))
                lwp = str((msg or {}).get("lwp") or "")
                self.lwp_seen.append(lwp)

                if self.mode == "drop":
                    self._note("dropping_on_message", lwp=lwp)
                    try:
                        await websocket.close()
                    except Exception:
                        pass
                    return

                if lwp == "/!":
                    mid = str(((msg.get("headers") or {}).get("mid")) or "")
                    self.default_heartbeat_mid = mid or self.default_heartbeat_mid
                    if self.mode == "responsive":
                        await websocket.send(json.dumps({"code": 200, "headers": {"mid": mid}}))
                        self.heartbeats_answered += 1
                        self._note("heartbeat_answered", mid=mid)
                    else:
                        self.heartbeats_ignored += 1
                        self._note("heartbeat_ignored", mid=mid)
                elif lwp == "/reg":
                    # 真实服务端会对 /reg 回一帧 {code, headers.mid}；这里照做，
                    # 让「注册应答被读出来」这件事在端到端测试里真的可观察。
                    mid = str(((msg.get("headers") or {}).get("mid")) or "")
                    self._note("reg_seen", mid=mid)
                    if self.reg_acks_enabled and self.mode != "silent":
                        await websocket.send(
                            json.dumps({"code": self.reg_code, "headers": {"mid": mid}})
                        )
                        self.reg_acks_sent += 1
                        self._note("reg_acked", mid=mid, code=self.reg_code)
                else:
                    self._note("frame", lwp=lwp)
        except Exception as exc:
            self._note("handler_error", error=repr(exc))
        finally:
            try:
                self._clients.remove(websocket)
            except ValueError:
                pass
            self._note("client_disconnected", remaining=len(self._clients))

    # ---------------- 主动下发 ----------------
    async def push_raw(self, payload) -> bool:
        """下发任意一帧（用于构造会话报文等非同步包场景）。"""
        text = json.dumps(payload, ensure_ascii=False)
        sent = False
        for ws in list(self._clients):
            try:
                await ws.send(text)
                sent = True
                self._note("pushed_raw")
            except Exception:
                pass
        return sent

    async def push_sync_package(self, inner: Dict[str, Any], mid: str = "SRV-PUSH") -> bool:
        sent = False
        for ws in list(self._clients):
            try:
                await ws.send(make_sync_package(inner, mid=mid))
                sent = True
                self._note("pushed_sync_package", mid=mid)
            except Exception:
                pass
        return sent
