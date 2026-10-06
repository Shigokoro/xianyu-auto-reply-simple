"""通用取值/规整工具（★ 2026-10-06 新建）。

背景：`blacklist_service._normalize_bool` 与 `message_filter_service._normalize_bool`
**函数体逐字节相同**（审计 md5 ac1f2f92），只是默认值一个 True 一个 False。
按"功能相同就只应有一份定义"的原则，逻辑收归此处，两个调用方各传自己的 default。
"""
from typing import Any


def normalize_bool(value: Any, default: bool = False) -> bool:
    """把各种形态的"开关值"规整成 bool。

    规则（与原两份实现完全一致）：None → default；bool 原样；数字 != 0；
    字符串白名单（含中文"启用/是/开启"）→ True，其余 → False。
    """
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in {'1', 'true', 'yes', 'y', 'on', '启用', '是', '开启'}:
        return True
    return False