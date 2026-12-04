# -*- coding: utf-8 -*-
"""项目自检：把"不该坏的地方"固化成可重复执行的检查。

用法：
    python run.py selfcheck        # 不需要起服务
    GET /api/selfcheck             # 服务运行时

每条检查都是一个不变量。改代码后跑一遍，比靠眼睛看可靠。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import config_store as cs


def _mask_leak(masked: dict, raw: dict, fields: tuple[str, ...]) -> list[str]:
    """密钥只要在"打码后的返回"里以原样出现，就是泄漏。"""
    leaks = []
    for f in fields:
        secret = (raw.get(f) or "").strip()
        shown = (masked.get(f) or "").strip()
        if len(secret) >= 8 and secret in shown:
            leaks.append(f)
    return leaks


def run() -> dict:
    results: list[dict] = []

    def check(name: str, ok: bool, detail: str = ""):
        results.append({"name": name, "ok": bool(ok), "detail": detail})

    # ── 1. 密钥不泄漏到接口返回 ──
    raw_llm = cs.llm_raw()
    leaks = _mask_leak(cs.load_llm(masked=True), raw_llm, ("api_key", "image_api_key"))
    check("生图/对话 Key 在接口返回中已打码", not leaks, f"泄漏字段: {leaks}" if leaks else "")

    raw_wx = cs.load_wechat(masked=False)
    leaks = _mask_leak(cs.load_wechat(masked=True), raw_wx, ("appsecret",))
    check("微信 AppSecret 在接口返回中已打码", not leaks, f"泄漏字段: {leaks}" if leaks else "")

    # ── 2. 每个配置字段都有默认值、且默认值本身合法 ──
    bad = []
    for g in cs.SCHEMA:
        for f in g["fields"]:
            if "default" not in f:
                bad.append(f"{g['group']}.{f['key']} 缺默认值")
            elif f["type"] == "color" and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(f["default"])):
                bad.append(f"{g['group']}.{f['key']} 默认色值非法")
            elif f["type"] == "select" and f["default"] not in [o[0] for o in f["options"]]:
                bad.append(f"{g['group']}.{f['key']} 默认值不在选项里")
    check("配置字段定义完整", not bad, "; ".join(bad[:3]))

    # ── 3. 越界值会被夹回范围 ──
    cfg = cs.defaults()
    cfg["layout"]["font_size"] = 999
    cfg["layout"]["line_height"] = -5
    cfg["colors"]["accent"] = "red"
    clean = cs.sanitize(cfg)
    ok = (clean["layout"]["font_size"] == 19 and clean["layout"]["line_height"] == 1.5
          and clean["colors"]["accent"] == "#3f3f46")
    check("越界配置被夹回范围、非法色值退回默认", ok)

    # ── 4. 损坏文件不影响启动 ──
    check("全局样式文件可解析", isinstance(cs._read_json(cs.DEFAULT_FILE, None), dict))
    presets = cs.list_presets()
    check("模板可读取", len(presets) >= 1, f"{len(presets)} 套")

    # ── 5. 模板的"骨架组合"不重合 ──
    sig: dict[tuple, list[str]] = {}
    for p in presets:
        key = (p["heading_style"], p["para_indent"], p["text_align"],
               p["quote_style"], p["lead_block"], p["cover_template"])
        sig.setdefault(key, []).append(p["name"])
    dup = [v for v in sig.values() if len(v) > 1]
    check("模板之间结构不重合", not dup,
          ("重合: " + "; ".join("/".join(v) for v in dup)) if dup else f"{len(sig)} 种骨架")

    # ── 6. 渲染器自洽：默认配置渲染出的 HTML 不含会被微信剥离的东西 ──
    try:
        from gzh import md2wx
        sample = ("## 标题\n\n一段正文，含**加粗**。\n\n> 引用\n\n- 列表\n\n"
                  "![图注](images/x.png)\n\n[链接](https://example.com)")
        html = md2wx.convert(sample, cs.get_style(None), lead="导语")
        forbidden = re.findall(r"<(script|style|iframe|form|class=|id=)", html)
        # 必须按 DOM 判断，不能用正则：正则分辨不出"已经在 span 里的文字"
        from bs4 import BeautifulSoup
        naked = []
        for node in BeautifulSoup(html, "html.parser").find_all(string=True):
            if node.strip() and re.search(r"[\u4e00-\u9fff]", node):
                par = node.parent
                if not (par is not None and par.name == "span" and par.has_attr("leaf")):
                    naked.append(node.strip()[:12])
        check("渲染输出不含禁用标签", not forbidden, str(forbidden[:3]))
        check("所有中文都被 span leaf 包裹", not naked, str(naked[:2]))
    except Exception as e:  # noqa: BLE001
        check("渲染器可运行", False, str(e))

    # ── 7. 前端资源存在，且 JS/HTML 引用的静态元素对得上 ──
    web = cs.ROOT / "web"
    js = web / "static" / "app.js"
    html = web / "templates" / "editor.html"
    css = web / "static" / "style.css"
    if js.exists() and html.exists() and css.exists():
        ids = set(re.findall(r'id="([A-Za-z0-9_-]+)"', html.read_text(encoding="utf-8")))
        used = set(re.findall(r"\$\('#([A-Za-z0-9_-]+)'\)", js.read_text(encoding="utf-8")))
        # 弹窗/大纲等是运行时动态生成的，列进白名单
        dynamic = {"btnRetryImg", "btnSaveLlm", "btnSaveWx", "btnTestLlm", "btnTestWx",
                   "btnUseImg", "llmBase", "llmImageBase", "llmImageKey", "llmImageModel",
                   "llmKey", "llmModel", "llmPreset", "llmTemp", "imgPreset", "btnSaveImg",
                   "btnCheckImg", "olDigest", "olLead", "olTitle", "wxAppid", "wxSecret",
                   "coverWidgetSrc", "llmNoThink"}
        missing = sorted(used - ids - dynamic)
        check("前端引用的页面元素都存在", not missing, str(missing[:4]))
    else:
        check("前端资源齐全", False)

    # ── 7.5 日期只有一个口径 ──
    from . import dates
    ok = (dates.resolve({}) == (dates.today_dot(), "today")
          and dates.resolve({"date": "2026-12-04"}) == ("2026.12.04", "front-matter")
          and dates.resolve({"date": "2026年12月4日"})[0] == "2026.12.04"
          and dates.resolve({"date": "2026.12.04 10:30"})[0] == "2026.12.04"
          and dates.resolve({"date": "2026.13.45"})[0] == dates.today_dot()
          and dates.resolve({"date": "abc"})[1] == "today")
    check("日期解析：多种写法归一，认不出退回当天", ok)
    # 前端曾用 toISOString() 取"今天"（UTC），北京时间凌晨会显示成前一天
    js_text = (web / "static" / "app.js").read_text(encoding="utf-8")
    check("前端不再用 UTC 取日期", not re.search(r"toISOString\(\)\.slice\(0,\s*10\)", js_text))

    # ── 7.55 推理型模型的兼容开关 ──
    from . import llm as llm_mod
    p_on = llm_mod._payload({"model": "m", "temperature": 0.7, "no_think": True}, [], max_tokens=16)
    p_off = llm_mod._payload({"model": "m", "temperature": 0.7, "no_think": False}, [], max_tokens=16)
    check("「关闭思考」只在该开关打开时才发 reasoning_effort",
          p_on.get("reasoning_effort") == "none" and "reasoning_effort" not in p_off,
          str(p_on))

    # ── 7.57 体检的小标题判断要覆盖四种标题样式 ──
    try:
        from gzh import check as chk, md2wx
        sample = "## 一、小节\n\n" + "这是一段用来凑字数的正文。" * 12
        missed = []
        for hs in ("bar", "bold", "number", "underline"):
            st = cs.get_style(None)
            st["heading_style"] = hs
            msgs = [i["msg"] for i in chk.run(md2wx.convert(sample, st),
                                              {"title": "测试标题写长一点", "digest": "摘要"},
                                              cs.ARTICLES_DIR)]
            if "没有小标题" in msgs:
                missed.append(hs)
        check("体检能认出四种小标题样式", not missed, "漏判: " + "/".join(missed))
    except Exception as e:  # noqa: BLE001
        check("体检能认出四种小标题样式", False, str(e))

    # ── 7.58 文稿导入 ──
    from . import importers
    sniff_ok = (
        importers.sniff("a.docx", b"PK\x03\x04rest") == "docx"
        and importers.sniff("a.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest") == "doc"
        and importers.sniff("a.txt", "正文".encode()) == "txt"
        and importers.sniff("a.md", b"# title") == "md"
        # 扩展名说 docx 但内容不是 zip：必须判成 other，不能硬着头皮解析
        and importers.sniff("假.docx", b"%PDF-1.7 rest") == "other"
    )
    check("导入：格式嗅探按内容判断，不信扩展名", sniff_ok)
    try:
        import docx  # noqa: F401
        check("导入：python-docx 可用", True)
    except ImportError:
        check("导入：python-docx 可用", False, "跑 pip install -r requirements.txt")

    # ── 7.6 封面图属于单篇，不能进全局 ──
    cover_keys = cs.GROUP_KEYS.get("cover", [])
    bad = [k for k in cs.ARTICLE_IMAGE_KEYS if k not in cover_keys]
    part = cs.split_article_images({"cover": {"custom_image": "images/a.png", "bg_image": ""}})
    check("封面图键已定义且能从配置里拆出来",
          not bad and part == {"custom_image": "images/a.png", "bg_image": ""}, str(bad))

    # ── 8. 没有把密钥写进可入库的文件 ──
    gitignore = (cs.ROOT / ".gitignore")
    gi = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    need = ("config/wechat.json", "config/llm.json", ".cache/")
    check("密钥文件已在 .gitignore 中", all(n in gi for n in need))

    passed = sum(1 for r in results if r["ok"])
    return {"ok": passed == len(results), "passed": passed, "total": len(results),
            "results": results}
