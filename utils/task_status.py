"""任务结果 → 状态字符串（★ 2026-10-06 新建）—— **全仓唯一一份**。

背景：`auto_rate_task.py` 与 `auto_red_flower_task.py` 各定义了一份**函数体逐字节相同**的
`_status_from_result`（审计 md5 0b9056b4）。按"功能相同就只应有一份定义"收归此处；
两个模块改为 `from utils.task_status import status_from_result as _status_from_result`，
**调用点零改动**。
"""
from typing import Any, Dict


def status_from_result(result: Dict[str, Any]) -> str:
    """与原先两份实现语义完全一致：success → success；session_expired → cookie_expired；其余 failed。"""
    if result.get("success"):
        return "success"
    if result.get("session_expired"):
        return "cookie_expired"
    return "failed"