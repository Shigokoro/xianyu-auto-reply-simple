"""商品发布（item-publish）功能下线守卫测试。

背景：2026-09-16 用户明确要求「下线整个功能，无论前后端或表单」，
本次删除了 8 条路由 + 前端整块 + 样式 + utils/item_publisher.py（共 3,757 行）。

本文件是**防止它悄悄回来**的守卫：
  · 契约基线（AST + 运行时）里不得再有这 8 条路由；
  · reply_server.py 里不得再有对应装饰器/handler/模型/助手；
  · 前端不得再有 section / 菜单项 / 加载函数；
  · utils/item_publisher.py 不得再出现。

★ 只做源码/基线断言，不需要 fastapi/db —— 本地毫秒级可跑。

注意：DB 的 product_materials / publish_logs **两张表刻意保留**（不做破坏性迁移），
因此这里**不**断言表不存在；只断言代码路径已消失。
"""
import io
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROUTES = [
    "GET /product-materials", "GET /product-materials/{material_id}",
    "POST /product-materials", "PUT /product-materials/{material_id}",
    "DELETE /product-materials/{material_id}",
    "GET /publish-logs", "POST /product-publish", "POST /item-publish",
]
IDENTIFIERS = [
    "list_product_materials", "create_product_material", "get_product_material",
    "update_product_material", "delete_product_material",
    "add_product_material", "add_publish_log", "update_publish_log",
    "list_publish_logs", "_publish_product_to_account", "ProductMaterialRequest",
    "ProductMaterialUpdateRequest", "ProductSinglePublishRequest",
]


def read(rel):
    with io.open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


class TestRoutesGone(unittest.TestCase):

    def test_ast_baseline_has_no_routes(self):
        base = json.loads(read(os.path.join("docs", "contract", "api-contract-baseline.json")))
        for k in ROUTES:
            self.assertNotIn(k, base, "AST 基线里商品发布路由又回来了: " + k)

    def test_runtime_baseline_has_no_routes(self):
        base = json.loads(read(os.path.join("docs", "contract", "api-contract-runtime.json")))
        for k in ROUTES:
            self.assertNotIn(k, base, "运行时基线里商品发布路由又回来了: " + k)


class TestBackendGone(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.server = read("reply_server.py")
        cls.db = read("db_manager.py")

    def test_no_route_decorators(self):
        for path in ("/product-materials", "/product-publish", "/publish-logs", "/item-publish"):
            self.assertNotIn('"%s"' % path, self.server, "又出现路由装饰器: " + path)

    def test_no_identifiers(self):
        for nm in IDENTIFIERS:
            self.assertNotIn(nm, self.server, "reply_server.py 里又出现 " + nm)

    def test_db_methods_gone(self):
        for nm in ("add_product_material", "list_publish_logs", "add_publish_log"):
            self.assertNotIn(nm, self.db, "db_manager.py 里又出现 " + nm)

    def test_item_publisher_module_deleted(self):
        self.assertFalse(os.path.exists(os.path.join(ROOT, "utils", "item_publisher.py")),
                         "utils/item_publisher.py 又被加回来了")


class TestFrontendGone(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.html = read(os.path.join("static", "index.html"))
        cls.js = read(os.path.join("static", "js", "app.js"))

    def test_section_gone(self):
        self.assertNotIn("item-publish-section", self.html)

    def test_sidebar_item_gone(self):
        self.assertNotIn('data-menu-id="item-publish"', self.html)

    def test_show_section_branch_gone(self):
        self.assertNotIn("case 'item-publish'", self.js)

    def test_loader_gone(self):
        for nm in ("loadItemPublish", "submitItemPublishForm", "requestItemPublishJson",
                   "itemPublishSkuState", "ensureItemPublishPageInitialized"):
            self.assertNotIn(nm, self.js, "app.js 里又出现 " + nm)

    def test_menu_config_gone(self):
        self.assertNotIn("{ id: 'item-publish'", self.js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
