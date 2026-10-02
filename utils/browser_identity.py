# -*- coding: utf-8 -*-
"""浏览器身份（User-Agent / Client Hints）的**唯一真源**。

为什么需要这个模块（2026-10-01 实测 + 上游 issue）
--------------------------------------------------
阿里风控网关把 `x5sec` 通行 Cookie 与**过滑块那次请求**的 User-Agent / `sec-ch-ua` 绑定；
本仓此前存在**三套互不相同**的身份：

  ① Python 发 `mtop.taobao.idlemessage.pc.login.token`：`_get_local_token_browser_identity()`
     写死默认 `139.0.0.0`（容器内 `_detect_local_browser_info()` 返回 `{}`，所以就是 139）；
  ② 有头（VNC）滑块浏览器：画像写死 `Chrome/120.0.0.0`；
  ③ 引擎真实身份：**Chromium/147.0.7727.15**（失败快照里 `navigator.userAgentData.brands` 实测）。

上游 issue `23Star/xianyu-super-butler#62` 把这种"指纹分裂"判为
"滑块验证通过后仍被 `FAIL_SYS_USER_VALIDATE` / `RRXVv_ERROR` 拒绝"的成因。

协议依据（Chrome DevTools Protocol · `Network.setUserAgentOverride`）
--------------------------------------------------------------------
`userAgentMetadata` 的官方描述是："**To be sent in Sec-CH-UA-* headers and returned in
navigator.userAgentData**" —— 即一次 CDP 调用同时决定 HTTP 头与 JS 层身份。
本模块产出的 `brands` / `secChUa` 同时供 CDP 覆盖与 Python 请求头使用，从而保证三面一致。

容器内对照实验（2026-10-01，Playwright Chromium 147.0.7727.15）
--------------------------------------------------------------
  有头 覆盖前：UA=Chrome/120、CH=`"Chromium";v="147", "Not.A/Brand";v="8"`（自相矛盾）
  无头 覆盖前：UA=Chrome/120、CH=`"HeadlessChrome";v="147", …`（还暴露无头品牌）
  覆盖后（两种模式一致）：UA=Chrome/147.0.7727.15、
      CH=`"Not.A/Brand";v="8", "Chromium";v="147", "Google Chrome";v="147"`

版本分辨率（优先级）
--------------------
本机真实浏览器（`_detect_local_browser_info()` 探到的版本） > 容器内 Playwright 自带
chromium 的真实版本（跑 `chrome --version`，带缓存） > 兜底常量（`139.0.0.0`，仅当探测失败）。
"""
from __future__ import annotations

import glob
import os
import re
import subprocess
import time
from typing import Any, Dict, Optional

from loguru import logger

# 兜底版本：仅当"本机浏览器探测"与"引擎探测"都失败时使用（保持修复前的行为，避免漂移）
FALLBACK_VERSION = "139.0.0.0"

# GREASE 品牌（与 client hints 规范一致；全仓只在这里定义一次）
_GREASE_BRAND = "Not.A/Brand"
_GREASE_VERSION = "8"

_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)\.(\d+)$")
# ★ 只用"第一个 x.y.z.w"匹配：实测容器内 `chrome --version` 输出是
#   "Google Chrome for Testing 147.0.7727.15"（不是 `Chromium 147.…`），
#   写成 `(?:Chromium|Chrome)\s+\d` 会一条都匹配不到（2026-10-01 实测踩过）。
_CHROMIUM_VERSION_RE = re.compile(r"(\d+\.\d+\.\d+\.\d+)")

_engine_version_cache: Dict[str, Any] = {}
# 身份降级 ERROR 的节流表：探测持续失败时，热路径（apply_browser_identity 挂在 3 个 mtop
# 调用点上）会逐请求打 ERROR，把真错误刷掉。同一 source 每 TTL 只打一次。
_identity_error_logged_at: Dict[str, float] = {}


def _log_identity_degraded_once(source: str, message: str) -> None:
    now = time.monotonic()
    last = _identity_error_logged_at.get(source)
    if isinstance(last, float) and (now - last) < _ENGINE_PROBE_FAILURE_TTL_SECONDS:
        return
    _identity_error_logged_at[source] = now
    logger.error(message)

# ★ B8 折中（2026-10-02 复审自查）：探测失败**不永久缓存**（否则本进程永不自愈），
#   但也**不能每请求都重试** —— resolve_user_agent 在多个热路径被逐请求调用，
#   重试会退化成"每请求 spawn 一次 chromium --version 子进程"（最坏每次 10s 超时）。
#   用短 TTL 节流：失败后 N 秒内直接返回空串，之后允许再探一次。
_ENGINE_PROBE_FAILURE_TTL_SECONDS = 60.0


