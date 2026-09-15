"""api/routes_notifications.py —— 通知渠道 CRUD（方案 C2 的第一个家族）。

迁移前：reply_server.py 里 5 条路由（装饰器 + 长签名 + docstring + user_id 取值
+ 404 判定 + 400 包装）。迁移后：一份 spec。响应形状逐字面保持：

| 操作 | 响应 | 失败 |
|---|---|---|
| GET  /notification-channels      | 透传 db 列表 | 异常 -> 500（全局出口） |
| POST /notification-channels      | {"msg":"notification channel created","id":N} | 异常 -> 400 |
| GET  /notification-channels/{id} | 透传渠道 | 不存在 -> 404「通知渠道不存在」 |
| PUT  /notification-channels/{id} | {"msg":"notification channel updated"} | 不存在 -> 404；异常 -> 400 |
| DEL  /notification-channels/{id} | {"msg":"notification channel deleted"} | 不存在 -> 404；异常 -> 500 |

模型（NotificationChannelIn/Update）、db_manager、get_current_user 都由 reply_server
在调用点注入 —— 不从 reply_server import，避免循环导入。

build() 与 register() 分开，是为了让 tests/test_api_family_specs.py 能直接拿到 spec，
按冻结的契约基线反查错误码与消息键（第一版把 500 写成 400 就是这么漏掉的）。
"""
from .crud import CrudSpec, register_crud


def build(db, create_model, update_model) -> CrudSpec:
    return CrudSpec(
        prefix="/notification-channels",
        tag="notification_channel",
        item="channel_id",
        list_items=lambda user_id: db.get_notification_channels(user_id),
        get_item=lambda user_id, channel_id: db.get_notification_channel(
            channel_id, user_id=user_id),
        create_item=lambda user_id, payload: db.create_notification_channel(
            payload.name, payload.type, payload.config, user_id),
        update_item=lambda user_id, channel_id, payload: db.update_notification_channel(
            channel_id, payload.name, payload.config, payload.enabled, user_id=user_id),
        delete_item=lambda user_id, channel_id: db.delete_notification_channel(
            channel_id, user_id=user_id),
        create_model=create_model,
        update_model=update_model,
        created_msg="notification channel created",
        updated_msg="notification channel updated",
        deleted_msg="notification channel deleted",
        not_found="通知渠道不存在",
    )


def register(app, auth_dep, db, create_model, update_model):
    return register_crud(
        app,
        build(db, create_model, update_model),
        auth_dep=auth_dep,
        db=db,
    )
