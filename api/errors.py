"""api/errors.py —— 统一错误出口（方案 C1）。

背景：reply_server.py 里散落着 441 处 raise HTTPException 与 335 个 try 块，
绝大多数是每条路由都在重复的"try 包全身 + except 抛 500"。
这里把"没人接的异常"收敛成一个出口，且响应与旧写法**逐字节相同**：

    raise HTTPException(status_code=500, detail=str(e))
        ==  {"detail": str(e)} + 500     <- 旧写法，客户端看到的就是这个

    unhandled_error_handler（本模块）
        ==  {"detail": str(e)} + 500     <- 新写法，客户端看到的完全一样

另外提供 ApiError：业务/服务层可以直接 raise ApiError(400, "...")，
不必把 HTTPException 这个 Web 框架类型透传进 service 层。

★ 刻意不改的地方：
  * 4xx 的 HTTPException 仍由 Starlette 内建处理器原样返回；
  * 请求校验失败仍是 422（FastAPI 默认）；
  * 只有"没有任何 except 接住"的异常落进 generic handler。
★ 日志：Starlette 的 ServerErrorMiddleware 在返回响应后仍会把异常抛给服务器
  （uvicorn 记 traceback），这里额外用 loguru 记一条带请求上下文的日志，
  所以"谁在什么时候炸了"的信息比旧写法只多不少。
"""
from __future__ import annotations

import traceback
from typing import Any, Dict, Optional

from fastapi import Request
from fastapi.responses import JSONResponse
from loguru import logger


class ApiError(Exception):
    """业务可读的错误类型：状态码 + 文案（+ 可选机器码）。

    与 HTTPException 的区别：不依赖 FastAPI，可以被 service/domain 层直接抛出。
    """

    def __init__(self, status_code: int, message: str, *, code: Optional[str] = None):
        super().__init__(message)
        self.status_code = int(status_code)
        self.message = str(message)
        self.code = code

    def as_detail(self) -> Any:
        return {"code": self.code, "message": self.message} if self.code else self.message


async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
    logger.warning(
        f"[ApiError] {request.method} {request.url.path} -> {exc.status_code}: {exc.message}"
    )
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.as_detail()})


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """未捕获异常的统一出口：响应体与旧代码手写的 500 完全一致。"""
    logger.error(
        f"[未处理异常] {request.method} {request.url.path} -> 500: {exc}\n"
        f"{''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))}"
    )
    return JSONResponse(status_code=500, content={"detail": str(exc)})


def install(app) -> Dict[str, Any]:
    """注册处理器并返回一份自描述信息（便于启动日志与测试断言）。"""
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)
    info = {
        "handlers": ["ApiError", "Exception"],
        "unhandled_shape": '{"detail": str(exc)} + 500',
    }
    logger.info(f"[api.errors] 统一错误出口已注册: {info}")
    return info
