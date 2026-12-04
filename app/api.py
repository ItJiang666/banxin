# -*- coding: utf-8 -*-
"""全部 /api 路由。

约定：
- 所有写操作都在本地文件系统上，没有数据库
- 密钥类配置读出来只回显后 4 位
- 建草稿不群发，接口层不存在群发能力
"""
from __future__ import annotations

import base64
import datetime
import io
import json
import re
import shutil
from pathlib import Path

from PIL import Image

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from gzh import check as check_mod
from gzh import wxapi

from . import config_store as cs
from . import dates as dates_svc
from . import fonts as fonts_svc
from . import imagegen, importers, ipguard, llm, publish as pub, render as rnd

router = APIRouter(prefix="/api")
PROMPT_DIR = Path(__file__).resolve().parent / "prompts"


# ── 基础 ────────────────────────────────────────────────────

@router.get("/health")
def health():
    wx = cs.load_wechat(masked=True)
    lm = cs.load_llm()
    f = fonts_svc.status()
    ip = None
    try:
        ip = ipguard.public_ip(timeout=4)
    except Exception:
        pass
    return {
        "ok": True,
        "fonts": f,
        "wechat": {"configured": bool(wx.get("appid") and wx.get("has_secret")),
                   "appid": wx.get("appid", "")},
        "llm": {"configured": bool(lm.get("base_url") and lm.get("model")),
                "model": lm.get("model", ""),
                "base_url": lm.get("base_url", "")},
        "ip": ip,
        "articles": len(cs.list_articles()),
        "today": dates_svc.today_dot(),
        "tz": dates_svc.tz_label(),
        "version": "1.0.0",
    }


@router.get("/selfcheck")
def self_check():
    from . import selfcheck
    return selfcheck.run()


@router.get("/schema")
def get_schema():
    return {"groups": cs.SCHEMA, "defaults": cs.defaults()}


# ── 配置 ────────────────────────────────────────────────────

@router.get("/config")
def get_config(slug: str | None = None):
    base = cs.load_global()
    override = cs.load_override(slug)
    merged = cs.merge(base, override)
    return {
        "global": base,
        "override": override,
        "merged": merged,
        "style": cs.flatten(merged),
        "has_override": bool(override and len(override) > 1),
    }


@router.post("/config")
def save_config(payload: dict):
    scope = payload.get("scope", "global")
    cfg = payload.get("config") or {}
    if scope == "article":
        slug = payload.get("slug")
        if not slug:
            raise HTTPException(400, "缺少 slug")
        diff = cs.save_override(slug, cfg)
        return {"ok": True, "scope": "article", "diff": diff}

    # 存全局时，封面图（自定义 / AI 背景）不能跟着进去 ——
    # 它们指向的是某一篇文章目录下的图片，进了全局就会套到所有文章上。
    # 所以：全局里清空这两个键，有值的话落到当前这篇的覆盖里。
    import copy
    clean = copy.deepcopy(cfg) if isinstance(cfg, dict) else {}
    if isinstance(clean.get("cover"), dict):
        for k in cs.ARTICLE_IMAGE_KEYS:
            clean["cover"][k] = ""
    saved = cs.save_global(clean)
    slug = payload.get("slug")
    if slug:
        try:
            cs.save_override_images(slug, cs.split_article_images(cfg))
        except FileNotFoundError:
            pass
    return {"ok": True, "scope": "global", "config": saved}


@router.post("/config/reset")
def reset_config(payload: dict):
    scope = payload.get("scope", "global")
    if scope == "article":
        slug = payload.get("slug")
        if not slug:
            raise HTTPException(400, "缺少 slug")
        cs.clear_override(slug)
        return {"ok": True}
    return {"ok": True, "config": cs.save_global(cs.defaults())}


# ── 预设 ────────────────────────────────────────────────────

@router.get("/presets")
def get_presets():
    return {"items": cs.list_presets()}


@router.get("/presets/{name}")
def get_preset(name: str):
    cfg = cs.load_preset(name)
    if not cfg:
        raise HTTPException(404, "预设不存在")
    return {"name": name, "config": cfg}


