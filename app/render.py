# -*- coding: utf-8 -*-
"""渲染编排：把一篇文章 + 一份样式，变成可用的 HTML 与体检结果。

CLI（run.py）和 Web API 共用这一层，避免两条链路各写一遍导致行为不一致。
区别只在「图片路径怎么输出」：
  CLI    → 相对 out/ 的本地路径，浏览器直接能打开
  Web    → /media/<slug>/... 这种 URL，iframe 里才显示得出来
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from bs4 import BeautifulSoup

from gzh import assets, check as check_mod, cover as cover_mod, md2wx

from . import config_store as cs, dates

ROOT = cs.ROOT
PLACEHOLDER_DIR = ROOT / ".cache" / "placeholder"


def apply_placeholders(html: str, article_dir: Path, strict: bool) -> tuple[str, list[str]]:
    """缺图时用占位图顶上。

    写作过程中最常见的状态是：文字写完了，图还在找。这时候预览页一片破图，
    根本看不出排版效果。所以预览用占位图顶着，发布则严格模式直接报错。
    """
    soup = BeautifulSoup(html, "html.parser")
    missing: list[str] = []
    for img in soup.find_all("img"):
        src = img.get("src") or ""
        if not src or src.startswith(("http", "data:")):
            continue
        if (article_dir / src).resolve().exists():
            continue
        missing.append(src)
        if strict:
            continue
        ph = PLACEHOLDER_DIR / (Path(src).stem + ".png")
        assets.make_placeholder(ph, src)
        img["src"] = str(ph)
    return (str(soup) if missing else html), missing


def rewrite_images(html: str, article_dir: Path, *, out_dir: Path | None = None,
                   url_prefix: str | None = None) -> str:
    """把图片路径换成目标形态：本地相对路径 或 Web URL。"""
    soup = BeautifulSoup(html, "html.parser")
    changed = False
    for img in soup.find_all("img"):
        src = img.get("src") or ""
        if not src or src.startswith(("http", "data:")):
            continue
        target = Path(src)
        if not target.is_absolute():
            target = (article_dir / src).resolve()
        if url_prefix:
            try:
                rel = target.relative_to(article_dir)
                img["src"] = f"{url_prefix}/{rel.as_posix()}"
            except ValueError:
                img["src"] = "/media/_placeholder/" + target.name
        elif out_dir is not None:
            img["src"] = os.path.relpath(target, out_dir).replace("\\", "/")
        changed = True
    return str(soup) if changed else html


def render(slug: str, style: dict | None = None, *, url_prefix: str | None = None,
           out_dir: Path | None = None, strict: bool = False,
           text: str | None = None) -> dict:
    """主入口。返回 html / issues / meta / 统计。

    text 不为空时用它代替磁盘上的 md —— 编辑器里正在输入的内容要能实时预览。
    """
    if text is not None:
        meta, body = cs.parse(text)
    else:
        art = cs.read_article(slug)
        meta, body = art["meta"], art["body"]
    article_dir = cs.ARTICLES_DIR / slug

    if style is None:
        style = cs.get_style(slug)
    if style.get("publish", {}).get("author") and not meta.get("author"):
        meta = {**meta, "author": style["publish"]["author"]}
    # 日期只在这里算一次：预览正文和封面共用，两处永远是同一天
    date_str, date_source = dates.resolve(meta)

    lead = meta.get("lead") if style.get("lead_block", True) else None

    html = md2wx.convert(body, style, lead=lead)
    html, missing = apply_placeholders(html, article_dir, strict)

    issues = check_mod.run(html, meta, article_dir, base_dir=article_dir)
    if missing and not strict:
        for m in missing:
            issues.append({"level": "P1", "msg": f"缺图：{m}",
                           "hint": "预览里是占位图，发布前必须补齐"})
        order = {"P0": 0, "P1": 1, "P2": 2}
        issues.sort(key=lambda x: order[x["level"]])

    html = rewrite_images(html, article_dir, out_dir=out_dir, url_prefix=url_prefix)

    soup = BeautifulSoup(html, "html.parser")
    return {
        "slug": slug,
        "title": meta.get("title", ""),
        "date": date_str,
        "date_source": date_source,
        "meta": meta,
        "html": html,
        "issues": issues,
        "n_chars": md2wx.count_chars(html),
        "n_img": len(soup.find_all("img")),
        "missing_images": missing,
    }


def make_cover(slug: str, style: dict | None = None, out_dir: Path | None = None,
               text: str | None = None) -> Path:
    """生成封面。默认写到 articles/<slug>/out/cover.png。

    text 不为空时用它（编辑器里正在写的内容）取标题和日期，
    这样改了标题还没保存，封面预览也是新的。
    """
    if style is None:
        style = cs.get_style(slug)
    target_dir = out_dir or (cs.ARTICLES_DIR / slug / "out")
    target_dir.mkdir(parents=True, exist_ok=True)
    meta = cs.parse(text)[0] if text is not None else cs.read_article(slug)["meta"]
    date_str, _ = dates.resolve(meta)
    return Path(cover_mod.make_cover(
        meta.get("title", "") or "未命名",
        str(target_dir / "cover.png"),
        style,
        date_str=date_str,
        brand=style.get("cover_brand", ""),
        base_dir=str(cs.ARTICLES_DIR / slug),
    ))


def clean_out(slug: str) -> None:
    """清掉某篇文章的生成物（不动 md 和 images）。"""
    out = cs.ARTICLES_DIR / slug / "out"
    if out.exists():
        shutil.rmtree(out, ignore_errors=True)
