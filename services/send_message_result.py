"""services/send_message_result.py —— 对外发消息 API 的**结果文案**（方案 C3 第五刀·第 12 段）。

/send-message 是**对外 API**（秘钥鉴权，第三方可直接调用），它返回的每一句话都会被
调用方看到。第 6 段收口了「前置校验」那一段（参数清洗 / 必填判定 / 秘钥文案），
本段收口**发出去之后**那一段 —— 六条文案此前散在五个 return 里，一行测试都没有：

    账号实例不存在或未连接，请检查账号状态
    账号WebSocket连接状态异常(<状态>)，请等待重连
    账号WebSocket连接未就绪，请等待重连
    消息发送成功
    发送消息失败，请稍后重试      （两处：HTTPException 的 detail 兜底 + 兜底 except）
    <HTTPException.detail>        （原样透传，为空才用上面那条兜底）

★ 与 delivery_preflight / delivery_result 同一分法：前置判定一个模块、结果文案一个模块。
★ 只搬文案，**不动**两处 except 里的 `'clean_param' in locals()` 守卫 ——
  那是防「clean_param 还没绑定就抛异常」的兜底，属于异常路径的写法，
  改它等于改行为，超出「抽纯函数」的范围（已在测试里原样钉住）。
"""
from typing import Any

MSG_NO_INSTANCE = "账号实例不存在或未连接，请检查账号状态"
MSG_WS_STATE_ABNORMAL_TPL = "账号WebSocket连接状态异常(%s)，请等待重连"
MSG_WS_NOT_READY = "账号WebSocket连接未就绪，请等待重连"
MSG_SEND_OK = "消息发送成功"
MSG_SEND_FAILED = "发送消息失败，请稍后重试"


def no_instance() -> str:
    """XianyuLive.get_instance 拿不到实例。"""
    return MSG_NO_INSTANCE


def ws_state_abnormal(state_value: Any) -> str:
    """connection_state 不是 CONNECTED（文案里带上原始状态值，便于调用方排查）。"""
    return MSG_WS_STATE_ABNORMAL_TPL % state_value


def ws_not_ready() -> str:
    """connection_state 正常但 ws 对象还没建起来。"""
    return MSG_WS_NOT_READY


def send_ok() -> str:
    return MSG_SEND_OK


def send_failed() -> str:
    return MSG_SEND_FAILED


def rejected_detail(detail: Any) -> str:
    """HTTPException 分支：detail 原样透传，为空（None/''）才用兜底文案。

    ★ 原实现是 `str(e.detail or "发送消息失败，请稍后重试")`：注意 or 的语义 ——
      detail 为 None 或空串都走兜底，而 0/False 这类值也走兜底（虽然实际不会是它们）。
    """
    return str(detail or MSG_SEND_FAILED)
