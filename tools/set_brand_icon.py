# -*- coding: utf-8 -*-
"""B-2：把指定的 PNG 设为面板品牌图标（favicon + 侧栏/登录页品牌图共用同一路径）。

为什么替换一个文件就够：全仓**只有** static/favicon.png 一个品牌资源，被 4 处引用
（index.html 的 link rel=icon 与侧栏 img、login.html 的 link rel=icon 与大图），
HTML 一行都不用改。

用法：python3 tools/set_brand_icon.py <源PNG> [目标路径]
"""
import hashlib
import os
import shutil
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 上游原图（判据：新图不得等于它）—— tests/test_brand_icon_replaced.py 也引用这个常量
UPSTREAM_MD5 = "4f48a564e4a695017358c8a20a35d686"


def md5(path):
    with open(path, "rb") as fh:
        return hashlib.md5(fh.read()).hexdigest()


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    src = sys.argv[1]
    dst = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, "static", "favicon.png")
    if not os.path.exists(src):
        print("源文件不存在: " + src)
        return 2
    with Image.open(src) as im:
        w, h = im.size
    if w < 64 or h < 64:
        print("图片太小（%dx%d），favicon 至少建议 256x256" % (w, h))
        return 2
    before = md5(dst) if os.path.exists(dst) else "(无)"
    if before == UPSTREAM_MD5:
        print("当前图标 = 上游原图（正是要换掉的那张）")
    shutil.copyfile(src, dst)
    after = md5(dst)
    print("尺寸 %dx%d" % (w, h))
    print("替换前 md5 = " + before)
    print("替换后 md5 = " + after)
    if after == UPSTREAM_MD5:
        print("拒绝：新图与上游原图相同")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
