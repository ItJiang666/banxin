# -*- coding: utf-8 -*-
"""图片预处理：把各种来源的图整理成微信能收的样子。

微信正文图的三条硬限制：
  格式只收 jpg / png（webp、gif 一律拒）
  单张 < 1MB
  尺寸不限制，但超过 1080px 宽对手机阅读是浪费

还有两个不写在文档里、但会踩到的坑：
  透明背景 PNG 在部分机型上显示成黑块 —— 铺白底
  中文文件名上传后链接会变成乱码 —— 改成 ASCII 名
"""
from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path

from PIL import Image, ImageFont

MAX_KB = 1000        # 留 24KB 余量，微信的 1MB 是 1024KB
MAX_WIDTH = 1080
JPEG_QUALITIES = (88, 80, 72, 64, 56)


def _flatten(img: Image.Image) -> Image.Image:
    """透明背景铺白，否则深色模式下会变成黑块。"""
    if img.mode in ("RGBA", "LA"):
        bg = Image.new("RGB", img.size, (255, 255, 255))
        alpha = img.convert("RGBA").split()[-1]
        bg.paste(img.convert("RGBA"), mask=alpha)
        return bg
    if img.mode == "P":
        return _flatten(img.convert("RGBA"))
    return img.convert("RGB")


def _safe_name(src: Path, ext: str) -> str:
    """中文名上传后链接会乱码，统一改成 原名拼音化不可靠，用哈希。"""
    stem = src.stem
    if stem.isascii() and stem.replace("-", "").replace("_", "").isalnum():
        base = stem
    else:
        base = hashlib.md5(stem.encode("utf-8")).hexdigest()[:8]
    return f"{base}{ext}"


def prepare(src: Path) -> tuple[bytes, str]:
    """返回 (图片字节, 上传用文件名)。必要时压缩到 1MB 以内。"""
    src = Path(src)
    with Image.open(src) as im:
        img = _flatten(im)

    # 超大图先缩到 1080 宽
    if img.width > MAX_WIDTH:
        h = round(img.height * MAX_WIDTH / img.width)
        img = img.resize((MAX_WIDTH, h), Image.LANCZOS)

    is_png = src.suffix.lower() == ".png"

    # PNG 保留原格式（线条图更清晰），超限才转 JPEG
    if is_png:
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        data = buf.getvalue()
        if len(data) / 1024 <= MAX_KB:
            return data, _safe_name(src, ".png")

    for q in JPEG_QUALITIES:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, optimize=True, progressive=True)
        data = buf.getvalue()
        if len(data) / 1024 <= MAX_KB:
            return data, _safe_name(src, ".jpg")

    # 还超标就继续缩尺寸
    cur = img
    while cur.width > 600:
        cur = cur.resize((round(cur.width * 0.85), round(cur.height * 0.85)), Image.LANCZOS)
        buf = io.BytesIO()
        cur.save(buf, "JPEG", quality=72, optimize=True)
        data = buf.getvalue()
        if len(data) / 1024 <= MAX_KB:
            return data, _safe_name(src, ".jpg")

    raise ValueError(f"{src.name} 压缩失败，请手动处理后再试")


def mime_of(filename: str) -> str:
    return "image/png" if filename.lower().endswith(".png") else "image/jpeg"


def _font(size: int):
    """字体统一从 app/fonts 取。局部导入，避免 gzh ← app 的循环引用。"""
    from app import fonts
    return fonts.get(size)


def make_placeholder(out_path: Path, label: str) -> Path:
    """给还没找到的图片画一张占位图，让预览能正常看。

    写作时最常见的状态是：文字写完了，图还在找。这时候预览页一片破图，
    根本没法判断排版效果。用占位图顶上去，位置和比例都是对的。
    """
    from PIL import ImageDraw

    W, H = 1080, 620
    img = Image.new("RGB", (W, H), "#f2f2f4")
    d = ImageDraw.Draw(img)
    d.rectangle([1, 1, W - 2, H - 2], outline="#d8d8de", width=3)

    # 中间画个叉，一眼看出是占位
    d.line([(W // 2 - 60, H // 2 - 96), (W // 2 + 60, H // 2 - 6)], fill="#c9c9d1", width=4)
    d.line([(W // 2 + 60, H // 2 - 96), (W // 2 - 60, H // 2 - 6)], fill="#c9c9d1", width=4)

    big = _font(40)
    small = _font(26)
    for text, font, y, color in (
        ("缺图", big, H // 2 + 20, "#9a9aa4"),
        (label, small, H // 2 + 78, "#b4b4bd"),
    ):
        w = d.textlength(text, font=font)
        d.text(((W - w) / 2, y), text, font=font, fill=color)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG")
    return out_path


def show(path: Path) -> str:
    """给控制台看的体积描述。"""
    kb = Path(path).stat().st_size / 1024
    return f"{kb:.0f}KB"