def normalize_version(value: Any) -> str:
    """把任意输入规整成 `x.y.z.w` 形式的版本号；不合法返回空串。"""
    text = str(value or "").strip()
    match = _VERSION_RE.match(text)
    return text if match else ""


def browser_roots() -> list:
    """Playwright 浏览器根目录候选（环境变量优先）。"""
    roots = []
    env_path = str(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or "").strip()
    if env_path:
        roots.append(env_path)
    roots.extend(["/ms-playwright", os.path.expanduser("~/.cache/ms-playwright")])
    seen = []
    for root in roots:
        if root and root not in seen:
            seen.append(root)
    return seen


def chromium_executable_candidates() -> list:
    """列出可能的 chromium 可执行文件（按目录名倒序：修订号大的优先）。"""
    found = []
    for root in browser_roots():
        for pattern in ("chromium-*/chrome-linux/chrome", "chromium-*/chrome-linux64/chrome"):
            # ★ 2026-10-02 复审修复（B6）：按修订号**数值**倒序。
            #   原先用字符串倒序：'chromium-998' 会排在 'chromium-1090' 前面（'9' > '1'），
            #   多份 chromium 共存时会探测到"不是实际启动那份"的版本 ⇒ 又一种指纹分裂。
            candidates = glob.glob(os.path.join(root, pattern))
            candidates.sort(key=_chromium_revision, reverse=True)
            for path in candidates:
                if os.path.isfile(path) and os.access(path, os.X_OK):
                    found.append(path)
    return found


def _chromium_revision(path: str) -> int:
    """从 .../chromium-1217/... 里取出修订号，用于数值排序（取不到排最后）。"""
    matched = re.search(r'chromium-(\d+)', str(path))
    try:
        return int(matched.group(1)) if matched else -1
    except (TypeError, ValueError):
        return -1


def detect_engine_version(force: bool = False) -> str:
    """探测 Playwright 自带 chromium 的真实版本（`chrome --version`，带进程内缓存）。

    只读、不启动浏览器：容器实测耗时约 50 ms，失败返回空串（调用方自行降级）。
    """
    if not force:
        cached = _engine_version_cache.get("value")
        if cached:
            return cached
        failed_at = _engine_version_cache.get("failed_at")
        if isinstance(failed_at, float) and (time.monotonic() - failed_at) < _ENGINE_PROBE_FAILURE_TTL_SECONDS:
            return ""  # 刚失败过：TTL 内不再 spawn 子进程，避免热路径被探测拖垮
    version = ""
    for candidate in chromium_executable_candidates():
        try:
            completed = subprocess.run(
                [candidate, "--version"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=10,
            )
            text = (completed.stdout or b"").decode("utf-8", "replace")
            match = _CHROMIUM_VERSION_RE.search(text)
            if match:
                version = match.group(1)
                break
        except Exception as exc:  # noqa: BLE001 - 探测失败只降级，不打断链路
            logger.debug(f"读取 chromium 版本失败: {candidate} - {exc}")
            continue
    # ★ 2026-10-02 复审修复（B8）：失败不写永久缓存（原先写 None ⇒ 本进程不再重试、
    #   用磁盘缓存或兜底常量且不自愈），改为「记录失败时刻 + 短 TTL 节流重试」。
    if version:
        _engine_version_cache["value"] = version
        _engine_version_cache.pop("failed_at", None)
        _remember_engine_version(version)
    else:
        _engine_version_cache["failed_at"] = time.monotonic()
    return version


def engine_version_cache_path() -> str:
    """上次成功探测到的引擎版本落盘位置（可用 XY_BROWSER_VERSION_CACHE 覆盖）。

    放在 browser_data/ 下（bind 挂载、跨重启持久），只写一个 4 段版本号。
    """
    override = str(os.environ.get("XY_BROWSER_VERSION_CACHE") or "").strip()
    if override:
        return override
    return os.path.join("browser_data", ".browser_engine_version")


def _remember_engine_version(version: str) -> None:
    """探测成功时把版本写盘，供下次探测失败时兜底（失败只记日志，不影响主链路）。"""
    text = normalize_version(version)
    if not text:
        return
    try:
        path = engine_version_cache_path()
        parent = os.path.dirname(path)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    except Exception as exc:  # noqa: BLE001
        logger.debug(f"记录引擎版本失败（不影响运行）: {exc}")


def _load_cached_engine_version() -> str:
    """读取上次成功探测到的引擎版本；没有/不合法返回空串。"""
    try:
        with open(engine_version_cache_path(), "r", encoding="utf-8") as fh:
            return normalize_version(fh.read().strip())
    except Exception:
        return ""


def build_user_agent(full_version: str, family: str = "chrome") -> str:
    """按浏览器家族拼 User-Agent（Windows 桌面）。"""
    version = normalize_version(full_version) or FALLBACK_VERSION
    if str(family or "").strip().lower() == "edge":
        return (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            f"(KHTML, like Gecko) Chrome/{version} Safari/537.36 Edg/{version}"
        )
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{version} Safari/537.36"
    )


