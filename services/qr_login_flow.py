"""services/qr_login_flow.py —— 扫码登录流程的纯函数边界（方案 C3 第五刀·第 8 段）。

本段覆盖 reply_server.py 里相邻的两条扫码登录路由：

**GET /qr-login/check/{session_id}（124 行）**
主体是「非阻塞抢锁 + 起后台任务」的编排，但「记录 -> 回复体」的映射在文件里写了三遍，
其中前两处（进锁前 / 拿到锁后的双重检查）**逐字节相同**：

  1. processed_response(record)              —— 前两处共用；
  2. pending_response(record, status_info)   —— 第三处（末尾「后台处理是否已完成」）。

★ 1 与 2 的形状**故意不同，不能合并**（合并就会改行为）：
  2 的完成分支以 status_info 为基底、只覆盖 status/account_info，
  **不带** already_processed，且 account_info 缺省为 {} 而不是 None。

**POST /qr-login/refresh-cookies（123 行）**
三处 db_manager.update_risk_control_log(...) 逐字面抄了同样的公共 kwargs，
只有 processing_status / result_code / 文案不同：

  3. risk_log_common_kwargs(...) + risk_log_duration_ms(started_at, now)；
  4. 六个响应信封（含用户可见文案）与一条错误信息截断规则。

★ services 层不反向依赖 reply_server / db：event_meta 由调用方用
  _build_risk_event_meta(...) 构建后注入，时钟由调用方传入（单测可注入固定值）。

第 9 段追加：process_qr_login_cookies 里还有同族的 1 处 add + 5 处 update，
公共件（duration_ms / 三键 kwargs / 场景常量）上移到 services/risk_log.py，
本模块转发旧名保持第 8 段的调用点与用例不受影响；qr_login_event_meta 提供那六处的
两种 event_meta 形状（等价于 _build_risk_event_meta：只放非 None 键）。
"""
from typing import Any, Dict, Optional

from services import risk_log as _risk_log

# ---- GET /qr-login/check/{session_id} 的三条用户可见文案 ----
MSG_QR_SUCCESS = "扫码登录已完成"
MSG_QR_ALREADY_PROCESSED = "该会话已处理完成"
MSG_QR_CONFIRMED = "已确认，正在获取Cookie..."


