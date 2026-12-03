"""The one interface the agent loop talks to, and model profiles."""
from __future__ import annotations

from typing import AsyncIterator

import httpx

# How much room each class of model gets. The 4B ("small") profile is the tightest.
PROFILES: dict[str, dict] = {
    "small": {"context": 16384, "max_tools": 8, "reply_tokens": 1024, "temperature": 0.3, "top_p": 0.8,
              "top_k": 20, "repeat_penalty": 1.05, "desc_chars": 90},
    "medium": {"context": 32768, "max_tools": 16, "reply_tokens": 2048, "temperature": 0.4, "top_p": 0.9,
               "top_k": 40, "repeat_penalty": 1.05, "desc_chars": 200},
    "large": {"context": 128000, "max_tools": 40, "reply_tokens": 4096, "temperature": 0.5, "top_p": 0.95,
              "top_k": 40, "repeat_penalty": 1.0, "desc_chars": 400},
}


class ProviderError(Exception):
    """A model could not be reached or answered with an error. The message is shown to the owner."""


def profile_for(cfg: dict) -> dict:
    base = dict(PROFILES.get(cfg.get("profile", "small"), PROFILES["small"]))
    base.update({k: v for k, v in (cfg.get("overrides") or {}).items() if k in base})
    return base


class Provider:
    """Streams one model call.

    stream() yields dicts: {"content": str}, {"tool_calls": [{"name", "arguments"}]},
    and finally {"usage": {...}, "truncated": bool}.
    """

    local = False

    def __init__(self, cfg: dict, http: httpx.AsyncClient | None = None, secret: str | None = None):
        self.cfg = cfg
        self.profile = profile_for(cfg)
        self.http = http or httpx.AsyncClient(timeout=httpx.Timeout(600, connect=5))
        self.secret = secret

    async def stream(self, messages: list[dict], tools: list[dict] | None = None,
                     options: dict | None = None) -> AsyncIterator[dict]:
        raise NotImplementedError
        yield {}

    async def health(self) -> dict:
        return {"ok": True}

    async def list_models(self) -> list[str]:
        """The model ids this server offers, for picking one in settings."""
        raise NotImplementedError
