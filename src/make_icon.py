# -*- coding: utf-8 -*-
"""生成 MindMux 自有图标（Split Prism 彩色渐变版）。

主视觉来自用户提供的品牌设计稿，母版存放于：
  src/assets/brand-app-icon.png   （1024px：白色圆角底板 + 彩色渐变棱镜）
  src/assets/brand-split-prism.png（512px：透明底彩色渐变棱镜，供其它场景使用）

仅图标生成脚本使用 Pillow；应用运行时不需要 Pillow。
用法：python src/make_icon.py
输出：src/assets/icon.png（256px）与 src/assets/icon.ico（16/24/32/48/64/128/256）。
"""

from __future__ import annotations

import os
import sys

from PIL import Image

MASTER_NAME = "brand-app-icon.png"
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def make_icon_image(size=256):
    """从 1024px 母版缩放到目标尺寸；母版缺失时无法生成。"""
    here = os.path.dirname(os.path.abspath(__file__))
    master = os.path.join(here, "assets", MASTER_NAME)
    if not os.path.isfile(master):
        raise FileNotFoundError("缺少品牌图标母版：%s" % master)
    return Image.open(master).convert("RGBA").resize((int(size), int(size)), Image.LANCZOS)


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
