"""The server's HTTP API, as the terminal interface uses it."""
from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

import httpx


class ApiError(Exception):
    """A short message from the server that can be shown as it is."""


class Api:
    def __init__(self, url: str):
        self.url = url
        # No time limit on answers: a tool may wait on a model, a download or a long command.
        self.http = httpx.AsyncClient(base_url=url, timeout=httpx.Timeout(None, connect=5), trust_env=False,
                                      headers={"X-Atomic-Client": "tui"})
        self.project: str | None = None

    async def close(self) -> None:
        await self.http.aclose()

    async def request(self, method: str, path: str, body: dict | None = None) -> Any:
        try:
            r = await self.http.request(method, path, json=body)
        except httpx.HTTPError as e:
            raise ApiError(f"Atomic's server did not answer ({type(e).__name__}).") from e
        try:
            data = r.json()
        except ValueError:
            data = None
        if r.status_code >= 400:
            raise ApiError((data or {}).get("error") if isinstance(data, dict) and data.get("error") else f"The server answered {r.status_code}.")
        return data

    async def get(self, path: str) -> Any:
        return await self.request("GET", path)

    async def post(self, path: str, body: dict | None = None) -> Any:
        return await self.request("POST", path, body or {})

    async def call(self, app: str, tool: str, **args) -> Any:
        """Run one of an app's tools as the owner, as its web panel does."""
        return (await self.call_undo(app, tool, args))[0]

    async def call_undo(self, app: str, tool: str, args: dict) -> tuple[Any, str | None]:
        body = {"args": {k: v for k, v in args.items() if v is not None}}
        if app == "code":
            body["project"] = self.project
        r = await self.post(f"/api/apps/{app}/call/{tool}", body)
        return r["result"], r["undo"]

    async def view(self, app: str, tool: str, args: dict | None = None) -> dict:
        return await self.post(f"/api/apps/{app}/view/{tool}", {"args": args or {}})

    async def accounts(self, app: str) -> list[str]:
        """The Google accounts this app shows: those the owner chose, else all."""
        acc, prefs = await asyncio.gather(self.get("/api/accounts"), self.get("/api/prefs"))
        every = [a["email"] for a in (acc.get("google") or {}).get("accounts") or []]
        chosen = (prefs.get("app_accounts") or {}).get(app) or []
        return [e for e in every if e in chosen] or every

    async def events(self) -> AsyncIterator[dict]:
        """The server's live events. Joins again if the connection drops, yielding {"kind": "connected"} each time."""
        wait = 0.3
        while True:
            try:
                async with self.http.stream("GET", "/api/events", timeout=httpx.Timeout(None, connect=5, read=60)) as r:
                    r.raise_for_status()
                    async for line in r.aiter_lines():
                        if line.startswith("event: hello"):
                            wait = 0.3
                            yield {"kind": "connected"}
                        elif line.startswith("data: ") and line != "data: {}":
                            yield json.loads(line[6:])
            except (httpx.HTTPError, ValueError):
                pass
            yield {"kind": "disconnected"}
            await asyncio.sleep(wait)
            wait = min(wait * 2, 5)
