"""api/crud.py —— 标准 CRUD 家族工厂（方案 C2）。

动机（第 41 轮实测）：216 条路由里有 127 条 <=32 行，其中 **78 条（1,379 行）**
形状是统一的「取 user_id -> 调 db_manager -> 返回 msg/id 字典 或 透传结果」，
却为每条都重复写了装饰器、长签名、docstring、user_id 取值、404 判定。

工厂把这 5 条路由压成一份 spec。**逐字面还原**原有行为：

| 操作 | 成功响应 | 失败 |
|---|---|---|
| GET  prefix            | 透传 list_items(user_id) | 异常 -> error 状态码 |
| GET  prefix/{item}     | 透传 get_item | None -> 404 |
| POST prefix            | {"msg": created_msg, "id": new_id} | 异常 -> create_error_status(默认 400) |
| PUT  prefix/{item}     | {"msg": updated_msg} | falsy -> 404；异常 -> update_error_status(默认 400) |
| DEL  prefix/{item}     | {"msg": deleted_msg} | falsy -> 404；异常 -> delete_error_status(默认 500) |

★ 默认值就是原代码最常见的写法，所以 spec 里只在"原代码不同"的地方显式覆盖；
  契约门禁（tools/api_contract.py）会盯着"错误码丢失/响应键丢失"，改错就变红。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional, Tuple

from fastapi import Depends
from loguru import logger

from .errors import ApiError


@dataclass
class CrudSpec:
    """一个 CRUD 家族的声明。callable 一律接收 user_id 在前。"""

    prefix: str
    tag: str
    item: str = "item_id"
    item_type: Any = int
    list_items: Optional[Callable] = None
    get_item: Optional[Callable] = None
    create_item: Optional[Callable] = None
    update_item: Optional[Callable] = None
    delete_item: Optional[Callable] = None
    create_model: Any = None
    update_model: Any = None
    created_msg: str = "created"
    updated_msg: str = "updated"
    deleted_msg: str = "deleted"
    not_found: str = "资源不存在"
    create_error_status: int = 400
    update_error_status: int = 400
    delete_error_status: int = 500
    created_id_key: str = "id"
    created_msg_key: str = "msg"
    id_first: bool = False          # 创建响应里 id 是否排在消息键之前（按家族原样）
    extra_routes: Tuple[Tuple[str, str, Callable], ...] = field(default_factory=tuple)


def _body(op: str, spec: CrudSpec) -> str:
    """按操作生成函数体源码（缩进 4 空格）。"""
    if op == "list":
        return "    return _spec.list_items(user_id)"
    if op == "get":
        return (
            "    item = _spec.get_item(user_id, " + spec.item + ")\n"
            "    if not item:\n"   # 与原代码 if not channel 的 falsy 语义一致
            "        raise ApiError(404, _spec.not_found)\n"
            "    return item"
        )
    if op == "create":
        pair = ("{_spec.created_id_key: new_id, _spec.created_msg_key: _spec.created_msg}"
                if spec.id_first else
                "{_spec.created_msg_key: _spec.created_msg, _spec.created_id_key: new_id}")
        return (
            "    try:\n"
            "        new_id = _spec.create_item(user_id, payload)\n"
            "        return " + pair + "\n"
            "    except ApiError:\n"
            "        raise\n"
            "    except Exception as e:\n"
            "        raise ApiError(_spec.create_error_status, str(e))"
        )
    if op == "update":
        return (
            "    try:\n"
            "        ok = _spec.update_item(user_id, " + spec.item + ", payload)\n"
            "    except ApiError:\n"
            "        raise\n"
            "    except Exception as e:\n"
            "        raise ApiError(_spec.update_error_status, str(e))\n"
            "    if not ok:\n"
            "        raise ApiError(404, _spec.not_found)\n"
            "    return {_spec.created_msg_key: _spec.updated_msg}"
        )
    if op == "delete":
        return (
            "    try:\n"
            "        ok = _spec.delete_item(user_id, " + spec.item + ")\n"
            "    except ApiError:\n"
            "        raise\n"
            "    except Exception as e:\n"
            "        raise ApiError(_spec.delete_error_status, str(e))\n"
            "    if not ok:\n"
            "        raise ApiError(404, _spec.not_found)\n"
            "    return {_spec.created_msg_key: _spec.deleted_msg}"
        )
    raise ValueError("unknown op: " + op)


def _sig(op: str, spec: CrudSpec) -> str:
    base = "current_user: Dict[str, Any] = Depends(_auth)"
    if op in ("list", "create"):
        if op == "create":
            return "payload: _create_model, " + base
        return base
    if op == "get":
        return spec.item + ": _item_type, " + base
    if op == "update":
        return spec.item + ": _item_type, payload: _update_model, " + base
    return spec.item + ": _item_type, " + base


def register_crud(app, spec: CrudSpec, auth_dep, db) -> list:
    """按 spec 注册路由；返回注册的 (method, path) 列表（便于测试与日志）。"""
    ns: Dict[str, Any] = {
        "Dict": Dict,
        "Any": Any,
        "Depends": Depends,
        "ApiError": ApiError,
        "_spec": spec,
        "_db": db,
        "_auth": auth_dep,
        "_item_type": spec.item_type,
        "_create_model": spec.create_model,
        "_update_model": spec.update_model,
    }
    registered = []
    ops = []
    if spec.list_items:
        ops.append(("list", "GET", spec.prefix))
    if spec.create_item:
        ops.append(("create", "POST", spec.prefix))
    if spec.get_item:
        ops.append(("get", "GET", spec.prefix + "/{" + spec.item + "}"))
    if spec.update_item:
        ops.append(("update", "PUT", spec.prefix + "/{" + spec.item + "}"))
    if spec.delete_item:
        ops.append(("delete", "DELETE", spec.prefix + "/{" + spec.item + "}"))

    for op, method, path in ops:
        name = "%s_%s" % (spec.tag, op)
        # ★ user_id 必须在这里统一取出：原代码每条路由第一行都是',
        #   user_id = current_user['user_id']；工厂第一版漏了这行，
        #   于是生成的处理器全部 NameError -> 500（路由表门禁与用例都没覆盖到，
        #   是 WebUI 识图时看到"加载通知渠道失败"才查出来的）。
        src = "def %s(%s):\n    user_id = current_user['user_id']\n%s\n" % (
            name, _sig(op, spec), _body(op, spec))
        exec(compile(src, "<api.crud:%s>" % name, "exec"), ns)
        fn = ns[name]
        fn.__doc__ = "%s %s（api/crud.py 生成）" % (method, path)
        app.add_api_route(path, fn, methods=[method])
        registered.append((method, path))
    logger.info("[api.crud] 已注册 %s: %s" % (spec.tag, registered))
    return registered
