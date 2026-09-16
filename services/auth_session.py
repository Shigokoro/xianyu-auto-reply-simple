"""services/auth_session.py —— 登录成功路径的会话载荷与文案（方案 C3 第五刀·第 4/14 段）。

/login（208 行）里有**三处**成功块，逐字面重复同一套动作：

    ① 用户名 + 密码        （第 4 段接入）
    ② 邮箱 + 密码          （第 4 段接入）
    ③ 邮箱 + 验证码        （★ 第 14 段补 —— 第 4 段只找到两处，
                            第三处仍在手搓 SESSION_TOKENS 字典与字面量「登录成功」）

第 4 段的原文如下（当时的判断是两处）：

/login（229 行）里有**两处逐字面重复**的成功块（用户名登录 / 邮箱密码登录）：

    user_is_admin = user.get("is_admin", False)
    token = generate_token()
    SESSION_TOKENS[token] = {"user_id":…, "username":…, "is_admin":…, "timestamp": time.time()}
    if user_is_admin: logger.info(…登录成功（管理员）…)
    else:             logger.info(…登录成功 …)
    return LoginResponse(success=True, token=…, message="登录成功", user_id=…, username=…, is_admin=…)

三处必须保持一致（SESSION_TOKENS 的形状是**所有鉴权路径的契约**：/login 之后的每个请求都靠它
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


# 目前已知的三种登录入口（前缀 = kind 本身，"用户名" 除外）
LOGIN_KINDS = ("用户名", "邮箱", "验证码")


def success_log_text(user: Mapping[str, Any], client_ip: str, *, kind: str = "用户名") -> str:
    """登录成功的日志文案。kind: "用户名" | "邮箱" | "验证码"（决定前缀）。

    ★ 第 14 段修正：原实现是 `prefix = "" if kind == "用户名" else "邮箱"` ——
      把「非用户名」一律当成邮箱。第三处（邮箱验证码）接进来时会把日志写成
      「邮箱登录成功」，与真实的「验证码登录成功」对不上，排障时会误导。
      改成 `prefix = kind`（kind="邮箱" 时结果不变，已有调用点行为零变化）
      —— 同时把已知取值列进 LOGIN_KINDS 便于对账。
    """
    prefix = "" if kind == "用户名" else kind
    admin_suffix = "（管理员）" if user.get("is_admin", False) else " "
    return "【%s#%s】%s登录成功%s(IP: %s)" % (
        user["username"], user["id"], prefix, admin_suffix, client_ip)
