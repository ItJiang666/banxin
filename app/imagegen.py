# -*- coding: utf-8 -*-
"""文生图：走 OpenAI 兼容的 /images/generations。

能直接用的服务商：OpenAI（gpt-image-1 / dall-e-3）、智谱（cogview-3）、
豆包（doubao-seedream）。它们都提供同形状的端点，只是 model 名不同。

Ollama 没有文生图，所以本地模型下这个功能会明确报错而不是静默失败。
"""
from __future__ import annotations

import base64

import httpx

from . import config_store as cs

TIMEOUT = httpx.Timeout(connect=15.0, read=180.0, write=60.0, pool=15.0)


class ImageError(Exception):
    pass


def _cfg() -> dict:
    raw = cs.llm_raw()
    # 生图可以和对话用不同服务商（DeepSeek 没有生图接口）
    base = (raw.get("image_base_url") or raw.get("base_url") or "").strip().rstrip("/")
    model = (raw.get("image_model") or "").strip()
    if not base:
        raise ImageError("还没配生图服务。打开「设置 → 大模型」，填「生图 base_url」。")
    if not model:
        raise ImageError(
            "还没指定文生图模型。打开「设置 → 大模型」，填「生图模型」，"
            "例如 cogview-3-flash、doubao-seedream-3-0-t2i、gpt-image-1。"
            "注意 DeepSeek 只有对话模型，生图要另配一家。")
    return {
        "base_url": base,
        "model": model,
        # 生图可能和对话不是同一家，Key 也分开
        "api_key": (raw.get("image_api_key") or raw.get("api_key") or "").strip(),
    }


def _headers(cfg: dict) -> dict:
    h = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        h["Authorization"] = f"Bearer {cfg['api_key']}"
    return h


async def generate(prompt: str, size: str = "1024x1024") -> bytes:
    """按描述生成一张图，返回 PNG/JPEG 字节。"""
    if not prompt.strip():
        raise ImageError("先写一句画面描述")
    cfg = _cfg()
    url = f"{cfg['base_url']}/images/generations"
    payload = {"model": cfg["model"], "prompt": prompt.strip(), "n": 1, "size": size}

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        try:
            r = await client.post(url, headers=_headers(cfg), json=payload)
            # 各家的 size 白名单不一样（智谱只认 1024x1024 / 768x1344 等），
            # 400 时退回最通用的方图再试一次，比直接报错让用户猜要好。
            if r.status_code == 400:
                retry = dict(payload, size="1024x1024")
                retry.pop("response_format", None)
                if retry != payload:
                    r = await client.post(url, headers=_headers(cfg), json=retry)
        except httpx.ConnectError as e:
            raise ImageError(f"连不上 {cfg['base_url']}（{e}）")
        except httpx.ReadTimeout:
            raise ImageError("生图超时。图较大的话可以换成 1024x1024 再试。")

        if r.status_code != 200:
            detail = r.text[:300]
            if r.status_code == 401:
                raise ImageError("API Key 无效（401）。它需要同时具备生图权限。")
            if r.status_code == 404:
                raise ImageError(
                    f"这个服务没有 /images/generations 接口（404）。"
                    f"说明它只支持对话模型，换个服务商或换成支持文生图的模型。返回：{detail}")
            raise ImageError(f"生图失败（{r.status_code}）：{detail}")

        data = r.json().get("data") or []
        if not data:
            raise ImageError(f"返回里没有图片：{str(r.json())[:200]}")

        item = data[0]
        if item.get("b64_json"):
            return base64.b64decode(item["b64_json"])
        if item.get("url"):
            try:
                img = await client.get(item["url"])
            except httpx.HTTPError as e:
                raise ImageError(f"图片下载失败：{e}")
            if img.status_code != 200:
                raise ImageError(f"图片下载失败（{img.status_code}）")
            return img.content
        raise ImageError("返回结构里既没有 b64_json 也没有 url")


async def test() -> dict:
    cfg = _cfg()
    return {"ok": True, "model": cfg["model"]}
