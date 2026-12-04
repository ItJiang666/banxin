# -*- coding: utf-8 -*-
"""大模型调用：统一走 OpenAI 兼容协议。

DeepSeek / 通义 / 智谱 / 豆包 / 本地 Ollama 全部提供 /v1/chat/completions，
只有 base_url、model、api_key 三个字段不同，所以一套代码够用。
换服务商只改配置，不改代码。
"""
from __future__ import annotations

import json
import re

import httpx

from . import config_store as cs

TIMEOUT = httpx.Timeout(connect=15.0, read=180.0, write=30.0, pool=15.0)


class LLMError(Exception):
    pass


def _cfg() -> dict:
    raw = cs.llm_raw()
    base = (raw.get("base_url") or "").strip().rstrip("/")
    model = (raw.get("model") or "").strip()
    if not base or not model:
        raise LLMError("还没配置模型。打开右上角「设置 → 模型」，填 base_url 和 model。")
    return {
        "base_url": base,
        "model": model,
        "api_key": (raw.get("api_key") or "").strip(),
        "temperature": float(raw.get("temperature") or 0.7),
        # 推理型模型（qwen3.x、deepseek-r1 等）默认会先输出一大段思维链，
        # token 预算被吃掉后 content 就是空的。打开这个开关让它直接给答案。
        "no_think": bool(raw.get("no_think")),
    }


def _headers(cfg: dict) -> dict:
    h = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        h["Authorization"] = f"Bearer {cfg['api_key']}"
    return h


def _payload(cfg: dict, messages: list[dict], *, stream: bool = False,
             temperature: float | None = None, max_tokens: int = 4096) -> dict:
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "stream": stream,
        "temperature": cfg["temperature"] if temperature is None else temperature,
        "max_tokens": max_tokens,
    }
    # Ollama 的 OpenAI 兼容层认 reasoning_effort:"none"（实测有效），
    # 不认 "think":false，所以统一用前者。
    if cfg.get("no_think"):
        payload["reasoning_effort"] = "none"
    return payload


def _explain(status: int, text: str) -> str:
    snippet = (text or "").strip()[:300]
    if status == 401:
        return "API Key 无效或没有权限（401）。检查设置里的 key。"
    if status == 404:
        return f"接口地址不对（404）。base_url 通常要以 /v1 结尾。返回：{snippet}"
    if status == 429:
        return "请求太频繁或额度用尽（429）。稍后再试或换模型。"
    if status >= 500:
        return f"模型服务端错误（{status}）。稍后重试。返回：{snippet}"
    return f"请求失败（{status}）：{snippet}"


async def chat(messages: list[dict], *, temperature: float | None = None,
               max_tokens: int = 4096) -> str:
    """一次性返回完整回复。"""
    cfg = _cfg()
    url = f"{cfg['base_url']}/chat/completions"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.post(url, headers=_headers(cfg),
                                  json=_payload(cfg, messages, temperature=temperature,
                                                max_tokens=max_tokens))
    except httpx.ConnectError as e:
        raise LLMError(f"连不上 {cfg['base_url']}。本地模型请确认 Ollama 已启动。（{e}）")
    except httpx.ReadTimeout:
        raise LLMError("模型响应超时。可以把期望字数调小，或换更快的模型。")

    if r.status_code != 200:
        raise LLMError(_explain(r.status_code, r.text))
    data = r.json()
    try:
        msg = data["choices"][0]["message"]
    except (KeyError, IndexError):
        raise LLMError(f"返回结构异常：{json.dumps(data, ensure_ascii=False)[:300]}")
    content = (msg.get("content") or "").strip()
    if not content and (msg.get("reasoning") or msg.get("reasoning_content")):
        # 只出思维链、没出正文：token 预算被推理过程吃光了
        raise LLMError(
            "这个模型只输出了思维链，正文是空的（token 预算被推理吃掉）。\n"
            "两条路：设置 →「关闭思考」打开；或换一个非推理模型（如 qwen-plus、deepseek-chat）。")
    return msg.get("content") or ""


async def stream_chat(messages: list[dict], *, temperature: float | None = None,
                      max_tokens: int = 8192):
    """流式输出，逐段 yield 文本增量（SSE 的 delta.content）。"""
    cfg = _cfg()
    url = f"{cfg['base_url']}/chat/completions"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            async with client.stream("POST", url, headers=_headers(cfg),
                                     json=_payload(cfg, messages, stream=True,
                                                   temperature=temperature,
                                                   max_tokens=max_tokens)) as r:
                if r.status_code != 200:
                    body = (await r.aread()).decode("utf-8", "ignore")
                    raise LLMError(_explain(r.status_code, body))
                async for line in r.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        return
                    try:
                        obj = json.loads(chunk)
                    except json.JSONDecodeError:
                        continue
                    choices = obj.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    piece = delta.get("content")
                    if piece:
                        yield piece
    except httpx.ConnectError as e:
        raise LLMError(f"连不上 {cfg['base_url']}。本地模型请确认 Ollama 已启动。（{e}）")


def extract_json(text: str):
    """从模型输出里抠出 JSON。模型很爱包 ```json 围栏和前后废话。"""
    if not text:
        raise LLMError("模型返回空内容")
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    candidate = fenced.group(1) if fenced else text
    candidate = candidate.strip()
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        pass
    # 退一步：找第一个 { 或 [ 到最后一个 } 或 ]
    for opener, closer in (("[", "]"), ("{", "}")):
        start = candidate.find(opener)
        end = candidate.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(candidate[start:end + 1])
            except json.JSONDecodeError:
                continue
    raise LLMError(f"模型没有返回合法 JSON。原文片段：{text[:200]}")


async def test() -> dict:
    """设置页的「测试」按钮：发一句最短的话，验证连通与鉴权。"""
    cfg = _cfg()
    # 推理型模型给 16 个 token 不够，留 200 保底，否则测试按钮会显示空回复
    extra = 200 if cfg.get("no_think") else 16
    reply = await chat([{"role": "user", "content": "只回复两个字：正常"}], max_tokens=extra)
    return {"ok": True, "model": cfg["model"], "reply": reply.strip()[:40]}
