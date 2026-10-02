# -*- coding: utf-8 -*-
"""Cookie 字典 ↔ 字符串规整的**唯一**纯函数实现（F-4，2026-10-02 审计）。

为什么要独立成模块
------------------
"把新 Cookie 写进内存"这套动作在本仓有 4 份各自实现，行为并不一致：

    XianyuAutoAsync._set_runtime_cookie_state        最全：unb 变更 → myid/device_id、
                                                     同步 aiohttp session 头、空值保护
    secure_confirm_decrypted._set_runtime_cookie_state   缺 unb 处理、**缺 session 头同步**
    secure_freeshipping_decrypted._set_runtime_cookie_state  缺 unb 处理
    utils/order_history_sync._set_runtime_cookie_state   另一套命名（cookie_string/fetcher）

现状靠调用方"回灌"补齐（XianyuAutoAsync 在 auto_confirm/auto_freeshipping 返回后比对新旧
再 _set_runtime_cookie_state 一次），属于隐式补偿：任何一处调用点被改动都会静默失配。

这里把**可共享且语义已一致**的部分收敛成纯函数（解析 / 规整 / 序列化 / 空值语义）；
各自的副作用（unb→设备指纹、session 头同步、fetcher 赋值）仍留在调用方，
但**不变量由 tests/test_cookie_chain_fixes.py 的 TestCookieStateSingleSource 钉住**。
★ 2026-10-02 订正：此处原写 tests/test_cookie_state_single_source.py —— 该文件**从来不存在**，
属 DESIGN-REQUIREMENTS 第 0 条点名的"自述会过期"假引用。
"""
from typing import Any, Dict, Optional, Tuple

from kernel.xianyu_utils import trans_cookies


def normalize_cookie_dict(
    cookies_dict: Optional[Dict[str, Any]] = None,
    cookies_str: Optional[str] = None,
) -> Dict[str, Any]:
    """把 (字典 | cookie 字符串) 规整成字典；空输入得到空字典。

    与历史实现逐字一致：字典优先，否则用 trans_cookies 解析字符串。
    """
    if cookies_dict:
        return dict(cookies_dict)
    text = (cookies_str or "").strip()
    if not text:
        # ★ 空输入直接给 {}：trans_cookies('') 会抛 ValueError("cookies不能为空")，
        #   而调用方本来就用 "if not normalized_cookies: 忽略空Cookie更新" 处理空值。
        return {}
    return dict(trans_cookies(text))


def serialize_cookie_dict(
    cookies: Optional[Dict[str, Any]] = None, *, drop_none: bool = False
) -> str:
    """字典 → '; ' 连接的 cookie 字符串（跳过空键名；与历史实现逐字一致）。

    drop_none=True 时同时跳过值为 None 的项 —— utils/order_history_sync 的历史语义，
    用它就能在**不改行为**的前提下委派到本函数。
    """
    return '; '.join(
        "{}={}".format(k, v)
        for k, v in (cookies or {}).items()
        if k and not (drop_none and v is None)
    )


def parse_and_normalize(
    cookies_dict: Optional[Dict[str, Any]] = None,
    cookies_str: Optional[str] = None,
) -> Tuple[Dict[str, Any], str]:
    """便捷入口：返回 (规整后的字典, 序列化后的字符串)。"""
    normalized = normalize_cookie_dict(cookies_dict=cookies_dict, cookies_str=cookies_str)
    return normalized, serialize_cookie_dict(normalized)
