"""Providers over HTTP APIs: any OpenAI-compatible server, Anthropic and Google Gemini.

Each converts the neutral message shape (see agent/loop.py) to its API and streams back the same chunk shape.
"""
from __future__ import annotations

import json
import re

import httpx

from .base import Provider, ProviderError


async def _sse(resp: httpx.Response):
    """Yield (event, data) from a server-sent event stream."""
    event, data = None, []
    async for line in resp.aiter_lines():
        if line == "":
            if data:
                yield event, "\n".join(data)
            event, data = None, []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    if data:
        yield event, "\n".join(data)


async def _check(r: httpx.Response, who: str) -> None:
    if r.status_code == 200:
        return
    body = (await r.aread()).decode(errors="replace")
    try:
        msg = json.loads(body)
        msg = (msg.get("error") or {}).get("message") if isinstance(msg.get("error"), dict) else msg.get("error") or msg.get("message") or body
    except Exception:
        msg = body
    if r.status_code in (401, 403):
        raise ProviderError(f"{who} refused the API key ({r.status_code}). Check it in settings.")
    if r.status_code == 429:
        raise ProviderError(f"{who} says too many requests or no credit left: {str(msg)[:200]}")
    raise ProviderError(f"{who} returned {r.status_code}: {str(msg)[:300]}")


