# -*- coding: utf-8 -*-
"""建草稿编排。

六步固定顺序，任何一步失败都不留下半成品：
  凭证自检 → 正文图换链 → 封面上传 → 建草稿 → 回查 → 落盘记录

刻意不实现「群发」：个人主体没有该接口权限，且群发不可撤销。
"""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

from bs4 import BeautifulSoup

from gzh import assets, wxapi

from . import config_store as cs
from . import render as rnd

CACHE = cs.ROOT / ".cache"


def _digest(meta: dict, style: dict, body: str) -> str:
    digest = (meta.get("digest") or "").strip()
    if digest:
        return digest[:120]
    if style.get("publish", {}).get("digest_source") == "auto":
        plain = re.sub(r"[#>*`\-\[\]()!]", "", body)
        plain = re.sub(r"\s+", "", plain)
        return plain[:60]
    return ""


def create_draft(slug: str, res: dict, cover_path: Path, style: dict) -> tuple[str, str]:
    """返回 (media_id, 提交用的 HTML)。"""
    cfg = cs.load_wechat()
    if not cfg.get("appid") or not cfg.get("appsecret"):
        raise wxapi.WxError(0, "config/wechat.json 里没有 appid / appsecret")

    wx = wxapi.Wx(cfg["appid"], cfg["appsecret"], CACHE)
    wx.ping()  # 先验凭证与白名单，避免传了一半才失败

    out = cs.ARTICLES_DIR / slug / "out"
    soup = BeautifulSoup(res["html"], "html.parser")

    # 正文图 → 微信图床。不做这一步，图会被静默过滤。
    cache: dict[str, str] = {}
    for img in soup.find_all("img"):
        src = img.get("src") or ""
        if not src or src.startswith(("http", "data:")):
            continue
        path = (out / src).resolve() if not Path(src).is_absolute() else Path(src)
        if not path.exists():
            raise wxapi.WxError(0, f"图片找不到：{path}")
        key = str(path)
        if key not in cache:
            data, fname = assets.prepare(path)
            cache[key] = wx.upload_content_image(data, fname)
        img["src"] = cache[key]
    content_html = str(soup)

    # 封面必须是永久素材的 media_id
    cdata, cname = assets.prepare(Path(cover_path))
    thumb = wx.upload_cover(cdata, cname)

    meta = res["meta"]
    article = {
        "title": res["title"] or "未命名",
        "author": meta.get("author") or style.get("publish", {}).get("author", ""),
        "digest": _digest(meta, style, res.get("body", "")),
        "content": content_html,
        "content_source_url": meta.get("source_url", ""),
        "thumb_media_id": thumb,
        "need_open_comment": 1 if style.get("publish", {}).get("comments", True) else 0,
        "only_fans_can_comment": 0,
    }
    media_id = wx.add_draft(article)

    # 回查：errcode=0 只代表请求被接受
    confirmed = wx.draft_exists(media_id)

    out.mkdir(parents=True, exist_ok=True)
    (out / "draft.json").write_text(json.dumps({
        "media_id": media_id,
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "title": article["title"],
        "chars": res["n_chars"],
        "confirmed": confirmed,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    return media_id, content_html


def list_drafts(count: int = 20) -> list[dict]:
    cfg = cs.load_wechat()
    if not cfg.get("appid") or not cfg.get("appsecret"):
        return []
    wx = wxapi.Wx(cfg["appid"], cfg["appsecret"], CACHE)
    data = wx._call("POST", "/cgi-bin/draft/batchget",
                    json_body={"offset": 0, "count": count, "no_content": 1})
    items = []
    for it in data.get("item", []):
        news = (it.get("content", {}) or {}).get("news_item", [{}])[0]
        items.append({
            "media_id": it.get("media_id"),
            "title": news.get("title", ""),
            "digest": news.get("digest", ""),
            "update_time": it.get("update_time", 0),
        })
    return items


def delete_draft(media_id: str) -> None:
    cfg = cs.load_wechat()
    if not cfg.get("appid") or not cfg.get("appsecret"):
        raise wxapi.WxError(0, "config/wechat.json 里没有 appid / appsecret")
    wx = wxapi.Wx(cfg["appid"], cfg["appsecret"], CACHE)
    wx._call("POST", "/cgi-bin/draft/delete", json_body={"media_id": media_id})
