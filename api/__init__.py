"""api/ —— L4 的 Web API 层（方案 C 的重写落点）。

约定：
  * 路由函数只做"解析入参 -> 调 service/domain -> 组装响应"，不写业务逻辑；
  * 错误统一走 api/errors.py 的出口，路由里不再手写 try/except + 500；
  * 契约由 tools/api_contract.py 冻结（路径/方法/鉴权/请求模型/响应键），
    每批重写完必须跑 contract check —— 213 条被前端调用的路由一条都不能少。

原 P2 阶段的目标布局（保留记录，逐步落位）：

  server.py          应用装配 / 生命周期
  auth.py            认证（D4：单一 Web 登录账号，移除注册/验证码/邮件验证/找回密码）
  routes_accounts.py
  routes_orders.py
  routes_delivery.py
  routes_settings.py
  routes_logs.py

★ 与计划的偏差（第 41 轮实测）：计划写的是「路由 128 → ~40、~4,500 行」，
  实际是 216 条路由 / 14,992 行，其中 213 条被前端调用。
  所以 C 的减行预期按实测下调为 −4,500~−6,500（详见 docs/S1-STATUS.md）。
"""
from . import errors  # noqa: F401

__all__ = ["errors"]
