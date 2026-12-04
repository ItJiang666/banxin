# -*- coding: utf-8 -*-
"""公网 IP 自检。

微信校验调用方的**公网 IPv4 出口地址**，不在白名单一律 40164。
本机跑最大的摩擦就在这儿：家庭宽带 IP 会变，一变链路就断。

这个模块只能"告诉你 IP 是多少、通不通"，改白名单必须人去后台点
（要管理员扫码），没法自动化。
"""
from __future__ import annotations

import re
from pathlib import Path

import requests

# 多个源依次试。icanhazip / ipify 在国内网络下经常超时，
# 所以优先用国内可达的这几个。
SOURCES = [
    "https://myip.ipip.net",
    "https://ifconfig.me/ip",
    "https://ipinfo.io/ip",
    "http://ip-api.com/json/?fields=query",
    "https://ddns.oray.com/checkip",
]

_IP_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")


def public_ip(timeout: int = 8) -> str | None:
    """取当前公网 IPv4。多个源依次试，全失败返回 None。"""
    for url in SOURCES:
        try:
            r = requests.get(url, timeout=timeout)
            if r.ok:
                text = r.text.strip()
                m = _IP_RE.search(text)
                if m:
                    return m.group(1)
        except requests.RequestException:
            continue
    return None


def diagnose(appid: str, secret: str, cache_dir: Path) -> dict:
    """跑一次最小请求，判断凭证与白名单是否都通。

    access_token 接口本身不消耗业务额度，适合当健康检查。
    """
    from gzh.wxapi import Wx, WxError

    ip = public_ip()
    result = {"ip": ip, "ok": False, "code": 0, "msg": "", "hint": ""}

    if not appid or not secret:
        result.update(msg="config.json 里没填 appid / appsecret", hint="先填凭证")
        return result

    wx = Wx(appid, secret, cache_dir)
    try:
        wx.ping()
        result.update(ok=True, msg="凭证有效，白名单通过")
        return result
    except WxError as e:
        result.update(code=e.errcode, msg=e.errmsg)
        if e.errcode == 40164:
            # 微信的报错里自带被拒的 IP，直接抠出来，省得用户猜
            m = _IP_RE.search(e.errmsg or "")
            bad = m.group(1) if m else ip
            result["hint"] = f"去开发者平台把 {bad} 加进「API IP 白名单」（需管理员扫码）"
        else:
            result["hint"] = str(e).split("\n")[-1].strip(" →")
        return result
    except requests.RequestException as e:
        result.update(msg=f"网络请求失败：{e}", hint="检查网络或代理")
        return result
