"""services/delivery_preflight.py —— 手动发货的前置判定（方案 C3 第一刀）。

为什么先切这一块：POST /api/orders/{order_id}/deliver 是 reply_server 里最大的路由
（627 行），而它的**前 100 行全是"这单能不能发"的判定** —— 每条判定都直接返回给前端
一个响应体，却埋在 async 路由 + 数据库 + 实例调用之间，无法单独测试。
而这一带恰恰是历史上出错最多的地方（黑名单误拦、已发货订单又去调平台确认发货、
数量解析异常、订单归属判断）。

★ 这里全部是**纯函数**：不碰数据库、不碰网络、不写日志、不改状态。
  调用方（路由）保持原有的**执行顺序与文案**，IO 仍旧发生在原来的位置 ——
  所以本模块的抽取对行为是零影响，只是让每个分支第一次变得可单测。
"""
from typing import Any, Callable, Dict, Optional, Tuple

# 与路由里逐字面一致的拒绝文案（测试据此钉死，改动必须是有意的）
MSG_ORDER_MISSING = "订单不存在"
MSG_ORDER_NO_COOKIE = "订单缺少账号信息"
MSG_ORDER_FORBIDDEN = "无权操作此订单"
MSG_ORDER_NO_ITEM = "订单缺少商品信息"
MSG_ORDER_NO_BUYER = "订单缺少买家信息，无法发送消息"
MSG_ACCOUNT_NOT_RUNNING = "账号 {cookie_id} 未运行，请先启动账号"

# 平台侧已是这些状态时，手动发货只补发卡券、不再调用"确认发货"
ALREADY_SHIPPED_STATUSES = frozenset({"shipped", "completed"})


def _reject(message: str) -> Dict[str, Any]:
    return {"success": False, "delivered": False, "message": message}


def order_basic_guard(order: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """订单存在性 + 账号字段。返回 None 表示放行。"""
    if not order:
        return _reject(MSG_ORDER_MISSING)
    if not order.get("cookie_id"):
        return _reject(MSG_ORDER_NO_COOKIE)
    return None


def cookie_owner_guard(cookie_info: Optional[Dict[str, Any]], user_id: Any) -> Optional[Dict[str, Any]]:
    """cookie 是否存在且属于当前用户（缺失与不属于是同一条文案，与原代码一致）。"""
    if not cookie_info or cookie_info.get("user_id") != user_id:
        return _reject(MSG_ORDER_FORBIDDEN)
    return None


def instance_guard(cookie_id: str, instance: Any) -> Optional[Dict[str, Any]]:
    """账号实例是否在跑（原代码用真值判断，不是 is None）。"""
    if not instance:
        return _reject(MSG_ACCOUNT_NOT_RUNNING.format(cookie_id=cookie_id))
    return None


def order_target_guard(order: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """商品与买家字段。"""
    if not order.get("item_id"):
        return _reject(MSG_ORDER_NO_ITEM)
    if not order.get("buyer_id"):
        return _reject(MSG_ORDER_NO_BUYER)
    return None


def parse_expected_quantity(order: Dict[str, Any]) -> int:
    """期望发货数量：非法值回落 1，且不小于 1（原代码 try/except 的等价实现）。"""
    try:
        return max(1, int(order.get("quantity") or 1))
    except (TypeError, ValueError):
        return 1


def normalize_order_status(order: Dict[str, Any], normalize: Callable[[Any], Any]) -> str:
    """归一化订单状态；归一化函数本身抛异常时回落为去空白小写（与原代码一致）。"""
    try:
        return normalize(order.get("order_status"))
    except Exception:
        return str(order.get("order_status") or "").strip().lower()


def delivery_mode_flags(normalized_status: str, force: bool, send_only: bool) -> Tuple[bool, bool, bool]:
    """返回 (already_shipped, effective_send_only, effective_force)。

    规则（从原代码逐条搬过来）：
      * 平台上已是 shipped/completed -> already_shipped
      * 只补发卡券 = 调用方要求 send_only **或** already_shipped
      * 要先重置发货状态 = 调用方要求 force **或** already_shipped
        （已发货订单必须重置，否则发货单元已标记完成会走成空转）
    """
    already_shipped = str(normalized_status or "") in ALREADY_SHIPPED_STATUSES
    return already_shipped, bool(send_only or already_shipped), bool(force or already_shipped)


def blacklist_rejection(block_message: str, blacklist_hit: Dict[str, Any]) -> Dict[str, Any]:
    """黑名单拦截的响应体（写日志/落 delivery_log 仍由路由负责，那是 IO）。"""
    return {
        "success": False,
        "delivered": False,
        "blocked": True,
        "message": block_message,
        "blacklist": blacklist_hit,
    }
