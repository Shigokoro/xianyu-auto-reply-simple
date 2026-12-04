"""services/delivery_unit.py —— 发货单元的数据形状与失败文案（方案 C3 第四刀）。

手动发货路由里有 10 处**手工拼装**的结构（下面列的是**三类**，不是两类）：

★ 第 11 轮前提复核修正：原文写「11 处…两台数据结构」，与它自己下面列的三条对不上。
  对着改动前的版本重新数：属于这三类的字典字面量共 **10** 处
  （判据：键集与 {status, rule_meta, card_id, delivery_unit_index} 有交集）。

  1) `rule_meta`（14 个键）—— 会被 `_build_delivery_send_groups`、
     `_mark_card_send_confirmed`、发货日志、以及路由末尾的进度统计共同消费；
  2) `prepared_units` 的条目（4 个键，其中 `rule_meta` 是上面那台）；
  3) `unit_results` 的条目（5 种 status：failed / card_sent / pending_finalize / finalized / waiting_session）。

★ 这两台结构的**键集本身就是契约**：API 响应的 `response_keys` 里能看到它们
  （契约门禁的基线里就有 card_id / rule_meta / delivery_unit_index …）。
  散在 11 处手写，任何一处漏键、写错键名，都要等某次真实发货或某次日志展示才暴露。

本模块全是纯函数：给定参数返回字典，不碰数据库/网络/日志。
"""
from typing import Any, Dict, List, Optional

# 单元状态（unit_results 的 status 取值；进度统计按这些字符串分类）
UNIT_FAILED = "failed"
UNIT_CARD_SENT = "card_sent"
UNIT_PENDING_FINALIZE = "pending_finalize"
UNIT_FINALIZED = "finalized"
UNIT_WAITING_SESSION = "waiting_session"

STEP_BUILD_FAILED = "第 %s 个发货单元发货步骤构建失败"
NO_RULE_MATCHED = "第 %s 个发货单元未匹配到发货规则，请检查卡券和发货规则配置"

# rule_meta 的键集合（顺序即原代码顺序；测试逐键断言）
RULE_META_KEYS = (
    "success", "rule_id", "rule_keyword", "card_id", "card_type", "match_mode",
    "order_spec_mode", "rule_spec_mode", "item_config_mode",
    "data_card_pending_consume", "data_line", "data_reservation_id",
    "data_reservation_status", "delivery_unit_index",
)


def step_build_failed(unit_index: Any) -> str:
    """发货步骤构建失败的文案。"""
    return STEP_BUILD_FAILED % unit_index


def no_rule_matched(unit_index: Any, failure_reason: Optional[str] = None) -> str:
    """未匹配到发货规则：优先用底层给的原因，否则用兜底文案。"""
    return failure_reason or NO_RULE_MATCHED % unit_index


def rule_meta(*, rule_id: Any = None, rule_keyword: Any = None, card_id: Any = None,
              card_type: Any = None, match_mode: Any = None, order_spec_mode: Any = None,
              rule_spec_mode: Any = None, item_config_mode: Any = None,
              data_card_pending_consume: Any = None, data_line: Any = None,
              data_reservation_id: Any = None, data_reservation_status: Any = None,
              unit_index: Any = None) -> Dict[str, Any]:
    """匹配成功后的规则元数据（键集与顺序与原代码一致）。"""
    return {
        "success": True,
        "rule_id": rule_id,
        "rule_keyword": rule_keyword,
        "card_id": card_id,
        "card_type": card_type,
        "match_mode": match_mode,
        "order_spec_mode": order_spec_mode,
        "rule_spec_mode": rule_spec_mode,
        "item_config_mode": item_config_mode,
        "data_card_pending_consume": data_card_pending_consume,
        "data_line": data_line,
        "data_reservation_id": data_reservation_id,
        "data_reservation_status": data_reservation_status,
        "delivery_unit_index": unit_index,
    }


def prepared_unit(unit_index: Any, delivery_steps: List[Any], card_type: Any,
                  meta: Dict[str, Any]) -> Dict[str, Any]:
    """待发送单元（prepared_units 的条目）。"""
    return {
        "unit_index": unit_index,
        "delivery_steps": delivery_steps,
        "card_type": card_type,
        "rule_meta": meta,
    }


def unit_failed(unit_index: Any, error: Optional[str]) -> Dict[str, Any]:
    return {"unit_index": unit_index, "status": UNIT_FAILED, "error": error}


def unit_card_sent(unit_index: Any) -> Dict[str, Any]:
    return {"unit_index": unit_index, "status": UNIT_CARD_SENT}


def unit_finalized(unit_index: Any) -> Dict[str, Any]:
    return {"unit_index": unit_index, "status": UNIT_FINALIZED}


def unit_waiting_session(unit_index: Any, error: Optional[str] = None) -> Dict[str, Any]:
    """会话ID暂不可用：等待重试，不是失败（不写失败日志、不消耗重试预算）。"""
    return {"unit_index": unit_index, "status": UNIT_WAITING_SESSION, "error": error}


_OMIT = object()          # 哨兵：区分"没传 error"与"显式传了 None"（原代码后者会带键）


def unit_pending_finalize(unit_index: Any, error: Any = _OMIT) -> Dict[str, Any]:
    """待补确认。

    原代码两种写法：{'unit_index': n, 'status': 'pending_finalize'}（不带 error）与
    {..., 'error': <可能是 None>}（带 error）。用哨兵保留这个差别 ——
    虽然目前只有 status 被读取，但键集是契约的一部分（见模块 docstring）。
    """
    item: Dict[str, Any] = {"unit_index": unit_index, "status": UNIT_PENDING_FINALIZE}
    if error is not _OMIT:
        item["error"] = error
    return item
