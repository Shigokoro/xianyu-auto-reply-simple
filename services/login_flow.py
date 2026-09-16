"""services/login_flow.py —— 登录与验证码入口的前置规则（方案 C3 第五刀·第 16 段）。

成功路径已在 services/auth_session.py（第 4/14 段）。本模块收口**它之前**那一层 ——
两条**安全相关**的纯规则，此前在多个路由里各写一遍、一行测试都没有：

  1. **客户端 IP 的取值链**（3 处：/captcha/generate、/captcha/check-required、/login）
        X-Forwarded-For 的**第一段** -> X-Real-IP -> TCP 对端 -> 'unknown'
     这个串是所有防暴力破解计数的键（check_ip_blocked / record_login_failure /
     get_response_delay 都按它累计）。取错了，攻击者伪造一个 XFF 头就能绕开封禁 ——
     而"取哪一段"是反向代理部署下的常见踩坑点（取最后一段 = 取到代理自己）。
     ★ 原表达式是 `a or b or c if cond else d`，Python 解析成 `(a or b or c) if cond else d`
       （条件表达式优先级低于 or）—— 所以 client 存在时结果可能是**空串**而不是 'unknown'。
       这里逐字面复刻该优先级，改成朴素的 if/elif 链会改变边界行为。

  2. **验证码开关的默认值**（3 处：/login、/login-captcha-settings、/api/login-captcha-enabled）
        系统设置没配过（None）时**默认开启**
     这是安全默认。三个站点里有两种写法（三目 / if-else），重构时若被写成"默认关闭"，
     登录页会静默失去验证码，而且没有任何测试会发现。

  3. 五条登录失败文案（用户可见）。前两条刻意**不区分**「用户不存在」与「密码错误」——
     避免账号枚举，别为了"提示更友好"把它们拆开。

★ 防暴力破解的执行链（record_login_failure / get_response_delay / asyncio.sleep /
  is_captcha_required / 账号锁定）**一字不动**留在路由 —— 带状态的链路，风险与收益不成比例
  （与第 4 段同一条边界）。
"""
from typing import Any, Optional

UNKNOWN_CLIENT_IP = "unknown"
CAPTCHA_ENABLED_TRUE = "true"

# ---- 登录失败文案（用户可见；前两条刻意不区分"用户不存在"与"密码错误"）----
MSG_BAD_CREDENTIALS = "用户名或密码错误"
MSG_BAD_EMAIL_CREDENTIALS = "邮箱或密码错误"
MSG_BAD_VERIFICATION_CODE = "验证码错误或已过期"
MSG_USER_NOT_FOUND = "用户不存在"
MSG_INVALID_LOGIN_INFO = "请提供有效的登录信息"


def client_ip(x_forwarded_for: Optional[str], x_real_ip: Optional[str],
              peer_host: Optional[str], client_present: bool) -> str:
    """客户端 IP 取值链。

    ★ 复刻原表达式的优先级：`xff_first or real_ip or peer_host` **先算**，
      再由 `client_present` 决定要不要用它 —— 所以三者全空且 client 存在时，
      结果是空串（不是 'unknown'）。'unknown' 只在 request.client 为 None 时出现。
    """
    if client_present:
        first_hop = (x_forwarded_for or "").split(",")[0].strip()
        return first_hop or x_real_ip or peer_host
    return UNKNOWN_CLIENT_IP


def captcha_enabled(setting_value: Any) -> bool:
    """登录验证码是否开启（系统设置没配过时**默认开启** —— 安全默认，别改成默认关闭）。"""
    if setting_value is None:
        return True
    return setting_value == CAPTCHA_ENABLED_TRUE
