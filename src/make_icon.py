# -*- coding: utf-8 -*-
"""生成“ChatGPT MindMux”自有图标（两个重叠对话窗 + 加号）。

仅图标生成脚本使用 Pillow；应用运行时不需要 Pillow。
用法：python src/make_icon.py
输出：src/assets/icon.png（256px）与 src/assets/icon.ico（16/24/32/48/64/128/256）。
"""

from __future__ import annotations

import os
import sys

from PIL import Image, ImageDraw

MASTER = 1024  # 先在 4x 画布上绘制再缩小，获得平滑边缘
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def _vertical_gradient(size, top, bottom):
    img = Image.new("RGBA", (size, size))
    px = img.load()
    r0, g0, b0 = top
    r1, g1, b1 = bottom
    for y in range(size):
        t = y / float(size - 1)
        c = (
            int(round(r0 + (r1 - r0) * t)),
            int(round(g0 + (g1 - g0) * t)),
            int(round(b0 + (b1 - b0) * t)),
            255,
        )
        for x in range(size):
            px[x, y] = c
    return img


def make_icon_image(size=256):
    """绘制 1024px 主图并缩放到 size。"""
    s = MASTER
    base = Image.new("RGBA", (s, s), (0, 0, 0, 0))

    # 深墨蓝圆角方形底板（轻微纵向渐变）
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([20, 20, s - 20, s - 20], radius=220, fill=255)
    grad = _vertical_gradient(s, (26, 56, 86), (10, 26, 43))
    base.paste(grad, (0, 0), mask)

    # 后层对话窗（青绿），左下带小尾巴，内部三个白点
    back = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    bd = ImageDraw.Draw(back)
    teal = (16, 163, 127, 255)
    bd.rounded_rectangle([150, 176, 636, 620], radius=132, fill=teal)
    bd.polygon([(236, 596), (236, 742), (372, 612)], fill=teal)
    for cx in (292, 393, 494):
        bd.ellipse([cx - 26, 372 - 26, cx + 26, 372 + 26], fill=(255, 255, 255, 235))
    base.alpha_composite(back)

    # 前层对话窗（近白），右下带小尾巴，内部青绿加号
    front = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    fd = ImageDraw.Draw(front)
    paper = (244, 249, 252, 255)
    fd.rounded_rectangle([388, 368, 888, 796], radius=132, fill=paper)
    fd.polygon([(772, 772), (858, 772), (846, 902), (716, 790)], fill=paper)
    plus = (14, 143, 112, 255)
    px, py = 636, 580
    fd.rounded_rectangle([px - 96, py - 27, px + 96, py + 27], radius=27, fill=plus)
    fd.rounded_rectangle([px - 27, py - 96, px + 27, py + 96], radius=27, fill=plus)
    base.alpha_composite(front)

    return base.resize((size, size), Image.LANCZOS)


def main(out_dir=None):
    here = os.path.dirname(os.path.abspath(__file__))
    out_dir = out_dir or os.path.join(here, "assets")
    os.makedirs(out_dir, exist_ok=True)
    img = make_icon_image(256)
    png_path = os.path.join(out_dir, "icon.png")
    ico_path = os.path.join(out_dir, "icon.ico")
    img.save(png_path, format="PNG")
    img.save(ico_path, format="ICO", sizes=ICO_SIZES)
    print("PNG:", png_path, os.path.getsize(png_path), "bytes")
    print("ICO:", ico_path, os.path.getsize(ico_path), "bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
