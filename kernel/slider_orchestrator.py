"""滑块验证编排与严格结果判定工具。

调用现有 XianyuSliderStealth 后，必须拿到 x5/x5sec 相关 Cookie 才认为
平台真正放行，避免“视觉通过但未下发 x5sec”被误当成功而导致 token
刷新死循环；同时提供可选远程服务与 DrissionPage 兜底入口。
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import requests
from typing import Any, Callable, Dict, Mapping, Optional, Tuple, Union


DEFAULT_SLIDER_ENGINE = "playwright"
DRISSIONPAGE_ENGINE = "drissionpage"
REMOTE_ENGINE = "remote"
_COOKIE_ATTR_NAMES = {"path", "domain", "expires", "max-age", "secure", "httponly", "samesite"}


@dataclass(frozen=True)
class SliderVerificationResult:
    """标准化滑块验证结果。"""

    success: bool
    cookies: Optional[Dict[str, Any]]
    engine: str
    x5_cookies: Dict[str, Any]
    message: str

def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _remote_config_from_env() -> Tuple[str, str]:
    return (
        os.environ.get("XY_SLIDER_REMOTE_URL", "").strip(),
        os.environ.get("XY_SLIDER_REMOTE_SECRET", "").strip(),
    )

def _manual_takeover_active(slider: Any) -> bool:
    """当前是否处于人工滑块接管模式（人工模式下兜底引擎必须让路）。

    主引擎的 auto_slider_enabled 已综合「XY_ENABLE_AUTO_SLIDER 显式指定」
    与「VNC 是否有客户端」两个条件；当主引擎在到达验证页之前就失败
    （对象还来不及给出该属性）时，这里用环境变量 + VNC 实时探测重新判定，
    避免兜底链路在人工在场时抢着拖滑块。
    """
    auto_enabled = getattr(slider, "auto_slider_enabled", None)
    if auto_enabled is False:
        return True
    if auto_enabled is True:
        return False

    if _env_bool("XY_ENABLE_AUTO_SLIDER", False):
        return False
    try:
        from kernel.slider_stealth import (
            is_vnc_client_connected,
            was_vnc_recently_connected,
        )
    except Exception:
        return False
    try:
        if is_vnc_client_connected():
            return True
        # 与主引擎保持一致：VNC 刚断开（抖动/重连中）仍按人工接管处理
        return bool(was_vnc_recently_connected(300))
    except Exception:
        return False


def parse_cookie_string(cookie_text: Optional[str]) -> Dict[str, str]:
    """解析 Cookie / Set-Cookie 字符串为字典。"""
    result: Dict[str, str] = {}
    if not cookie_text:
        return result

    # Set-Cookie 可能用逗号分隔多个 cookie；这里做保守解析，只取 name=value 片段。
    normalized_text = str(cookie_text).replace("\ufeff", "").replace(", ", "; ")
    for part in normalized_text.split(";"):
        item = part.strip()
        if not item or "=" not in item:
            continue
        key, value = item.split("=", 1)
        key = key.strip()
        if key and key.lower() not in _COOKIE_ATTR_NAMES:
            result[key] = value.strip()
    return result


def extract_x5_cookies(cookies: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """提取 x5/x5sec 相关 Cookie。"""
    if not isinstance(cookies, Mapping):
        return {}

    result: Dict[str, Any] = {}
    for name, value in cookies.items():
        name_lower = str(name or "").lower()
        if name_lower.startswith("x5") or "x5sec" in name_lower:
            result[str(name)] = value
    return result


def has_x5_cookie(cookies: Optional[Mapping[str, Any]]) -> bool:
    """判断浏览器返回 Cookie 中是否包含真正放行用的 x5/x5sec 票据。"""
    return bool(extract_x5_cookies(cookies))


def _hard_reject_text(feedback) -> str:
    """把 last_verification_feedback 归一成可判定的文本。"""
    data = feedback if isinstance(feedback, dict) else {}
    return " ".join([
        str(data.get("message") or ""),
        str(data.get("dom_error_text") or ""),
    ]).strip()


def is_hard_reject_feedback(feedback, *, require_error_code: bool = False) -> bool:
    """平台「验证失败，点击框体重试(error:XXXX)」文案的**唯一**判据来源（2026-10-07 收敛）。

    收敛前该判据在本仓有 5 份内联复制，且语义不一致：
      · kernel/slider_stealth.py:1548            文案 + 错误码
      · XianyuAutoAsync.py:8842 / :8897          文案 + 错误码
      · kernel/slider_orchestrator.py:305 / :405 **只有文案**
    差异是**有意的、保留**的（由 require_error_code 显式表达）：
      · 挡「账密恢复」（token_refresh 场景）必须同时有错误码 —— 只凭文案会把
        普通滑块失败（阿里系常先落该文案）也拉进账密恢复；
      · 挡「DrissionPage 兜底引擎」只需文案 —— 兜底会自己开有头窗口拖动，
        与正在操作的人工打架，代价更高，故宁可更早拦下。
    改判据时只改这一处，不要再复制。

    Args:
        feedback: slider.last_verification_feedback（dict）或 None
        require_error_code: True 时额外要求 fail_code 或文本里的 "error:"
    """
    return is_hard_reject_message(
        _hard_reject_text(feedback),
        require_error_code=require_error_code,
        fail_code=str((feedback or {}).get("fail_code") or ""),
    )


def is_hard_reject_message(text, *, require_error_code: bool = False, fail_code: str = "") -> bool:
    """字符串版入口：给只拿得到一行 message 的调用点用（如 XianyuAutoAsync）。"""
    text = str(text or "")
    if "验证失败，点击框体重试" not in text:
        return False
    if not require_error_code:
        return True
    if str(fail_code or "").strip():
        return True
    return "error:" in text.lower()


def _is_hard_reject_feedback_here(feedback) -> bool:
    """本文件内历史调用点的薄包装：本文件历史上只需要「文案」这一半（见上）。"""
    return is_hard_reject_feedback(feedback, require_error_code=False)

def validate_slider_result(
    success: bool,
    cookies: Optional[Union[Mapping[str, Any], str]],
    *,
    engine: Optional[str] = DEFAULT_SLIDER_ENGINE,
) -> SliderVerificationResult:
    """严格判定滑块结果。

    旧逻辑只要页面视觉上通过且返回了任意 Cookie 就可能进入成功分支。
    闲鱼/阿里风控下，视觉通过但没有下发 x5sec 时，后续 token 接口仍会
    继续返回验证要求。因此这里强制要求 x5/x5sec 相关 Cookie。
    """
    normalized_engine = str(engine or DEFAULT_SLIDER_ENGINE).strip() or DEFAULT_SLIDER_ENGINE
    if isinstance(cookies, str):
        normalized_cookies = parse_cookie_string(cookies)
    else:
        normalized_cookies = dict(cookies or {}) if isinstance(cookies, Mapping) else None
    x5_cookies = extract_x5_cookies(normalized_cookies)

    if not success:
        return SliderVerificationResult(
            success=False,
            cookies=None,
            engine=normalized_engine,
            x5_cookies={},
            message="滑块验证失败",
        )

    if not normalized_cookies:
        return SliderVerificationResult(
            success=False,
            cookies=None,
            engine=normalized_engine,
            x5_cookies={},
            message="滑块视觉通过但未返回 Cookie，平台可能未真正放行",
        )

    if not x5_cookies:
        return SliderVerificationResult(
            success=False,
            cookies=normalized_cookies,
            engine=normalized_engine,
            x5_cookies={},
            message=(
                "滑块视觉通过但未获取到 x5sec Cookie，判定为失败；"
                "常见原因是浏览器环境/IP 仍被风控拦截"
            ),
        )

    return SliderVerificationResult(
        success=True,
        cookies=normalized_cookies,
        engine=normalized_engine,
        x5_cookies=x5_cookies,
        message="滑块验证成功并获取到 x5sec Cookie",
    )


def _call_remote_solve(
    url: str,
    *,
    user_id: str,
    remote_url: str,
    remote_secret: str,
    timeout: int = 60,
) -> SliderVerificationResult:
    """调用远程过滑块服务，返回严格判定结果。"""
    try:
        response = requests.post(
            remote_url,
            json={
                "secret_key": remote_secret,
                "account_id": user_id,
                "url": url,
                "browser_timeout": timeout,
            },
            timeout=max(10, int(timeout or 60)),
        )
        response.raise_for_status()
        payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        data = data if isinstance(data, dict) else {}
        cookies = data.get("cookies") or data.get("x5_cookies") or data.get("cookie")
        success = bool(payload.get("success") if isinstance(payload, dict) else False)
        result = validate_slider_result(success, cookies, engine=REMOTE_ENGINE)
        if not result.success and isinstance(payload, dict) and payload.get("message"):
            return SliderVerificationResult(
                success=False,
                cookies=result.cookies,
                engine=REMOTE_ENGINE,
                x5_cookies=result.x5_cookies,
                message=str(payload.get("message")),
            )
        return result
    except Exception as exc:
        return SliderVerificationResult(
            success=False,
            cookies=None,
            engine=REMOTE_ENGINE,
            x5_cookies={},
            message=f"远程滑块服务不可用: {exc}",
        )


def _run_drissionpage_fallback(
    url: str,
    *,
    user_id: str,
    existing_cookies_str: str = "",
    headless: bool = True,
    max_retries: int = 3,
    handler_factory: Optional[Callable[..., Any]] = None,
) -> SliderVerificationResult:
    """运行 DrissionPage 兜底引擎并返回严格判定结果。"""
    try:
        if handler_factory is None:
            from kernel.slider_fallback import DrissionHandler
            handler_factory = DrissionHandler
        handler = handler_factory(
            max_retries=max_retries,
            is_headless=headless,
            maximize_window=not headless,
            show_mouse_trace=False,
        )
        raw_cookies = handler.get_cookies(url, existing_cookies_str=existing_cookies_str, cookie_id=user_id)
        return validate_slider_result(bool(raw_cookies), raw_cookies, engine=DRISSIONPAGE_ENGINE)
    except Exception as exc:
        return SliderVerificationResult(
            success=False,
            cookies=None,
            engine=DRISSIONPAGE_ENGINE,
            x5_cookies={},
            message=f"DrissionPage兜底引擎执行失败: {exc}",
        )


def run_slider_strict(
    slider: Any,
    url: str,
    *,
    engine: Optional[str] = DEFAULT_SLIDER_ENGINE,
    **kwargs: Any,
) -> SliderVerificationResult:
    """调用同步 slider.run，并进行严格 x5sec 判定。"""
    success, cookies = slider.run(url, **kwargs)
    return validate_slider_result(success, cookies, engine=engine)


def run_slider_with_fallback(
    slider: Any,
    url: str,
    *,
    engine: Optional[str] = DEFAULT_SLIDER_ENGINE,
    fallback_enabled: Optional[bool] = None,
    remote_enabled: Optional[bool] = None,
    remote_config: Optional[Tuple[str, str]] = None,
    remote_timeout: int = 60,
    fallback_headless: Optional[bool] = None,
    fallback_max_retries: int = 3,
    handler_factory: Optional[Callable[..., Any]] = None,
    **kwargs: Any,
) -> SliderVerificationResult:
    """先运行远程/现有 Playwright 滑块，失败时可用 DrissionPage 兜底。"""
    user_id = str(getattr(slider, "user_id", None) or getattr(slider, "pure_user_id", None) or "unknown")

    use_remote = _env_bool("XY_SLIDER_REMOTE_ENABLED", False) if remote_enabled is None else bool(remote_enabled)
    remote_url, remote_secret = remote_config or _remote_config_from_env()
    if use_remote and remote_url and remote_secret:
        remote_result = _call_remote_solve(
            url,
            user_id=user_id,
            remote_url=remote_url,
            remote_secret=remote_secret,
            timeout=remote_timeout,
        )
        if remote_result.success:
            return remote_result

    primary_result = run_slider_strict(slider, url, engine=engine, **kwargs)
    if primary_result.success:
        return primary_result

    # 风险门控、硬风控页面或已知硬拒绝（验证失败，点击框体重试，如 vjYRYq/xaftjq）
    # 已经明确要求停止时，不得再启动 DrissionPage 兜底。否则主引擎刚拦截，
    # 旧兜底链路又会弹出验证码窗口重复拖动，且在 token_refresh 场景下会卡在
    # cookie 收集阶段无法退出。
    feedback = getattr(slider, "last_verification_feedback", None) or {}
    feedback_status = str(feedback.get("status") or "").strip().lower()
    feedback_text = " ".join([
        str(feedback.get("message") or ""),
        str(feedback.get("dom_error_text") or ""),
    ]).strip()
    # 2026-10-07 收敛：判据改由公共函数提供（本文件只需「文案」这一半，见其 docstring）
    is_hard_reject_feedback = _is_hard_reject_feedback_here(feedback)
    if feedback_status in {"preflight_deferred", "hard_block", "manual_required_vnc_wait"} or is_hard_reject_feedback:
        message = str(feedback.get("message") or primary_result.message)
        return SliderVerificationResult(
            success=False,
            cookies=None,
            engine=str(engine or DEFAULT_SLIDER_ENGINE),
            x5_cookies={},
            message=message,
        )

    # 人工接管优先：人工模式下绝不启动 DrissionPage 兜底引擎。否则主引擎在
    # 到达验证页之前就失败（last_verification_feedback 为空，上面的门控拦不住）
    # 时，兜底链路会自己打开有头窗口拖动滑块，与正在操作的人工打架。
    if _manual_takeover_active(slider):
        try:
            from loguru import logger
            logger.warning(
                f"【{user_id}】人工滑块接管模式：本次不启动 DrissionPage 兜底引擎，等待人工完成验证"
            )
        except Exception:
            pass
        return primary_result

    enabled = _env_bool("XY_SLIDER_DRISSION_FALLBACK", True) if fallback_enabled is None else bool(fallback_enabled)
    if not enabled:
        return primary_result

    existing_cookies_str = str(getattr(slider, "initial_cookies", "") or "")
    headless = bool(getattr(slider, "headless", True)) if fallback_headless is None else bool(fallback_headless)
    fallback_result = _run_drissionpage_fallback(
        url,
        user_id=user_id,
        existing_cookies_str=existing_cookies_str,
        headless=headless,
        max_retries=fallback_max_retries,
        handler_factory=handler_factory,
    )
    return fallback_result if fallback_result.success else primary_result


async def run_slider_async_strict(
    slider: Any,
    url: str,
    *,
    engine: Optional[str] = DEFAULT_SLIDER_ENGINE,
    **kwargs: Any,
) -> SliderVerificationResult:
    """调用异步 slider.async_run，并进行严格 x5sec 判定。"""
    success, cookies = await slider.async_run(url, **kwargs)
    return validate_slider_result(success, cookies, engine=engine)


async def run_slider_async_with_fallback(
    slider: Any,
    url: str,
    *,
    engine: Optional[str] = DEFAULT_SLIDER_ENGINE,
    fallback_enabled: Optional[bool] = None,
    remote_enabled: Optional[bool] = None,
    remote_config: Optional[Tuple[str, str]] = None,
    remote_timeout: int = 60,
    fallback_headless: Optional[bool] = None,
    fallback_max_retries: int = 3,
    handler_factory: Optional[Callable[..., Any]] = None,
    **kwargs: Any,
) -> SliderVerificationResult:
    """异步版本：远程/Playwright 严格判定失败后可运行 DrissionPage 兜底。"""
    import asyncio

    user_id = str(getattr(slider, "user_id", None) or getattr(slider, "pure_user_id", None) or "unknown")

    use_remote = _env_bool("XY_SLIDER_REMOTE_ENABLED", False) if remote_enabled is None else bool(remote_enabled)
    remote_url, remote_secret = remote_config or _remote_config_from_env()
    if use_remote and remote_url and remote_secret:
        remote_result = await asyncio.to_thread(
            _call_remote_solve,
            url,
            user_id=user_id,
            remote_url=remote_url,
            remote_secret=remote_secret,
            timeout=remote_timeout,
        )
        if remote_result.success:
            return remote_result

    primary_result = await run_slider_async_strict(slider, url, engine=engine, **kwargs)
    if primary_result.success:
        return primary_result

    # 风险门控、硬风控页面或已知硬拒绝（验证失败，点击框体重试，如 vjYRYq/xaftjq）
    # 已经明确要求停止时，不得再启动 DrissionPage 兜底。否则主引擎刚拦截，
    # 旧兜底链路又会弹出验证码窗口重复拖动，且在 token_refresh 场景下会卡在
    # cookie 收集阶段无法退出。
    feedback = getattr(slider, "last_verification_feedback", None) or {}
    feedback_status = str(feedback.get("status") or "").strip().lower()
    feedback_text = " ".join([
        str(feedback.get("message") or ""),
        str(feedback.get("dom_error_text") or ""),
    ]).strip()
    # 2026-10-07 收敛：判据改由公共函数提供（本文件只需「文案」这一半，见其 docstring）
    is_hard_reject_feedback = _is_hard_reject_feedback_here(feedback)
    if feedback_status in {"preflight_deferred", "hard_block", "manual_required_vnc_wait"} or is_hard_reject_feedback:
        message = str(feedback.get("message") or primary_result.message)
        return SliderVerificationResult(
            success=False,
            cookies=None,
            engine=str(engine or DEFAULT_SLIDER_ENGINE),
            x5_cookies={},
            message=message,
        )

    # 人工接管优先：人工模式下绝不启动 DrissionPage 兜底引擎。否则主引擎在
    # 到达验证页之前就失败（last_verification_feedback 为空，上面的门控拦不住）
    # 时，兜底链路会自己打开有头窗口拖动滑块，与正在操作的人工打架。
    if _manual_takeover_active(slider):
        try:
            from loguru import logger
            logger.warning(
                f"【{user_id}】人工滑块接管模式：本次不启动 DrissionPage 兜底引擎，等待人工完成验证"
            )
        except Exception:
            pass
        return primary_result

    enabled = _env_bool("XY_SLIDER_DRISSION_FALLBACK", True) if fallback_enabled is None else bool(fallback_enabled)
    if not enabled:
        return primary_result

    existing_cookies_str = str(getattr(slider, "initial_cookies", "") or "")
    headless = bool(getattr(slider, "headless", True)) if fallback_headless is None else bool(fallback_headless)
    # 兜底引擎全程加超时，避免 DrissionPage 卡死把调用方永远挂住
    fallback_timeout = max(60, int(os.environ.get("XY_SLIDER_DRISSION_TIMEOUT", "240") or 240))
    try:
        fallback_result = await asyncio.wait_for(
            asyncio.to_thread(
                _run_drissionpage_fallback,
                url,
                user_id=user_id,
                existing_cookies_str=existing_cookies_str,
                headless=headless,
                max_retries=fallback_max_retries,
                handler_factory=handler_factory,
            ),
            timeout=fallback_timeout,
        )
    except asyncio.TimeoutError:
        try:
            from loguru import logger
        except Exception:
            logger = None
        if logger is not None:
            logger.warning(
                f"【{user_id}】DrissionPage 兜底引擎超过 {fallback_timeout}s 未完成，放弃等待并返回主引擎结果"
            )
        return primary_result
    return fallback_result if fallback_result.success else primary_result
