"""services/notification_send.py —— 测试通知的请求构造与结果文案（方案 C3 第五刀·第 13 段）。

POST /notification-templates/test（208 行）主体是一个 163 行的「按渠道类型分发」循环：
飞书 / 钉钉 / Bark / Telegram / 通用 webhook / Server酱³ / 邮件。aiohttp 那部分动不了，
但里面每一支的**请求体构造**与**失败文案**都是纯的，此前一行测试都没有：

  1. 飞书签名 —— HMAC-SHA256，**key = "时间戳\n密钥"、msg = 空**，再 base64。
     这个参数顺序看着别扭，但正是飞书文档给的算法（不是 hmac.new(key=secret) 那种写法）；
     协议细节最容易在重构时被「顺手改对」而改坏，所以本模块带了**已知答案向量**测试。
  2. 四种请求体（飞书 / 钉钉 / Telegram / 通用 webhook）与 Bark 的 URL 拼接。
  3. 八条失败文案 —— 形状统一为「渠道名 (原因)」，原因有常量也有带参数的。
  4. 结果信封 + 「所有渠道发送失败」的 detail。

★ 与 notification_preview.py（第 3 段，负责取测试数据与渲染模板）的分工：
  那个模块决定「发什么内容」，本模块决定「怎么发出去、失败怎么说」。

★ 邮件那支是**占位**（`邮件测试暂不支持`），不是漏写 —— 文案里写清楚了，别当成 bug 修。
"""
import base64
import hashlib
import hmac
import json
from typing import Any, Dict, List, Optional

TEST_NOTICE_TITLE = "测试通知"
TEST_NOTICE_PREFIX = "【测试通知】\n\n"

REASON_NO_WEBHOOK = "未配置webhook_url"
REASON_SC3_FAILED = "Server酱³发送失败，详见日志"
REASON_EMAIL_UNSUPPORTED = "邮件测试暂不支持"
REASON_UNSUPPORTED_TYPE = "不支持的渠道类型"


def test_text(template: Any) -> str:
    """所有渠道共用的正文前缀。

    ★ 第 11 轮前提复核修正：原文写「散在四处」，重新数改动前的版本是 **三处**
      （飞书 / 钉钉 / Telegram 各一次）。Bark 用的是**裸的**「测试通知」做路径段、
      通用 webhook 的 title 也是裸的 —— 它们不带【】前缀，当时被算进去了。
    """
    return TEST_NOTICE_PREFIX + str(template)


def parse_channel_config(raw: Any) -> Any:
    """渠道配置解析（字符串才 loads，其它原样返回）—— 与原实现逐字面一致。"""
    return json.loads(raw) if isinstance(raw, str) else raw


# ---------------- 飞书 ----------------

def feishu_sign(timestamp: str, secret: str) -> str:
    """飞书自定义机器人签名。

    ★ key 是 "时间戳\\n密钥"、msg 为空字节串 —— 这是飞书文档给的算法，
      不是常见的 hmac.new(key=secret, msg=string_to_sign)。重构时**不要顺手改对**。
    """
    string_to_sign = "%s\n%s" % (timestamp, secret)
    digest = hmac.new(string_to_sign.encode("utf-8"), "".encode("utf-8"),
                      digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def feishu_payload(template: Any, timestamp: str, sign: Optional[str] = None) -> Dict[str, Any]:
    """飞书请求体。★ sign 为空串时不带 sign 字段（原实现就是 if sign）。"""
    payload: Dict[str, Any] = {
        "msg_type": "text",
        "content": {"text": test_text(template)},
        "timestamp": timestamp,
    }
    if sign:
        payload["sign"] = sign
    return payload


# ---------------- 其它渠道 ----------------

def dingtalk_payload(template: Any) -> Dict[str, Any]:
    return {"msgtype": "text", "text": {"content": test_text(template)}}


def telegram_payload(chat_id: Any, template: Any) -> Dict[str, Any]:
    return {"chat_id": chat_id, "text": test_text(template)}


def telegram_url(bot_token: Any) -> str:
    return "https://api.telegram.org/bot%s/sendMessage" % bot_token


def webhook_payload(template: Any, template_type: Any) -> Dict[str, Any]:
    """通用 webhook 的请求体（★ 这里的 title 是裸的「测试通知」，不带【】前缀）。"""
    return {"title": TEST_NOTICE_TITLE, "content": template, "type": template_type}


def bark_url(server_url: Any, device_key: Any, template: Any) -> str:
    """Bark：路径里带 URL 编码后的正文（★ 用 quote，未编码的 / 会被当路径分隔符）。

    ★ 2026-09-17 修：原来写 quote(str(template))，而 quote 默认 safe='/' ——
      正文里出现 / 时**不会**被编码，Bark 会把正文当成多级路径切开。这里显式 safe=''。
    """
    import urllib.parse
    return "%s/%s/测试通知/%s" % (
        server_url, device_key, urllib.parse.quote(str(template), safe=''))


# ---------------- 失败文案 ----------------

def channel_failed(channel_name: Any, reason: Any) -> str:
    """八条失败文案的统一形状：渠道名 (原因)。"""
    return "%s (%s)" % (channel_name, reason)


def http_reason(status: Any) -> str:
    return "HTTP %s" % status


def http_reason_with_body(status: Any, body: Any) -> str:
    """飞书那支多带 50 字响应体（★ 其它支不带，别统一）。"""
    return "HTTP %s: %s" % (status, str(body)[:50])


def feishu_reason(resp_json: Dict[str, Any], resp_text: Any) -> Any:
    """飞书业务码非 0 时的原因：优先取响应里的 msg，没有就截 50 字正文。"""
    return resp_json.get("msg", str(resp_text)[:50])


def exception_reason(exc: BaseException) -> str:
    """★ 第 B-1 处顺手修过的坑：TimeoutError / CancelledError 的 str(e) 是空串，
    原来会渲染成「渠道名 ()」，操作者看不到任何原因；空串时退回异常类名。"""
    return str(exc) or type(exc).__name__


# ---------------- 结果信封 ----------------

def all_ok(success_channels: List[Any], failed_channels: List[Any]) -> Dict[str, Any]:
    return {
        "success": True,
        "message": "测试通知发送成功: %s" % ", ".join(success_channels),
        "success_channels": success_channels,
        "failed_channels": failed_channels,
    }


def all_failed_message(failed_channels: List[Any]) -> str:
    """全失败时抛 HTTPException(400) 的 detail（不是字面量，故不受 error_details 门禁约束）。"""
    return "所有渠道发送失败: %s" % ", ".join(failed_channels)
