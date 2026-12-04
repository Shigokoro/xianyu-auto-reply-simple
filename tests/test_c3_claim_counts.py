"""C3 前提复核 + 计数守卫（第 11 轮）。

起因：第 14 段发现**第 4 段对「有几处重复」的判断是错的**（说两处，实际三处），
于是把 services/ 里所有「N 处…」类断言拿出来逐条对着改动前的 git 版本重数了一遍。

结果（四条里有三条明确写错、一条不精确）：
  1. services/notification_send.py  「散在四处」   -> 实为 3（Bark/webhook 用的是裸「测试通知」）
  2. services/order_refresh.py      「7 处 / 7 个 return」 -> 实为 8（漏了平台兜底那条成功信封）
  3. services/delivery_reason.py    「9 处调用」   -> 实为 8
  4. services/delivery_unit.py      「11 处…两台」 -> 实为 10 处、且是三类结构（原文自己就列了三条）
四条已按实测值订正，并在各文件里写明「第 11 轮前提复核」。

★ 但订正数字只是补文档；真正防复发的是把**历史断言换成可执行的当前计数守卫** ——
  「改动前有 N 处」这种话永远无法自动验证，而「现在这几处必须全部走服务」可以。
  本文件就是后者。它不关心历史，只问：今天还有没有绕过服务的手写点。
"""
import ast
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _load():
    with io.open(os.path.join(ROOT, 'reply_server.py'), encoding='utf-8') as f:
        src = f.read()
    tree = ast.parse(src)
    funcs = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs.setdefault(n.name, n)
    return src, tree, funcs


SRC, TREE, FUNCS = _load()


def seg(name):
    return ast.get_source_segment(SRC, FUNCS[name])


class TestOrderRefreshEnvelopes(unittest.TestCase):
    """services/order_refresh.py：原写「7 处」，实为 8。"""

    def test_every_return_is_a_service_envelope(self):
        rets = [x for x in ast.walk(FUNCS['refresh_order_status']) if isinstance(x, ast.Return)]
        self.assertEqual(len(rets), 8, '实测 8 个 return')
        for r in rets:
            self.assertIsInstance(r.value, ast.Call,
                                  'L%d 的 return 不再是服务调用（信封又被写回内联了？）' % r.lineno)
            f = r.value.func
            self.assertEqual(getattr(f, 'value', None).id if isinstance(f, ast.Attribute) else None,
                             'order_refresh',
                             'L%d 不是 order_refresh.* 产出的信封' % r.lineno)

    def test_no_inline_envelope_dict_left(self):
        s = seg('refresh_order_status')
        self.assertNotIn("'success':", s)
        self.assertNotIn('"success":', s)


class TestDeliveryReasonSites(unittest.TestCase):
    """services/delivery_reason.py：原写「9 处调用」，实为 8。"""

    def test_exactly_eight_call_sites(self):
        s = seg('manual_deliver_order')
        self.assertEqual(s.count('format_delivery_reason('), 8,
                         '实测 8 处；新增调用点时请一并更新这条与 delivery_reason 的说明')

    def test_bound_once_to_the_service(self):
        s = seg('manual_deliver_order')
        self.assertEqual(s.count('delivery_reason.format_reason'), 1,
                         '写入方应只从服务绑定一次')


class TestNotificationSendPrefix(unittest.TestCase):
    """services/notification_send.py：原写「散在四处」，实为 3。"""

    def test_no_prefix_literal_left_in_route(self):
        s = seg('test_notification_template')
        self.assertNotIn('【测试通知】', s)
        self.assertNotIn('测试通知\\n', s)

    def test_four_payload_builders_each_once(self):
        s = seg('test_notification_template')
        for fn in ('feishu_payload(', 'dingtalk_payload(', 'telegram_payload(', 'webhook_payload('):
            self.assertEqual(s.count('notification_send.' + fn), 1, fn)


class TestDeliveryUnitStructure(unittest.TestCase):
    """services/delivery_unit.py：原写「11 处…两台」，实为 10 处、三类。"""

    MARKERS = {'status', 'rule_meta', 'card_id', 'delivery_unit_index'}

    def test_no_inline_structure_dict_left(self):
        left = []
        for d in ast.walk(FUNCS['manual_deliver_order']):
            if isinstance(d, ast.Dict):
                keys = {k.value for k in d.keys
                        if isinstance(k, ast.Constant) and isinstance(k.value, str)}
                if keys & self.MARKERS:
                    left.append((d.lineno, sorted(keys)[:5]))
        self.assertEqual(left, [], '还有内联拼装的结构字典: %r' % (left,))

    def test_all_sites_go_through_the_service(self):
        s = seg('manual_deliver_order')
        self.assertEqual(s.count('delivery_unit.'), 14,
                         '实测 14 处服务调用（2026-12-04 新增两处 waiting_session 结果）')


if __name__ == '__main__':
    unittest.main(verbosity=2)
