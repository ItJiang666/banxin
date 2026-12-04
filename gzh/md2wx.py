# -*- coding: utf-8 -*-
"""Markdown → 微信公众号可用的内联样式 HTML。

微信编辑器的三条硬约束：
1. <style> 块和 class 会被整段剥离 —— 只能写内联 style
2. 纯文本节点必须包在 <span leaf=""> 里 —— 漏了会让样式成片失效，且不报错
3. 外链图片会被静默过滤 —— 图必须是微信自己的链接（这一步在发布模块做）

入参从「主题名」改成了扁平的样式 dict（由 config_store.flatten 生成），
这样网页上改一个字号，渲染结果立刻跟着变。
"""
from __future__ import annotations

import re
from html import escape

from bs4 import BeautifulSoup, NavigableString, Tag

_CJK_RE = re.compile(r"[\u2e80-\u9fff\u3000-\u303f\uff00-\uffef]")


def _norm_text(s: str) -> str:
    """压掉源码里的换行：中文之间不留空格，英文之间留一个空格。

    Markdown 里一个段落常常折成多行，直接输出会在中文之间插入空格，
    看起来像"排版错了"，其实是换行符被当成空白。
    """
    def repl(m):
        before = s[m.start() - 1] if m.start() > 0 else ""
        after = s[m.end()] if m.end() < len(s) else ""
        return "" if (_CJK_RE.match(before) or _CJK_RE.match(after)) else " "
    return re.sub(r"[ \t]*[\r\n]+[ \t]*", repl, s)


def _styles(t: dict) -> dict:
    """把配置翻译成每个标签的内联样式字符串。"""
    fs = t.get("font_size", 16)
    lh = t.get("line_height", 1.78)
    ls = t.get("letter_spacing", 0.35)
    gap = t.get("para_gap", 22)
    hs = t.get("heading_size", 19)
    radius = t.get("radius", 6)
    accent, text = t.get("accent", "#3f3f46"), t.get("text", "#2b2b30")

    h_base = (f"margin:{round(hs * 2)}px 0 {round(hs * 0.95)}px;font-size:{hs}px;"
              "font-weight:700;line-height:1.5;")
    style_variant = t.get("heading_style", "bar")
    if style_variant == "bar":
        h_base += f"padding-left:11px;border-left:3px solid {accent};color:{text};"
    elif style_variant == "underline":
        h_base += f"border-bottom:2px solid {accent};padding-bottom:7px;color:{text};"
    else:  # bold / number：编号由 convert 里插入
        h_base += f"color:{text};"

    align = "text-align:justify;" if t.get("text_align") == "justify" else ""
    return {
        "p": (f"margin:0 0 {gap}px;font-size:{fs}px;line-height:{lh};"
              f"letter-spacing:{ls}px;color:{text};{align}"),
        "h": h_base,
        "h3": (f"margin:{round(hs * 1.5)}px 0 {round(hs * 0.75)}px;"
               f"font-size:{max(15, hs - 2)}px;font-weight:700;line-height:1.6;"
               f"color:{accent};"),
        "h4": (f"margin:{round(hs * 1.25)}px 0 {round(hs * 0.65)}px;"
               f"font-size:{fs}px;font-weight:700;line-height:1.6;color:{text};"),
        "strong": f"font-weight:700;color:{text};",
        "em": f"font-style:normal;color:{accent};",
        "code": (f"font-family:Menlo,Consolas,monospace;font-size:{max(12, fs - 2)}px;"
                 f"background:{t.get('tint', '#f5f5f6')};color:{accent};"
                 f"padding:2px 5px;border-radius:{min(radius, 4)}px;"),
        "li": (f"margin:0 0 {round(gap * 0.55)}px;padding-left:1.15em;text-indent:-1.15em;"
               f"font-size:{fs}px;line-height:{lh};letter-spacing:{ls}px;color:{text};"),
    }


def _only_child_is_img(p: Tag) -> bool:
    kids = [c for c in p.children if isinstance(c, Tag) or str(c).strip()]
    return len(kids) == 1 and isinstance(kids[0], Tag) and kids[0].name == "img"


