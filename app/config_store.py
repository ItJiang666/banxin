# -*- coding: utf-8 -*-
"""配置的唯一读写入口。

设计要点：
1. SCHEMA 是单一真相源 —— 默认值、取值校验、前端表单全部由它生成。
   加一个配置项只改这里，前后端自动跟上。
2. 分两层存储：config/theme.default.json（全局）+ articles/<slug>/style.json（单篇差异）。
   单篇只存改过的键，改全局默认时未覆盖的文章自动跟着变。
3. 密钥单独存 config/wechat.json 与 config/llm.json，读接口只回显后 4 位。
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
PRESET_DIR = CONFIG_DIR / "presets"
ARTICLES_DIR = ROOT / "articles"

DEFAULT_FILE = CONFIG_DIR / "theme.default.json"
WECHAT_FILE = CONFIG_DIR / "wechat.json"
LLM_FILE = CONFIG_DIR / "llm.json"

# ── 字段定义 ────────────────────────────────────────────────
# type: color | range | select | switch | text | textarea
SCHEMA: list[dict] = [
    {
        "group": "colors", "title": "颜色", "icon": "◐",
        "fields": [
            {"key": "accent", "label": "主色", "type": "color", "default": "#3f3f46",
             "hint": "小标题竖线、列表圆点、引用边框、链接、封面竖条"},
            {"key": "text", "label": "正文色", "type": "color", "default": "#2b2b30",
             "hint": "正文与小标题文字"},
            {"key": "muted", "label": "次要色", "type": "color", "default": "#8a8a94",
             "hint": "图注、日期、署名、参考链接"},
            {"key": "tint", "label": "浅底色", "type": "color", "default": "#f5f5f6",
             "hint": "导语块、引用块、代码块底色"},
            {"key": "line", "label": "分割线", "type": "color", "default": "#e6e6e9",
             "hint": "分割线与表格边框"},
            {"key": "quote", "label": "引用文字", "type": "color", "default": "#5c5c66",
             "hint": "引用块内的文字颜色"},
        ],
    },
    {
        "group": "layout", "title": "排版", "icon": "≡",
        "fields": [
            {"key": "font_size", "label": "正文字号", "type": "range", "default": 16,
             "min": 14, "max": 19, "step": 1, "unit": "px"},
            {"key": "line_height", "label": "行高", "type": "range", "default": 1.78,
             "min": 1.5, "max": 2.0, "step": 0.02},
            {"key": "letter_spacing", "label": "字间距", "type": "range", "default": 0.35,
             "min": 0, "max": 1.5, "step": 0.05, "unit": "px"},
            {"key": "para_gap", "label": "段落间距", "type": "range", "default": 22,
             "min": 12, "max": 36, "step": 1, "unit": "px"},
            {"key": "heading_size", "label": "小标题字号", "type": "range", "default": 19,
             "min": 16, "max": 24, "step": 1, "unit": "px"},
            {"key": "heading_style", "label": "小标题样式", "type": "select", "default": "bar",
             "options": [["bar", "左侧竖线"], ["bold", "纯加粗"],
                         ["number", "自动编号"], ["underline", "下划线"]]},
            {"key": "radius", "label": "圆角", "type": "range", "default": 6,
             "min": 0, "max": 16, "step": 1, "unit": "px"},
            {"key": "lead_block", "label": "显示导语块", "type": "switch", "default": True,
             "hint": "关闭后 lead 文字并入正文首段"},
            {"key": "caption_align", "label": "图注对齐", "type": "select", "default": "center",
             "options": [["center", "居中"], ["left", "左对齐"]]},
            {"key": "img_radius", "label": "配图圆角", "type": "range", "default": 6,
             "min": 0, "max": 16, "step": 1, "unit": "px"},
            # 下面三项是"结构性"的：改的是版面骨架而不是颜色，
            # 模板之间要拉开差异，主要靠它们。
            {"key": "para_indent", "label": "首行缩进", "type": "switch", "default": False,
             "hint": "每段开头空两格，偏传统出版物的读感"},
            {"key": "text_align", "label": "正文对齐", "type": "select", "default": "left",
             "options": [["left", "左对齐"], ["justify", "两端对齐"]]},
            {"key": "quote_style", "label": "引用样式", "type": "select", "default": "bar",
             "options": [["bar", "左竖线"], ["box", "方框"], ["plain", "仅细线"]]},
        ],
    },
    {
        "group": "cover", "title": "封面", "icon": "▤",
        "fields": [
            {"key": "bg", "label": "封面底色", "type": "color", "default": "#fafafa"},
            {"key": "template", "label": "版式", "type": "select", "default": "left-bar",
             "options": [["left-bar", "左侧竖线"], ["center", "居中"],
                         ["bottom-band", "底部色带"]]},
            {"key": "bar_width", "label": "竖条粗细", "type": "range", "default": 4,
             "min": 2, "max": 12, "step": 1, "unit": "px"},
            {"key": "brand", "label": "品牌文字", "type": "text", "default": "",
             "hint": "显示在封面左下角，留空则不显示"},
            {"key": "show_date", "label": "显示日期", "type": "switch", "default": True,
             "hint": "取文章头信息里的 date；没填就用当天"},
            # type=cover 不是输入框，是一个入口按钮：上传 / 按标题生成 / 从图库选
            {"key": "custom_image", "label": "封面图", "type": "cover", "default": "",
             "hint": "上传自己的图、按标题生成，或留空用上面的版式合成"},
            {"key": "bg_image", "label": "AI 背景图", "type": "hidden", "default": ""},
            {"key": "bg_text", "label": "叠印标题", "type": "switch", "default": True,
             "hint": "在 AI 背景图上压白并叠印标题、品牌和日期；关闭则只显示图片"},
        ],
    },
    {
        "group": "publish", "title": "发布", "icon": "↗",
        "fields": [
            {"key": "author", "label": "作者名", "type": "text", "default": "",
             "hint": "留空则使用公众号名"},
            {"key": "comments", "label": "允许留言", "type": "switch", "default": True},
            {"key": "digest_source", "label": "摘要来源", "type": "select", "default": "manual",
             "options": [["manual", "手动填写"], ["auto", "自动截取正文"]]},
        ],
    },
]

GROUP_KEYS = {g["group"]: [f["key"] for f in g["fields"]] for g in SCHEMA}
ALL_FIELDS = {f["key"]: f for g in SCHEMA for f in g["fields"]}
DEFAULT_GROUP = {g["group"]: g["group"] for g in SCHEMA}


def defaults() -> dict:
    """按 SCHEMA 生成一份默认配置（分组结构）。"""
    out: dict = {"version": 1, "name": "自定义"}
    for g in SCHEMA:
        out[g["group"]] = {f["key"]: f["default"] for f in g["fields"]}
    return out


# ── 校验 ────────────────────────────────────────────────────

def _clamp_num(v, lo, hi):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, v))


def sanitize(cfg: dict) -> dict:
    """按 SCHEMA 清洗：类型错退回默认，数值越界夹到范围，非法选项退回默认。"""
    base = defaults()
    if not isinstance(cfg, dict):
        return base
    out = {"version": 1, "name": str(cfg.get("name") or base["name"])[:40]}
    for g in SCHEMA:
        group = g["group"]
        src = cfg.get(group) or {}
        if not isinstance(src, dict):
            src = {}
        dst = {}
        for f in g["fields"]:
            key, typ, dv = f["key"], f["type"], f["default"]
            v = src.get(key, dv)
            if typ == "color":
                v = v if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) else dv
            elif typ == "range":
                n = _clamp_num(v, f["min"], f["max"])
                v = dv if n is None else (int(n) if f["step"] >= 1 else round(n, 2))
            elif typ == "select":
                allowed = [o[0] for o in f["options"]]
                v = v if v in allowed else dv
            elif typ == "switch":
                v = bool(v) if isinstance(v, bool) else dv
            elif typ in ("text", "textarea", "cover", "hidden"):
                v = str(v)[:200] if v is not None else dv
            dst[key] = v
        out[group] = dst
    return out


def flatten(cfg: dict) -> dict:
    """把分组配置压平成渲染层要的 dict（md2wx / cover 直接吃这个）。"""
    flat = {}
    for g in SCHEMA:
        flat.update(cfg.get(g["group"], {}))
    # 渲染层用的别名，避免和 colors.bg / cover.bg 混淆
    flat["cover_bg"] = cfg.get("cover", {}).get("bg", "#fafafa")
    flat["cover_template"] = cfg.get("cover", {}).get("template", "left-bar")
    flat["cover_bar_width"] = cfg.get("cover", {}).get("bar_width", 4)
    flat["cover_brand"] = cfg.get("cover", {}).get("brand", "")
    flat["cover_date"] = cfg.get("cover", {}).get("show_date", True)
    flat["cover_custom"] = cfg.get("cover", {}).get("custom_image", "")
    flat["cover_bg_image"] = cfg.get("cover", {}).get("bg_image", "")
    flat["cover_bg_text"] = cfg.get("cover", {}).get("bg_text", True)
    return flat


# 这两个键指向的是"某一篇文章"目录下的图片，不能进全局默认 ——
# 否则一张封面会被套到所有文章上。保存全局时把它们拆到单篇覆盖里。
ARTICLE_IMAGE_KEYS = ("custom_image", "bg_image")


def split_article_images(cfg: dict) -> dict:
    """取出属于某一篇的封面图键。"""
    cover = cfg.get("cover") if isinstance(cfg, dict) else None
    cover = cover if isinstance(cover, dict) else {}
    return {k: str(cover.get(k) or "") for k in ARTICLE_IMAGE_KEYS}


def save_override_images(slug: str, images: dict) -> dict:
    """只更新单篇覆盖里的封面图键，其余键原样保留。"""
    cur = merge(load_global(), load_override(slug))
    cur["cover"].update(images)
    return save_override(slug, cur)


# ── 读写 ────────────────────────────────────────────────────

def _read_json(path: Path, fallback):
    if not path.exists():
        return fallback
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return fallback


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def ensure_files() -> None:
    """首启时补齐所有必需文件，目录不存在就建。"""
    CONFIG_DIR.mkdir(exist_ok=True)
    PRESET_DIR.mkdir(exist_ok=True)
    ARTICLES_DIR.mkdir(exist_ok=True)
    if not DEFAULT_FILE.exists():
        _write_json(DEFAULT_FILE, defaults())
    # 只在预设目录完全为空时铺默认三套；用户删掉的模板不该被自动补回来
    has_preset = any(PRESET_DIR.glob("*.json"))
    for name, preset in (() if has_preset else
                         (("石墨极简", "#3f3f46"), ("墨绿", "#1f6f5c"), ("暖陶", "#a8623f"))):
        p = PRESET_DIR / f"{name}.json"
        if not p.exists():
            cfg = defaults()
            cfg["name"] = name
            if preset != "#3f3f46":
                cfg["colors"]["accent"] = preset
                cfg["colors"]["text"] = "#2c3a35" if preset == "#1f6f5c" else "#3a302a"
                cfg["colors"]["muted"] = "#7b8a84" if preset == "#1f6f5c" else "#94867c"
                cfg["colors"]["tint"] = "#f1f7f4" if preset == "#1f6f5c" else "#faf3ee"
                cfg["colors"]["line"] = "#e2ece8" if preset == "#1f6f5c" else "#f0e4dc"
                cfg["colors"]["quote"] = "#51645c" if preset == "#1f6f5c" else "#6b564a"
                cfg["cover"]["bg"] = "#f8fbf9" if preset == "#1f6f5c" else "#fdfaf7"
            _write_json(p, cfg)
    for f in (WECHAT_FILE, LLM_FILE):
        if not f.exists():
            _write_json(f, {})


def load_global() -> dict:
    return sanitize(_read_json(DEFAULT_FILE, defaults()))


def save_global(cfg: dict) -> dict:
    clean = sanitize(cfg)
    _write_json(DEFAULT_FILE, clean)
    return clean


def _style_path(slug: str) -> Path:
    return ARTICLES_DIR / slug / "style.json"


def load_override(slug: str | None) -> dict:
    if not slug:
        return {}
    data = _read_json(_style_path(slug), {})
    return data if isinstance(data, dict) else {}


def save_override(slug: str, patch: dict) -> dict:
    """单篇只存「和全局不同」的键，省空间也省 merge 成本。"""
    base = load_global()
    clean = sanitize(patch)
    diff: dict = {"version": 1}
    for g in SCHEMA:
        group = g["group"]
        d = {k: v for k, v in clean[group].items() if base[group].get(k) != v}
        if d:
            diff[group] = d
    if diff.get("version") == 1 and len(diff) == 1:
        p = _style_path(slug)
        if p.exists():
            p.unlink()
        return {}
    _write_json(_style_path(slug), diff)
    return diff


def clear_override(slug: str) -> None:
    p = _style_path(slug)
    if p.exists():
        p.unlink()


def merge(base: dict, override: dict) -> dict:
    """把单篇差异叠到全局上，再洗一遍防脏数据。"""
    out = copy.deepcopy(base)
    for g in SCHEMA:
        group = g["group"]
        if isinstance(override.get(group), dict):
            out[group].update(override[group])
    return sanitize(out)


def get_style(slug: str | None = None) -> dict:
    return flatten(merge(load_global(), load_override(slug)))


# ── 预设 ────────────────────────────────────────────────────

def list_presets() -> list[dict]:
    ensure_files()
    out = []
    for p in sorted(PRESET_DIR.glob("*.json")):
        data = _read_json(p, None)
        if not isinstance(data, dict):
            continue
        colors = data.get("colors", {})
        layout = data.get("layout", {})
        cover = data.get("cover", {})
        out.append({
            "id": p.stem,
            "name": data.get("name") or p.stem,
            "desc": data.get("desc", ""),
            "accent": colors.get("accent", "#3f3f46"),
            "text": colors.get("text", "#2b2b30"),
            "tint": colors.get("tint", "#f5f5f6"),
            "bg": cover.get("bg", "#fafafa"),
            "heading_style": layout.get("heading_style", "bar"),
            "cover_template": cover.get("template", "left-bar"),
            "quote_style": layout.get("quote_style", "bar"),
            "para_indent": bool(layout.get("para_indent", False)),
            "text_align": layout.get("text_align", "left"),
            "lead_block": layout.get("lead_block", True),
            "cat": data.get("cat", ""),
            "order": data.get("order", 99),
        })
    out.sort(key=lambda x: (x["order"], x["name"]))
    return out


def load_preset(name: str) -> dict | None:
    p = PRESET_DIR / f"{name}.json"
    if not p.exists():
        return None
    return sanitize(_read_json(p, defaults()))


def save_preset(name: str, cfg: dict) -> dict:
    safe = re.sub(r"[^\w\u4e00-\u9fff\- ]", "", name).strip()[:24]
    if not safe:
        raise ValueError("预设名不能为空")
    clean = sanitize(cfg)
    clean["name"] = safe
    if cfg.get("desc"):
        clean["desc"] = str(cfg["desc"])[:80]
    if cfg.get("cat"):
        clean["cat"] = str(cfg["cat"])[:12]
    else:
        clean["cat"] = "我的"
    _write_json(PRESET_DIR / f"{safe}.json", clean)
    return clean


# ── 密钥类配置 ──────────────────────────────────────────────

def mask(secret: str) -> str:
    if not secret:
        return ""
    return "•" * 6 + secret[-4:] if len(secret) > 6 else "•" * len(secret)


def load_wechat(masked: bool = False) -> dict:
    data = _read_json(WECHAT_FILE, {}) or {}
    out = {"appid": data.get("appid", ""), "appsecret": data.get("appsecret", "")}
    if masked:
        out["appsecret"] = mask(out["appsecret"])
        out["has_secret"] = bool(data.get("appsecret"))
    return out


def save_wechat(cfg: dict) -> dict:
    old = _read_json(WECHAT_FILE, {}) or {}
    appid = str(cfg.get("appid") or old.get("appid", "")).strip()
    secret = str(cfg.get("appsecret") or "").strip()
    # 前端传来的是掩码就不覆盖原值
    if not secret or "\u2022" in secret:
        secret = old.get("appsecret", "")
    data = {"appid": appid, "appsecret": secret}
    _write_json(WECHAT_FILE, data)
    _restrict(WECHAT_FILE)
    return {"appid": appid, "appsecret": mask(secret), "has_secret": bool(secret)}


def load_llm(masked: bool = True) -> dict:
    data = _read_json(LLM_FILE, {}) or {}
    out = {
        "base_url": data.get("base_url", ""),
        "model": data.get("model", ""),
        "image_model": data.get("image_model", ""),
        "image_base_url": data.get("image_base_url", ""),
        "image_api_key": data.get("image_api_key", ""),
        "temperature": data.get("temperature", 0.7),
        "no_think": bool(data.get("no_think", False)),
        "api_key": data.get("api_key", ""),
    }
    if masked:
        out["api_key"] = mask(out["api_key"])
        out["has_key"] = bool(data.get("api_key"))
        out["image_api_key"] = mask(out.get("image_api_key", ""))
        out["has_image_key"] = bool(data.get("image_api_key"))
    return out


def save_llm(cfg: dict) -> dict:
    old = _read_json(LLM_FILE, {}) or {}
    key = str(cfg.get("api_key") or "").strip()
    if not key or "\u2022" in key:
        key = old.get("api_key", "")
    ikey = str(cfg.get("image_api_key") or "").strip()
    if not ikey or "\u2022" in ikey:
        ikey = old.get("image_api_key", "")
    data = {
        "base_url": str(cfg.get("base_url") or old.get("base_url", "")).strip().rstrip("/"),
        "model": str(cfg.get("model") or old.get("model", "")).strip(),
        "image_model": str(cfg.get("image_model") or old.get("image_model", "")).strip(),
        "image_base_url": str(cfg.get("image_base_url")
                              or old.get("image_base_url", "")).strip().rstrip("/"),
        "image_api_key": ikey,
        "temperature": float(cfg.get("temperature", old.get("temperature", 0.7)) or 0.7),
        "no_think": bool(cfg.get("no_think", old.get("no_think", False))),
        "api_key": key,
    }
    _write_json(LLM_FILE, data)
    _restrict(LLM_FILE)
    return {**data, "api_key": mask(key), "has_key": bool(key),
            "image_api_key": mask(data.get("image_api_key", "")),
            "has_image_key": bool(data.get("image_api_key"))}


def llm_raw() -> dict:
    """内部调用用，不做掩码。"""
    return _read_json(LLM_FILE, {}) or {}


def _restrict(path: Path) -> None:
    """尽量把权限收到仅本人可读。Windows 上 chmod 语义有限，失败就跳过。"""
    try:
        if sys.platform == "win32":
            os.chmod(path, 0o600)
            import subprocess
            user = os.environ.get("USERNAME", "")
            if user:
                subprocess.run(["icacls", str(path), "/inheritance:r",
                                "/grant:r", f"{user}:F"],
                               capture_output=True, timeout=10)
        else:
            path.chmod(0o600)
    except Exception:
        pass


# ── 文章 ────────────────────────────────────────────────────

def list_articles() -> list[dict]:
    ensure_files()
    out = []
    for d in sorted(ARTICLES_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if not d.is_dir():
            continue
        mds = sorted(d.glob("*.md"))
        if not mds:
            continue
        md = d / "article.md" if (d / "article.md").exists() else mds[0]
        meta = read_meta(md)
        out.append({
            "slug": d.name,
            "file": md.name,
            "title": meta.get("title") or "（无标题）",
            "chars": len(re.sub(r"\s+", "", _body(md.read_text(encoding="utf-8")))),
            "has_override": (d / "style.json").exists(),
            "has_draft": (d / "out" / "draft.json").exists(),
            "mtime": int(md.stat().st_mtime),
        })
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out


def article_md(slug: str) -> Path:
    d = ARTICLES_DIR / slug
    if not d.is_dir():
        raise FileNotFoundError(slug)
    p = d / "article.md"
    if p.exists():
        return p
    mds = sorted(d.glob("*.md"))
    if not mds:
        raise FileNotFoundError(f"{slug}/article.md")
    return mds[0]


def article_dir(slug: str) -> Path:
    return ARTICLES_DIR / slug


def latest_slug() -> str:
    """最近修改的那一篇，命令行省略参数时用。"""
    items = list_articles()
    if not items:
        raise FileNotFoundError("还没有文章")
    return max(items, key=lambda x: x["mtime"])["slug"]


def read_meta(md: Path) -> dict:
    try:
        text = md.read_text(encoding="utf-8")
    except OSError:
        return {}
    meta, _ = parse(text)
    return meta


def _body(text: str) -> str:
    _, body = parse(text)
    return body


FM_RE = re.compile(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n", re.S)


def parse(text: str) -> tuple[dict, str]:
    meta: dict = {}
    m = FM_RE.match(text)
    if not m:
        return meta, text
    for line in m.group(1).splitlines():
        if ":" in line and not line.strip().startswith("#"):
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta, text[m.end():]


def read_article(slug: str) -> dict:
    md = article_md(slug)
    text = md.read_text(encoding="utf-8")
    meta, body = parse(text)
    return {"slug": slug, "file": md.name, "text": text, "meta": meta, "body": body}


def write_article(slug: str, text: str) -> None:
    """写入正文。显式用 LF：Windows 默认会把 \n 转成 \r\n，
    内容里本来就带 \r 时会变成 \r\r\n，读回来就多出空行。"""
    md = article_md(slug)
    with open(md, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def create_article(slug: str, title: str = "新文章") -> str:
    d = ARTICLES_DIR / slug
    if d.exists():
        raise FileExistsError(slug)
    (d / "images").mkdir(parents=True)
    (d / "article.md").write_text(
        f"---\ntitle: {title}\ndigest: \nauthor: \n---\n\n",
        encoding="utf-8",
    )
    return slug