def _args(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        v = json.loads(raw or "{}")
        return v if isinstance(v, dict) else {"value": v}
    except json.JSONDecodeError:
        return {"_raw": raw}


async def _get_json(http: httpx.AsyncClient, url: str, headers: dict, who: str) -> dict:
    try:
        r = await http.get(url, headers=headers, timeout=10)
    except httpx.HTTPError:
        raise ProviderError(f"Cannot reach {who}.")
    await _check(r, who)
    try:
        return r.json()
    except ValueError:
        raise ProviderError(f"{who} did not answer with a model list.")


# Listed by model servers, but not for chat.
_NOT_CHAT = re.compile(r"whisper|tts|embed|dall-e|moderation|guard|transcribe|realtime|orpheus|image", re.I)


class OpenAIProvider(Provider):
    """Any API with a base URL and key: OpenAI, Groq, OpenRouter, LM Studio, llama.cpp server, vLLM and others."""

    @property
    def base(self) -> str:
        return (self.cfg.get("endpoint") or "https://api.openai.com/v1").rstrip("/").removesuffix("/chat/completions")

    @property
    def local(self) -> bool:
        return any(h in self.base for h in ("localhost", "127.0.0.1", "[::1]"))

    async def list_models(self) -> list[str]:
        headers = {"Authorization": f"Bearer {self.secret}"} if self.secret else {}
        headers.update(self.cfg.get("headers") or {})
        data = await _get_json(self.http, f"{self.base}/models", headers, "The model server")
        ids = (str(m.get("id", "")).removeprefix("models/") for m in data.get("data") or [])
        return sorted(i for i in ids if i and not _NOT_CHAT.search(i))

    @staticmethod
    def _messages(messages: list[dict]) -> list[dict]:
        out = []
        for m in messages:
            if m["role"] == "assistant" and m.get("tool_calls"):
                out.append({"role": "assistant", "content": m.get("content") or None,
                            "tool_calls": [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                                           for c in m["tool_calls"]]})
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        return out

    async def stream(self, messages, tools=None, options=None):
        p = self.profile
        body = {"model": self.cfg["model"], "messages": self._messages(messages), "stream": True,
                "temperature": (options or {}).get("temperature", p["temperature"]), "top_p": p["top_p"], "max_tokens": p["reply_tokens"]}
        if options and options.get("repeat_penalty", 1) > 1.1:
            body["frequency_penalty"] = 0.6
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        headers = {"Authorization": f"Bearer {self.secret}"} if self.secret else {}
        headers.update(self.cfg.get("headers") or {})
        calls: dict[int, dict] = {}
        try:
            async with self.http.stream("POST", f"{self.base}/chat/completions", json=body, headers=headers) as r:
                await _check(r, "The model server")
                async for _, data in _sse(r):
                    if data == "[DONE]":
                        break
                    d = json.loads(data)
                    if d.get("error"):
                        raise ProviderError(f"The model server: {d['error'].get('message', d['error'])}")
                    for ch in d.get("choices") or []:
                        delta = ch.get("delta") or {}
                        if delta.get("content"):
                            yield {"content": delta["content"]}
                        for tc in delta.get("tool_calls") or []:
                            c = calls.setdefault(tc.get("index", 0), {"name": "", "args": ""})
                            fn = tc.get("function") or {}
                            c["name"] += fn.get("name") or ""
                            c["args"] += fn.get("arguments") or ""
                        if ch.get("finish_reason"):
                            if calls:
                                yield {"tool_calls": [{"name": c["name"], "arguments": _args(c["args"])} for _, c in sorted(calls.items())]}
                                calls = {}
                            yield {"usage": d.get("usage") or {}, "truncated": ch["finish_reason"] == "length"}
            if calls:
                yield {"tool_calls": [{"name": c["name"], "arguments": _args(c["args"])} for _, c in sorted(calls.items())]}
        except httpx.ConnectError:
            raise ProviderError(f"Cannot reach the model server at {self.base}.")

    async def health(self) -> dict:
        try:
            headers = {"Authorization": f"Bearer {self.secret}"} if self.secret else {}
            r = await self.http.get(f"{self.base}/models", headers=headers, timeout=6)
            if r.status_code in (401, 403):
                return {"ok": False, "error": "The API key was refused."}
            if r.status_code >= 400:
                return {"ok": False, "error": f"The server answered {r.status_code}."}
            try:
                ids = {str(m["id"]).removeprefix("models/") for m in r.json()["data"]}
            except Exception:   # a server that does not list its models in the usual shape
                return {"ok": True, "error": None}
            want = self.cfg["model"].removeprefix("models/")
            if ids and want not in ids and f"{want}:latest" not in ids:
                return {"ok": False, "error": f"The server has no model called {want}."}
            return {"ok": True, "error": None}
        except Exception:
            return {"ok": False, "error": f"Cannot reach {self.base}."}


class AnthropicProvider(Provider):
    URL = "https://api.anthropic.com/v1/messages"

    async def list_models(self) -> list[str]:
        url = (self.cfg.get("endpoint") or self.URL).removesuffix("/messages") + "/models?limit=1000"
        data = await _get_json(self.http, url, {"x-api-key": self.secret or "", "anthropic-version": "2023-06-01"}, "Anthropic")
        return [m["id"] for m in data.get("data") or []]

    @staticmethod
    def _convert(messages: list[dict]) -> tuple[str, list[dict]]:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        out: list[dict] = []
        for m in messages:
            if m["role"] == "system":
                continue
            if m["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"] or "(empty)"}
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) and out[-1]["content"][0].get("type") == "tool_result":
                    out[-1]["content"].append(block)
                else:
                    out.append({"role": "user", "content": [block]})
            elif m["role"] == "assistant":
                blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
                blocks += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["arguments"]} for c in m.get("tool_calls") or []]
                out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "(no reply)"}]})
            else:
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], str):
                    out[-1]["content"] += "\n\n" + m["content"]
                else:
                    out.append({"role": "user", "content": m["content"]})
        return system, out

    async def stream(self, messages, tools=None, options=None):
        p = self.profile
        system, msgs = self._convert(messages)
        body = {"model": self.cfg["model"], "max_tokens": p["reply_tokens"], "messages": msgs, "stream": True,
                "temperature": (options or {}).get("temperature", p["temperature"])}
        if system:
            body["system"] = system
        if tools:
            body["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
        headers = {"x-api-key": self.secret or "", "anthropic-version": "2023-06-01"}
        blocks: dict[int, dict] = {}
        try:
            async with self.http.stream("POST", self.cfg.get("endpoint") or self.URL, json=body, headers=headers) as r:
                await _check(r, "Anthropic")
                async for ev, data in _sse(r):
                    d = json.loads(data)
                    t = d.get("type") or ev
                    if t == "content_block_start" and d["content_block"]["type"] == "tool_use":
                        blocks[d["index"]] = {"name": d["content_block"]["name"], "args": ""}
                    elif t == "content_block_delta":
                        delta = d["delta"]
                        if delta.get("type") == "text_delta":
                            yield {"content": delta["text"]}
                        elif delta.get("type") == "input_json_delta" and d["index"] in blocks:
                            blocks[d["index"]]["args"] += delta.get("partial_json", "")
                    elif t == "message_delta":
                        if blocks:
                            yield {"tool_calls": [{"name": b["name"], "arguments": _args(b["args"])} for _, b in sorted(blocks.items())]}
                            blocks = {}
                        yield {"usage": d.get("usage") or {}, "truncated": (d.get("delta") or {}).get("stop_reason") == "max_tokens"}
                    elif t == "error":
                        raise ProviderError(f"Anthropic: {(d.get('error') or {}).get('message', d)}")
        except httpx.ConnectError:
            raise ProviderError("Cannot reach Anthropic.")

    async def health(self) -> dict:
        return {"ok": bool(self.secret), "error": None if self.secret else "No API key saved."}


_GEMINI_KEYS = {"type", "description", "enum", "properties", "required", "items", "nullable", "format", "anyOf"}


def _gemini_schema(s, defs: dict | None = None, depth: int = 0):
    """Gemini takes a subset of JSON Schema and refuses the whole request over anything else."""
    if not isinstance(s, dict):
        return s
    defs = {**(defs or {}), **s.get("$defs", {}), **s.get("definitions", {})}
    if "$ref" in s:
        target = defs.get(s["$ref"].rsplit("/", 1)[-1]) if depth < 4 else None
        s = {**(target or {"type": "string"}), **{k: v for k, v in s.items() if k != "$ref"}}
        depth += 1
    out = {k: v for k, v in s.items() if k in _GEMINI_KEYS}
    if isinstance(out.get("type"), list):
        kinds = [t for t in out["type"] if t != "null"]
        out["nullable"] = len(kinds) < len(out["type"]) or out.get("nullable", False)
        out["type"] = kinds[0] if kinds else "string"
    if "anyOf" in out:
        options = [o for o in out["anyOf"] if o.get("type") != "null"]
        if len(options) < len(out["anyOf"]):
            out["nullable"] = True
        out.pop("anyOf")
        if len(options) == 1:
            out = {**_gemini_schema(options[0], defs, depth), **out}
        elif options:
            return {**{k: out[k] for k in ("description", "nullable") if k in out},
                    "anyOf": [_gemini_schema(o, defs, depth) for o in options]}
    if "enum" in out and not all(isinstance(v, str) for v in out["enum"]):
        out.pop("enum")
    if out.get("format") not in (None, "enum", "date-time", "int32", "int64", "float", "double"):
        out.pop("format")
    if isinstance(out.get("items"), dict):
        out["items"] = _gemini_schema(out["items"], defs, depth)
    if "properties" in out:
        out["properties"] = {k: _gemini_schema(v, defs, depth) for k, v in out["properties"].items()}
        if not out["properties"]:
            out.pop("properties")
    if out.get("type") == "object" and "properties" not in out:
        out.pop("required", None)
    return out


# Gemini 3 and later refuse a replayed tool call with no signature. This value is Google's documented
# stand-in for calls that never had one, such as history written by another model.
_NO_SIGNATURE = "skip_thought_signature_validator"
_NEEDS_SIGNATURE = re.compile(r"gemini-(?:[3-9]|\d\d)|latest")


class GeminiProvider(Provider):
    BASE = "https://generativelanguage.googleapis.com/v1beta"

    @property
    def model(self) -> str:
        return self.cfg["model"].strip().removeprefix("models/")

    @property
    def base(self) -> str:
        return (self.cfg.get("endpoint") or self.BASE).rstrip("/")

    async def list_models(self) -> list[str]:
        data = await _get_json(self.http, f"{self.base}/models?pageSize=1000", {"x-goog-api-key": self.secret or ""}, "Gemini")
        ids = (m["name"].removeprefix("models/") for m in data.get("models") or []
               if "generateContent" in m.get("supportedGenerationMethods", []))
        return sorted(i for i in ids if not _NOT_CHAT.search(i))

    def _convert(self, messages: list[dict]) -> tuple[str, list[dict]]:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        out: list[dict] = []
        for m in messages:
            if m["role"] == "system":
                continue
            if m["role"] == "tool":
                part = {"functionResponse": {"name": m["name"], "response": {"content": m["content"]}}}
                if out and out[-1]["role"] == "user" and "functionResponse" in out[-1]["parts"][0]:
                    out[-1]["parts"].append(part)
                else:
                    out.append({"role": "user", "parts": [part]})
            elif m["role"] == "assistant":
                parts = [{"text": m["content"]}] if m.get("content") else []
                for i, c in enumerate(m.get("tool_calls") or []):
                    part = {"functionCall": {"name": c["name"], "args": c["arguments"]}}
                    sig = (c.get("extra") or {}).get("thoughtSignature")
                    if not sig and i == 0 and _NEEDS_SIGNATURE.search(self.model):
                        sig = _NO_SIGNATURE
                    if sig:
                        part["thoughtSignature"] = sig
                    parts.append(part)
                out.append({"role": "model", "parts": parts or [{"text": "(no reply)"}]})
            else:
                out.append({"role": "user", "parts": [{"text": m["content"]}]})
        return system, out

    async def stream(self, messages, tools=None, options=None):
        p = self.profile
        system, contents = self._convert(messages)
        body = {"contents": contents, "generationConfig": {"temperature": (options or {}).get("temperature", p["temperature"]),
                                                           "topP": p["top_p"], "maxOutputTokens": p["reply_tokens"]}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = [{"functionDeclarations": [{"name": t["name"], "description": t["description"],
                                                        **({"parameters": _gemini_schema(t["parameters"])} if t["parameters"].get("properties") else {})}
                                                       for t in tools]}]
        url = f"{self.base}/models/{self.model}:streamGenerateContent?alt=sse"
        try:
            async with self.http.stream("POST", url, json=body, headers={"x-goog-api-key": self.secret or ""}) as r:
                await _check(r, "Gemini")
                async for _, data in _sse(r):
                    d = json.loads(data)
                    for cand in d.get("candidates") or []:
                        calls = []
                        for part in (cand.get("content") or {}).get("parts") or []:
                            if part.get("text") and not part.get("thought"):
                                yield {"content": part["text"]}
                            if part.get("functionCall"):
                                call = {"name": part["functionCall"]["name"], "arguments": part["functionCall"].get("args") or {}}
                                if part.get("thoughtSignature"):
                                    call["extra"] = {"thoughtSignature": part["thoughtSignature"]}
                                calls.append(call)
                        if calls:
                            yield {"tool_calls": calls}
                        if cand.get("finishReason"):
                            yield {"usage": d.get("usageMetadata") or {}, "truncated": cand["finishReason"] == "MAX_TOKENS"}
        except httpx.ConnectError:
            raise ProviderError("Cannot reach Gemini.")

    async def health(self) -> dict:
        if not self.secret:
            return {"ok": False, "error": "No API key saved."}
        try:
            r = await self.http.get(f"{self.base}/models/{self.model}", headers={"x-goog-api-key": self.secret}, timeout=6)
        except Exception:
            return {"ok": False, "error": "Cannot reach Gemini."}
        if r.status_code == 200:
            return {"ok": True, "error": None}
        if r.status_code == 404:
            return {"ok": False, "error": f"Gemini has no model called {self.model}."}
        if r.status_code in (400, 401, 403):
            return {"ok": False, "error": "The API key was refused."}
        return {"ok": False, "error": f"Gemini answered {r.status_code}."}
