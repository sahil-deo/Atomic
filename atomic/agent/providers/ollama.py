"""Ollama: local models, including the reference 4B."""
from __future__ import annotations

import json

import httpx

from .base import Provider, ProviderError


class OllamaProvider(Provider):
    local = True

    @property
    def base(self) -> str:
        return self.cfg.get("endpoint", "http://127.0.0.1:11434").rstrip("/")

    def _options(self, extra: dict | None) -> dict:
        p = self.profile
        opts = {"temperature": p["temperature"], "top_p": p["top_p"], "top_k": p["top_k"],
                "repeat_penalty": p["repeat_penalty"], "num_ctx": p["context"], "num_predict": p["reply_tokens"]}
        return {**opts, **(extra or {})}

    @staticmethod
    def _messages(messages: list[dict]) -> list[dict]:
        out = []
        for m in messages:
            if m["role"] == "assistant" and m.get("tool_calls"):
                out.append({"role": "assistant", "content": m.get("content", ""),
                            "tool_calls": [{"function": {"name": c["name"], "arguments": c["arguments"]}} for c in m["tool_calls"]]})
            elif m["role"] == "tool":
                out.append({"role": "tool", "content": m["content"], "tool_name": m["name"]})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        return out

    async def stream(self, messages, tools=None, options=None):
        body = {"model": self.cfg["model"], "messages": self._messages(messages), "stream": True, "keep_alive": "30m",
                "options": self._options(options)}
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        try:
            async with self.http.stream("POST", f"{self.base}/api/chat", json=body) as r:
                if r.status_code != 200:
                    detail = (await r.aread()).decode(errors="replace")[:300]
                    if r.status_code == 404:
                        raise ProviderError(f"The model {body['model']} is not installed. Run: ollama pull {body['model']}")
                    raise ProviderError(f"Ollama returned {r.status_code}: {detail}")
                async for line in r.aiter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    if data.get("error"):
                        raise ProviderError(f"Ollama: {data['error']}")
                    msg = data.get("message") or {}
                    chunk: dict = {}
                    if msg.get("content"):
                        chunk["content"] = msg["content"]
                    if msg.get("tool_calls"):
                        chunk["tool_calls"] = [{"name": c["function"]["name"], "arguments": c["function"].get("arguments") or {}}
                                               for c in msg["tool_calls"]]
                    if data.get("done"):
                        u = {"prompt": data.get("prompt_eval_count", 0), "completion": data.get("eval_count", 0)}
                        if data.get("eval_duration"):
                            u["eval_ms"] = round(data["eval_duration"] / 1_000_000, 2)
                        chunk["usage"] = u
                        chunk["truncated"] = data.get("done_reason") == "length"
                    if chunk:
                        yield chunk
        except httpx.ConnectError:
            raise ProviderError(f"Cannot reach Ollama at {self.base}. Start it with `ollama serve` or open the Ollama app.")

    async def health(self) -> dict:
        try:
            r = await self.http.get(f"{self.base}/api/tags", timeout=3)
            names = [m["name"] for m in r.json().get("models", [])]
            want = self.cfg["model"]
            ok = want in names or f"{want}:latest" in names
            return {"ok": ok, "error": None if ok else f"The model {want} is not installed. Run: ollama pull {want}"}
        except Exception:
            return {"ok": False, "error": f"Cannot reach Ollama at {self.base}."}
