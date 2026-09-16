"""services/order_refresh.py —— 「刷新订单状态」的判定与响应信封（方案 C3 第五刀·第 7 段）。

/api/orders/{order_id}/refresh（114 行）主体是与 db / XianyuLive 的编排，但里面有：

  ① **8 处响应信封**，形状统一为 {"success": bool, "updated": bool, "message": str}
     （成功且状态有变时额外带 new_status）—— 文案是用户可见契约，散在 8 个 return 里。
     ★ 第 11 轮前提复核修正：原文写「7 处 / 7 个 return」，重新数是 8 ——
       漏掉的是**第二个成功信封**（走平台接口兜底那条分支，updated 硬编码 True）。
  ② 「页面解析不出状态」的判据：归一化后落在 {"", "unknown"} 才去走平台接口兜底；
  ③ 「状态是否真的变了」的判据：**两侧都要归一化**再比（不能只归一化一边，
     否则 paid/已付款 这类同义写法会被当成变化，前端就会做无意义刷新）；
  ④ 两条文案：状态有变 -> "状态已更新: X"；无变化 -> "订单状态无变化"。

★ 与 delivery_result.py（第 2 刀）同一路数：先把「响应形状 + 用户可见文案」收口成纯函数，
  再谈抽业务逻辑 —— 这类文案没有任何测试保护，却是对外契约。
★ 归一化函数由调用方注入（db_manager._normalize_order_status），services 层不反向依赖 db。
"""
from typing import Any, Callable, Dict, Optional

MSG_NOT_FOUND = "订单不存在"
MSG_NO_COOKIE = "订单缺少账号信息"
MSG_FORBIDDEN = "无权操作此订单"
MSG_ACCOUNT_NOT_RUNNING_TPL = "账号 %s 未运行，请先启动账号"
MSG_DETAIL_FAILED = "获取订单详情失败，请稍后重试"
MSG_REFRESH_FAILED_TPL = "刷新失败: %s"
MSG_NO_CHANGE = "订单状态无变化"
MSG_STATUS_UPDATED_TPL = "状态已更新: %s"

# 页面解析不出状态时（归一化后）才去走订单接口兜底
FALLBACK_UNKNOWN_STATUSES = frozenset({"", "unknown"})


def failure(message: str) -> Dict[str, Any]:
    """失败信封（8 处里除两个成功信封以外的统一形状）。"""
    return {"success": False, "updated": False, "message": message}


def not_found() -> Dict[str, Any]:
    return failure(MSG_NOT_FOUND)


def no_cookie() -> Dict[str, Any]:
    return failure(MSG_NO_COOKIE)


def forbidden() -> Dict[str, Any]:
    return failure(MSG_FORBIDDEN)


def account_not_running(cookie_id: Any) -> Dict[str, Any]:
    return failure(MSG_ACCOUNT_NOT_RUNNING_TPL % cookie_id)


def detail_failed() -> Dict[str, Any]:
    return failure(MSG_DETAIL_FAILED)


def refresh_failed(exc: Any) -> Dict[str, Any]:
    return failure(MSG_REFRESH_FAILED_TPL % str(exc))


def needs_platform_fallback(normalized_status: Any) -> bool:
    """归一化后的状态是否属于「解析不出」—— 是则用订单接口兜底。"""
    return normalized_status in FALLBACK_UNKNOWN_STATUSES


def status_changed(old_status: Any, new_status: Any,
                   normalize: Callable[[Any], Any]) -> bool:
    """状态是否真的变了（★ 两侧都要归一化，与路由原实现一致）。"""
    return normalize(old_status) != normalize(new_status)


def updated_message(new_status: Any, changed: bool) -> str:
    return MSG_STATUS_UPDATED_TPL % new_status if changed else MSG_NO_CHANGE


def refreshed(new_status: Any, changed: bool,
              normalize: Optional[Callable[[Any], Any]] = None) -> Dict[str, Any]:
    """成功信封（changed 由调用方按 status_changed 判定后传入）。"""
    return {
        "success": True,
        "updated": bool(changed),
        "new_status": new_status,
        "message": updated_message(new_status, changed),
    }
