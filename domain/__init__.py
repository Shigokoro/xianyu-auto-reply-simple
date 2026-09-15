# domain/ —— 域层（业务规则，目标替代 order_status_handler.py 等）
#
#   delivery.py      发货（硬门控 + 落地校验正确接线）
#   orders.py        订单状态（状态机 + 单一真相源）
#   order_detail.py  订单详情获取
#   reply.py         回复编排（调用 AI/黑白名单/过滤，默认关闭）
#
# 红线：
#   落地校验是一等公民 —— send_and_confirm() 返回"是否真正落会话"，发货与回复都必须用它
#   会话 ID 只信回执 —— cid 仅在 send_and_confirm 成功后才写缓存