def build_client_hint_profile(
    user_agent: str,
    *,
    family: str = "",
    is_mobile: bool = False,
    platform: str = "Windows",
) -> Dict[str, Any]:
    """由 User-Agent 派生完整 Client Hints 画像。

    返回值与旧 `XianyuSliderStealth._build_client_hint_profile` 完全同形，
    有头/无头/CDP/Python 请求四处共用同一份 —— 这是"指纹同源"的落点。
    """
    ua_text = str(user_agent or "")
    match = re.search(r"Chrome/(\d+(?:\.\d+){0,3})", ua_text)
    full_version = match.group(1) if match else FALLBACK_VERSION
    major_version = full_version.split(".", 1)[0]

    family_text = str(family or "").strip().lower()
    if family_text not in ("chrome", "edge"):
        family_text = "edge" if re.search(r"Edg/", ua_text) else "chrome"

    brands = [{"brand": _GREASE_BRAND, "version": _GREASE_VERSION}]
    full_version_list = [{"brand": _GREASE_BRAND, "version": "8.0.0.0"}]
    sec_ch_ua_parts = [f'"{_GREASE_BRAND}";v="{_GREASE_VERSION}"']

    if family_text == "edge":
        brands.extend([
            {"brand": "Chromium", "version": major_version},
            {"brand": "Microsoft Edge", "version": major_version},
        ])
        full_version_list.extend([
            {"brand": "Chromium", "version": full_version},
            {"brand": "Microsoft Edge", "version": full_version},
        ])
        sec_ch_ua_parts.extend([
            f'"Chromium";v="{major_version}"',
            f'"Microsoft Edge";v="{major_version}"',
        ])
    else:
        brands.extend([
            {"brand": "Chromium", "version": major_version},
            {"brand": "Google Chrome", "version": major_version},
        ])
        full_version_list.extend([
            {"brand": "Chromium", "version": full_version},
            {"brand": "Google Chrome", "version": full_version},
        ])
        sec_ch_ua_parts.extend([
            f'"Chromium";v="{major_version}"',
            f'"Google Chrome";v="{major_version}"',
        ])

    return {
        "userAgent": ua_text,
        "fullVersion": full_version,
        "majorVersion": major_version,
        "brands": brands,
        "fullVersionList": full_version_list,
        "secChUa": ", ".join(sec_ch_ua_parts),
        "secChUaMobile": "?1" if is_mobile else "?0",
        "secChUaPlatform": f'"{platform or "Windows"}"',
        "platform": platform or "Windows",
        "platformVersion": "10.0.0",
        "architecture": "x86",
        "bitness": "64",
        "mobile": bool(is_mobile),
        "model": "",
        "wow64": False,
    }


# 滑块画像池（kernel/slider_stealth 的 browser_profiles）里 `platform` 字段的取值，
# 与 sec-ch-ua-platform 的映射 —— 只在这里维护一份。
_POOL_PLATFORM_BY_CH_PLATFORM = {
    "windows": "Win32",
    "macos": "MacIntel",
    "linux": "Linux x86_64",
}


def pool_platform_tag(local_info: Optional[Dict[str, Any]] = None) -> str:
    """滑块画像池应选用的 platform 标签（与 sec-ch-ua-platform 同源）。

    ★ 2026-10-02（P0）新增：画像池此前按**宿主 OS** 过滤（os.name == 'nt'），
    而本模块产出的 UA / sec-ch-ua-platform 恒为 Windows ⇒ Linux 容器里 6 个画像中的
    2 个 mac（idx 4/5）仍会被选中：同一浏览器 UA=Windows NT 10.0 而
    navigator.platform=MacIntel（生产快照实测
    logs/slider_debug/言情诗心_hard_block_page_20261002_142902_451396.json）。
    画像池的过滤条件必须与这里同源，而不是与宿主 OS 相关。
    """
    presented = str(resolve_browser_identity(local_info).get("platform") or "Windows")
    return _POOL_PLATFORM_BY_CH_PLATFORM.get(presented.strip().lower(), "Win32")


def detect_identity_conflict(user_agent: str, platform: str) -> str:
    """返回 UA 与 JS 层 platform 的矛盾描述；两者一致时返回空串。

    用作运行时守卫：画像池与身份真源若再次分叉，这条日志会直接指出哪两面不一致。
    """
    ua_text = str(user_agent or "")
    platform_text = str(platform or "")
    expected = ""
    if "Windows NT" in ua_text:
        expected = "Win32"
    elif "Macintosh" in ua_text or "Mac OS X" in ua_text:
        expected = "MacIntel"
    elif "Linux" in ua_text and "Android" not in ua_text:
        expected = "Linux x86_64"
    if expected and platform_text and platform_text != expected:
        return f"UA 声明 {expected}，但 platform={platform_text}"
    return ""


