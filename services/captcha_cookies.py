# -*- coding: utf-8 -*-
"""验证挑战标记的清理规则（纯函数）。

为什么需要它（上游实证 + 本仓实测）
----------------------------------
阿里风控的两类 Cookie 语义不同：

* x5sec —— **通行证**：滑块真正通过后下发的凭证；
* x5secdata / x5sectag / x5step —— **挑战标记**：表示"这个请求还有一道验证没做完"。

两者**同时存在**时，闲鱼会认为挑战仍未完成，继续返回 FAIL_SYS_USER_VALIDATE
（"滑块明明过了却一直用不了"）。
出处：23Star/xianyu-super-butler 的 f45b58fa 及其回归 test_captcha_challenge_cleanup.py
（原话："x5secdata / x5sectag 这类'挑战标记'表示'这个请求还有一道验证没做完'，
而 x5sec 才是通过凭证"）。

本仓实测（2026-10-01）：protected_merge_cookie_dicts 会把旧 x5secdata 一起**保留**
（日志原文：「保留旧Cookie字段 (8个): unb, …, x5secdata」）；线上库该账号 Cookie 同时存在
x5sec + x5secdata + x5sectag，同一时段 token 接口持续 FAIL_SYS_USER_VALIDATE / RGV587_ERROR。

约定
----
* **只在确实拿到新的 x5sec 之后**才清理（has_pass_cookie=True）——
  没拿到通行证就丢挑战标记，等于把唯一线索也扔了；
* x5sec 本身**永不**在清理名单里（本模块只碰 CHALLENGE_COOKIE_FIELDS）。
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

# 挑战标记：拿到 x5sec 通行证后就该丢弃的"未完成验证"残留
CHALLENGE_COOKIE_FIELDS: Tuple[str, ...] = ("x5secdata", "x5sectag", "x5step")


def drop_stale_captcha_challenge(
    cookies: Dict[str, Any],
    *,
    has_pass_cookie: bool,
) -> Tuple[Dict[str, Any], List[str]]:
    """拿到 x5sec 通行证后清掉遗留的挑战标记。

    Args:
        cookies: 待清理的 cookie 字典（不改原字典）。
        has_pass_cookie: 本次是否**确实**拿到了新的 x5sec；为假时原样返回。

    Returns:
        (清理后的字典, 被清掉的字段名列表)。字典保持原有键序。
    """
    original = dict(cookies or {})
    if not has_pass_cookie or not original:
        return original, []

    dropped: List[str] = []
    cleaned: Dict[str, Any] = {}
    for key, value in original.items():
        if key in CHALLENGE_COOKIE_FIELDS:
            dropped.append(key)
            continue
        cleaned[key] = value
    return cleaned, dropped


def drop_challenge_when_fresh_pass(
    incoming: Dict[str, Any],
    previous: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[str]]:
    """按**差量**派生 fresh 判据后清挑战标记（内存写入口与写库层共用的唯一规则）。

    ★ 2026-10-02（A4 收口）：此前该差量规则内联在
    XianyuAutoAsync._set_runtime_cookie_state 里，而直写 db_manager 的路径绕过它；
    现在抽到这里，两处共用同一份实现（避免"内存入口一套、写库层另一套"）。

    规则：入参 x5sec 存在、且与上一份的值不同（或从无到有）才算**新取得**通行证。
    派生出来的判据交给 drop_stale_captcha_challenge 执行。
    """
    previous_pass = str((previous or {}).get('x5sec') or '')
    incoming_pass = str((incoming or {}).get('x5sec') or '')
    return drop_stale_captcha_challenge(
        incoming,
        has_pass_cookie=bool(incoming_pass) and incoming_pass != previous_pass,
    )
