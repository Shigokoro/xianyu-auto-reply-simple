"""方案 C1：统一错误出口 api/errors.py 回归测试。

剥掉基线里散落在各条路由上的「try 包全身 + except 抛 500」样板，前提是
**响应与旧写法逐字节一致**。本文件就是这条前提的证据：

    旧: raise HTTPException(status_code=500, detail=str(e))
    新: api/errors.py 的 unhandled_error_handler
    两者对同一个异常必须产出同一个 JSON 与同一个状态码。

另外覆盖 ApiError（业务层可直接抛，不必透传 HTTPException）。
"""
import importlib.util
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

HAS_FASTAPI = importlib.util.find_spec("fastapi") is not None
HAS_LOGURU = importlib.util.find_spec("loguru") is not None


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


class TestErrorOutletContract(unittest.TestCase):

    def test_module_and_registration_exist(self):
        src = read("api/errors.py")
        for sym in ("class ApiError", "async def api_error_handler",
                    "async def unhandled_error_handler", "def install(app)"):
            self.assertIn(sym, src, "缺少符号: " + sym)

    def test_reply_server_installs_the_outlet(self):
        src = read("reply_server.py")
        self.assertIn("from api import errors", src)
        self.assertIn("_api_errors.install(app)", src)

    def test_no_provably_redundant_500_wrapper_remains(self):
        """★ 不做文本匹配（注释里提到旧写法就会假失败 —— 这类坑踩过 4 次了）。

        改为跑剥离工具自己的检测器：既然全局出口已接管 500，
        "可安全剥离的样板"必须为 0，否则说明还有路由在重复写它。
        仍带业务分支（400/404）或自定义日志的 handler **不算**样板，会被检测器放过。
        """
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import strip_500_boilerplate as strip
        import ast as _ast

        src = read("reply_server.py")
        tree = _ast.parse(src)
        jobs = []
        for func in strip.route_nodes(tree):
            jobs.extend(strip.collect(func))
        self.assertEqual(
            jobs, [],
            "还有 %d 个可安全剥离的 500 样板未处理: %s"
            % (len(jobs), [n.lineno for n in jobs]),
        )


@unittest.skipUnless(HAS_FASTAPI and HAS_LOGURU, "需要容器环境（fastapi + loguru）")
class TestErrorOutletRuntime(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from fastapi import FastAPI, HTTPException
        from fastapi.testclient import TestClient
        from api import errors

        app = FastAPI()
        errors.install(app)

        @app.get("/boom")
        def boom():
            raise ValueError("数据库连接失败")

        @app.get("/boom-old-style")
        def boom_old():
            try:
                raise ValueError("数据库连接失败")
            except Exception as e:
                raise HTTPException(status_code=500, detail=str(e))

        @app.get("/bad-request")
        def bad_request():
            raise errors.ApiError(400, "参数不对", code="BAD_PARAM")

        cls.client = TestClient(app, raise_server_exceptions=False)
        cls.HTTPException = HTTPException

    def test_unhandled_error_matches_old_style_byte_for_byte(self):
        new = self.client.get("/boom")
        old = self.client.get("/boom-old-style")
        self.assertEqual(new.status_code, 500)
        self.assertEqual(old.status_code, 500)
        self.assertEqual(new.json(), old.json(),
                         "★ 统一出口必须与旧写法产出同一个响应体")
        self.assertEqual(new.json(), {"detail": "数据库连接失败"})

    def test_api_error_carries_status_and_code(self):
        r = self.client.get("/bad-request")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {"detail": {"code": "BAD_PARAM", "message": "参数不对"}})

    def test_api_error_without_code_is_a_plain_detail(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from api import errors

        app = FastAPI()
        errors.install(app)

        @app.get("/plain")
        def plain():
            raise errors.ApiError(404, "找不到")

        c = TestClient(app, raise_server_exceptions=False)
        self.assertEqual(c.get("/plain").json(), {"detail": "找不到"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
