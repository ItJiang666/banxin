# -*- coding: utf-8 -*-
"""生成审核用的预览页。

为什么需要这一页：
1. 你不可能每次都"真发一次草稿"来检查效果
2. 公众号后台的编辑器看不出手机上的实际观感
3. 复制按钮把"手动粘贴"从「全选 + 担心丢样式」变成一步操作

页面里那个隐藏的 div 是关键：它装着不带标题的正文 HTML，用来喂给
剪贴板 API —— 因为公众号编辑器的标题是单独一个输入框，把标题也复制
进去会重复。
"""
from __future__ import annotations

from html import escape
from pathlib import Path

_T = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>预览 · __TITLE__</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  body{background:#0f0f11;color:#e8e8ea;padding:24px 20px 60px;
    font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
    -webkit-font-smoothing:antialiased}
  .wrap{max-width:1080px;margin:0 auto}
  .bar{display:flex;flex-wrap:wrap;gap:14px;align-items:center;justify-content:space-between;
    margin-bottom:22px;padding-bottom:18px;border-bottom:1px solid #23232a}
  .t{font-size:15px;color:#d8d8de;font-weight:600}
  .t small{display:block;font-weight:400;color:#71717a;font-size:12px;margin-top:5px;letter-spacing:.04em}
  .btn{border:none;background:#fff;color:#111;padding:10px 20px;border-radius:8px;
    font-size:13.5px;font-weight:600;cursor:pointer;font-family:inherit;transition:.15s}
  .btn:hover{background:#dcdce2}
  .btn.ghost{background:transparent;border:1px solid #2c2c34;color:#a1a1aa;margin-left:8px}
  .btn.ghost:hover{border-color:#44444e;color:#e4e4e7}
  .stage{display:grid;grid-template-columns:400px 1fr;gap:40px;align-items:start}
  @media(max-width:880px){.stage{grid-template-columns:1fr}}
  .phone{background:#fff;border-radius:32px;overflow:hidden;
    box-shadow:0 0 0 1px #2a2a30,0 24px 60px rgba(0,0,0,.55)}
  .sb{height:32px;display:flex;align-items:center;justify-content:space-between;
    padding:0 20px;font-size:11px;color:#111;font-weight:600;background:#fff}
  .nv{height:40px;display:flex;align-items:center;justify-content:space-between;
    padding:0 16px;font-size:13px;color:#333;background:#fff;border-bottom:1px solid #f2f2f4}
  .nv .d{font-size:18px;color:#bbb;letter-spacing:2px}
  .art{padding:22px 20px 44px;background:#fff}
  .art .hd-title{__TITLE_STYLE__}
  .art .hd-meta{__META_STYLE__}
  .panel h3{font-size:12px;color:#71717a;font-weight:500;letter-spacing:.12em;
    text-transform:uppercase;margin:0 0 14px}
  .stats{display:grid;grid-template-columns:repeat(2,1fr);gap:10px;margin-bottom:26px}
  .stat{background:#17171b;border:1px solid #23232a;border-radius:10px;padding:13px 15px}
  .stat b{display:block;font-size:20px;color:#f4f4f5;font-weight:600}
  .stat span{font-size:11.5px;color:#71717a;letter-spacing:.04em}
  .iss{display:flex;gap:11px;padding:12px 0;border-bottom:1px solid #1c1c22;align-items:flex-start}
  .iss:last-child{border-bottom:none}
  .lv{flex:0 0 auto;font-size:10.5px;font-weight:700;padding:3px 7px;border-radius:4px;
    letter-spacing:.06em;margin-top:1px}
  .p0{background:#3b1219;color:#ff8095}
  .p1{background:#3a2a10;color:#f0b64a}
  .p2{background:#1a1f2b;color:#7d94b5}
  .iss .txt{font-size:13.5px;line-height:1.65;color:#d4d4d8}
  .iss .txt em{display:block;font-style:normal;font-size:12.5px;color:#71717a;margin-top:4px}
  .ok{font-size:13.5px;color:#5fbf8a;padding:6px 0}
  .toast{position:fixed;left:50%;bottom:36px;transform:translate(-50%,20px);
    background:#fff;color:#111;padding:12px 22px;border-radius:10px;font-size:13.5px;
    font-weight:600;opacity:0;pointer-events:none;transition:.25s;
    box-shadow:0 10px 40px rgba(0,0,0,.5)}
  .toast.on{opacity:1;transform:translate(-50%,0)}
  #copySrc{position:fixed;left:-99999px;top:0;width:400px}
</style>
</head>
<body>
<div class="wrap">
  <div class="bar">
    <div class="t">__TITLE__<small>__THEME__ · 390px 真机宽度预览 · 共 __NCHAR__ 字</small></div>
    <div>
      <button class="btn" onclick="copyArticle()">复制正文到公众号</button>
      <button class="btn ghost" onclick="location.reload()">刷新</button>
    </div>
  </div>

  <div class="stage">
    <div class="phone">
      <div class="sb"><span>9:41</span><span>●●● ⏻</span></div>
      <div class="nv"><span>‹</span><span style="font-weight:600">公众号</span><span class="d">···</span></div>
      <div class="art">
        <div class="hd-title">__TITLE__</div>
        <div class="hd-meta">__META__</div>
        __ARTICLE__
      </div>
    </div>

    <div class="panel">
      <h3>体检报告</h3>
      <div class="stats">__STATS__</div>
      <h3>问题清单</h3>
      __ISSUES__
    </div>
  </div>
</div>

<div class="toast" id="toast"></div>
<div id="copySrc">__ARTICLE__</div>

<script>
function toast(msg){
  var el = document.getElementById('toast');
  el.textContent = msg; el.classList.add('on');
  setTimeout(function(){ el.classList.remove('on'); }, 2400);
}

async function copyArticle(){
  var src = document.getElementById('copySrc');
  var html = src.innerHTML;
  var plain = src.innerText;

  // 首选剪贴板 API：能写入 text/html，粘到公众号里样式才完整
  if (navigator.clipboard && window.ClipboardItem) {
    try {
      await navigator.clipboard.write([new ClipboardItem({
        'text/html': new Blob([html], {type:'text/html'}),
        'text/plain': new Blob([plain], {type:'text/plain'})
      })]);
      toast('已复制，去公众号后台粘贴即可');
      return;
    } catch(e) {}
  }

  // 兜底：file:// 打开时剪贴板 API 不可用，走选区复制
  try {
    var range = document.createRange();
    range.selectNodeContents(src);
    var sel = window.getSelection();
    sel.removeAllRanges(); sel.addRange(range);
    var ok = document.execCommand('copy');
    sel.removeAllRanges();
    toast(ok ? '已复制，去公众号后台粘贴' : '复制失败，请手动全选复制');
  } catch(e) {
    toast('复制失败，请手动全选复制');
  }
}
</script>
</body>
</html>
"""


def _issue_html(issues: list[dict]) -> str:
    if not issues:
        return '<div class="ok">✓ 没有问题，可以直接发布</div>'
    out = []
    for it in issues:
        cls = {"P0": "p0", "P1": "p1", "P2": "p2"}[it["level"]]
        hint = f"<em>{escape(it['hint'])}</em>" if it.get("hint") else ""
        out.append(
            f'<div class="iss"><span class="lv {cls}">{it["level"]}</span>'
            f'<div class="txt">{escape(it["msg"])}{hint}</div></div>'
        )
    return "\n".join(out)


def build(out_path: Path, article_html: str, title: str, theme: dict,
          issues: list[dict], n_chars: int, n_img: int,
          meta_line: str = "") -> Path:
    stats = (
        f'<div class="stat"><b>{n_chars}</b><span>正文字数</span></div>'
        f'<div class="stat"><b>{n_img}</b><span>配图数量</span></div>'
        f'<div class="stat"><b>{len(title)}</b><span>标题字数</span></div>'
        f'<div class="stat"><b>{max(1, round(n_chars / 450))}</b><span>预计阅读(分钟)</span></div>'
    )
    html = (_T
            .replace("__TITLE_STYLE__",
                     f"font-size:22px;line-height:1.42;font-weight:700;"
                     f"color:{theme['text']};margin-bottom:12px;")
            .replace("__META_STYLE__",
                     f"font-size:13px;color:{theme['muted']};"
                     f"padding-bottom:15px;border-bottom:1px solid {theme['line']};margin-bottom:2px;")
            .replace("__TITLE__", escape(title or "未命名"))
            .replace("__THEME__", theme["name"])
            .replace("__META__", escape(meta_line))
            .replace("__NCHAR__", str(n_chars))
            .replace("__STATS__", stats)
            .replace("__ISSUES__", _issue_html(issues))
            .replace("__ARTICLE__", article_html))
    out_path.write_text(html, encoding="utf-8")
    return out_path
