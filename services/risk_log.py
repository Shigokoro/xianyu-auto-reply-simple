"""services/risk_log.py —— 风控日志记账的公共形状（方案 C3 第五刀·第 9 段）。

reply_server 里每一处风控日志写入都长成同一个样子：

    risk_log_started_at = time.time()
    ...
    db_manager.add_risk_control_log(
        ...,
        session_id=risk_session_id,
        trigger_scene='<某种场景>',
        event_meta=_build_risk_event_meta({...}))
    ...
    db_manager.update_risk_control_log(
        ...,
        session_id=risk_session_id,
        trigger_scene='<同一种场景>',
        duration_ms=max(0, int((time.time() - risk_log_started_at) * 1000)),
        event_meta=_build_risk_event_meta({...}))

第 8 段把扫码刷新那一条路由的 3 处收了口，但**同一族里还有 6 处**（
process_qr_login_cookies 的 1 处 add + 5 处 update），密码登录族另有 2 处。
本模块把其中跨家族都成立的两件事提出来：

  1. duration_ms()      —— 耗时换算，含原实现就有的 max(0, ...) 时钟回拨保护；
  2. common_kwargs()    —— session_id / trigger_scene / event_meta 这三个键。

★ 场景常量集中在这里，避免同一条链路的「开始」与「结束」写成两个不同的字符串 ——
  那会让风控日志按场景聚合时对不上。（有测试钉住同族写入用的是同一个常量。）

★ services 层不反向依赖 reply_server：event_meta 仍由调用方用 _build_risk_event_meta 或
  各自的 *_event_meta 构造函数产出后注入。
"""
from typing import Any, Dict, Optional

# ---- 触发场景（写库字面量，改动等于改历史数据的归类）----
TRIGGER_SCENE_QR_LOGIN = "qr_login"
TRIGGER_SCENE_MANUAL_QR_REFRESH = "manual_qr_refresh"
TRIGGER_SCENE_MANUAL_PASSWORD_REFRESH = "manual_password_refresh"


def duration_ms(started_at: float, now: float) -> int:
    """耗时毫秒。max(0, ...) 是原实现就有的时钟回拨保护，别删。"""
    return max(0, int((now - started_at) * 1000))


def common_kwargs(session_id: Any, trigger_scene: str,
                  event_meta: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """add / update_risk_control_log 的公共三键（原代码每处各抄一遍）。"""
    return {
        "session_id": session_id,
        "trigger_scene": trigger_scene,
        "event_meta": event_meta,
    }
