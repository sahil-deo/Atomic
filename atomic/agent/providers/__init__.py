"""Model providers, picked by a saved model's "provider" field."""
from __future__ import annotations

from .base import PROFILES, Provider, ProviderError, profile_for
from .claude_code import ClaudeCodeProvider
from .cloud import AnthropicProvider, GeminiProvider, OpenAIProvider
from .ollama import OllamaProvider

PROVIDERS: dict[str, type[Provider]] = {"ollama": OllamaProvider, "openai": OpenAIProvider, "anthropic": AnthropicProvider,
                                        "gemini": GeminiProvider, "claude-code": ClaudeCodeProvider}

__all__ = ["PROFILES", "PROVIDERS", "Provider", "ProviderError", "profile_for", "make_provider"]


def make_provider(cfg: dict, http=None, secret: str | None = None) -> Provider:
    cls = PROVIDERS.get(cfg.get("provider", ""))
    if not cls:
        raise ProviderError(f"Unknown model provider: {cfg.get('provider')!r}.")
    return cls(cfg, http=http, secret=secret)
