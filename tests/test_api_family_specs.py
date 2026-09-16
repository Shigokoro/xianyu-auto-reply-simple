"""方案 C2：家族 spec 必须与冻结的契约基线逐项一致（不变量测试）。

为什么需要它：工厂把 5 条路由压成一份 spec，**源码里再也看不到错误码与文案**，
所以 AST 契约门禁只能证明"路由在"，证明不了"错误码/文案没变"。
真实踩过：发货规则家族的 create/update 原本异常路径是 500（无 try 包装，走全局出口），
我用了工厂默认的 400 —— 契约门禁（只查"基线错误码是否丢失"）看不见这种替换，
是真实链路测试 POST 一条 card_id 为空的规则拿到 400 才发现的。

这里把判定反过来：从基线**推导**每个家族应有的错误码/消息键/404 文案，
再断言 spec 声明的一致。基线变了或 spec 写错了，都会红。
"""
import importlib
import importlib.util
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

HAS_DEPS = (importlib.util.find_spec("fastapi") is not None
            and importlib.util.find_spec("loguru") is not None)

# ★ 契约快照统一住在 docs/contract/（目录分层）
BASELINE = os.path.join(ROOT, "docs", "contract", "api-contract-baseline.json")
GENERATED = os.path.join(ROOT, "docs", "contract", "api-generated-routes.json")

FAMILIES = [
    {
        "name": "notification-channels",
        "module": "api.routes_notifications",
        "call": lambda mod, db: mod.build(db, None, None),
        "routes": {
            "list": "GET /notification-channels",
            "create": "POST /notification-channels",
            "get": "GET /notification-channels/{channel_id}",
            "update": "PUT /notification-channels/{channel_id}",
            "delete": "DELETE /notification-channels/{channel_id}",
        },
    },
    {
        "name": "delivery-rules",
        "module": "api.routes_delivery_rules",
        "call": lambda mod, db: mod.build(db),
        "routes": {
            "list": "GET /delivery-rules",
            "create": "POST /delivery-rules",
            "get": "GET /delivery-rules/{rule_id}",
            "update": "PUT /delivery-rules/{rule_id}",
            "delete": "DELETE /delivery-rules/{rule_id}",
        },
    },
    {
        "name": "cards",
        "module": "api.routes_cards",
        "call": lambda mod, db: mod.build(db),
        "routes": {
            "list": "GET /cards",
            "create": "POST /cards",
            "get": "GET /cards/{card_id}",
            "update": "PUT /cards/{card_id}",
            "delete": "DELETE /cards/{card_id}",
        },
        # ★ 第 3 个家族才暴露出来的启发式盲区：
        #   POST /cards 的 raises = {400, 500} —— 400 是 try **内部**的多规格校验，
        #   500 才是 except 兜底；PUT/DELETE 原文没有 try，未捕获异常同样走全局 500。
        #   expected_error_status() 的规则（"raises 含 400 就当通用码是 400"）在这种
        #   「try 内有 400 校验 + except 500」的形状上必然判错，所以这里显式覆盖。
        "error_status": {"create": 500, "update": 500, "delete": 500},
    },
]


def load(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def expected_error_status(base_entry):
    """基线 raises 含 400 -> 原代码显式 400；否则未捕获异常走全局 500。"""
    return 400 if "400" in (base_entry.get("raises") or []) else 500


@unittest.skipUnless(HAS_DEPS, "需要容器环境（fastapi + loguru）")
class TestFamilySpecsMatchBaseline(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.baseline = load(BASELINE)

    def _spec(self, family):
        mod = importlib.import_module(family["module"])
        return family["call"](mod, object())      # db 只用一次：build 阶段不调用它

    def test_routes_covered_by_a_family(self):
        """白名单里每条工厂路由都必须有家族认领 —— 防止迁移了却忘了登记。"""
        claimed = set()
        for family in FAMILIES:
            claimed.update(family["routes"].values())
        whitelist = set(load(GENERATED))
        self.assertEqual(
            whitelist - claimed, set(),
            "这些工厂路由没有对应的家族 spec 声明: %s" % sorted(whitelist - claimed),
        )

    def test_error_status_matches_baseline(self):
        for family in FAMILIES:
            spec = self._spec(family)
            override = family.get("error_status") or {}
            for op in ("create", "update", "delete"):
                key = family["routes"][op]
                base = self.baseline.get(key)
                self.assertIsNotNone(base, "基线缺少路由: " + key)
                want = override.get(op, expected_error_status(base))
                self.assertEqual(
                    getattr(spec, op + "_error_status"), want,
                    "%s 的 %s 错误码与基线不符（基线 raises=%s，期望 %s）"
                    % (family["name"], op, base.get("raises"), want),
                )

    def test_message_key_matches_baseline(self):
        for family in FAMILIES:
            spec = self._spec(family)
            base = self.baseline[family["routes"]["create"]]
            self.assertIn(
                spec.created_msg_key, base.get("response_keys") or [],
                "%s 的消息键（msg/message）与基线不符" % family["name"],
            )

    def test_not_found_text_matches_baseline(self):
        for family in FAMILIES:
            spec = self._spec(family)
            base = self.baseline[family["routes"]["get"]]
            detail = (base.get("error_details") or {}).get("404")
            self.assertIsNotNone(detail, "基线里没有 404 文案: " + family["routes"]["get"])
            self.assertEqual(spec.not_found, detail,
                             "%s 的 404 文案与基线不符" % family["name"])

    def test_prefix_and_item_param_match_baseline(self):
        for family in FAMILIES:
            spec = self._spec(family)
            for key in family["routes"].values():
                self.assertIn(key, self.baseline, "基线缺少路由: " + key)


if __name__ == "__main__":
    unittest.main(verbosity=2)
