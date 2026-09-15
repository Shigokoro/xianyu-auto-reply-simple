"""方案 C2：api/crud.py 工厂的行为回归测试。

为什么必须有这个文件：工厂生成的路由**在源码里没有函数体**，
所以 AST 契约门禁只能证明"路由存在"，证明不了"路由能跑"。
第一版工厂漏了 user_id 提取，生成的路由全部 NameError -> 500 ——
路由表 216/216 全绿、275 个用例全过，是 WebUI 识图时看到「加载通知渠道失败」才发现的。

这里用一个假的 db + 真的 FastAPI TestClient 把 5 个操作全跑一遍，
逐条断言响应体、状态码与错误码 —— 与迁移前的形状逐字面一致。
"""
import importlib.util
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

HAS_DEPS = (importlib.util.find_spec("fastapi") is not None
            and importlib.util.find_spec("loguru") is not None)


@unittest.skipUnless(HAS_DEPS, "需要容器环境（fastapi + loguru）")
class TestCrudFactoryRuntime(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from fastapi import Depends, FastAPI
        from fastapi.testclient import TestClient
        from pydantic import BaseModel

        from api.crud import CrudSpec, register_crud

        class ItemIn(BaseModel):
            name: str
            config: str = ""

        class ItemUpdate(BaseModel):
            name: str
            enabled: bool = True

        class FakeDb:
            """记录调用参数，便于断言"工厂把 user_id 传对了"。"""

            def __init__(self):
                self.calls = []
                self.rows = {1: {"id": 1, "name": "dingtalk"}}
                self.fail_next = False
                self.return_false = False

            def list_items(self, user_id):
                self.calls.append(("list", user_id))
                return list(self.rows.values())

            def get_item(self, user_id, item_id):
                self.calls.append(("get", user_id, item_id))
                return self.rows.get(item_id)

            def create_item(self, user_id, payload):
                self.calls.append(("create", user_id, payload.name))
                if self.fail_next:
                    raise RuntimeError("db 炸了")
                return 7

            def update_item(self, user_id, item_id, payload):
                self.calls.append(("update", user_id, item_id, payload.enabled))
                if self.fail_next:
                    raise RuntimeError("db 炸了")
                return not self.return_false

            def delete_item(self, user_id, item_id):
                self.calls.append(("delete", user_id, item_id))
                if self.fail_next:
                    raise RuntimeError("db 炸了")
                return not self.return_false

        def auth():
            return {"user_id": 42}

        app = FastAPI()
        # ★ 工厂用 ApiError 表达 404/400，必须由统一出口转成响应 ——
        #   生产环境由 reply_server.py 安装（tests/test_api_error_outlet.py 盯着这一点）。
        #   本文件第一版没装，于是 4 个错误路径用例全部拿到 500（测试自己抓到的）。
        from api import errors as api_errors
        api_errors.install(app)
        db = FakeDb()
        register_crud(
            app,
            CrudSpec(
                prefix="/items",
                tag="item",
                item="item_id",
                list_items=lambda user_id: db.list_items(user_id),
                get_item=lambda user_id, item_id: db.get_item(user_id, item_id),
                create_item=lambda user_id, payload: db.create_item(user_id, payload),
                update_item=lambda user_id, item_id, payload: db.update_item(user_id, item_id, payload),
                delete_item=lambda user_id, item_id: db.delete_item(user_id, item_id),
                create_model=ItemIn,
                update_model=ItemUpdate,
                created_msg="item created",
                updated_msg="item updated",
                deleted_msg="item deleted",
                not_found="资源不存在",
            ),
            auth_dep=auth,
            db=db,
        )
        cls.client = TestClient(app, raise_server_exceptions=False)
        cls.db = db

    def setUp(self):
        self.db.calls.clear()
        self.db.fail_next = False
        self.db.return_false = False
        self.db.rows = {1: {"id": 1, "name": "dingtalk"}}

    def test_list_passes_user_id_and_returns_db_payload(self):
        r = self.client.get("/items")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), [{"id": 1, "name": "dingtalk"}])
        self.assertEqual(self.db.calls, [("list", 42)], "★ user_id 必须来自 current_user")

    def test_get_one_and_404(self):
        self.assertEqual(self.client.get("/items/1").json()["name"], "dingtalk")
        r = self.client.get("/items/999")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json(), {"detail": "资源不存在"})

    def test_create_shape_and_error_status(self):
        r = self.client.post("/items", json={"name": "feishu"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"msg": "item created", "id": 7})
        self.assertEqual(self.db.calls[-1], ("create", 42, "feishu"))

        self.db.fail_next = True
        r = self.client.post("/items", json={"name": "feishu"})
        self.assertEqual(r.status_code, 400, "创建失败按原代码是 400")
        self.assertEqual(r.json(), {"detail": "db 炸了"})

    def test_update_shape_404_and_error_status(self):
        r = self.client.put("/items/1", json={"name": "x", "enabled": False})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"msg": "item updated"})
        self.assertEqual(self.db.calls[-1], ("update", 42, 1, False))

        self.db.return_false = True
        r = self.client.put("/items/1", json={"name": "x"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json(), {"detail": "资源不存在"})

        self.db.return_false = False
        self.db.fail_next = True
        r = self.client.put("/items/1", json={"name": "x"})
        self.assertEqual(r.status_code, 400)

    def test_delete_shape_404_and_error_status(self):
        r = self.client.delete("/items/1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"msg": "item deleted"})
        self.assertEqual(self.db.calls[-1], ("delete", 42, 1))

        self.db.return_false = True
        self.assertEqual(self.client.delete("/items/1").status_code, 404)

        self.db.return_false = False
        self.db.fail_next = True
        r = self.client.delete("/items/1")
        self.assertEqual(r.status_code, 500, "删除失败按原代码走全局 500")


if __name__ == "__main__":
    unittest.main(verbosity=2)