@router.post("/presets")
def create_preset(payload: dict):
    name = (payload.get("name") or "").strip()
    cfg = payload.get("config") or {}
    try:
        saved = cs.save_preset(name, cfg)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "name": saved["name"], "items": cs.list_presets()}


# ── 文章 ────────────────────────────────────────────────────

@router.get("/articles")
def list_articles():
    return {"items": cs.list_articles()}


def _next_slug() -> str:
    """按当天日期取下一个可用编号。"""
    today = datetime.date.today().isoformat()
    n = 1
    while (cs.ARTICLES_DIR / f"{today}-{n:03d}").exists():
        n += 1
    return f"{today}-{n:03d}"


@router.post("/articles")
def create_article(payload: dict):
    title = (payload.get("title") or "新文章").strip()[:60]
    slug = (payload.get("slug") or "").strip()
    if not slug:
        slug = _next_slug()
    if not re.fullmatch(r"[\w\u4e00-\u9fff\-]{1,40}", slug):
        raise HTTPException(400, "文章名只能用中文、字母、数字、横线")
    try:
        cs.create_article(slug, title)
    except FileExistsError:
        raise HTTPException(400, "同名文章已存在")
    md = cs.article_md(slug)
    text = md.read_text(encoding="utf-8").replace("title: 新文章", f"title: {title}", 1)
    md.write_text(text, encoding="utf-8")
    return {"ok": True, "slug": slug, "items": cs.list_articles()}


@router.get("/articles/{slug}")
def get_article(slug: str):
    try:
        return cs.read_article(slug)
    except FileNotFoundError:
        raise HTTPException(404, "文章不存在")


@router.put("/articles/{slug}")
def save_article(slug: str, payload: dict):
    text = payload.get("text")
    if text is None:
        raise HTTPException(400, "缺少 text")
    try:
        cs.article_md(slug)
    except FileNotFoundError:
        raise HTTPException(404, "文章不存在")
    cs.write_article(slug, text)
    meta, _ = cs.parse(text)
    return {"ok": True, "title": meta.get("title", ""), "items": cs.list_articles()}


# ── 导入外来文稿 ────────────────────────────────────────────

@router.post("/import")
def import_article(payload: dict):
    """把 .md / .txt / .docx 转成一篇新文章。

    流程：校验 → 建目录 → 解析（图片会落进 images/）→ 写 md → 套模板。
    解析失败会把刚建的目录整个删掉，不留半成品。
    """
    filename = str(payload.get("filename") or "").strip()
    data = payload.get("data")
    if not filename:
        raise HTTPException(400, detail={"code": "E_ARGS", "msg": "缺少文件名"})
    if data is None or data == "":
        raise HTTPException(400, detail={"code": "E_EMPTY", "msg": "文件是空的（0 字节）"})

    try:
        raw = base64.b64decode(data, validate=False)
    except Exception:
        raise HTTPException(400, detail={"code": "E_B64", "msg": "文件内容解析失败"})

    # 先做便宜的前置校验，避免为一个坏文件建目录
    try:
        importers.check_size(raw)
        kind = importers.sniff(filename, raw)
        if kind == "doc":
            raise importers.DocOldError(
                "这是 Word 97-2003 格式（.doc），读不了。"
                "用 Word 或 WPS「另存为」.docx 后再导入")
        if kind == "other":
            raise importers.ExtError(
                "文件内容和扩展名对不上，可能已损坏或者不是文档。支持 .md、.txt、.docx")
    except importers.ImportError_ as e:
        raise HTTPException(400, detail={"code": e.code, "msg": str(e)})

    slug = _next_slug()
    title_hint = Path(filename).stem[:40] or "导入的文稿"
    cs.create_article(slug, title_hint)
    d = cs.ARTICLES_DIR / slug

    try:
        meta, body, warnings, _ = importers.parse(filename, raw, d / "images")
    except importers.ImportError_ as e:
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(400, detail={"code": e.code, "msg": str(e)})
    except Exception as e:  # noqa: BLE001
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(500, detail={"code": "E_UNKNOWN", "msg": f"导入失败：{e}"})

    title = (meta.get("title") or title_hint).strip()[:80]
    meta["title"] = title
    # 固定字段顺序，其余（date 等）跟在后面
    order = ("title", "lead", "digest", "author", "date")
    lines = [f"{k}: {meta[k]}" for k in order if meta.get(k)]
    lines += [f"{k}: {v}" for k, v in meta.items() if k not in order and v]
    text = "---\n" + "\n".join(lines) + f"\n---\n\n{body}\n"
    try:
        cs.write_article(slug, text)
    except OSError as e:
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(500, detail={"code": "E_WRITE", "msg": f"写入失败：{e}"})

    tpl = str(payload.get("template") or "").strip()
    if tpl:
        cfg = cs.load_preset(tpl)
        if cfg:
            cs.save_override(slug, cfg)

    return {"ok": True, "slug": slug, "title": title, "kind": kind,
            "chars": len(re.sub(r"\s", "", body)),
            "images": len(list((d / "images").glob("*"))) if (d / "images").is_dir() else 0,
            "warnings": warnings}


