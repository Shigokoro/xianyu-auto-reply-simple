"""services/delivery_reason.py —— 发货日志原因的写入/解析（方案 C3 第三刀）。

为什么单独抽：发货日志的 reason 字段是**一对读写契约** ——

    写入方  format_reason()            手动发货路由（8 处调用）
                                       ★ 第 11 轮前提复核修正：原文写 9 处，重新数是 8
    读取方  extract_spec_mode_context() /delivery-logs/recent 展示时把模式信息摘出来

格式是「原因文本 [order_spec_mode=x, rule_spec_mode=y]」。
写入方多加一个空格、读取方正则改一个字符，日志页就会开始显示原始括号串 ——
而这种漂移**没有任何测试能发现**（两边原本都埋在各自的 async 路由里）。

抽成纯函数后，本模块的往返测试（test_services_delivery_reason.py）把两边钉在一起。
"""
import re
from typing import Any, Dict, Optional, Tuple

MODE_KEYS = ("order_spec_mode", "rule_spec_mode", "item_config_mode")
FALLBACK_REASON = "未提供发货日志原因"
_SUFFIX_PATTERN = re.compile(
    r"\[(?:[^\]]*?)(order_spec_mode=[^\],]+|rule_spec_mode=[^\],]+|item_config_mode=[^\],]+)(?:[^\]]*?)\]$"
)


def format_reason(reason: str, order_spec_mode: Optional[str] = None,
                  rule_spec_mode: Optional[str] = None,
                  item_config_mode: Optional[str] = None) -> str:
    """把模式信息以 [k=v, k=v] 后缀接到原因后面（与原实现逐字面一致）。

    三种模式都为空 -> 原样返回；
    原因里已经带了任一个模式键 -> 只取 strip 后的原因，不重复追加。
    """
    context_parts = []
    if order_spec_mode:
        context_parts.append("order_spec_mode=%s" % order_spec_mode)
    if rule_spec_mode:
        context_parts.append("rule_spec_mode=%s" % rule_spec_mode)
    if item_config_mode:
        context_parts.append("item_config_mode=%s" % item_config_mode)

    if not context_parts:
        return reason

    reason_text = (reason or "").strip() or FALLBACK_REASON
    if any(part.split("=")[0] + "=" in reason_text for part in context_parts):
        return reason_text
    return "%s [%s]" % (reason_text, ", ".join(context_parts))


def extract_spec_mode_context(reason: str) -> Tuple[str, Dict[str, Any]]:
    """从原因里摘出模式后缀；返回 (去掉后缀的原因, {模式键: 值或 None})。"""
    reason_text = (reason or "").strip()
    context: Dict[str, Any] = {key: None for key in MODE_KEYS}

    if not reason_text or "[" not in reason_text or "]" not in reason_text:
        return reason_text, context

    bracket_start = reason_text.rfind("[")
    bracket_end = reason_text.rfind("]")
    if bracket_start == -1 or bracket_end == -1 or bracket_end < bracket_start:
        return reason_text, context

    suffix = reason_text[bracket_start:bracket_end + 1]
    if not _SUFFIX_PATTERN.search(suffix):
        return reason_text, context

    for part in suffix[1:-1].split(","):
        key, _, value = part.strip().partition("=")
        if key in context and value:
            context[key] = value.strip()

    cleaned_reason = reason_text[:bracket_start].rstrip()
    return cleaned_reason or reason_text, context
