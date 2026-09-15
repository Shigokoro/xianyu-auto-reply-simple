"""api/routes_cards.py —— 卡券 CRUD（方案 C2 第 3 个家族）。

迁移前：reply_server.py 里 5 条路由（GET/POST /cards、GET/PUT/DELETE /cards/{card_id}）共 127 行。
迁移后：一份 spec。响应形状**逐字面**保持：

| 操作 | 成功响应 | 失败 |
|---|---|---|
| GET  /cards           | 透传 db.get_all_cards(user_id) | 异常 -> 500（全局出口） |
| POST /cards           | {"id": N, "message": "卡券创建成功"} | 多规格校验 -> 400；异常 -> **500** |
| GET  /cards/{card_id} | 透传卡券 | 不存在 -> 404「卡券不存在」 |
| PUT  /cards/{card_id} | {"message": "卡券更新成功"} | 多规格校验 -> 400；不存在 -> 404；异常 -> 500 |
| DEL  /cards/{card_id} | {"message": "卡券删除成功"} | 不存在 -> 404；异常 -> 500 |

★ 为什么三个 error_status 都显式写 500（而不是吃工厂默认）：
  原代码 POST 的 400 只来自**多规格校验**这一条显式分支，其余异常走 except -> 500；
  PUT/DELETE 原文**没有 try**，未捕获异常由全局出口变 500。
  工厂的通用 except 只能有一个状态码 —— 校验分支改由 callable 里抛 ApiError(400, 文案)
  （工厂的 except ApiError: raise 会原样透出），通用路径则必须声明成 500。
  tests/test_api_family_specs.py 因此给本族加了**显式 error_status 覆盖**：
  它原有的启发式（raises 含 400 就当通用码是 400）在「try 内有 400 校验 + except 500」
  这种形状上会判错 —— 这是第三个家族才暴露出来的。

★ 与原实现的一处**已知差异**（不影响 HTTP 契约，但如实记录）：
  原 POST/PUT 里各有若干 log_with_user(...) 面板操作日志与 [DEBUG] logger 行，
  工厂不提供日志钩子（前两个家族同样如此），迁移后这些行不再产生。
  契约门禁与家族 spec 测试覆盖的是**响应键/错误码/文案**，不含日志。

★ 不迁移的兄弟路由：PUT /cards/{card_id}/image（multipart 上传 + 图片处理，
  响应含 image_url，形状不是标准 update），仍留在 reply_server.py。
"""
from .crud import CrudSpec, register_crud

MULTI_SPEC_ERROR = "多规格卡券必须提供规格名称和规格值"
CREATED_MSG = "卡券创建成功"
UPDATED_MSG = "卡券更新成功"
DELETED_MSG = "卡券删除成功"
NOT_FOUND = "卡券不存在"


def build(db) -> CrudSpec:
    from .errors import ApiError

    def _validate_multi_spec(payload):
        """原代码：if is_multi_spec and not (spec_name and spec_value): 400"""
        if payload.get("is_multi_spec"):
            if not payload.get("spec_name") or not payload.get("spec_value"):
                raise ApiError(400, MULTI_SPEC_ERROR)

    def create_item(user_id, payload):
        _validate_multi_spec(payload)
        is_multi_spec = payload.get("is_multi_spec", False)
        card_id = db.create_card(
            name=payload.get("name"),
            card_type=payload.get("type"),
            api_config=payload.get("api_config"),
            text_content=payload.get("text_content"),
            data_content=payload.get("data_content"),
            image_url=payload.get("image_url"),
            description=payload.get("description"),
            enabled=payload.get("enabled", True),
            delay_seconds=payload.get("delay_seconds", 0),
            is_multi_spec=is_multi_spec,
            spec_name=payload.get("spec_name") if is_multi_spec else None,
            spec_value=payload.get("spec_value") if is_multi_spec else None,
            spec_name_2=payload.get("spec_name_2") if is_multi_spec else None,
            spec_value_2=payload.get("spec_value_2") if is_multi_spec else None,
            user_id=user_id,
        )
        # 原代码的副作用：可选地顺带生成一条发货规则；失败只记日志，不影响卡券创建。
        if payload.get("generate_delivery_rule"):
            try:
                db.create_delivery_rule(
                    keyword=payload.get("name"),
                    card_id=card_id,
                    delivery_count=1,
                    enabled=True,
                    description="自动生成的发货规则 - 对应卡券: %s" % payload.get("name"),
                    user_id=user_id,
                )
            except Exception:
                pass
        return card_id

    def update_item(user_id, card_id, payload):
        _validate_multi_spec(payload)
        return db.update_card(
            card_id=card_id,
            name=payload.get("name"),
            card_type=payload.get("type"),
            api_config=payload.get("api_config"),
            text_content=payload.get("text_content"),
            data_content=payload.get("data_content"),
            image_url=payload.get("image_url"),
            description=payload.get("description"),
            enabled=payload.get("enabled", True),
            delay_seconds=payload.get("delay_seconds"),
            is_multi_spec=payload.get("is_multi_spec"),
            spec_name=payload.get("spec_name"),
            spec_value=payload.get("spec_value"),
            spec_name_2=payload.get("spec_name_2"),
            spec_value_2=payload.get("spec_value_2"),
            user_id=user_id,
        )

    return CrudSpec(
        prefix="/cards",
        tag="card",
        item="card_id",
        item_type=int,
        id_first=True,                    # {"id": N, "message": ...}
        created_msg_key="message",
        list_items=lambda user_id: db.get_all_cards(user_id),
        get_item=lambda user_id, card_id: db.get_card_by_id(card_id, user_id),
        create_item=create_item,
        update_item=update_item,
        delete_item=lambda user_id, card_id: db.delete_card(card_id, user_id),
        create_model=dict,
        update_model=dict,
        created_msg=CREATED_MSG,
        updated_msg=UPDATED_MSG,
        deleted_msg=DELETED_MSG,
        not_found=NOT_FOUND,
        create_error_status=500,
        update_error_status=500,
        delete_error_status=500,
    )


def register(app, auth_dep, db):
    return register_crud(app, build(db), auth_dep=auth_dep, db=db)