# ── 渲染 ────────────────────────────────────────────────────

def _style_from(payload: dict) -> dict:
    cfg = payload.get("config")
    if isinstance(cfg, dict) and cfg:
        return cs.flatten(cs.sanitize(cfg))
    return cs.get_style(payload.get("slug"))


@router.post("/render")
def do_render(payload: dict):
    slug = payload.get("slug")
    if not slug:
        raise HTTPException(400, "缺少 slug")
    try:
        res = rnd.render(slug, _style_from(payload), url_prefix=f"/media/{slug}",
                         text=payload.get("text"))
    except FileNotFoundError:
        raise HTTPException(404, "文章不存在")
    except Exception as e:
        raise HTTPException(500, f"渲染失败：{e}")
    p0, p1, p2 = check_mod.summary(res["issues"])
    return {
        "html": res["html"],
        "title": res["title"],
        # 日期由后端算好下发。前端以前用 toISOString() 取的是 UTC，
        # 北京时间凌晨 0–8 点会显示成前一天。
        "date": res["date"],
        "date_source": res["date_source"],
        "issues": res["issues"],
        "counts": {"p0": p0, "p1": p1, "p2": p2,
                   "chars": res["n_chars"], "images": res["n_img"]},
        "missing_images": res["missing_images"],
    }


@router.post("/cover")
def do_cover(payload: dict):
    slug = payload.get("slug")
    if not slug:
        raise HTTPException(400, "缺少 slug")
    style = _style_from(payload)
    try:
        # 带上编辑器里的实时文本：改了标题还没保存，封面预览也是新的
        p = rnd.make_cover(slug, style, cs.ROOT / ".cache",
                           text=payload.get("text") or None)
    except Exception as e:
        raise HTTPException(500, f"封面生成失败：{e}")
    data = base64.b64encode(p.read_bytes()).decode()
    return {"data_url": f"data:image/png;base64,{data}"}


# ── 设置 ────────────────────────────────────────────────────

@router.get("/settings/wechat")
def get_wechat():
    return cs.load_wechat(masked=True)


@router.post("/settings/wechat")
def set_wechat(payload: dict):
    return {"ok": True, **cs.save_wechat(payload)}


@router.post("/settings/wechat/test")
def test_wechat():
    raw = cs.load_wechat()
    if not raw.get("appid") or not raw.get("appsecret"):
        return {"ok": False, "msg": "还没填 AppID / AppSecret"}
    res = ipguard.diagnose(raw["appid"], raw["appsecret"], cs.ROOT / ".cache")
    return {"ok": res["ok"], "Msg": res.get("msg"), "msg": res.get("hint") or res.get("msg"),
            "code": res.get("code"), "ip": res.get("ip")}


@router.get("/settings/llm")
def get_llm():
    return cs.load_llm(masked=True)


@router.post("/settings/llm")
def set_llm(payload: dict):
    return {"ok": True, **cs.save_llm(payload)}


@router.post("/settings/llm/test")
async def test_llm():
    try:
        return await llm.test()
    except llm.LLMError as e:
        return {"ok": False, "msg": str(e)}


