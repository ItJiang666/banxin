# -*- coding: utf-8 -*-
"""微信接口封装。

只做三件事：拿 token、传图、建草稿。
刻意不实现「发表」和「群发」——个人主体没有那两个权限，
而且群发不可撤销，不该交给程序。

三个必须处理的现实问题：
1. access_token 有效期 2 小时，且是单点有效的 —— 别处刷新一次，
   你手上的立刻作废。所以必须缓存 + 提前刷新 + 失效重试一次。
2. 所有接口都校验调用方公网 IP —— 家庭宽带 IP 变了就 40164。
3. errcode=0 只代表"请求被接受"，不代表结果正确，关键步骤要回查。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import requests

API = "https://api.weixin.qq.com"
TIMEOUT = 30

# 错误码 → (含义, 怎么办)。只收常见的那几个，够用。
HINTS = {
    -1: ("微信系统繁忙", "等几秒重试，通常是微信侧抖动"),
    40001: ("access_token 无效", "删掉 .cache/token.json 重试；多见于别处刷新了同一个 token"),
    40013: ("AppID 无效", "检查 config.json 的 appid 是否复制完整"),
    40125: ("AppSecret 无效", "检查 appsecret，注意别带上空格"),
    40164: ("调用 IP 不在白名单", "去开发者平台把当前公网 IP 加进「API IP 白名单」，需管理员扫码"),
    40243: ("AppSecret 被冻结", "去公众平台后台解冻"),
    45009: ("接口调用次数超限", "等次日额度重置，或减少重复调用"),
    48001: ("接口未授权", "个人主体没有发布/群发权限，只能建草稿——这是账号资质问题，重试无用"),
    40007: ("media_id 无效", "封面素材上传失败，重跑一次 draft"),
    40009: ("图片体积超限", "压到 1MB 以内"),
    40005: ("文件格式不支持", "正文图只收 jpg / png"),
    53503: ("发布审核未通过", "内容触发了平台审核，改稿后重试"),
    53504: ("发布失败", "到公众平台后台手动点发表"),
    53505: ("发布失败", "到公众平台后台手动点发表"),
}


class WxError(Exception):
    def __init__(self, errcode: int, errmsg: str):
        self.errcode = errcode
        self.errmsg = errmsg
        hint = HINTS.get(errcode, ("未知错误", "把这条报错原文贴出来再排查"))[1]
        super().__init__(f"[{errcode}] {errmsg}\n  → {hint}")


class Wx:
    def __init__(self, appid: str, secret: str, cache_dir: Path):
        self.appid = appid
        self.secret = secret
        self.cache = Path(cache_dir) / "token.json"
        self._token: str | None = None

    # ── token ────────────────────────────────────────────────
    def _load_cache(self) -> str | None:
        if not self.cache.exists():
            return None
        try:
            data = json.loads(self.cache.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
        if data.get("appid") != self.appid:
            return None
        if data.get("expires_at", 0) - time.time() < 300:   # 留 5 分钟余量
            return None
        return data.get("access_token")

    def _save_cache(self, token: str, expires_in: int) -> None:
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        self.cache.write_text(json.dumps({
            "appid": self.appid,
            "access_token": token,
            "expires_at": time.time() + expires_in,
        }), encoding="utf-8")

    def forget_token(self) -> None:
        self._token = None
        if self.cache.exists():
            self.cache.unlink()

    @property
    def token(self) -> str:
        if self._token:
            return self._token
        cached = self._load_cache()
        if cached:
            self._token = cached
            return cached
        r = requests.get(f"{API}/cgi-bin/token", params={
            "grant_type": "client_credential",
            "appid": self.appid,
            "secret": self.secret,
        }, timeout=TIMEOUT)
        data = r.json()
        if "access_token" not in data:
            raise WxError(data.get("errcode", -99), data.get("errmsg", "取 token 失败"))
        self._token = data["access_token"]
        self._save_cache(self._token, int(data.get("expires_in", 7200)))
        return self._token

    # ── 底层请求 ─────────────────────────────────────────────
    @staticmethod
    def _json(r) -> dict:
        """微信返回的 JSON 不带 charset，requests 会按 ISO-8859-1 猜，
        中文标题就变成乱码。所以显式按 UTF-8 解码。"""
        try:
            return json.loads(r.content.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return r.json()

    def _call(self, method: str, path: str, *, params=None, json_body=None,
              files=None, retry=True) -> dict:
        p = {"access_token": self.token}
        if params:
            p.update(params)
        url = f"{API}{path}"
        r = requests.request(method, url, params=p, json=json_body,
                             files=files, timeout=TIMEOUT)
        data = self._json(r)
        code = data.get("errcode", 0)
        # token 失效：清缓存重试一次，这是唯一值得自动重试的错误
        if code in (40001, 42001) and retry:
            self.forget_token()
            return self._call(method, path, params=params, json_body=json_body,
                              files=files, retry=False)
        if code:
            raise WxError(code, data.get("errmsg", ""))
        return data

    # ── 业务接口 ─────────────────────────────────────────────
    def ping(self) -> None:
        """只验证凭证 + 白名单，不上传任何东西。"""
        _ = self.token

    def upload_content_image(self, data: bytes, filename: str) -> str:
        """正文图 → 微信图床链接。这一步不做，图会被静默过滤。"""
        mime = "image/png" if filename.endswith(".png") else "image/jpeg"
        r = self._call("POST", "/cgi-bin/media/uploadimg",
                       files={"media": (filename, data, mime)})
        return r["url"]

    def upload_cover(self, data: bytes, filename: str) -> str:
        """封面 → 永久素材 media_id（草稿的封面字段只认 media_id）。"""
        mime = "image/png" if filename.endswith(".png") else "image/jpeg"
        r = self._call("POST", "/cgi-bin/material/add_material",
                       params={"type": "image"},
                       files={"media": (filename, data, mime)})
        return r["media_id"]

    def add_draft(self, article: dict) -> str:
        """建草稿。content 必须是已换好图片链接的 HTML 字符串。"""
        body = json.dumps({"articles": [article]}, ensure_ascii=False).encode("utf-8")
        r = requests.post(f"{API}/cgi-bin/draft/add",
                          params={"access_token": self.token},
                          data=body,
                          headers={"Content-Type": "application/json; charset=utf-8"},
                          timeout=TIMEOUT)
        data = self._json(r)
        if data.get("errcode"):
            raise WxError(data["errcode"], data.get("errmsg", ""))
        return data["media_id"]

    def draft_exists(self, media_id: str) -> bool:
        """回查：确认草稿真的进了后台，而不是只收到一个成功码。"""
        try:
            self._call("POST", "/cgi-bin/draft/get", json_body={"media_id": media_id})
            return True
        except WxError:
            return False
