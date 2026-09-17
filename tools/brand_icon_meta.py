# -*- coding: utf-8 -*-
"""品牌图标判据的**唯一真源**。

为什么单独放一个模块：这两条 md5 原先在 set_brand_icon.py、vis_check_brand.py、
tests/test_brand_icon_replaced.py 里各写了一份（共 3 份），而守卫只断言"三处文本一致" ——
于是三处**同时写错**时全绿。2026-09-17 查出的图标事故正是这样发生的：

  · 真正的上游作者头像 = d456907103c7a3434a475c83cc9cbb6d（96x96，commit 1a3c2d0 = tag pre-L4）
  · 本仓 S1-P1（commit 1f430d7）自绘的"蓝底白鱼" = 4f48a564e4a695017358c8a20a35d686（256x256）
  · B-2（commit 764be73）把**小鱼**误当成"上游原图"换掉了，从此 4f48a564 被当成"上游"
    写进三处常量，真正的上游 d4569071 反而没人记得。

证据（可复现）：git cat-file blob <rev>:static/favicon.png 逐版算 md5。
本模块被 tools/set_brand_icon.py、tools/vis_check_brand.py、
tests/test_brand_icon_replaced.py 共同引用；守卫会断言这两个字面量**只出现在本文件里**。
"""

# 上游作者本人的头像（要被换掉的那张）。96x96 PNG。
UPSTREAM_AVATAR_MD5 = "d456907103c7a3434a475c83cc9cbb6d"

# 本项目**有意使用**的品牌图标 = 自绘"蓝底白鱼"（256x256 PNG）。
# 换图标时必须同步改这个值，否则 tests/test_brand_icon_replaced.py 会红 —— 这是故意的：
# B-2 那次"悄悄把图标换成了别的东西"就是没有这道闸。
BRAND_ICON_MD5 = "4f48a564e4a695017358c8a20a35d686"

# 品牌图标的唯一路径（<link rel=icon> 与侧栏/登录页 <img> 共用）
ICON_PATH = "/static/favicon.png"
