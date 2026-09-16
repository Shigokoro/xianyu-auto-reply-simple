# -*- coding: utf-8 -*-
"""生成品牌图标候选（B-2）。纯 Pillow 绘制，不用任何外部素材，也不复制闲鱼商标。

用法（容器内）：python3 /app/tools/make_icons.py [输出目录]
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

S = 256
RADIUS = 56
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]


def font(size):
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def rounded_bg(top, bottom):
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for y in range(S):
        t = y / (S - 1)
        d.line([(0, y), (S, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=RADIUS, fill=255)
    img.putalpha(mask)
    return img


def centered_text(draw, text, f, y_offset=0, fill=(255, 255, 255, 255)):
    box = draw.textbbox((0, 0), text, font=f)
    w, h = box[2] - box[0], box[3] - box[1]
    draw.text(((S - w) / 2 - box[0], (S - h) / 2 - box[1] + y_offset), text, font=f, fill=fill)


def icon_chat_parcel():
    """方案 A：聊天气泡 + 包裹（语义：自动回复 + 自动发货）"""
    img = rounded_bg((37, 99, 235), (29, 78, 216))     # 蓝
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([52, 58, 176, 146], radius=22, fill=(255, 255, 255, 255))
    d.polygon([(86, 146), (86, 182), (122, 146)], fill=(255, 255, 255, 255))
    for i, y in enumerate((84, 104, 124)):
        d.rounded_rectangle([72, y, 156 - i * 22, y + 8], radius=4, fill=(29, 78, 216, 255))
    d.rounded_rectangle([150, 150, 214, 214], radius=14, fill=(255, 255, 255, 255))
    d.line([(150, 172), (182, 190), (214, 172)], fill=(29, 78, 216, 255), width=8)
    d.line([(182, 190), (182, 214)], fill=(29, 78, 216, 255), width=8)
    return img


def icon_letters(text, top, bottom):
    img = rounded_bg(top, bottom)
    d = ImageDraw.Draw(img)
    centered_text(d, text, font(112 if len(text) <= 2 else 84), y_offset=-4)
    return img


def icon_reply_box():
    """方案 D：对话气泡内嵌对勾（语义：自动回复已处理）"""
    img = rounded_bg((15, 118, 110), (13, 92, 86))     # 青绿
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([40, 52, 216, 172], radius=26, fill=(255, 255, 255, 255))
    d.polygon([(74, 172), (74, 214), (122, 172)], fill=(255, 255, 255, 255))
    d.line([(86, 112), (118, 144), (172, 84)], fill=(13, 92, 86, 255), width=18, joint="curve")
    return img


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "/app/_vis/icons"
    os.makedirs(out, exist_ok=True)
    made = []
    for name, img in (
        ("cand_a_chat_parcel.png", icon_chat_parcel()),
        ("cand_b_xy.png", icon_letters("XY", (37, 99, 235), (29, 78, 216))),
        ("cand_c_l4.png", icon_letters("L4", (51, 65, 85), (30, 41, 59))),
        ("cand_d_reply_check.png", icon_reply_box()),
    ):
        path = os.path.join(out, name)
        img.save(path, "PNG", optimize=True)
        made.append((name, os.path.getsize(path)))
    for n, sz in made:
        print("%-28s %d bytes" % (n, sz))
    print("OUT_DIR " + out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
