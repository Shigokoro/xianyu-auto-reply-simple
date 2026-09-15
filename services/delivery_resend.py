"""services/delivery_resend.py —— 手动发货「强制重发前置重置」的判定与文案（方案 C3 第五刀·第 1 段）。

与 delivery_preflight / delivery_result / delivery_reason / delivery_unit 同一原则：
**纯函数**，不碰数据库 / 网络 / 日志 / 全局状态。

为什么第一刀挑这一段（reply_server.py 的 manual_deliver_order，try 块第 #27 段）：

  · 它是「强制重发」这条**修复通道**的唯一入口 —— 历史"假成功"订单靠它重置发货单元后
    才能重新发送，写错会表现为"点了强制重发却走了空转"（发货单元已标记完成），**不报错**。
  · 它有两个**极易写反的布尔量**：
      - 门禁用 `effective_force`（订单已是"已发货"且未指定 send_only 时，
        delivery_preflight 会把 force 抬起来，于是**自动**走补发卡券通道）；
      - 而**文案与 reason 用 `force`**（只有操作者显式点了"强制重发"才写"强制"）。
    把这两个混用会静默改掉日志口径与传给 `reset_delivery_state_for_resend` 的 reason。
  · 三条文案会被操作者直接当"战果"看（"已重置发货单元 N 条"），而 `reset_info` 的形状
    由 `XianyuAutoAsync.reset_delivery_state_for_resend` 决定 —— 是跨模块隐式契约。

★ 逐字面保持与原实现一致（含全角括号与冒号后空格），由
  `tests/test_services_delivery_resend.py` 与 `tests/test_domain_delivery.py` 共同钉死。
"""
from typing import Any

# ---- 文案常量（原代码里散落的字面量，抽出来便于逐字面断言）----
LABEL_FORCE = "（强制重发）"
LABEL_ALREADY_SHIPPED = "（已发货订单补发卡券）"
REASON_FORCE = "手动强制重发"
REASON_ALREADY_SHIPPED = "已发货订单补发卡券"
MSG_RESET_ERROR_LOG_PREFIX = "手动发货重置失败: "
MSG_RESET_FAILED_PREFIX = "重置发货状态失败: "


def resend_reason(force: bool) -> str:
    """传给 reset_delivery_state_for_resend 的 reason。

    ★ 只看 `force`，**不看** `effective_force` —— 自动补发卡券的订单，
      reason 仍然是"已发货订单补发卡券"。
    """
    return REASON_FORCE if force else REASON_ALREADY_SHIPPED


def resend_notice(order_id: Any, force: bool) -> str:
    """重置发货状态**之前**的提示文案（★ 同样只看 `force`）。"""
    label = LABEL_FORCE if force else LABEL_ALREADY_SHIPPED
    return "手动发货%s: 订单 %s 先重置发货状态再发送" % (label, order_id)


def reset_done_notice(reset_info: Any) -> str:
    """重置成功后的提示文案。

    ★ 忠实保留原实现：直接对返回值调 `.get("reset_units", 0)`。
      返回值不是 dict 时**会抛 AttributeError**，而调用方在 try 内 —— 原实现同样会
      被 except 捕获并转成失败信封，这里的异常语义与原来逐字面一致（测试已钉死）。
    """
    return "手动发货: 已重置发货单元 %s 条，开始重新发送" % reset_info.get("reset_units", 0)


def reset_failed_log_text(error: Any) -> str:
    """重置失败时写进日志的文案。"""
    return MSG_RESET_ERROR_LOG_PREFIX + str(error)


def reset_failed_message(error: Any) -> str:
    """重置失败时返回给前端的用户可见文案（外层再包成失败信封）。"""
    return MSG_RESET_FAILED_PREFIX + str(error)