@router.get("/settings/llm/presets")
def llm_presets():
    return {"items": [
        {"id": "deepseek", "name": "DeepSeek", "base_url": "https://api.deepseek.com/v1",
         "model": "deepseek-chat"},
        {"id": "qwen", "name": "通义千问", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
         "model": "qwen-plus"},
        {"id": "zhipu", "name": "智谱 GLM", "base_url": "https://open.bigmodel.cn/api/paas/v4",
         "model": "glm-4-plus"},
        {"id": "doubao", "name": "豆包", "base_url": "https://ark.cn-beijing.volces.com/api/v3",
         "model": "doubao-pro-32k"},
        {"id": "ollama", "name": "本地 Ollama", "base_url": "http://127.0.0.1:11434/v1",
         "model": "qwen2.5:7b"},
        {"id": "openai", "name": "OpenAI", "base_url": "https://api.openai.com/v1",
         "model": "gpt-4o-mini"},
    ]}


# ── 生成 ────────────────────────────────────────────────────

def _prompt(name: str, **kw) -> str:
    text = (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")
    for k, v in kw.items():
        text = text.replace("{{" + k + "}}", str(v))
    return text


@router.post("/gen/topics")
async def gen_topics(payload: dict):
    topic = (payload.get("topic") or "").strip()
    if not topic:
        raise HTTPException(400, "先填一个方向")
    prompt = _prompt("topics",
                     topic=topic,
                     audience=payload.get("audience") or "公众号读者",
                     words=payload.get("words") or 2200,
                     tone=payload.get("tone") or "克制、平实、不用感叹号")
    try:
        raw = await llm.chat([{"role": "user", "content": prompt}], max_tokens=1200)
        data = llm.extract_json(raw)
    except llm.LLMError as e:
        raise HTTPException(400, str(e))
    if isinstance(data, dict):
        data = data.get("topics") or data.get("items") or []
    return {"items": data[:6]}


@router.post("/gen/outline")
async def gen_outline(payload: dict):
    title = (payload.get("title") or "").strip()
    if not title:
        raise HTTPException(400, "缺少选题标题")
    prompt = _prompt("outline",
                     title=title,
                     angle=payload.get("angle") or "",
                     audience=payload.get("audience") or "公众号读者",
                     words=payload.get("words") or 2200)
    try:
        raw = await llm.chat([{"role": "user", "content": prompt}], max_tokens=2000)
        data = llm.extract_json(raw)
    except llm.LLMError as e:
        raise HTTPException(400, str(e))
    return {"outline": data}


def _outline_text(outline: dict) -> str:
    lines = []
    for i, s in enumerate(outline.get("sections") or [], 1):
        lines.append(f"{i}. {s.get('h2', '')}")
        for p in s.get("points") or []:
            lines.append(f"   - {p}")
        lines.append(f"   （约 {s.get('words', 400)} 字）")
    return "\n".join(lines)


@router.post("/gen/draft")
async def gen_draft(payload: dict):
    outline = payload.get("outline") or {}
    if not outline.get("sections"):
        raise HTTPException(400, "先出大纲")
    words = sum(int(s.get("words") or 400) for s in outline["sections"])
    prompt = _prompt("draft",
                     title=outline.get("title") or payload.get("title") or "",
                     lead=outline.get("lead") or "",
                     audience=payload.get("audience") or "公众号读者",
                     tone=payload.get("tone") or "克制、平实、不用感叹号",
                     words=words,
                     outline=_outline_text(outline))

    async def event_stream():
        try:
            async for piece in llm.stream_chat(
                    [{"role": "user", "content": prompt}], max_tokens=8192):
                yield "data: " + json.dumps({"delta": piece}, ensure_ascii=False) + "\n\n"
            yield "data: [DONE]\n\n"
        except llm.LLMError as e:
            yield "data: " + json.dumps({"error": str(e)}, ensure_ascii=False) + "\n\n"
        except Exception as e:  # noqa: BLE001
            yield "data: " + json.dumps({"error": f"生成中断：{e}"},
                                        ensure_ascii=False) + "\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


# ── 草稿 ────────────────────────────────────────────────────

@router.post("/draft")
def create_draft(payload: dict):
    slug = payload.get("slug")
    if not slug:
        raise HTTPException(400, "缺少 slug")
    style = _style_from(payload)
    res = rnd.render(slug, style, out_dir=cs.ARTICLES_DIR / slug / "out", strict=True)
    p0 = sum(1 for i in res["issues"] if i["level"] == "P0")
    if p0:
        first = next(i for i in res["issues"] if i["level"] == "P0")
        raise HTTPException(400, f"体检未通过（{p0} 个 P0）：{first['msg']}")
    cover = rnd.make_cover(slug, style, cs.ARTICLES_DIR / slug / "out")
    try:
        media_id, wx_html = pub.create_draft(slug, res, cover, style)
    except wxapi.WxError as e:
        raise HTTPException(400, str(e))
    (cs.ARTICLES_DIR / slug / "out" / "article.wx.html").write_text(wx_html, encoding="utf-8")
    return {"ok": True, "media_id": media_id,
            "msg": "已进草稿箱，去「订阅号助手」看一遍再点群发"}


@router.get("/drafts")
def get_drafts():
    try:
        return {"items": pub.list_drafts()}
    except wxapi.WxError as e:
        raise HTTPException(400, str(e))


@router.delete("/drafts/{media_id}")
def remove_draft(media_id: str):
    try:
        pub.delete_draft(media_id)
    except wxapi.WxError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


# ── 图片管理 ────────────────────────────────────────────────

IMG_EXT = (".png", ".jpg", ".jpeg")
MAX_UPLOAD_MB = 8


def _img_dir(slug: str) -> Path:
    d = cs.ARTICLES_DIR / slug / "images"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_img_name(name: str, fallback: str = "img") -> str:
    """文件名只留 ASCII，中文名在微信上传后会变成乱码链接。"""
    stem = Path(name or "").stem
    suffix = Path(name or "").suffix.lower()
    if suffix not in IMG_EXT:
        suffix = ".png"
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,40}", stem or ""):
        stem = re.sub(r"[^A-Za-z0-9_\-]", "", stem or "")
        if not stem:
            stem = f"{fallback}-{datetime.datetime.now():%H%M%S}"
    return f"{stem}{suffix}"


