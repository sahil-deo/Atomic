"""Tries the chosen model first, then the owner's fallback models, when one cannot answer."""
from __future__ import annotations

import httpx

from .base import Provider, ProviderError


class FallbackProvider(Provider):
    """chain is [(model id, make)] in order; make() returns that model's provider.

    A model is only given up on before it has said anything, so no reply is half from one and half from another.
    Once one answers, later calls through this object start there.
    """

    def __init__(self, chain: list, on_switch=None):
        self.chain = chain
        self.on_switch = on_switch      # (failed id, next id, why)
        self.at = 0

    async def stream(self, messages, tools=None, options=None):
        while True:
            mid, make = self.chain[self.at]
            started = False
            try:
                provider = make()
                self.model, self.kind = provider.cfg.get("model", mid), type(provider).__name__   # for telemetry
                async for chunk in provider.stream(messages, tools, options):
                    started = True
                    yield chunk
                return
            except (ProviderError, httpx.HTTPError) as e:
                why = str(e) or f"{mid} did not answer in time."
                # A reply that named a missing tool came from a model that works; the loop corrects it.
                if started or "not in request.tools" in why or self.at + 1 >= len(self.chain):
                    raise e if isinstance(e, ProviderError) else ProviderError(why)
                self.at += 1
                if self.on_switch:
                    self.on_switch(mid, self.chain[self.at][0], why)
