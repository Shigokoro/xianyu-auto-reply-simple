"""services/password_login_flow.py —— 账号密码登录族的信封、会话终态与过期判据
（方案 C3 第五刀·第 10 段）。

族内三条路由：

    POST /password-login                      （118 行）
    GET  /password-login/check/{session_id}   （ 87 行）
    POST /password-login/cancel/{session_id}  （ 48 行）

抽出的都是无 IO 的判定与对外文案：

  1. **会话过期判据**（check 路由开头的清理）：终态后 300 秒、或创建后 3600 秒。
     两个阈值原先直接以字面量写死在列表推导里、一行注释都没有，现在是有名字的常量。
  2. **终态与「终态回退」判据**：PASSWORD_LOGIN_TERMINAL_STATUSES 由这里做唯一真源
     （原先定义在 reply_server 的常量区，被三处判据引用）。
  3. **check 路由的 status -> 回复体映射**：五个分支键集各不相同。
  4. **三条路由的全部信封**（用户可见文案是对外契约）。

★ services 层不反向依赖 reply_server：会话字典由调用方传入，这里**只读不改**。
"""
from typing import Any, Dict, Optional

# ---- 会话终态（唯一真源；reply_server 的 PASSWORD_LOGIN_TERMINAL_STATUSES 从这里取）----
TERMINAL_STATUSES = frozenset({'success', 'failed', 'cancelled'})

# 终态后保留 5 分钟，够前端把最后一次结果取走；
# 非终态会话兜底留 1 小时（防止前端再没来轮询时字典无限增长）。
TERMINAL_SESSION_TTL_SECONDS = 300
SESSION_TTL_SECONDS = 3600

MSG_SESSION_NOT_FOUND = '会话不存在或已过期'
MSG_SESSION_FORBIDDEN = '无权限访问该会话'
MSG_SESSION_ENDED = '会话已结束'
MSG_LOGIN_CANCELLED = '登录已取消'
MSG_LOGIN_PROCESSING = '登录处理中，请稍候...'
MSG_LOGIN_STARTED = '登录任务已启动，请等待...'
MSG_CANCEL_REASON = '用户取消登录'
MSG_DEFAULT_FAILURE = '登录失败'
DEFAULT_VERIFICATION_TYPE = '身份验证'


def normalize_status(status: Any) -> str:
    """会话状态归一化（原实现：str(x or '').strip().lower()）。"""
    return str(status or '').strip().lower()


def is_terminal(status: Any) -> bool:
    return normalize_status(status) in TERMINAL_STATUSES


def is_terminal_rollback(current_status: Any, next_status: Any) -> bool:
    """终态是否被改成了**另一个**状态（同状态重复写允许，用于补字段）。"""
    current = normalize_status(current_status)
    return current in TERMINAL_STATUSES and normalize_status(next_status) != current


def is_expired_session(session: Optional[Dict[str, Any]], now: float) -> bool:
    """check 路由开头的清理判据：终态超 300 秒，或创建超 3600 秒。

    ★ 与原实现逐字面对齐：timestamp 用**直接取键**而不是 .get ——
      会话字典创建时必写该键，改成 .get 会把原本会暴露的 KeyError
      悄悄吞成「未过期」，那是行为改变而不是健壮性提升。
    """
    if not session:
        return False
    completed_at = session.get('completed_at')
    if completed_at and now - completed_at > TERMINAL_SESSION_TTL_SECONDS:
        return True
    return now - session['timestamp'] > SESSION_TTL_SECONDS


def status_response(session: Dict[str, Any]) -> Dict[str, Any]:
    """check 路由的 status -> 回复体映射（五个分支，键集各不相同）。

    ★ failed 分支的 log_with_user 留在调用方（本函数无副作用）。
    """
    status = session['status']

    if status == 'verification_required':
        screenshot_path = session.get('screenshot_path')
        verification_type = session.get('verification_type') or DEFAULT_VERIFICATION_TYPE
        return {
            'status': 'verification_required',
            'verification_url': session.get('verification_url'),
            'screenshot_path': screenshot_path,
            'qr_code_url': session.get('qr_code_url'),   # 保留兼容性
            'verification_type': verification_type,
            'message': ('需要%s，请查看验证截图' % verification_type) if screenshot_path
                       else ('需要%s，请点击验证链接' % verification_type),
        }

    if status == 'success':
        return {
            'status': 'success',
            'message': '账号 %s 登录成功' % session['account_id'],
            'account_id': session['account_id'],
            'is_new_account': session.get('is_new_account', False),
            'cookie_count': session.get('cookie_count', 0),
        }

    if status == 'failed':
        error_msg = session.get('error', MSG_DEFAULT_FAILURE)
        # error 与 message 都给，前端两条路都能取到（原注释如此）
        return {'status': 'failed', 'message': error_msg, 'error': error_msg}

    if status == 'cancelled':
        return {'status': 'cancelled', 'message': session.get('error') or MSG_LOGIN_CANCELLED}

    # 处理中（含未知状态，与原实现的 else 一致）
    return {'status': 'processing', 'message': MSG_LOGIN_PROCESSING}


# ---------------- POST /password-login 的信封 ----------------

def login_not_found(account_id: Any) -> Dict[str, Any]:
    return {'success': False, 'message': '未找到账号: %s' % account_id}


def login_no_permission() -> Dict[str, Any]:
    return {'success': False, 'message': '无权操作此账号'}


def login_no_credentials() -> Dict[str, Any]:
    return {'success': False, 'message': '该账号未配置用户名和密码，无法刷新Cookie'}


def login_manual_refresh_busy(account_id: Any) -> Dict[str, Any]:
    return {'success': False, 'message': '账号 %s 正在执行手动刷新，请稍候再试' % account_id}


def login_missing_fields() -> Dict[str, Any]:
    return {'success': False, 'message': '账号ID、登录账号和密码不能为空'}


def login_started(session_id: str) -> Dict[str, Any]:
    return {
        'success': True,
        'session_id': session_id,
        'status': 'processing',
        'message': MSG_LOGIN_STARTED,
    }


def login_exception(exc: Any) -> Dict[str, Any]:
    return {'success': False, 'message': '登录失败: %s' % str(exc)}


# ---------------- GET /password-login/check/{session_id} 的信封 ----------------

def check_not_found() -> Dict[str, Any]:
    return {'status': 'not_found', 'message': MSG_SESSION_NOT_FOUND}


def check_forbidden() -> Dict[str, Any]:
    return {'status': 'forbidden', 'message': MSG_SESSION_FORBIDDEN}


def check_error(exc: Any) -> Dict[str, Any]:
    return {'status': 'error', 'message': str(exc)}


# ---------------- POST /password-login/cancel/{session_id} 的信封 ----------------

def cancel_not_found() -> Dict[str, Any]:
    return {'success': False, 'status': 'not_found', 'message': MSG_SESSION_NOT_FOUND}


def cancel_forbidden() -> Dict[str, Any]:
    return {'success': False, 'status': 'forbidden', 'message': MSG_SESSION_FORBIDDEN}


def cancel_already_finished(current_status: str, session: Dict[str, Any]) -> Dict[str, Any]:
    return {
        'success': True,
        'status': current_status,
        'message': session.get('error') or MSG_SESSION_ENDED,
    }


def cancel_ok() -> Dict[str, Any]:
    return {'success': True, 'status': 'cancelled', 'message': MSG_LOGIN_CANCELLED}


def cancel_error(exc: Any) -> Dict[str, Any]:
    return {'success': False, 'status': 'error', 'message': str(exc)}
