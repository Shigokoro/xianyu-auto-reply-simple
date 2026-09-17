# -*- coding: utf-8 -*-
"""B-2：把指定的 PNG 设为面板品牌图标（favicon + 侧栏/登录页品牌图共用同一路径）。

为什么替换一个文件就够：全仓**只有** static/favicon.png 一个品牌资源，被 4 处引用
（index.html 的 link rel=icon 与侧栏 img、login.html 的 link rel=icon 与大图），
HTML 一行都不用改。

判据常量在 tools/brand_icon_meta.py（唯一真源），本文件不再自己抄一份。

用法：python3 tools/set_brand_icon.py <源PNG> [目标路径]
"""
import hashlib
import os
import shutil
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from brand_icon_meta import BRAND_ICON_MD5, UPSTREAM_AVATAR_MD5  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
    if before == UPSTREAM_AVATAR_MD5:
        print("当前图标 = 上游作者头像（正是要换掉的那张）")
    shutil.copyfile(src, dst)
    after = md5(dst)
    print("尺寸 %dx%d" % (w, h))
    print("替换前 md5 = " + before)
    print("替换后 md5 = " + after)
    if after == UPSTREAM_AVATAR_MD5:
        print("拒绝：新图与上游作者头像相同")
        return 1
    if after != BRAND_ICON_MD5:
        print("注意：新图标与 tools/brand_icon_meta.py 里登记的 BRAND_ICON_MD5 不同。")
        print("      这是一次有意的品牌变更 —— 请把 BRAND_ICON_MD5 改成 " + after + "，")
        print("      否则 tests/test_brand_icon_replaced.py 会红。那道闸就是为了拦住")
        print("      像 B-2 那样悄悄把图标换掉的操作。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
