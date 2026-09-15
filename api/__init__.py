# api/ —— API 层（重写 reply_server.py，路由 128 → ~40，目标 ~4,500 行）
#
#   server.py          应用装配 / 生命周期
#   auth.py            认证（D4：单一 Web 登录账号，移除注册/验证码/邮件验证/找回密码）
#   routes_accounts.py
#   routes_orders.py
#   routes_delivery.py
#   routes_settings.py
#   routes_logs.py
#
# 已确定的删除面：9 条 /api/update/* 路由 + auto_updater.py（独立化必需）
