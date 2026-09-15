# -*- coding: utf-8 -*-
"""静态资源版本一致性：app.js 的缓存串必须随版本走。

为什么会有这条用例
------------------
`static/index.html` 原先引用 `/static/js/app.js?v=1.2.9` —— 这个串**不随版本变化**，
于是升级后浏览器继续命中缓存里的旧 app.js，用户看到"还是旧界面"。
L4 上线当天真踩到了：服务端已经是 L4（`/static/index.html` 298KB 且含 Server酱³），
而用户浏览器仍显示旧界面 —— 排查花了一轮，根因就是这个不动的缓存串。

约定：`?v=` 的值 == `static/version.txt` 去掉前导 v。
"""
import io
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, 'static', 'index.html')
VERSION = os.path.join(ROOT, 'static', 'version.txt')


class TestStaticAssetVersion(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with io.open(INDEX, 'r', encoding='utf-8') as fh:
            cls.index = fh.read()
        with io.open(VERSION, 'r', encoding='utf-8') as fh:
            cls.version = fh.read().strip()

    def test_version_txt_ok(self):
        self.assertRegex(self.version, r'^v?\d+\.\d+', 'version.txt 应当是 vX.Y[.Z] 形式')

    def test_app_js_reference_has_cache_buster(self):
        m = re.search(r'/static/js/app\.js\?v=([0-9A-Za-z._-]+)', self.index)
        self.assertIsNotNone(
            m, 'index.html 必须用带版本串的方式引 app.js（否则升级后浏览器不取新文件）'
        )
        self.assertEqual(
            m.group(1), self.version.lstrip('v'),
            '缓存串必须等于 static/version.txt（去掉前导 v）—— 否则升级后用户仍看到旧界面'
        )

    def test_no_stale_buster(self):
        """★ 别用文本断言"旧串不存在"之前先去注释：本项目在解释性注释上踩过 5 次。"""
        code = re.sub(r'<!--.*?-->', '', self.index, flags=re.S)
        self.assertNotIn('app.js?v=1.2.9', code, '旧缓存串（1.2.9）不得残留')

    def test_all_static_refs_carry_some_version(self):
        refs = re.findall(r'(?:src|href)="(/static/js/[^"]+)"', self.index)
        self.assertTrue(refs, '应当至少引用一个 /static/js 资源')
        for ref in refs:
            self.assertIn('?v=', ref, 'JS 资源都应带缓存串: %s' % ref)


if __name__ == '__main__':
    unittest.main(verbosity=2)
