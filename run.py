# -*- coding: utf-8 -*-
"""命令行入口（CLI）。

    python run.py new    [名字]      新建一篇
    python run.py render [名字]      生成 HTML + 封面 + 预览页
    python run.py check  [名字]      只体检
    python run.py draft  [名字]      上传图片并建草稿（需 config/wechat.json）
    python run.py serve              启动网页编辑器
    python run.py ip                 查当前公网 IP 与白名单是否通
    python run.py doctor             环境自检
    python run.py selfcheck         项目不变量自检
    python run.py list               列出所有文章

文章名可省略，默认操作最近修改的那一篇。
样式取自 config/theme.default.json（+ 单篇 style.json 覆盖），
与网页编辑器完全同源，两边改的都是同一份配置。
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
import webbrowser
from pathlib import Path

from bs4 import BeautifulSoup

from app import config_store as cs
from app import fonts as fonts_svc
from app import ipguard, publish as pub, render as rnd
from app import dates
from gzh import wxapi
from gzh import assets, check as check_mod, preview as preview_mod

ROOT = cs.ROOT
ARTICLES = cs.ARTICLES_DIR
CACHE = ROOT / ".cache"


# ────────────────────────── 工具 ──────────────────────────

def slug_of(arg: str | None) -> str:
    if arg and (arg.lower().endswith(".md") or "/" in arg or "\\" in arg):
        p = Path(arg)
        if not p.is_absolute():
            p = (Path.cwd() / p).resolve()
        if not p.is_file():
            sys.exit(f"找不到这个文件：{arg}")
        rel = p.parent
        try:
            rel = p.parent.relative_to(ARTICLES)
        except ValueError:
            # 项目外的 md：临时挂到 articles 下不现实，直接提示用网页或复制进来
            sys.exit("项目外的 md 请先复制到 articles/ 下，或直接用网页编辑器导入")
        return rel.as_posix()
    return cs.latest_slug() if not arg else arg


def preview_theme(style: dict) -> dict:
    return {
        "name": style.get("name") or "自定义",
        "text": style.get("text", "#2b2b30"),
        "muted": style.get("muted", "#8a8a94"),
        "line": style.get("line", "#e6e6e9"),
    }


def report(res: dict, out: Path, cover: Path) -> None:
    p0 = sum(1 for i in res["issues"] if i["level"] == "P0")
    print(f"\n{'─' * 54}")
    print(f"  标题    {res['title'] or '（空）'}")
    print(f"  字数    {res['n_chars']}    配图 {res['n_img']} 张")
    print(f"{'─' * 54}")
    if res["issues"]:
        for it in res["issues"]:
            print(f"  [{it['level']}] {it['msg']}")
    else:
        print("  ✓ 没有问题")
    print(f"{'─' * 54}")
    print(f"  HTML   {out / 'article.html'}")
    print(f"  封面   {cover}")
    print(f"  预览   {out / 'preview.html'}")
    print()


# ────────────────────────── 子命令 ──────────────────────────

def cmd_new(args):
    slug = args.slug or datetime.date.today().isoformat() + "-001"
    try:
        cs.create_article(slug, "新文章")
    except FileExistsError:
        sys.exit(f"已存在：{ARTICLES / slug}")
    d = ARTICLES / slug
    (d / "article.md").write_text(
        "---\ntitle: 在这里写标题\n"
        "lead: 一句话导语，会显示在正文最上方的浅色块里。\n"
        "digest: 摘要写在这里，出现在分享卡片和列表页，控制在 120 字内。\n"
        "author: \n---\n\n"
        "## 一、第一个小标题\n\n正文段落写在这里。一段一个意思，手机上不要超过四行。\n\n"
        "> 想强调的结论放引用块里，视觉上会跳出来。\n\n"
        "- 要点一\n- 要点二\n- 要点三\n\n"
        "## 二、第二个小标题\n\n![图 1　图注写在方括号里](images/fig1.png)\n",
        encoding="utf-8")
    (d / "images" / ".gitkeep").write_text("", encoding="utf-8")
    print(f"✓ 已创建 {d}")
    print(f"  网页编辑：python run.py serve  然后打开 http://127.0.0.1:8770")
    print(f"  命令行：python run.py render {slug} --open")


def cmd_render(args):
    slug = slug_of(args.slug)
    style = cs.get_style(slug)
    out = ARTICLES / slug / "out"
    out.mkdir(parents=True, exist_ok=True)

    res = rnd.render(slug, style, out_dir=out)
    (out / "article.html").write_text(res["html"], encoding="utf-8")
    cover = rnd.make_cover(slug, style, out)
    preview_mod.build(out / "preview.html", res["html"], res["title"],
                      preview_theme(style), res["issues"],
                      res["n_chars"], res["n_img"],
                      f"文 ｜ {res['meta'].get('author', '')} · {dates.normalize(args.date) or res['date']}")

    report(res, out, cover)
    if args.open:
        webbrowser.open((out / "preview.html").as_uri())


def cmd_check(args):
    slug = slug_of(args.slug)
    style = cs.get_style(slug)
    res = rnd.render(slug, style, strict=True)
    p0, p1, p2 = check_mod.summary(res["issues"])
    for it in res["issues"]:
        print(f"[{it['level']}] {it['msg']}" + (f"  →  {it['hint']}" if it.get("hint") else ""))
    print(f"\nP0 {p0} 个 · P1 {p1} 个 · P2 {p2} 个")
    sys.exit(1 if p0 else 0)


def cmd_draft(args):
    slug = slug_of(args.slug)
    style = cs.get_style(slug)
    out = ARTICLES / slug / "out"
    out.mkdir(parents=True, exist_ok=True)

    res = rnd.render(slug, style, out_dir=out, strict=True)
    (out / "article.html").write_text(res["html"], encoding="utf-8")
    cover = rnd.make_cover(slug, style, out)
    report(res, out, cover)

    p0 = sum(1 for i in res["issues"] if i["level"] == "P0")
    if p0:
        sys.exit("有 P0 问题，不上传。改完再跑一次。")

    try:
        media_id, wx_html = pub.create_draft(slug, res, cover, style)
    except wxapi.WxError as e:
        sys.exit(f"\n{e}")
    (out / "article.wx.html").write_text(wx_html, encoding="utf-8")

    print(f"\n{'─' * 54}")
    print(f"  ✓ 草稿已进后台   media_id = {media_id}")
    print(f"{'─' * 54}")
    print("  下一步：打开「订阅号助手」App 或公众平台后台草稿箱，看一遍，")
    print("         然后手动点「群发」。程序不会替你群发。\n")


def cmd_serve(args):
    import uvicorn
    port = args.port
    url = f"http://127.0.0.1:{port}"
    print(f"\n  编辑器：{url}")
    print("  按 Ctrl+C 停止\n")
    if not args.no_browser:
        webbrowser.open(url)
    uvicorn.run("app.main:app", host="127.0.0.1", port=port, log_level="warning")


def cmd_ip(args):
    ip = ipguard.public_ip()
    print(f"\n当前公网 IP：{ip or '取不到（检查网络或代理）'}")
    cfg = cs.load_wechat()
    if not cfg.get("appid") or not cfg.get("appsecret"):
        print("config/wechat.json 还没填凭证，跳过连通性检查\n")
        return
    print("正在验证凭证与白名单 ...", end=" ", flush=True)
    res = ipguard.diagnose(cfg["appid"], cfg["appsecret"], CACHE)
    print("通过" if res["ok"] else "失败")
    if not res["ok"]:
        print(f"  {res['code']} {res['msg']}")
        if res["hint"]:
            print(f"  → {res['hint']}")
    print()


def cmd_doctor(args):
    print("\n环境自检")
    print("─" * 48)
    print(f"  Python       {sys.version.split()[0]}")
    ok = True
    for mod_name, label in (("PIL", "Pillow"), ("markdown", "markdown"),
                            ("bs4", "beautifulsoup4"), ("requests", "requests"),
                            ("fastapi", "fastapi"), ("uvicorn", "uvicorn"),
                            ("jinja2", "jinja2"), ("httpx", "httpx")):
        try:
            __import__(mod_name)
            print(f"  {label:<12} ✓")
        except ImportError:
            print(f"  {label:<12} ✗ 没装，跑 pip install -r requirements.txt")
            ok = False

    f = fonts_svc.status()
    print(f"  中文字体      {'✓ ' + str(f['regular']) if f['ok'] else '✗ 未找到中文字体，封面会异常'}")

    wx = cs.load_wechat(masked=True)
    print(f"  微信凭证      {'✓ ' + wx['appid'] if wx.get('appid') else '· 未填（只影响建草稿）'}")
    llm = cs.load_llm()
    print(f"  模型配置      {'✓ ' + llm['model'] if llm.get('model') else '· 未填（只影响生成）'}")

    ip = ipguard.public_ip()
    print(f"  公网 IP       {ip or '取不到'}")

    if wx.get("appid") and wx.get("has_secret"):
        raw = cs.load_wechat()
        res = ipguard.diagnose(raw["appid"], raw["appsecret"], CACHE)
        print(f"  白名单        {'✓ 连通' if res['ok'] else '✗ ' + (res['hint'] or res['msg'])}")

    print(f"  文章数        {len(cs.list_articles())} 篇")
    print("─" * 48)
    print("  可以开编辑器了：python run.py serve\n" if ok else "  先把缺的依赖装上\n")


def cmd_selfcheck(args):
    """把"不该坏的地方"逐条验一遍，比靠眼睛看可靠。"""
    from app import selfcheck
    r = selfcheck.run()
    print("\n项目自检")
    print("─" * 52)
    for it in r["results"]:
        mark = "✓" if it["ok"] else "✗"
        print(f"  {mark} {it['name']}" + (f"   {it['detail']}" if it["detail"] and not it["ok"] else ""))
        if it["ok"] and it["detail"]:
            print(f"      {it['detail']}")
    print("─" * 52)
    print(f"  {r['passed']}/{r['total']} 通过" + ("" if r["ok"] else "   ← 有未通过项，先修再发布"))
    print()
    sys.exit(0 if r["ok"] else 1)


def cmd_list(args):
    items = cs.list_articles()
    if not items:
        print("还没有文章")
        return
    for it in items:
        flag = "  已建草稿" if it["has_draft"] else ("  有单独样式" if it["has_override"] else "")
        print(f"{it['slug']:<22} {it['title']:<30} {it['chars']:>5} 字{flag}")


def main():
    p = argparse.ArgumentParser(prog="run.py", description="公众号排版流水线")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("new", help="新建一篇文章"); sp.add_argument("slug", nargs="?")
    sp.set_defaults(func=cmd_new)

    sp = sub.add_parser("render", help="生成 HTML / 封面 / 预览页")
    sp.add_argument("slug", nargs="?"); sp.add_argument("--open", action="store_true")
    sp.add_argument("--date", default="", help="封面日期，默认今天")
    sp.set_defaults(func=cmd_render)

    sp = sub.add_parser("check", help="只体检"); sp.add_argument("slug", nargs="?")
    sp.set_defaults(func=cmd_check)

    sp = sub.add_parser("draft", help="上传图片并建草稿")
    sp.add_argument("slug", nargs="?"); sp.set_defaults(func=cmd_draft)

    sp = sub.add_parser("serve", help="启动网页编辑器")
    sp.add_argument("--port", type=int, default=8770)
    sp.add_argument("--no-browser", action="store_true")
    sp.set_defaults(func=cmd_serve)

    sp = sub.add_parser("ip", help="查公网 IP 与白名单"); sp.set_defaults(func=cmd_ip)
    sp = sub.add_parser("doctor", help="环境自检"); sp.set_defaults(func=cmd_doctor)
    sp = sub.add_parser("selfcheck", help="项目不变量自检"); sp.set_defaults(func=cmd_selfcheck)
    sp = sub.add_parser("list", help="列出所有文章"); sp.set_defaults(func=cmd_list)

    args = p.parse_args()
    cs.ensure_files()
    args.func(args)


if __name__ == "__main__":
    main()
