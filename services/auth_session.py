"""services/auth_session.py —— 登录成功路径的会话载荷与文案（方案 C3 第五刀·第 4 段）。

/login（229 行）里有**两处逐字面重复**的成功块（用户名登录 / 邮箱密码登录）：

    user_is_admin = user.get("is_admin", False)
    token = generate_token()
    SESSION_TOKENS[token] = {"user_id":…, "username":…, "is_admin":…, "timestamp": time.time()}
    if user_is_admin: logger.info(…登录成功（管理员）…)
    else:             logger.info(…登录成功 …)
    return LoginResponse(success=True, token=…, message="登录成功", user_id=…, username=…, is_admin=…)

两处必须保持一致（SESSION_TOKENS 的形状是**所有鉴权路径的契约**：/login 之后的每个请求都靠它
取 user_id / is_admin）。此前没有任何测试钉住它 —— 改一处忘另一处就会让"邮箱登录进去的人
看不到管理员菜单"这类问题只在一半入口出现。

★ 本段**只抽成功路径**。失败路径（record_login_failure / get_response_delay 的异步延迟 /
  is_captcha_required / 账号锁定）一字不动 —— 那是防暴力破解链路，风险与收益不成比例。

★ 逐字面保留原代码的一个排版怪癖（测试里已钉死）：
    管理员：…登录成功（管理员）(IP: x)     ← （管理员）与 (IP 之间**没有**空格
    非管理员：…登录成功 (IP: x)            ← 登录成功与 (IP 之间**有**一个空格
"""
from typing import Any, Dict, NamedTuple, Mapping

LOGIN_SUCCESS_MESSAGE = "登录成功"


class LoginSuccess(NamedTuple):
    """一次成功登录需要落地的全部字段（形状即契约）。"""

    token: str
    session: Dict[str, Any]
    user_id: Any
    username: Any
    is_admin: Any


def success_payload(user: Mapping[str, Any], *, token: str, timestamp: float) -> LoginSuccess:
    """构造会话条目与响应字段（原代码两处成功块的逐字面等价物）。"""
    user_is_admin = user.get("is_admin", False)
    session = {
        "user_id": user["id"],
        "username": user["username"],
        "is_admin": user_is_admin,
        "timestamp": timestamp,
    }
    return LoginSuccess(
        token=token,
        session=session,
        user_id=user["id"],
        username=user["username"],
        is_admin=user_is_admin,
    )


def success_log_text(user: Mapping[str, Any], client_ip: str, *, kind: str = "用户名") -> str:
    """登录成功的日志文案。kind: "用户名" | "邮箱"（决定是否有"邮箱"前缀）。"""
    prefix = "" if kind == "用户名" else "邮箱"
    admin_suffix = "（管理员）" if user.get("is_admin", False) else " "
    return "【%s#%s】%s登录成功%s(IP: %s)" % (
        user["username"], user["id"], prefix, admin_suffix, client_ip)