def processed_response(record: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """「已处理完成」的记录 -> 直接回复体；记录不存在或尚未处理 -> None。

    对应原代码里进锁前与拿到锁后双重检查两处（两处逐字节相同）。
    """
    if not record or not record.get("processed"):
        return None
    if record.get("error"):
        return {"status": "error", "message": record["error"]}
    account_info = record.get("account_info")
    if account_info:
        return {
            "status": "success",
            "message": MSG_QR_SUCCESS,
            "account_info": account_info,
            "already_processed": True,
        }
    return {"status": "already_processed", "message": MSG_QR_ALREADY_PROCESSED}


def pending_response(record: Optional[Dict[str, Any]],
                     status_info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """后台扫码处理记录 -> 回复体；无记录或记录既不完成也不处理中 -> None。

    ★ 与 processed_response 的差别（与原实现逐字面对齐，勿合并）：
      - 完成分支以 status_info 为基底，只覆盖 status / account_info；
      - 不带 already_processed 字段，account_info 缺省为 {}；
      - 返回的是副本，不就地改调用方的 status_info（原实现改完即 return，等价）。
    """
    if not record:
        return None
    if record.get("processed") and not record.get("processing"):
        if record.get("error"):
            return {"status": "error", "message": record["error"]}
        merged = dict(status_info)
        merged["status"] = "success"
        merged["account_info"] = record.get("account_info", {})
        return merged
    if record.get("processing"):
        return {"status": "confirmed", "message": MSG_QR_CONFIRMED}
    return None


# ---- POST /qr-login/refresh-cookies 的信封与风控日志 ----
MSG_MISSING_QR_COOKIES = "缺少扫码登录cookie"
MSG_MISSING_COOKIE_ID = "缺少cookie_id"
MSG_REFRESH_OK = "真实cookie获取并保存成功"
MSG_REFRESH_FAILED = "获取真实cookie失败"
MSG_REFRESH_EXCEPTION_TPL = "刷新cookie失败: %s"

# ★ 第 9 段起场景常量统一住在 services/risk_log.py，这里转发保持既有调用点可用
TRIGGER_SCENE_MANUAL_QR_REFRESH = _risk_log.TRIGGER_SCENE_MANUAL_QR_REFRESH
TRIGGER_SCENE_QR_LOGIN = _risk_log.TRIGGER_SCENE_QR_LOGIN

# process_qr_login_cookies 的六处写入（一处 add + 五处 update）
RESULT_CODE_QR_COOKIE_REFRESH_STARTED = "qr_cookie_refresh_started"
RESULT_CODE_QR_COOKIE_REFRESH_SUCCESS = "qr_cookie_refresh_success"
RESULT_CODE_QR_COOKIE_TASK_NOT_STARTED = "qr_cookie_task_not_started"
RESULT_CODE_QR_COOKIE_MISSING_AFTER_REFRESH = "qr_cookie_missing_after_refresh"
RESULT_CODE_QR_COOKIE_REFRESH_FAILED = "qr_cookie_refresh_failed"
RESULT_CODE_QR_COOKIE_REFRESH_EXCEPTION = "qr_cookie_refresh_exception"
RESULT_CODE_REFRESH_STARTED = "manual_qr_refresh_started"
RESULT_CODE_REFRESH_SUCCESS = "manual_qr_refresh_success"
RESULT_CODE_REFRESH_FAILED = "manual_qr_refresh_failed"
RESULT_CODE_REFRESH_EXCEPTION = "manual_qr_refresh_exception"

# 异常路径写库前把错误信息截断（原实现只在这一处截断，失败分支写的是文案常量）
MAX_ERROR_MESSAGE_LEN = 200


def missing_qr_cookies() -> Dict[str, Any]:
    return {"success": False, "message": MSG_MISSING_QR_COOKIES}


def missing_cookie_id() -> Dict[str, Any]:
    return {"success": False, "message": MSG_MISSING_COOKIE_ID}


def refresh_ok(cookie_id: Any) -> Dict[str, Any]:
    return {"success": True, "message": MSG_REFRESH_OK, "cookie_id": cookie_id}


def refresh_failed() -> Dict[str, Any]:
    return {"success": False, "message": MSG_REFRESH_FAILED}


def refresh_exception(exc: Any) -> Dict[str, Any]:
    return {"success": False, "message": MSG_REFRESH_EXCEPTION_TPL % str(exc)}


def truncate_error_message(exc: Any) -> str:
    """异常路径落库的错误信息（原实现：str(e)[:200]）。"""
    return str(exc)[:MAX_ERROR_MESSAGE_LEN]


def risk_log_common_kwargs(session_id: str,
                           event_meta: Optional[Dict[str, Any]],
                           trigger_scene: str = TRIGGER_SCENE_MANUAL_QR_REFRESH) -> Dict[str, Any]:
    """风控日志公共 kwargs（第 8 段收口三处 update；第 9 段起转发到 services/risk_log.py）。"""
    return _risk_log.common_kwargs(session_id, trigger_scene, event_meta)


# 第 8 段落的公开名，第 9 段迁到 services/risk_log.py 后在此转发（调用点与用例不受影响）
risk_log_duration_ms = _risk_log.duration_ms


def qr_login_event_meta(account_id: Any,
                        is_new_account: Any,
                        task_restarted: Any = None,
                        token_prewarmed: Any = None) -> Dict[str, Any]:
    """process_qr_login_cookies 六处 event_meta 的两种形状。

    与 _build_risk_event_meta **严格等价**：最后统一丢掉值为 None 的键。
    ★ 两个固定键也要过这道过滤 —— 双跑对拍发现 is_new_account=None 时原实现会把该键删掉，
      只对可选键过滤的话这里就会多出一个 is_new_account: None（虽然线上恒为 bool，
      但等价性不该建立在「调用方不会传 None」这种假设上）。
    """
    meta: Dict[str, Any] = {"account_id": account_id, "is_new_account": is_new_account}
    if task_restarted is not None:
        meta["task_restarted"] = task_restarted
    if token_prewarmed is not None:
        meta["token_prewarmed"] = token_prewarmed
    return {key: value for key, value in meta.items() if value is not None}