def _normalize(raw: bytes, prefer: str = "") -> tuple[bytes, str]:
    """统一转成 png/jpg，并压到 1MB 以内。webp、bmp 都能吃进来。

    prefer 传 "png" 时优先保留 PNG —— 截图和线条图用 JPEG 会发虚。
    """
    with Image.open(io.BytesIO(raw)) as im:
        im.load()
        has_alpha = im.mode in ("RGBA", "LA", "P")
        if has_alpha:
            bg = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[-1])
            out = bg
            is_png = True
        else:
            out = im.convert("RGB")
            is_png = prefer == "png"

    if out.width > 1400:
        h = round(out.height * 1400 / out.width)
        out = out.resize((1400, h), Image.LANCZOS)

    buf = io.BytesIO()
    if is_png:
        out.save(buf, "PNG", optimize=True)
        if len(buf.getvalue()) <= 1_000_000:
            return buf.getvalue(), ".png"
    for q in (88, 80, 72, 64):
        buf = io.BytesIO()
        out.save(buf, "JPEG", quality=q, optimize=True, progressive=True)
        if len(buf.getvalue()) <= 1_000_000:
            return buf.getvalue(), ".jpg"
    return buf.getvalue(), ".jpg"


@router.get("/articles/{slug}/images")
def list_images(slug: str):
    d = cs.ARTICLES_DIR / slug / "images"
    items = []
    if d.is_dir():
        for f in sorted(d.iterdir(), key=lambda x: -x.stat().st_mtime):
            if not f.is_file() or f.name.startswith(".") or f.suffix.lower() not in IMG_EXT:
                continue
            w = h = 0
            try:
                with Image.open(f) as im:
                    w, h = im.size
            except Exception:
                pass
            items.append({
                "name": f.name,
                "url": f"/media/{slug}/images/{f.name}",
                "kb": round(f.stat().st_size / 1024),
                "w": w, "h": h,
            })
    return {"items": items}


