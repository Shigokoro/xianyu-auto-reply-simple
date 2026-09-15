# store/ —— 数据层（从 db_manager.py 裁剪拆分，目标 ~4,500 行）
#
#   db.py        连接池 / 单实例锁 / 加解密 / 迁移
#   accounts.py  cookies / cookie_status          ★ 唯一 cookie 写入口（红线：单一写入口）
#   orders.py    orders / delivery_logs / delivery_finalization_states / delivery_rules
#   chats.py     chat_messages / conversation_cid_cache
#   settings.py  system_settings / user_settings / 通知模板
#
# DB schema 向后兼容：不删列、不改类型。
