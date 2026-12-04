# -*- coding: utf-8 -*-
"""界面回归检查：用本机 Chrome 驱动无头浏览器，量尺寸而不是靠眼睛看。

    python tools/ui_check.py                 # 默认检查 http://127.0.0.1:8770
    python tools/ui_check.py http://127.0.0.1:8779

检查的是"不变量"，任何一条不成立都算失败：
  1. 根元素高度 == 视口高度（否则点任何可聚焦元素都可能整页跳走）
  2. 三栏都不横向溢出，手机预览始终在中栏之内
  3. 逐个点击所有开关，页面位置不发生任何变化
  4. 抽屉分屏时预览可见、可切换全屏
  5. 生图表单的按钮不压在下拉框上

依赖：pip install playwright（不需要下载它自带的 chromium，直接用系统 Chrome）。
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]
VIEWPORTS = [(1280, 720), (1366, 768), (1536, 864), (1920, 1080)]

POS = """() => ({grid: document.querySelector('.grid').getBoundingClientRect().top,
              bar: document.querySelector('.topbar').getBoundingClientRect().top,
              docTop: document.documentElement.scrollTop, y: window.scrollY})"""
GEOM = """() => { const q = s => { const b = document.querySelector(s).getBoundingClientRect();
    return {l: Math.round(b.left), r: Math.round(b.right), t: Math.round(b.top), b: Math.round(b.bottom)}; };
  const c = q('.center'), p = q('.phone');
  return {c, p, inside: p.l >= c.l - 1 && p.r <= c.r + 1,
           docH: document.documentElement.scrollHeight, vh: innerHeight,
           tbOverflow: document.querySelector('.topbar').scrollWidth > document.querySelector('.topbar').clientWidth,
           stageOverflow: document.querySelector('.stage').scrollWidth > document.querySelector('.stage').clientWidth}; }"""

ok: list[str] = []
bad: list[str] = []


def check(name: str, cond: bool, detail: str = ""):
    (ok if cond else bad).append(f"{name} {detail}".strip())


def find_browser() -> str:
    for p in CHROME_CANDIDATES:
        if Path(p).is_file():
            return p
    sys.exit("没找到 Chrome 或 Edge，无法运行界面检查")


def main(url: str) -> int:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=find_browser(), headless=True)
        for (w, h) in VIEWPORTS:
            pg = browser.new_page(viewport={"width": w, "height": h})
            errs: list[str] = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
            pg.goto(url, wait_until="networkidle")
            pg.wait_for_timeout(800)
            tag = f"[{w}×{h}]"

            g = pg.evaluate(GEOM)
            check(f"{tag} 根元素高度等于视口", g["docH"] <= g["vh"] + 1, f'{g["docH"]}/{g["vh"]}')
            check(f"{tag} 手机预览在中栏内", g["inside"], f'预览{g["p"]["l"]}..{g["p"]["r"]} 中栏{g["c"]["l"]}..{g["c"]["r"]}')
            check(f"{tag} 顶栏不溢出", not g["tbOverflow"])
            check(f"{tag} 预览区不溢出", not g["stageOverflow"])
            check(f"{tag} 无 JS 报错", not errs, errs[:1][0] if errs else "")

            # 逐个点开关
            base = pg.evaluate(POS)
            jumps = clicks = 0
            for frac in (0, 0.5, 1.0):
                pg.evaluate(
                    "f => { const e = document.querySelector('#configPanel');"
                    " e.scrollTop = (e.scrollHeight - e.clientHeight) * f; }", frac)
                pg.wait_for_timeout(150)
                for i in range(pg.locator(".switch").count()):
                    sw = pg.locator(".switch").nth(i)
                    try:
                        sw.scroll_into_view_if_needed(timeout=800)
                        sw.click(timeout=1500)
                        clicks += 1
                        pg.wait_for_timeout(180)
                        now = pg.evaluate(POS)
                        if (now["grid"], now["bar"], now["docTop"], now["y"]) != (base["grid"], base["bar"], 0, 0):
                            jumps += 1
                    except Exception:
                        pass
            check(f"{tag} 点击 {clicks} 个开关页面不跳动", jumps == 0, f"跳动 {jumps} 次")

            # 抽屉
            pg.click("#btnGen")
            pg.wait_for_timeout(400)
            d = pg.evaluate("""() => ({p: document.querySelector('.phone').getBoundingClientRect().bottom,
                                      d: document.querySelector('#genDrawer').getBoundingClientRect().top})""")
            check(f"{tag} 分屏时预览在抽屉上方可见", d["p"] <= d["d"])
            pg.click("#btnGenMode")
            pg.wait_for_timeout(250)
            top = pg.evaluate("document.querySelector('#genDrawer').getBoundingClientRect().top")
            check(f"{tag} 可切到全屏", top <= 54)
            pg.click("#btnCloseGen")
            pg.wait_for_timeout(250)
            shown = pg.evaluate("getComputedStyle(document.querySelector('.editor')).display !== 'none'")
            check(f"{tag} 关闭抽屉后编辑区恢复", shown)

            # 生图表单
            pg.click("#btnInsertImg")
            pg.wait_for_timeout(300)
            pg.click("[data-itab='ai']")
            pg.wait_for_timeout(250)
            hit = pg.evaluate("""() => { const a = document.querySelector('#aiSize').getBoundingClientRect();
                const b = document.querySelector('#btnGenImage').getBoundingClientRect();
                const h = (x, y) => { const e = document.elementFromPoint(x, y); return e && e.id; };
                return {sel: h(a.left + 20, a.top + a.height / 2), btn: h(b.left + b.width / 2, b.top + b.height / 2)}; }""")
            check(f"{tag} 生图按钮不压住下拉框", hit["sel"] == "aiSize" and hit["btn"] == "btnGenImage")
            pg.keyboard.press("Escape")
            pg.close()
        browser.close()

    print(f"\n界面检查：{len(ok)} 项通过，{len(bad)} 项失败")
    for x in ok:
        print("  ✓", x)
    for x in bad:
        print("  ✗", x)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8770"))