def resolve_user_agent(local_info: Optional[Dict[str, Any]] = None) -> str:
    """便捷入口：只要 UA 字符串（带进程内缓存，重复调用无成本）。

    ★ 2026-10-02：全仓业务请求（aiohttp 头 / Playwright new_context）统一走这里。
    修复前同一账号在平台侧同时呈现 Chrome/120、133、138、139 四种身份（审计实测），
    与模块头部记录的"指纹分裂"同源。
    刻意**不**并入的两类：滑块画像池（kernel/slider_stealth 的 browser_profiles，
    多画像机制且 profile_id 与持久化目录绑定）、WS /reg 的钉钉 IM 客户端 ua。
    """
    return resolve_browser_identity(local_info).get("userAgent") or build_user_agent(
        FALLBACK_VERSION, "chrome"
    )


def resolve_browser_identity(local_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """解析当前应当使用的浏览器身份（本机浏览器 > 引擎 > 兜底）。

    Args:
        local_info: `_detect_local_browser_info()` 的结果（可空）。

    Returns:
        含 `userAgent` / `secChUa` / `brands` / `fullVersion` / `family` / `source` 的字典。
    """
    info = dict(local_info or {})
    family = str(info.get("family") or "").strip().lower()
    if family not in ("chrome", "edge"):
        family = "chrome"

    version = normalize_version(info.get("version"))
    source = "local_browser"
    if not version:
        version = detect_engine_version()
        source = "playwright_engine"
    if not version:
        # ★ U-1（2026-10-02）：探测失败时**先用上次成功探测到的版本**，而不是写死的常量。
        #   否则会出现"token 请求说 Chrome/139、滑块浏览器实际是 147"的分裂 ——
        #   正是上游 bde458ac 花 22 处改动去消灭、且被 issue #62 判定为
        #   "验证通过却被 FAIL_SYS_USER_VALIDATE 拒"的那类成因。
        version = _load_cached_engine_version()
        if version:
            source = "cached_engine"
            _log_identity_degraded_once(
                "cached_engine",
                f"浏览器引擎版本探测失败，改用上次成功探测值 {version}（source=cached_engine）；"
                f"若该值与真实引擎不符，会出现指纹分裂，请检查 PLAYWRIGHT_BROWSERS_PATH 与 chromium 可执行权限",
            )
    if not version:
        version = FALLBACK_VERSION
        source = "fallback"
        # ★ 落到写死常量是**最后手段**：这时 HTTP 身份与滑块浏览器很可能不一致，必须显式告警。
        _log_identity_degraded_once(
            "fallback",
            f"浏览器版本探测与缓存都不可用，使用兜底版本 {FALLBACK_VERSION}（source=fallback）——"
            f"该值与真实引擎不一致会造成指纹分裂，请尽快修复探测链路",
        )

    user_agent = build_user_agent(version, family)
    profile = build_client_hint_profile(user_agent, family=family)
    profile.update({"family": family, "source": source})
    return profile


def apply_browser_identity(
    headers: Optional[Dict[str, Any]] = None,
    local_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """把唯一真源的 UA / Client Hints 写进一份请求头字典（就地修改并返回）。

    ★ 2026-10-02 复审收口（F-1 补漏）：本仓仍有若干路径直接复制 global_config.yml 的
    DEFAULT_HEADERS（会话创建 / 轻量会话保活 / 通用 mtop）。那份配置写死 Chrome/133，
    而 token 请求与滑块浏览器已是 Chrome/147 —— 同一账号在平台侧同时呈现两套身份，
    正是上游 issue #62 判定的"验证通过却被 FAIL_SYS_USER_VALIDATE 拒"的那类成因。
    凡"以账号身份直接对平台发请求"的头，都必须经过这里收口。

    Args:
        headers: 待覆写的请求头字典；None 时新建。大小写不敏感地覆盖同名键。
        local_info: `_detect_local_browser_info()` 的结果（可空）。

    Returns:
        同一个字典对象（已写入 user-agent / sec-ch-ua* 的真源值）。
    """
    target = headers if isinstance(headers, dict) else {}
    identity = resolve_browser_identity(local_info)
    canonical = {
        'user-agent': identity.get('userAgent') or resolve_user_agent(local_info),
        'sec-ch-ua': identity.get('secChUa') or '',
        'sec-ch-ua-mobile': identity.get('secChUaMobile') or '?0',
        'sec-ch-ua-platform': identity.get('secChUaPlatform') or '"Windows"',
    }
    for key in list(target.keys()):
        if str(key).strip().lower() in canonical:
            del target[key]
    target.update(canonical)
    return target

