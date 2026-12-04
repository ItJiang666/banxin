# -*- coding: utf-8 -*-
"""FastAPI 入口。

只绑 127.0.0.1：不对外网开放，也不需要登录。
静态资源走 /static，文章图片走 /media/<slug>/...，页面只有一个 editor.html。
"""
from __future__ import annotations

import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import api
from . import config_store as cs

ROOT = cs.ROOT
WEB = ROOT / "web"

app = FastAPI(title="公众号排版编辑器", docs_url="/api/docs", redoc_url=None)
app.include_router(api.router)

(WEB / "static").mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(WEB / "static")), name="static")

templates = Jinja2Templates(directory=str(WEB / "templates"))
BOOT = str(int(time.time()))


@app.on_event("startup")
def _startup():
    cs.ensure_files()


@app.get("/")
def index(request: Request):
    return templates.TemplateResponse(
        request=request, name="editor.html", context={"v": BOOT}
    )


@app.get("/media/_placeholder/{name}")
def placeholder(name: str):
    p = (ROOT / ".cache" / "placeholder" / name).resolve()
    root = (ROOT / ".cache" / "placeholder").resolve()
    try:
        p.relative_to(root)
    except ValueError:
        raise HTTPException(403, "forbidden")
    if not p.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(p)


@app.get("/media/{slug}/{rest:path}")
def media(slug: str, rest: str):
    """文章目录下的图片。挡掉 ../ 穿越，只允许读 articles/<slug>/ 之内的文件。"""
    base = (cs.ARTICLES_DIR / slug).resolve()
    if not base.is_dir():
        raise HTTPException(404, "not found")
    target = (base / rest).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        raise HTTPException(403, "forbidden")
    if not target.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(target)


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


@app.exception_handler(500)
def _500(request: Request, exc: Exception):
    return JSONResponse({"detail": f"服务内部错误：{exc}"}, status_code=500)