def convert(md_text: str, style: dict, lead: str | None = None) -> str:
    """主入口：Markdown 正文 → 微信 HTML 片段。"""
    import markdown as mdlib

    t = style
    st = _styles(t)
    accent = t.get("accent", "#3f3f46")
    text_c = t.get("text", "#2b2b30")
    muted = t.get("muted", "#8a8a94")
    tint = t.get("tint", "#f5f5f6")
    line_c = t.get("line", "#e6e6e9")
    quote_c = t.get("quote", "#5c5c66")
    radius = t.get("radius", 6)
    base_fs = t.get("font_size", 16)
    caption_align = "center" if t.get("caption_align", "center") == "center" else "left"
    # 配图圆角单独一项：截图、流程图往往想要直角，跟引用块的圆角不是一回事
    img_radius = t.get("img_radius", radius)

    src = mdlib.markdown(md_text, extensions=["extra", "sane_lists", "tables"])
    soup = BeautifulSoup(src, "html.parser")
    links: list[tuple[str, str]] = []

    # ── 1. 代码块：逐行拆成 <p> ──────────────────────────────
    for pre in soup.find_all("pre"):
        code = pre.find("code")
        raw = (code or pre).get_text()
        block = soup.new_tag("section")
        block["style"] = (f"margin:24px 0;padding:14px 16px;background:{tint};"
                          f"border-radius:{radius}px;overflow-x:auto;")
        for row_line in raw.replace("\t", "    ").split("\n"):
            row = soup.new_tag("p")
            row["style"] = ("margin:0;font-family:Menlo,Consolas,monospace;font-size:13px;"
                            "line-height:1.75;white-space:pre-wrap;word-break:break-all;"
                            f"color:{text_c};")
            # 行首缩进的空格必须换成不换行空格，否则 HTML 折叠成 0
            row.append(NavigableString(row_line.replace(" ", "\u00a0")
                                       if row_line.strip() else "\u00a0"))
            block.append(row)
        pre.replace_with(block)

    # ── 2. 图片：包成 figure，alt 当图注 ──────────────────────
    for img in soup.find_all("img"):
        alt = (img.get("alt") or "").strip()
        img["style"] = (f"width:100%;display:block;border-radius:{img_radius}px;"
                        f"margin:0;")
        for attr in ("width", "height", "class", "id", "loading"):
            img.attrs.pop(attr, None)
        parent = img.parent
        if parent and parent.name == "p" and _only_child_is_img(parent):
            fig = soup.new_tag("section")
            fig["style"] = "margin:26px 0;"
            parent.replace_with(fig)
            fig.append(img.extract())
            if alt:
                cap = soup.new_tag("p")
                cap["style"] = (f"margin:10px 0 0;text-align:{caption_align};font-size:13px;"
                                f"line-height:1.6;color:{muted};letter-spacing:0.5px;")
                cap.append(NavigableString(alt))
                fig.append(cap)

    # ── 3. 列表：转成悬挂缩进的 <p> ───────────────────────────
    for lst in soup.find_all(["ul", "ol"]):
        ordered = lst.name == "ol"
        tags = []
        for i, li in enumerate(lst.find_all("li", recursive=False)):
            p = soup.new_tag("p")
            p["style"] = st["li"]
            bullet = soup.new_tag("span")
            bullet["style"] = f"color:{accent};font-weight:700;margin-right:5px;"
            bullet.append(NavigableString(f"{i + 1}." if ordered else "·"))
            p.append(bullet)
            for child in list(li.children):
                p.append(child.extract())
            tags.append(p)
        if tags:
            lst.replace_with(*tags)
        else:
            lst.decompose()

    # ── 4. 块级元素上样式（标题降级成 <p>）───────────────────
    # 微信会改写 h1–h6，样式和语义都留不住，统一换成带内联样式的 p。
    heading_no = 0
    for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        name = tag.name
        key = "h" if name in ("h1", "h2") else ("h3" if name == "h3" else "h4")
        tag["style"] = st[key]
        if key == "h" and t.get("heading_style") == "number":
            heading_no += 1
            num = soup.new_tag("span")
            num["style"] = (f"color:{accent};font-weight:700;margin-right:8px;")
            num.append(NavigableString(f"{heading_no:02d}"))
            sep = soup.new_tag("span")
            sep["style"] = f"color:{accent};opacity:0.4;margin-right:8px;"
            sep.append(NavigableString("|"))
            tag.insert(0, sep)
            tag.insert(0, num)
        tag.name = "p"
    # 首行缩进只给"正文段落"：顶层的普通段落。
    # 小标题、列表项、图注、引用、代码行都已带自己的样式，不会被波及。
    indent = "text-indent:2em;" if t.get("para_indent") else ""
    for tag in soup.find_all("p"):
        if not tag.get("style"):
            tag["style"] = st["p"] + (indent if tag.parent is soup else "")

    # ── 5. 引用块（降级成 section）───────────────────────────
    q_style = t.get("quote_style", "bar")
    for bq in soup.find_all("blockquote"):
        if q_style == "box":
            bq["style"] = (f"margin:26px 0;padding:14px 16px;background:{tint};"
                           f"border:1px solid {line_c};border-radius:{radius}px;")
        elif q_style == "plain":
            bq["style"] = (f"margin:26px 0;padding:2px 0 2px 14px;"
                           f"border-left:2px solid {line_c};")
        else:  # bar
            bq["style"] = (f"margin:26px 0;padding:14px 16px;"
                           f"border-left:3px solid {accent};"
                           f"background:{tint};border-radius:{radius}px;")
        for p in bq.find_all("p"):
            p["style"] = (f"margin:0;font-size:{max(14, base_fs - 1)}px;"
                          "line-height:1.75;letter-spacing:0.35px;"
                          f"color:{quote_c};")
        bq.name = "section"

    # ── 6. 分割线 ────────────────────────────────────────────
    for hr in soup.find_all("hr"):
        line = soup.new_tag("section")
        line["style"] = f"height:1px;background:{line_c};margin:34px 0;"
        hr.replace_with(line)

    # ── 7. 行内格式 ──────────────────────────────────────────
    for tag in soup.find_all("strong"):
        tag["style"] = st["strong"]
    for tag in soup.find_all("em"):
        tag["style"] = st["em"]
    for tag in soup.find_all("code"):
        tag["style"] = st["code"]

    # ── 8. 链接：正文不放外链，抽到文末 ───────────────────────
    # 个人订阅号的正文外链在微信里不可点，写进去只会变成死文字。
    for a in soup.find_all("a"):
        href = a.get("href") or ""
        link_text = a.get_text()
        span = soup.new_tag("span")
        span["style"] = f"color:{accent};text-decoration:underline;"
        span.append(NavigableString(link_text))
        a.replace_with(span)
        if href.startswith("http"):
            links.append((link_text, href))

    # ── 9. 表格 ──────────────────────────────────────────────
    for tb in soup.find_all("table"):
        tb["style"] = "width:100%;border-collapse:collapse;margin:24px 0;font-size:14px;"
        for cell in tb.find_all(["th", "td"]):
            head = cell.name == "th"
            cell["style"] = (f"border:1px solid {line_c};padding:8px 10px;"
                             "line-height:1.6;text-align:left;"
                             + (f"background:{tint};font-weight:700;" if head else ""))

    # ── 10. 收尾：所有裸文本包 <span leaf> ────────────────────
    for node in list(soup.find_all(string=True)):
        if node.parent is not None and node.parent.name == "span" \
                and node.parent.has_attr("leaf"):
            continue
        normalized = _norm_text(str(node))
        if not normalized:
            node.extract()
            continue
        if not normalized.strip():
            node.replace_with(NavigableString(" "))
            continue
        span = soup.new_tag("span")
        span["leaf"] = ""
        span.append(NavigableString(normalized))
        node.replace_with(span)

    # ── 11. 清掉 class / id ──────────────────────────────────
    for tag in soup.find_all(True):
        tag.attrs.pop("class", None)
        tag.attrs.pop("id", None)

    parts: list[str] = []

    # 导语块（可在配置里关闭）
    if lead and t.get("lead_block", True):
        parts.append(
            f'<section style="margin:22px 0 26px;padding:14px 16px;background:{tint};'
            f'border-radius:{radius}px;">'
            f'<p style="margin:0;font-size:{max(14, base_fs - 1)}px;'
            f'line-height:1.7;letter-spacing:0.35px;'
            f'color:{text_c};"><span leaf="">{escape(lead)}</span></p></section>'
        )

    parts.append(str(soup))

    # 参考链接
    if links:
        ref = [
            f'<section style="margin:32px 0 0;padding-top:16px;'
            f'border-top:1px solid {line_c};">',
            f'<p style="margin:0 0 10px;font-size:13px;letter-spacing:1px;'
            f'color:{muted};"><span leaf="">参考链接</span></p>',
        ]
        for i, (link_text, href) in enumerate(links, 1):
            ref.append(
                f'<p style="margin:0 0 6px;font-size:13px;line-height:1.7;'
                f'color:{muted};"><span leaf="">'
                f"{i}. {escape(link_text)}：{escape(href)}</span></p>"
            )
        ref.append("</section>")
        parts.extend(ref)

    return "\n".join(parts)


def count_chars(html: str) -> int:
    """正文字数（纯文本，不含标签与空白）。"""
    text = BeautifulSoup(html, "html.parser").get_text()
    return len(re.sub(r"\s+", "", text))
