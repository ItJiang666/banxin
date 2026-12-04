# -*- coding: utf-8 -*-
"""字体查找的唯一入口。

之前 `cover.py` / `assets.py` / `run.py` 三处各写了一遍
`C:\\Windows\\Fonts\\msyh.ttc`，改一处漏两处是早晚的事。全部收敛到这里。

查找优先级：
  1. 项目内 assets/fonts/  —— 用户想换字体或想多机完全一致时，丢文件进来即可
  2. 系统字体目录（Windows / macOS / Linux 各一套候选）
  3. Pillow 默认字体 —— 并告警，这是中文会变方块的信号

目前目标平台只考虑 Windows，但候选链写全了，将来加平台只改本文件。
"""
from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

ROOT = Path(__file__).resolve().parent.parent
PROJECT_FONT_DIR = ROOT / "assets" / "fonts"

# 按优先级排列，先命中先用
BOLD_CANDIDATES = ["msyhbd.ttc", "msyh.ttc", "simhei.ttf", "simsun.ttc",
                   "SourceHanSansSC-Bold.otf", "NotoSansCJK-Bold.ttc"]
REG_CANDIDATES = ["msyh.ttc", "simhei.ttf", "simsun.ttc",
                  "SourceHanSansSC-Regular.otf", "NotoSansCJK-Regular.ttc"]


def _system_font_dirs() -> list[Path]:
    """各平台的字体目录。现在只会命中 Windows 那一行。"""
    dirs: list[Path] = []
    if sys.platform == "win32":
        win = os.environ.get("WINDIR", r"C:\Windows")
        dirs.append(Path(win) / "Fonts")
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    elif sys.platform == "darwin":
        dirs += [Path("/System/Library/Fonts"), Path("/Library/Fonts")]
    else:
        dirs += [Path("/usr/share/fonts"), Path("/usr/local/share/fonts")]
    return [d for d in dirs if d.is_dir()]


def _search(candidates: list[str]) -> Path | None:
    roots = [PROJECT_FONT_DIR] + _system_font_dirs()
    for name in candidates:
        for root in roots:
            p = root / name
            if p.is_file():
                return p
    # 项目目录里可能有任意命名的字体，宽松匹配一次
    if PROJECT_FONT_DIR.is_dir():
        for p in sorted(PROJECT_FONT_DIR.glob("*.[ot]tf")):
            return p
    return None


@lru_cache(maxsize=8)
def path_for(bold: bool) -> str | None:
    found = _search(BOLD_CANDIDATES if bold else REG_CANDIDATES)
    return str(found) if found else None


@lru_cache(maxsize=64)
def get(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """取字体对象。找不到时退回 Pillow 默认字体，不抛异常。"""
    p = path_for(bold)
    if p:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default()


def status() -> dict:
    """给 /api/health 和 CLI doctor 用。"""
    bold, reg = path_for(True), path_for(False)
    return {
        "ok": bool(reg),
        "regular": Path(reg).name if reg else None,
        "bold": Path(bold).name if bold else None,
        "from_project": bool(reg and Path(reg).parent == PROJECT_FONT_DIR),
    }
