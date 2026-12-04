# -*- coding: utf-8 -*-
"""发布前体检。

存在的理由：微信对错误的反馈极差——图片挂掉不报错、样式丢失不报错、
外链图被静默过滤也不报错。所以你只能在本地先拦一遍。

级别：
  P0 必须改，否则一定出问题（阻断）
  P1 建议改，发出去能看但有瑕疵
  P2 属于内容质量提醒，自己判断
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from bs4 import BeautifulSoup

CJK = re.compile(r"[\u4e00-\u9fff]")

# 半角标点出现在中文语境里 —— 是最常见的"看起来不专业"细节
HALF_PUNCT = re.compile(r"[\u4e00-\u9fff][,.;:!?]|[,.;:!?][\u4e00-\u9fff]")

# 广告法极限词（精选，不做全量词库以免误伤）
BANNED = [
    "最好", "最佳", "最强", "最优", "第一品牌", "全国第一", "世界第一",
    "国家级", "世界级", "顶级", "唯一", "永久", "绝对", "100%有效",
    "史上最", "全网最", "销量第一",
]

FORBIDDEN_TAGS = ("script", "iframe", "form", "style", "link", "input")


def _issue(level, msg, hint=""):
    return {"level": level, "msg": msg, "hint": hint}


def run(html: str, meta: dict, article_dir: Path,
        base_dir: Path | None = None) -> list[dict]:
    """base_dir 是 HTML 所在目录（out/），图片路径相对它解析。"""
    issues: list[dict] = []
    base = base_dir or article_dir
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text()
    plain = re.sub(r"\s+", "", text)

    title = (meta.get("title") or "").strip()
    digest = (meta.get("digest") or "").strip()

    # ── 标题 ──
    if not title:
        issues.append(_issue("P0", "标题为空", "在 article.md 的 --- 头信息里填 title"))
    else:
        if len(title) > 64:
            issues.append(_issue("P0", f"标题 {len(title)} 字，超过微信上限 64 字",
                                 "精简标题"))
        elif len(title) > 26:
            issues.append(_issue("P1", f"标题 {len(title)} 字，列表页可能被截断",
                                 "建议控制在 18–26 字"))

    # ── 摘要 ──
    if not digest:
        issues.append(_issue("P1", "没有摘要", "填 digest，它决定分享卡片上显示什么"))
    elif len(digest) > 120:
        issues.append(_issue("P1", f"摘要 {len(digest)} 字，超过 120 字会被截断",
                             "压到 60–100 字更好"))

    # ── 正文长度 ──
    if len(plain) < 100:
        issues.append(_issue("P0", f"正文只有 {len(plain)} 字，疑似没写内容", ""))
    elif len(plain) < 800:
        issues.append(_issue("P2", f"正文 {len(plain)} 字，偏短",
                             "公众号长文 1800–3000 字更容易被读完"))

    # ── 结构 ──
    # 四种小标题样式生成的 HTML 不同：竖线用 border-left、下划线用 border-bottom、
    # 加粗和编号靠自己的 font-weight。只认 border-left 会让另外三种误报。
    heading = soup.find(
        "p", style=re.compile(r"border-left|border-bottom|font-weight:\s*(?:700|bold)"))
    if not heading:
        issues.append(_issue("P2", "没有小标题", "长文加分节标题，手机上好扫读"))

    # ── 图片 ──
    imgs = soup.find_all("img")
    img_dir = article_dir / "images"
    files = ([f for f in img_dir.glob("*") if f.is_file() and not f.name.startswith(".")]
             if img_dir.exists() else [])

    for f in files:
        if f.suffix.lower() not in (".jpg", ".jpeg", ".png"):
            issues.append(_issue("P0", f"图片格式不支持：{f.name}",
                                 "微信正文只收 jpg / png，GIF 和 webp 都不行"))
            continue
        size_kb = f.stat().st_size / 1024
        if size_kb > 1024:
            issues.append(_issue("P1", f"{f.name} 有 {size_kb:.0f}KB，超过 1MB",
                                 "程序会自动压缩，但原图小一点上传更快"))
        try:
            from PIL import Image
            with Image.open(f) as im:
                if im.width < 600:
                    issues.append(_issue("P2", f"{f.name} 宽度只有 {im.width}px",
                                         "正文图建议 1080px 宽，手机上才不糊"))
        except Exception:
            issues.append(_issue("P1", f"{f.name} 无法读取，可能已损坏", "重新导出一份"))

    if not imgs and files:
        issues.append(_issue("P1", f"images/ 里有 {len(files)} 张图，但正文没引用",
                             "在 article.md 里写 ![](images/xxx.png)"))
    if not imgs:
        issues.append(_issue("P2", "正文没有配图", "纯文字长文在手机上很难读完"))
    elif len(imgs) > 8:
        issues.append(_issue("P2", f"配图 {len(imgs)} 张，偏多",
                             "每 500–700 字一张比较舒服，多了会稀释文字"))

    for img in imgs:
        src = img.get("src") or ""
        if src.startswith("http"):
            issues.append(_issue("P0", "正文里有外链图片", "外链会被微信静默过滤，改成本地文件"))
        elif not src.startswith("data:"):
            path = (base / src).resolve()
            if not path.exists():
                issues.append(_issue("P0", f"图片不存在：{src}", "检查 images/ 目录和文件名"))

    # ── 禁用标签 ──
    for name in FORBIDDEN_TAGS:
        if soup.find(name):
            issues.append(_issue("P0", f"HTML 里含 <{name}>",
                                 "微信会剥离，且可能导致整篇样式失效"))

    # ── span leaf 完整性（自检渲染器）──
    naked = []
    for node in soup.find_all(string=True):
        if not node.strip() or not CJK.search(node):
            continue
        p = node.parent
        if p is not None and p.name == "span" and p.has_attr("leaf"):
            continue
        naked.append(node.strip()[:18])
    if naked:
        issues.append(_issue("P0", f"有 {len(naked)} 处文字没被 <span leaf> 包裹",
                             f"例如：{naked[0]} —— 粘贴后样式会成片失效"))

    # ── 标点 ──
    hits = HALF_PUNCT.findall(text)
    if hits:
        issues.append(_issue("P1", f"中文里混了 {len(hits)} 处半角标点",
                             "改成全角，细节影响质感"))

    # ── 极限词 ──
    found = [w for w in BANNED if w in text]
    if found:
        issues.append(_issue("P1", "疑似广告法极限词：" + "、".join(found),
                             "换成客观表述，被投诉会被扣分"))

    # ── 段长（按源码行粗判）──
    long_paras = [p for p in soup.find_all("p")
                  if len(p.get_text()) > 180 and "border-left" not in (p.get("style") or "")]
    if long_paras:
        issues.append(_issue("P2", f"有 {len(long_paras)} 个段落超过 180 字",
                             "手机上一屏读不完，建议拆段"))

    order = {"P0": 0, "P1": 1, "P2": 2}
    issues.sort(key=lambda x: order[x["level"]])
    return issues


def summary(issues: list[dict]) -> tuple[int, int, int]:
    return (sum(1 for i in issues if i["level"] == "P0"),
            sum(1 for i in issues if i["level"] == "P1"),
            sum(1 for i in issues if i["level"] == "P2"))
