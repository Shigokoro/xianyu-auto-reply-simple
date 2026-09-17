# -*- coding: utf-8 -*-
"""品牌图标守卫（2026-09-17 重写）。

历史教训 —— 本文件原来的判据常量是**错的**：
它把 4f48a564… 当成"上游原图"，而那其实是本仓 S1-P1 自绘的"蓝底白鱼"；
真正的上游作者头像是 d4569071…。更糟的是当时的守卫只断言"本文件的常量文本出现在
tools/set_brand_icon.py 里"—— 三处**同时写错**也全绿，于是 B-2 把小鱼当"上游头像"
换掉了，没有任何一道闸拦下它。

现在改成守**值**而不是守"两边一致"：
  ① 判据只有一处定义（tools/brand_icon_meta.py），本文件与两个工具都从那里 import；
  ② 当前 favicon 必须**等于**登记的品牌图标 md5 —— 悄悄换图标会红；
  ③ 且必须**不等于**上游作者头像 md5；
  ④ 它仍是一张尺寸合理的 PNG（用 PNG 头解析，不依赖 PIL/Pillow）；
  ⑤ 两处 HTML 的引用仍在，且带缓存串 —— 否则换了图浏览器也不认；
  ⑥ static/ 下不应再出现第二个品牌图（uploads 是运行时挂载，lib 是第三方库，排除）。
"""
import hashlib
import os
import struct
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tools.brand_icon_meta import (  # noqa: E402
    BRAND_ICON_MD5,
    ICON_PATH,
    UPSTREAM_AVATAR_MD5,
)

FAVICON = os.path.join(ROOT, "static", "favicon.png")
INDEX = os.path.join(ROOT, "static", "index.html")
LOGIN = os.path.join(ROOT, "static", "login.html")
SET_TOOL = os.path.join(ROOT, "tools", "set_brand_icon.py")
VIS_TOOL = os.path.join(ROOT, "tools", "vis_check_brand.py")
META = os.path.join(ROOT, "tools", "brand_icon_meta.py")


def read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def read_text(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def png_size(blob):
    """从 PNG 的 IHDR 里取宽高（不依赖任何图像库）。"""
    if blob[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("不是 PNG")
    if blob[12:16] != b"IHDR":
        raise ValueError("缺少 IHDR")
    w, h = struct.unpack(">II", blob[16:24])
    return w, h


class TestBrandIcon(unittest.TestCase):

    def test_favicon_is_the_registered_brand_icon(self):
        """悄悄换图标会在这里红 —— B-2 那次正是缺这道闸。"""
        got = hashlib.md5(read_bytes(FAVICON)).hexdigest()
        self.assertEqual(got, BRAND_ICON_MD5,
                         "品牌图标与 tools/brand_icon_meta.py 登记的 BRAND_ICON_MD5 不符。"
                         "若这是有意变更，请同步更新 BRAND_ICON_MD5。")

    def test_favicon_is_not_the_upstream_avatar(self):
        got = hashlib.md5(read_bytes(FAVICON)).hexdigest()
        self.assertNotEqual(got, UPSTREAM_AVATAR_MD5,
                            "品牌图标又变回上游作者头像了（md5=%s）" % got)

    def test_favicon_is_a_valid_png_of_reasonable_size(self):
        w, h = png_size(read_bytes(FAVICON))
        self.assertGreaterEqual(w, 64, "favicon 宽度过小: %d" % w)
        self.assertGreaterEqual(h, 64, "favicon 高度过小: %d" % h)

    def test_both_pages_still_reference_it(self):
        for path in (INDEX, LOGIN):
            text = read_text(path)
            self.assertIn(ICON_PATH, text, "%s 不再引用品牌图标" % os.path.basename(path))

    def test_icon_references_carry_a_cache_buster(self):
        """favicon 的 URL 必须带版本串。

        浏览器与中间代理对 favicon 的缓存极其顽固：同一个 URL 换内容，常常刷新也看不到变化。
        2026-09-17 排查"图标没换"时就撞上过这一点，所以把它变成结构断言。
        """
        for path in (INDEX, LOGIN):
            self.assertIn(ICON_PATH + "?v=", read_text(path),
                          "%s 的图标引用缺少缓存串（?v=），换了图浏览器可能不认"
                          % os.path.basename(path))

    def test_criterion_is_defined_in_exactly_one_place(self):
        """判据只能有一处定义 —— 三份副本同时写错就是 2026-09-17 那次事故的成因。"""
        for path in (SET_TOOL, VIS_TOOL, os.path.abspath(__file__)):
            text = read_text(path)
            name = os.path.basename(path)
            for literal in (BRAND_ICON_MD5, UPSTREAM_AVATAR_MD5):
                self.assertNotIn(literal, text,
                                 "%s 又抄了一份 md5 字面量，请改成从 brand_icon_meta import" % name)
            self.assertIn("brand_icon_meta", text, "%s 没有从 brand_icon_meta 取判据" % name)

    def test_meta_module_owns_both_constants(self):
        text = read_text(META)
        for literal in (BRAND_ICON_MD5, UPSTREAM_AVATAR_MD5):
            self.assertIn(literal, text, "brand_icon_meta.py 里缺少判据字面量")

    def test_no_other_brand_assets_left(self):
        """盘点结论：static 下除 favicon.png 外不应再出现品牌图（uploads 是运行时挂载，排除）。"""
        static_root = os.path.join(ROOT, "static")
        found = []
        for root, dirs, files in os.walk(static_root):
            dirs[:] = [d for d in dirs if d not in ("uploads", "lib")]
            for name in files:
                if name.lower().endswith((".png", ".ico", ".svg", ".jpg", ".jpeg", ".webp")):
                    found.append(os.path.relpath(os.path.join(root, name), ROOT))
        self.assertEqual(found, [os.path.join("static", "favicon.png")],
                         "品牌资源清单变了（新增的图也要一并盘点）: %s" % found)


if __name__ == "__main__":
    unittest.main(verbosity=2)