@router.post("/articles/{slug}/images")
def upload_image(slug: str, payload: dict):
    data_url = payload.get("data_url") or ""
    if "," not in data_url:
        raise HTTPException(400, "缺少图片数据")
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1])
    except Exception:
        raise HTTPException(400, "图片数据解析失败")
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(400, f"图片超过 {MAX_UPLOAD_MB}MB，先压一下再传")

    mime = data_url.split(";")[0]
    prefer = "png" if "png" in mime else ("jpg" if ("jpeg" in mime or "jpg" in mime) else "")
    try:
        norm, ext = _normalize(raw, prefer)
    except Exception as e:
        raise HTTPException(400, f"不是能识别的图片：{e}")

    name = _safe_img_name(payload.get("name") or "", "img")
    name = Path(name).stem + ext
    target = _img_dir(slug) / name
    if target.exists():
        name = f"{Path(name).stem}-{int(datetime.datetime.now().timestamp())}{ext}"
        target = _img_dir(slug) / name
    target.write_bytes(norm)
    return {"ok": True, "name": name, "url": f"/media/{slug}/images/{name}",
            "kb": round(len(norm) / 1024)}


def image_refs(slug: str, name: str) -> list[str]:
    """这张图正在被哪里引用：正文、封面。删文件之前必须先问这一句。"""
    refs = []
    try:
        text = cs.article_md(slug).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        text = ""
    safe = re.escape(name)
    if re.search(rf"images/{safe}(?=$|[)\\s\"'])", text):
        refs.append("正文")
    for cfg in (cs.load_override(slug), cs.load_global()):
        cover = cfg.get("cover") or {}
        for key, label in (("custom_image", "封面"), ("bg_image", "封面背景")):
            if (cover.get(key) or "").split("/")[-1] == name:
                refs.append(label)
    return sorted(set(refs))


@router.delete("/articles/{slug}/images/{name}")
def delete_image(slug: str, name: str, force: bool = False):
    target = (_img_dir(slug) / name).resolve()
    base = (cs.ARTICLES_DIR / slug / "images").resolve()
    try:
        target.relative_to(base)
    except ValueError:
        raise HTTPException(403, "forbidden")
    if not target.is_file():
        raise HTTPException(404, "图片不存在")
    # 前端的"是否在用"判断曾经写错，差点删掉正在用的图。
    # 所以后端自己再查一遍：被引用的图不带 force 不给删。
    refs = image_refs(slug, name)
    if refs and not force:
        raise HTTPException(409, f"这张图正在用作{'和'.join(refs)}")
    target.unlink()
    return {"ok": True}


def _stamp() -> str:
    return f"{datetime.datetime.now():%H%M%S}"


def _cover_bg_bytes(raw: bytes) -> tuple[bytes, str]:
    """封面背景：裁成 2.35:1。源图都比这个比例"高"，所以裁的是上下，左右构图不动。"""
    with Image.open(io.BytesIO(raw)) as im:
        im = im.convert("RGB")
        w, h = im.size
        nh = int(w * 383 / 900)
        top = (h - nh) // 2
        im = im.crop((0, top, w, top + nh))
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        data = buf.getvalue()
        if len(data) > 1_000_000:
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=88, optimize=True)
            data = buf.getvalue()
            return data, ".jpg"
        return data, ".png"


@router.post("/gen/image")
async def gen_image(payload: dict):
    slug = payload.get("slug")
    if not slug:
        raise HTTPException(400, "缺少 slug")
    kind = payload.get("kind") or "inline"
    size = payload.get("size") or ("1536x1024" if kind == "cover-bg" else "1024x1024")

    try:
        raw = await imagegen.generate(payload.get("prompt") or "", size=size)
    except imagegen.ImageError as e:
        raise HTTPException(400, str(e))

    try:
        if kind == "cover-bg":
            data, ext = _cover_bg_bytes(raw)
            name = f"cover-bg-{_stamp()}{ext}"
        else:
            data, ext = _normalize(raw)
            name = f"ai-{_stamp()}{ext}"
    except Exception as e:
        raise HTTPException(500, f"返回的不是有效图片：{e}")

    (_img_dir(slug) / name).write_bytes(data)
    return {"ok": True, "name": name, "url": f"/media/{slug}/images/{name}",
            "kb": round(len(data) / 1024), "kind": kind}


