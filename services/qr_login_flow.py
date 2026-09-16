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
"""
from typing import Any, Dict, Optional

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

TRIGGER_SCENE_MANUAL_QR_REFRESH = "manual_qr_refresh"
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
                           event_meta: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """三处 update_risk_control_log 的公共 kwargs（原代码三处各抄一遍）。"""
    return {
        "session_id": session_id,
        "trigger_scene": TRIGGER_SCENE_MANUAL_QR_REFRESH,
        "event_meta": event_meta,
    }


def risk_log_duration_ms(started_at: float, now: float) -> int:
    """耗时毫秒：max(0, ...) 是原实现就有的时钟回拨保护，别删。"""
    return max(0, int((now - started_at) * 1000))
