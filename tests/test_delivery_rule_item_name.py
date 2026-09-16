"""B-4 守卫：自动发货规则的关键字列要能显示**商品名**（纯前端映射，不改后端契约）。

用户原话：「自动发货规则，如果使用的是通过选择商品而填写的商品ID，那么应当显示商品名更合适」。

背景：表单里的「选择商品」下拉会把**商品 ID** 填进规则 keyword（loadItemsForRulePicker），
于是列表里只有一串裸 ID。修法：用已有的 GET /items 建 item_id -> 商品名 映射，
能对上就显示商品名（ID 作为副标题保留），对不上就原样显示。

★ 约束：不新增/改动任何后端路由与响应结构 —— 契约门禁（AST + 运行时）必须保持绿，
  本文件也断言基线里没有因此多出任何 delivery-rules 相关键。
"""
import io
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

APP_JS = os.path.join(ROOT, "static", "js", "app.js")
BASELINE = os.path.join(ROOT, "docs", "contract", "api-contract-baseline.json")


def read(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


class TestItemTitleMapping(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.js = read(APP_JS)

    def test_mapping_state_and_loader_exist(self):
        self.assertIn("let itemTitleById = {};", self.js)
        self.assertIn("async function ensureItemTitleMap()", self.js)
        self.assertIn("await fetch(`${apiBase}/items`", self.js,
                      "商品名应来自已有的 GET /items")

    def test_loader_tolerates_failure(self):
        """拿不到商品列表不能把规则列表搞崩 —— 必须 try/catch 且不抛出。"""
        idx = self.js.find("async function ensureItemTitleMap()")
        body = self.js[idx:idx + 1200]
        self.assertIn("catch (error)", body)
        self.assertNotIn("throw", body, "映射加载失败不应向上抛")

    def test_renderer_uses_the_helper(self):
        self.assertIn("${deliveryKeywordCellHtml(rule.keyword)}", self.js,
                      "规则行首单元格必须走 helper")
        idx = self.js.find("function deliveryKeywordCellHtml(")
        self.assertGreater(idx, 0)
        body = self.js[idx:idx + 700]
        self.assertIn("itemTitleById[key]", body)
        self.assertIn("商品ID: ", body, "ID 要作为副标题保留（排查时仍要看得到）")
        self.assertIn("escapeHtml(title)", body, "商品名含特殊字符时必须转义")

    def test_empty_keyword_is_safe(self):
        """★ escapeHtml 在 app.js 里被定义三次、最后一次没有空值保护，
        直接传 undefined 会渲染成字符串 undefined —— helper 必须先做空值归一。"""
        idx = self.js.find("function deliveryKeywordCellHtml(")
        body = self.js[idx:idx + 700]
        self.assertIn("keyword == null ? '' : String(keyword)", body)

    def test_rule_list_loads_map_before_render(self):
        idx = self.js.find("async function loadDeliveryRules()")
        body = self.js[idx:idx + 900]
        self.assertLess(body.find("ensureItemTitleMap()"), body.find("renderDeliveryRulesList("),
                        "必须先备好映射再渲染，否则第一屏拿不到商品名")


class TestBackendContractUntouched(unittest.TestCase):

    def test_baseline_has_no_extra_delivery_rule_keys(self):
        """本项是纯前端展示，后端响应结构一个键都不该变。"""
        base = json.loads(read(BASELINE))
        keys = sorted(k for k in base if "delivery-rules" in k)
        # ★ 断言集合而不是数量：第一次写成 4 是数错了（漏了 /stats 与参数路由）。
        self.assertEqual(keys, [
            "DELETE /delivery-rules/{rule_id}",
            "GET /delivery-rules",
            "GET /delivery-rules/stats",
            "GET /delivery-rules/{rule_id}",
            "POST /delivery-rules",
            "PUT /delivery-rules/{rule_id}",
        ], "发货规则路由集合变了")
        for k in keys:
            self.assertNotIn("item_title", base[k].get("response_keys") or [],
                             "%s 不该为了显示商品名而新增响应键" % k)


if __name__ == "__main__":
    unittest.main(verbosity=2)
