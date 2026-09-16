"""方案 C3 第五刀·第 11 段：services/backup_upload.py 的纯函数回归测试。

双跑对拍 + 边界：把原代码的三处内联判据原样抄进本文件逐字面比较。
重点钉住四件事：
  1. 扩展名判据是**大小写敏感**的（.DB 会被拒 —— 原实现就是 .endswith('.db')）；
  2. 大小上限是**严格大于**（恰好 100MB 放行）；
  3. 缺失表的顺序 = REQUIRED_TABLES 的顺序（文案里会把它们 join 出来，顺序可见）；
  4. ★ 四条 HTTPException 的文案**必须留在路由里**（门禁的 error_details 只认内联
     detail= 字面量）—— 本文件用阳性对照把它钉住，防止以后有人顺手搬走。
"""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services import backup_upload as bu        # noqa: E402


# ================= 原代码（原样抄写） =================

def original_name_ok(filename):
    return filename.endswith('.db')


def original_too_large(n):
    return n > 100 * 1024 * 1024


def original_missing(table_names):
    required_tables = ['users', 'cookies']
    return [table for table in required_tables if table not in table_names]


class TestBackupName(unittest.TestCase):

    def test_double_run(self):
        for name in ('a.db', 'xianyu_data.db', 'a.DB', 'a.Db', '.db', 'db', 'a.db.bak',
                     'a.db ', ' a.db', 'a.sqlite', ''):
            self.assertEqual(bu.is_supported_backup_name(name), original_name_ok(name), repr(name))

    def test_extension_is_case_sensitive(self):
        """★ 原实现就是大小写敏感：.DB 会被拒。别顺手 lower() 掉。"""
        self.assertTrue(bu.is_supported_backup_name('xianyu_data.db'))
        self.assertFalse(bu.is_supported_backup_name('xianyu_data.DB'))
        self.assertFalse(bu.is_supported_backup_name('xianyu_data.Db'))
        self.assertNotEqual(bu.is_supported_backup_name('a.DB'),
                            bu.is_supported_backup_name('a.DB'.lower()),
                            '本用例要有区分度：lower() 之后就会被放行')

    def test_none_raises_like_original(self):
        """★ 与原实现一致：None 抛 AttributeError（由路由兜底转 500），
        不改成 str(x or '') —— 那会把 500 变成 400。"""
        with self.assertRaises(AttributeError):
            bu.is_supported_backup_name(None)
        with self.assertRaises(AttributeError):
            original_name_ok(None)

    def test_only_suffix_matters(self):
        self.assertTrue(bu.is_supported_backup_name('../../etc/passwd.db'),
                        '只看后缀（路径拼接用的是自己生成的名字，与 filename 无关）')


class TestSize(unittest.TestCase):

    def test_double_run(self):
        for n in (0, 1, 1024, 100 * 1024 * 1024 - 1, 100 * 1024 * 1024,
                  100 * 1024 * 1024 + 1, 10 ** 9):
            self.assertEqual(bu.is_backup_too_large(n), original_too_large(n), n)

    def test_limit_is_strictly_greater(self):
        """★ 恰好 100MB 放行（原实现是 > 不是 >=）。"""
        self.assertFalse(bu.is_backup_too_large(100 * 1024 * 1024))
        self.assertTrue(bu.is_backup_too_large(100 * 1024 * 1024 + 1))
        self.assertEqual(bu.MAX_BACKUP_BYTES, 104857600)


class TestMissingTables(unittest.TestCase):

    def test_double_run(self):
        cases = [['users', 'cookies'], ['users'], ['cookies'], [],
                 ['users', 'cookies', 'orders'], ('users', 'cookies'), set(),
                 ['USERS', 'cookies'], ['users ', 'cookies']]
        for c in cases:
            self.assertEqual(bu.missing_required_tables(copy.deepcopy(c)),
                             original_missing(copy.deepcopy(c)), repr(c))

    def test_order_follows_required_tables(self):
        """★ 顺序可见：文案里是 ', '.join(missing_tables)，反了文案就变了。"""
        self.assertEqual(bu.missing_required_tables([]), ['users', 'cookies'])
        self.assertEqual(bu.missing_required_tables(['cookies']), ['users'])
        self.assertEqual(bu.missing_required_tables(['users']), ['cookies'])
        self.assertEqual(bu.missing_required_tables([]),
                         list(bu.REQUIRED_TABLES))

    def test_non_iterable_raises_like_original(self):
        """★ 与原实现一致：传 None 抛 TypeError，不悄悄当成「一张表都没有」。"""
        with self.assertRaises(TypeError):
            bu.missing_required_tables(None)
        with self.assertRaises(TypeError):
            original_missing(None)

    def test_matching_is_case_sensitive(self):
        self.assertEqual(bu.missing_required_tables(['USERS', 'COOKIES']), ['users', 'cookies'])
        self.assertEqual(bu.missing_required_tables(['users ', 'cookies']), ['users'])

    def test_all_present(self):
        self.assertEqual(bu.missing_required_tables(['orders', 'cookies', 'users']), [])


class TestEnvelope(unittest.TestCase):

    def test_upload_ok(self):
        got = bu.upload_ok(r'/data/xianyu_data_backup_20260916.db', 7)
        self.assertEqual(got, {'success': True, 'message': '数据库恢复成功',
                               'backup_file': r'/data/xianyu_data_backup_20260916.db',
                               'user_count': 7})
        self.assertEqual(sorted(got.keys()),
                         ['backup_file', 'message', 'success', 'user_count'])


class TestReplyServerWiring(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, 'reply_server.py'), encoding='utf-8') as f:
            cls.src = f.read()
        start = cls.src.index('async def upload_database_backup')
        body = cls.src[start:]
        cls.seg = body[:body.index('\n@app.')]

    def test_rules_moved_out(self):
        for lit in ("endswith('.db')", '100 * 1024 * 1024', "['users', 'cookies']"):
            self.assertNotIn(lit, self.seg, lit)
        code_lines = [l for l in self.seg.split('\n') if not l.lstrip().startswith('#')]
        self.assertEqual('\n'.join(code_lines).count('backup_upload.'), 4,
                         '三条规则 + 一个成功信封（注释里提到模块名不算）')
        self.assertEqual(self.seg.count('backup_upload.is_supported_backup_name('), 1)
        self.assertEqual(self.seg.count('backup_upload.is_backup_too_large('), 1)
        self.assertEqual(self.seg.count('backup_upload.missing_required_tables('), 1)
        self.assertEqual(self.seg.count('backup_upload.upload_ok('), 1)

    def test_error_details_stay_inline(self):
        """★ 阳性对照：四条 HTTPException 的 detail 文案必须**留在路由里** ——
        门禁的 error_details 没有委派机制，搬走就会被判「错误文案丢失」。"""
        for text in ('只支持.db格式的数据库文件', '备份文件大小不能超过100MB',
                     '无效的数据库文件', '数据库恢复失败，已回滚到原数据库'):
            self.assertIn('detail="%s"' % text, self.seg, text)
        self.assertIn('from services import backup_upload', self.src)

    def test_raises_still_visible(self):
        # 400 四处：扩展名 / 大小 / 缺表 / sqlite 打不开
        self.assertEqual(self.seg.count('raise HTTPException(status_code=400'), 4)
        self.assertEqual(self.seg.count('raise HTTPException(status_code=500'), 2)
        self.assertIn('except HTTPException:', self.seg)


if __name__ == '__main__':
    unittest.main(verbosity=2)
