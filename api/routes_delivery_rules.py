"""api/routes_delivery_rules.py —— 自动发货规则 CRUD（方案 C2 第 2 个家族）。

与通知渠道家族的差异（全部用 spec 表达，不改工厂代码）：
  * 成功消息键是 message（不是 msg），且创建响应里 id 排在 message 之前；
  * 请求体是**裸 dict**（原代码 rule_data: dict），不是 Pydantic 模型；
  * 创建/更新前校验 card_id 对应卡券是否存在，不存在 -> 404「卡券不存在」
    （放在 callable 里抛 ApiError，工厂的 except ApiError: raise 会原样透出）；
  * ★ 异常路径返回 **500**，不是 400 —— 原代码这两条路由没有 try 包装，
    未捕获异常由全局出口变成 500。第一版我用了工厂默认的 400，
    是真实链路测试（POST 一个 card_id 为空的规则 -> 400）才发现的；
    契约基线里 POST/PUT /delivery-rules 的 raises 含 500、generic500_wrapped=True，
    现在由 tests/test_api_family_specs.py 按基线逐家族反查，不会再漏。
  * /delivery-rules/stats 是自定义响应，**不迁移**，留在 reply_server.py；
    工厂注册块必须排在它**之后**（否则 {rule_id} 会抢先匹配 stats -> 422），
    这由 tools/migrate_family.py 的「插入到最后一条被删路由处」保证。
"""
from .crud import CrudSpec, register_crud


def build(db) -> CrudSpec:
    from .errors import ApiError

    def _check_card(user_id, payload):
        card_id = payload.get("card_id")
        if card_id is not None and not db.get_card_by_id(card_id, user_id):
            raise ApiError(404, "卡券不存在")
        return card_id

    def create_item(user_id, payload):
        card_id = _check_card(user_id, payload)
        return db.create_delivery_rule(
            keyword=payload.get("keyword"),
            card_id=card_id,
            delivery_count=payload.get("delivery_count", 1),
            enabled=payload.get("enabled", True),
            description=payload.get("description"),
            user_id=user_id,
        )

    def update_item(user_id, rule_id, payload):
        card_id = _check_card(user_id, payload)
        return db.update_delivery_rule(
            rule_id=rule_id,
            keyword=payload.get("keyword"),
            card_id=card_id,
            delivery_count=payload.get("delivery_count", 1),
            enabled=payload.get("enabled", True),
            description=payload.get("description"),
            user_id=user_id,
        )

    return CrudSpec(
        prefix="/delivery-rules",
        tag="delivery_rule",
        item="rule_id",
        id_first=True,
        created_msg_key="message",
        list_items=lambda user_id: db.get_all_delivery_rules(user_id),
        get_item=lambda user_id, rule_id: db.get_delivery_rule_by_id(rule_id, user_id),
        create_item=create_item,
        update_item=update_item,
        delete_item=lambda user_id, rule_id: db.delete_delivery_rule(rule_id, user_id),
        create_model=dict,
        update_model=dict,
        created_msg="发货规则创建成功",
        updated_msg="发货规则更新成功",
        deleted_msg="发货规则删除成功",
        not_found="发货规则不存在",
        create_error_status=500,      # 原代码无 try 包装 -> 未捕获异常走全局 500
        update_error_status=500,
        delete_error_status=500,
    )


def register(app, auth_dep, db):
    return register_crud(app, build(db), auth_dep=auth_dep, db=db)
