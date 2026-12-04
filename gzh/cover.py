# -*- coding: utf-8 -*-
"""封面合成：900×383（2.35:1）。

这个比例不是随便定的——公众号列表页按 2.35:1 裁切，比例不对标题会被切掉
一截。所以尺寸写死，只调版式。

封面有三种"来源"，优先级从高到低：
  custom_image   用户自己的完整封面，居中裁成 2.35:1，原样使用
  bg_image       AI 按标题生成的背景图：左侧压白，叠印标题（bg_text 可关）
  （都没有）      按版式用纯色底合成，共三套：
                   left-bar     左侧竖线（默认，最像杂志）
                   center       标题居中，下方一条主色短线
                   bottom-band  底部实色带，品牌与日期反白

字体统一从 app/fonts 取，不再各处写死路径。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import fonts  # noqa: E402

W, H = 900, 383
PAD_L, PAD_R = 72, 72

# 中文排印的「避头尾」：这些标点不能出现在行首
NO_START = "、。，．：；！？）］｝」』】》”’%‰℃"
# 这些不能留在行尾
NO_END = "（［｛「『【《“‘"


def _wrap(draw, text: str, font, max_w: float) -> list[str]:
    """按像素宽度折行，并做基本的避头尾处理。

    中文逐字断行时，最容易出现的就是「、」或「。」被顶到下一行开头，
    视觉上很刺眼。这里做两件事：
      行首不放标点 —— 让它挤在上一行末尾
      行尾不放开引号 —— 把它推到下一行
    """
    lines: list[str] = []
    cur = ""
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        cand = cur + ch
        if draw.textlength(cand, font=font) <= max_w:
            cur = cand
            continue
        if ch in NO_START:
            lines.append(cand)
            cur = ""
            continue
        if cur and cur[-1] in NO_END:
            lines.append(cur[:-1])
            cur = cur[-1] + ch
            continue
        lines.append(cur)
        cur = ch
    if cur:
        lines.append(cur)
    return lines


def _fit(draw, title: str, max_w: float, max_lines: int = 3):
    """自适应字号：先大后小，凑到行数上限以内。"""
    for size, lh in ((46, 64), (42, 58), (38, 53), (34, 48), (30, 44), (26, 38)):
        font = fonts.get(size, bold=True)
        lines = _wrap(draw, title, font, max_w)
        if len(lines) <= max_lines:
            return font, lines, lh
    font = fonts.get(26, bold=True)
    return font, _wrap(draw, title, font, max_w)[:max_lines], 38


def _use_custom(src: Path, out_path: str) -> str:
    """用自定义图当封面：居中裁成 2.35:1，避免列表页裁切时把主体切掉。"""
    from PIL import Image as _Image

    with _Image.open(src) as im:
        im = im.convert("RGB")
        target_ratio = W / H
        w, h = im.size
        if w / h > target_ratio:          # 太宽，裁左右
            new_w = int(h * target_ratio)
            left = (w - new_w) // 2
            im = im.crop((left, 0, left + new_w, h))
        else:                              # 太高，裁上下
            new_h = int(w / target_ratio)
            top = (h - new_h) // 2
            im = im.crop((0, top, w, top + new_h))
        im = im.resize((W, H), _Image.LANCZOS)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        im.save(out_path, "PNG")
    return out_path


def _resolve(src: str, base_dir: str | None) -> Path:
    p = Path(src)
    return p if p.is_absolute() else Path(base_dir or ".") / src


def _crop_ratio(im, ratio: float, max_w: int):
    """任意图居中裁成指定比例；比 max_w 宽才缩小，从不放大。"""
    w, h = im.size
    if w / h > ratio:
        nw = int(h * ratio)
        left = (w - nw) // 2
        im = im.crop((left, 0, left + nw, h))
    else:
        nh = int(w / ratio)
        top = (h - nh) // 2
        im = im.crop((0, top, w, top + nh))
    if im.width > max_w:
        im = im.resize((max_w, round(max_w / ratio)), Image.LANCZOS)
    return im


def _scrim() -> Image.Image:
    """压白用的遮罩：左侧一块实心、向右渐隐，底部再托一条保证小字可读。

    只做左半边是为了让 AI 图的主体（提示词里要求放右侧）不被盖住。
    """
    row = Image.new("L", (W, 1))
    hold, fade_end, floor = int(W * 0.50), int(W * 0.88), 36
    top_a, bottom_a = 244, 205
    row.putdata([
        top_a if x <= hold
        else int(top_a - (top_a - floor) * (x - hold) / max(1, fade_end - hold))
        if x < fade_end else floor
        for x in range(W)])
    left = row.resize((W, H))
    col = Image.new("L", (1, H))
    band = 86
    col.putdata([int(bottom_a * max(0.0, (y - (H - band)) / band)) for y in range(H)])
    bottom = col.resize((W, H))
    return ImageChops.lighter(left, bottom)


def _use_bg_image(src: Path, out_path: str, title: str, style: dict,
                  date_str: str, brand: str) -> str:
    """AI 背景图模式：图铺满 → 左侧压白 → 叠印标题。"""
    bg_color = style.get("cover_bg") or style.get("bg") or "#fafafa"
    img = _crop_ratio(Image.open(src).convert("RGB"), W / H, 2 * W)
    img = img.resize((W, H), Image.LANCZOS)
    if style.get("cover_bg_text", True):
        img = Image.composite(Image.new("RGB", (W, H), bg_color), img, _scrim())
        draw = ImageDraw.Draw(img)
        _draw_on_image(draw, title,
                       style.get("accent", "#3f3f46"), style.get("text", "#2b2b30"),
                       style.get("muted", "#8a8a94"), int(style.get("cover_bar_width", 4)),
                       brand, date_str, style.get("cover_date", True))
    img.save(out_path, "PNG")
    return out_path


def _draw_on_image(draw, title, accent, text_c, muted, bar_w, brand, date_str, show_date):
    """压白区域里的版式：标题只占左侧一半，品牌和日期并排放在左下。"""
    pad = 60
    max_w = int(W * 0.50) - pad - 10
    font, lines, lh = _fit(draw, title or "未命名", max_w)
    block_h = len(lines) * lh
    top = max(48, (H - block_h) // 2 - 22)

    bar_x = pad - 22
    draw.rectangle([bar_x, top + 8, bar_x + bar_w, top + block_h - 14], fill=accent)

    y = top
    for ln in lines:
        draw.text((pad, y), ln, font=font, fill=text_c)
        y += lh

    parts = [x for x in (brand, date_str if show_date else "") if x]
    small = fonts.get(16)
    base_y = H - 58
    # 文字下面垫一小段线，和纯色版式的"底部信息行"呼应；只画在压白范围内
    draw.line([(pad, base_y - 12), (int(W * 0.50) - 24, base_y - 12)], fill=muted, width=1)
    if parts:
        draw.text((pad, base_y), "   ·   ".join(parts), font=small, fill=muted)


def make_cover(title: str, out_path: str, style: dict,
               date_str: str = "", brand: str = "", base_dir: str | None = None) -> str:
    """生成封面，返回文件路径。来源优先级见文件头。"""
    custom = (style.get("cover_custom") or "").strip()
    if custom:
        src = _resolve(custom, base_dir)
        if src.is_file():
            return _use_custom(src, out_path)

    bg_image = (style.get("cover_bg_image") or "").strip()
    if bg_image:
        src = _resolve(bg_image, base_dir)
        if src.is_file():
            os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
            return _use_bg_image(src, out_path, title, style, date_str, brand)

    bg = style.get("cover_bg") or style.get("bg") or "#fafafa"
    accent = style.get("accent", "#3f3f46")
    text_c = style.get("text", "#2b2b30")
    muted = style.get("muted", "#8a8a94")
    line_c = style.get("line", "#e6e6e9")
    template = style.get("cover_template", "left-bar")
    bar_w = int(style.get("cover_bar_width", 4))
    brand = brand or style.get("cover_brand", "")
    show_date = style.get("cover_date", True)
    title = title or "未命名"

    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)

    if template == "bottom-band":
        _draw_bottom_band(img, draw, title, accent, text_c, brand, date_str, show_date)
    elif template == "center":
        _draw_center(draw, title, text_c, muted, line_c, accent, brand, date_str, show_date)
    else:
        _draw_left_bar(draw, title, accent, text_c, muted, line_c, bar_w, brand,
                       date_str, show_date)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    img.save(out_path, "PNG")
    return out_path


# ── 版式一：左侧竖线 ────────────────────────────────────────

def _draw_left_bar(draw, title, accent, text_c, muted, line_c, bar_w,
                   brand, date_str, show_date):
    max_w = W - PAD_L - PAD_R
    font, lines, lh = _fit(draw, title, max_w)
    block_h = len(lines) * lh
    top = max(72, (H - 62 - block_h) // 2 - 8)

    bar_x = PAD_L - 22
    draw.rectangle([bar_x, top + 8, bar_x + bar_w, top + block_h - 14], fill=accent)

    y = top
    for ln in lines:
        draw.text((PAD_L, y), ln, font=font, fill=text_c)
        y += lh

    line_y = H - 70
    draw.line([(PAD_L, line_y), (W - PAD_R, line_y)], fill=line_c, width=1)
    small = fonts.get(17)
    if brand:
        draw.text((PAD_L, line_y + 16), brand, font=small, fill=muted)
    if show_date and date_str:
        tw = draw.textlength(date_str, font=small)
        draw.text((W - PAD_R - tw, line_y + 16), date_str, font=small, fill=muted)


# ── 版式二：标题居中 ────────────────────────────────────────

def _draw_center(draw, title, text_c, muted, line_c, accent, brand, date_str, show_date):
    max_w = W - PAD_L * 2
    font, lines, lh = _fit(draw, title, max_w, max_lines=2)
    block_h = len(lines) * lh
    top = (H - block_h) // 2 - 14

    y = top
    for ln in lines:
        tw = draw.textlength(ln, font=font)
        draw.text(((W - tw) / 2, y), ln, font=font, fill=text_c)
        y += lh

    # 标题下方一小段主色短线，代替竖线的视觉锚点
    draw.rectangle([W / 2 - 24, y + 12, W / 2 + 24, y + 15], fill=accent)

    small = fonts.get(16)
    parts = [p for p in (brand, date_str if show_date else "") if p]
    if parts:
        label = "   ·   ".join(parts)
        tw = draw.textlength(label, font=small)
        draw.text(((W - tw) / 2, H - 54), label, font=small, fill=muted)


# ── 版式三：底部色带 ────────────────────────────────────────

def _draw_bottom_band(img, draw, title, accent, text_c, brand, date_str, show_date):
    band_h = 96
    draw.rectangle([0, H - band_h, W, H], fill=accent)

    max_w = W - PAD_L - PAD_R
    font, lines, lh = _fit(draw, title, max_w)
    block_h = len(lines) * lh
    y = max(56, (H - band_h - block_h) // 2)

    for ln in lines:
        draw.text((PAD_L, y), ln, font=font, fill=text_c)
        y += lh

    small = fonts.get(17)
    ty = H - band_h + (band_h - 22) / 2
    if brand:
        draw.text((PAD_L, ty), brand, font=small, fill="#ffffff")
    if show_date and date_str:
        tw = draw.textlength(date_str, font=small)
        draw.text((W - PAD_R - tw, ty), date_str, font=small, fill="#ffffff")