# ── 配图描述：让模型把"文章内容"翻译成"画面描述" ──

def _fallback_prompt(kind: str, title: str, context: str, accent: str) -> dict:
    """模型没配、或调用失败时的保底描述：模板化，但能用。"""
    if kind == "cover":
        return {"prompt": (f"围绕「{title}」的核心意象创作一张极简概念插画，"
                           f"主体集中在画面右侧，左侧大面积留白，扁平风格，低饱和，"
                           f"主色调 {accent}，柔和光线，横向构图，画面干净，无文字无水印"),
                "caption": ""}
    snippet = context[:50]
    return {"prompt": (f"为一段讲「{title}」的文章配的示意图，对应内容：{snippet}。"
                       f"扁平插画，浅色背景，主色调 {accent}，构图简洁，一个核心意象，无文字无水印"),
            "caption": ""}


@router.post("/gen/prompt")
async def gen_prompt(payload: dict):
    """kind=cover 用标题和摘要；kind=inline 用光标附近的一段正文。

    正文插图会顺便给一个图注建议。模型不可用时退回模板描述并说明原因，功能不至于完全不可用。
    """
    kind = payload.get("kind") or "inline"
    title = (payload.get("title") or "").strip()[:80] or "（未填标题）"
    digest = (payload.get("digest") or "").strip()[:300]
    context = (payload.get("context") or "").strip()[:700]
    accent = (payload.get("accent") or "").strip() or "#3f3f46"
    fallback = _fallback_prompt(kind, title, context or digest, accent)

    rules = (_KIND_RULES["cover"] if kind == "cover" else _KIND_RULES["inline"])
    prompt = _prompt("image_prompt", title=title, digest=digest or "（无）",
                      context=context or "（无）", accent=accent, kind_rules=rules)
    try:
        raw = await llm.chat([{"role": "user", "content": prompt}], max_tokens=500,
                             temperature=0.8)
        data = llm.extract_json(raw)
    except llm.LLMError as e:
        return {**fallback, "source": "fallback", "note": str(e)}
    except Exception as e:  # noqa: BLE001
        return {**fallback, "source": "fallback", "note": f"模型返回无法解析：{e}"}

    if isinstance(data, dict) and isinstance(data.get("prompt"), str) and data["prompt"].strip():
        return {"prompt": data["prompt"].strip()[:600],
                "caption": str(data.get("caption") or "").strip()[:40],
                "source": "llm", "note": ""}
    return {**fallback, "source": "fallback", "note": "模型返回里没有可用的 prompt"}


_KIND_RULES = {
    "cover": ("6. 这是封面背景，后面要在**左侧压白并叠印标题**：主体放在画面右侧二分之一到三分之一，"
              "左侧保持干净或大面积留白；横向构图\n"
              "7. caption 固定输出空字符串"),
    "inline": ("6. caption 是给读者看的图注，18 字以内，说明这张图解释了什么；"
               "不要写「如图所示」「示意图」，不要带编号"),
}


@router.get("/settings/llm/image-presets")
def image_model_presets():
    """只列真正支持文生图的服务。DeepSeek / Ollama 没有生图接口，不列。"""
    return {"items": [
        {"id": "zhipu", "name": "智谱 BigModel（cogview-3-flash 免费）",
         "base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "cogview-3-flash"},
        {"id": "zhipu-paid", "name": "智谱 CogView-3（付费更清晰）",
         "base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "cogview-3"},
        {"id": "doubao", "name": "豆包 Seedream",
         "base_url": "https://ark.cn-beijing.volces.com/api/v3",
         "model": "doubao-seedream-3-0-t2i"},
        {"id": "openai", "name": "OpenAI",
         "base_url": "https://api.openai.com/v1", "model": "gpt-image-1"},
    ]}
