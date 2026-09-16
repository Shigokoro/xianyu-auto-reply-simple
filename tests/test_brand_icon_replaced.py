"""B-2 守卫：面板品牌图标不得再是上游原作者的那张图。

盘点结论（为什么只改一个文件就够）：全仓**只有** static/favicon.png 一个品牌资源，
被 4 处引用 —— index.html 的 <link rel=icon> 与侧栏 <img>、login.html 的 <link rel=icon>
与登录页大图。所以替换同一个路径即可，HTML 不用改。

本文件守三件事：
  ① 当前 favicon **不是**上游那张（按 md5 判，判据常量与 tools/set_brand_icon.py 一致）；
  ② 它仍然是一张尺寸合理的 PNG（用 PNG 头解析，不依赖 PIL/Pillow）；
  ③ 两处 HTML 的引用路径仍在 —— 否则换了图也不会生效。
"""
import hashlib
import io
import os
import struct
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FAVICON = os.path.join(ROOT, "static", "favicon.png")
INDEX = os.path.join(ROOT, "static", "index.html")
LOGIN = os.path.join(ROOT, "static", "login.html")
SET_TOOL = os.path.join(ROOT, "tools", "set_brand_icon.py")

# 上游原图的 md5（换掉它的判据；改动此值等于改判据，需同步 tools/set_brand_icon.py）
UPSTREAM_MD5 = "4f48a564e4a695017358c8a20a35d686"
ICON_PATH = "/static/favicon.png"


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

    def test_favicon_is_not_the_upstream_one(self):
        blob = read_bytes(FAVICON)
        got = hashlib.md5(blob).hexdigest()
        self.assertNotEqual(got, UPSTREAM_MD5,
                            "品牌图标又变回上游原作者那张了（md5=%s）" % got)

    def test_favicon_is_a_valid_png_of_reasonable_size(self):
        w, h = png_size(read_bytes(FAVICON))
        self.assertGreaterEqual(w, 64, "favicon 宽度过小: %d" % w)
        self.assertGreaterEqual(h, 64, "favicon 高度过小: %d" % h)

    def test_both_pages_still_reference_it(self):
        for path in (INDEX, LOGIN):
            text = read_text(path)
            self.assertIn(ICON_PATH, text, "%s 不再引用品牌图标" % os.path.basename(path))

    def test_setter_shares_the_same_criterion(self):
        """判据必须只有一处定义 —— 两边 md5 写不一致会让守卫形同虚设。"""
        text = read_text(SET_TOOL)
        self.assertIn(UPSTREAM_MD5, text,
                      "tools/set_brand_icon.py 里的 UPSTREAM_MD5 与本文件不一致")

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
