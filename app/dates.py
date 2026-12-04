# -*- coding: utf-8 -*-
"""日期：只有一个口径 —— 本机本地日期，格式 YYYY.MM.DD。

为什么要有这个文件：
前端曾经用 new Date().toISOString() 取"今天"，它返回的是 **UTC** 日期。
北京时间凌晨 0–8 点，UTC 还是前一天，于是封面和预览显示的是"昨天"。

所以定两条规矩：
  1. 日期一律由后端在这里算好再下发给前端，前端不自己算；
  2. 预览正文和封面用同一个 resolve()，两处永远是同一天。
"""
from __future__ import annotations

import datetime

_DOT = "%Y.%m.%d"


def _local_now() -> datetime.datetime:
    """带本机时区的当前时间。astimezone() 不带参数就是系统本地时区。"""
    return datetime.datetime.now().astimezone()


def today_dot() -> str:
    """今天的本地日期，YYYY.MM.DD。"""
    return _local_now().strftime(_DOT)


def tz_label() -> str:
    """时区标签，只用于诊断显示，例如 UTC+0800。"""
    return "UTC" + _local_now().strftime("%z")


def normalize(value) -> str | None:
    """把头信息里的 date 统一成 YYYY.MM.DD；认不出来返回 None。

    支持 2026.12.04 / 2026-12-04 / 2026/12/04 / 2026年12月4日，
    也支持后面带时间（只取日期部分）。invalid => None。
    """
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.strftime(_DOT)
    s = str(value or "").strip().strip("\"'").strip()
    if not s:
        return None
    s = (s.replace("年", ".").replace("月", ".").replace("日", "")
         .replace("-", ".").replace("/", "."))
    s = s.split("T")[0].split()[0]
    parts = s.split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    try:
        return datetime.date(int(parts[0]), int(parts[1]), int(parts[2])).strftime(_DOT)
    except ValueError:
        return None


def resolve(meta: dict) -> tuple[str, str]:
    """文章该显示哪一天的日期。返回 (日期, 来源)。

    头信息里有合法的 date 就用它（来源 front-matter），否则用今天（来源 today）。
    """
    fixed = normalize((meta or {}).get("date"))
    if fixed:
        return fixed, "front-matter"
    return today_dot(), "today"
