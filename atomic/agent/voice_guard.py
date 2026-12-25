"""Approval rules for what live voice does through the page.

Atomic trusts the page: a click on Send in a panel is the owner's. When voice worked the page last, the page marks its
requests with a header, and they follow the assistant's rules instead. App calls run with the origin "voice"
(core.needs_card decides, as for any tool). This covers the rest of the API: arranging the screen is free, changing
settings, accounts and the like waits for a card, and approving is never possible.
"""
from __future__ import annotations

import json
import re

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from ..core.errors import Denied

HEADER = "x-atomic-voice"
FREE = ("/api/layout", "/api/layouts", "/api/prefs", "/api/ui/", "/api/notifications", "/api/undo", "/api/memory", "/api/apps/")
WHAT = {"/api/settings": "Change Atomic's settings", "/api/secrets": "Change a saved key or password", "/api/accounts": "Change a connected account",
        "/api/mcp": "Change an MCP server", "/api/projects": "Share a new project folder", "/api/models": "Contact a model provider"}
_HIDE = re.compile(r"secret|token|key|value|password|code|hash|env|headers", re.I)


def from_voice(headers) -> bool:
    return HEADER in headers


def _shown(x):
    if isinstance(x, dict):
        return {k: "(hidden)" if _HIDE.search(k) and v else _shown(v) for k, v in x.items()}
    return [_shown(v) for v in x] if isinstance(x, list) else x


class VoiceGuard:
    """ASGI middleware."""

    def __init__(self, app, srv):
        self.app, self.srv = app, srv

    async def check(self, method: str, path: str, body: dict) -> None:
        """Returns if the request may go ahead; raises Denied if not."""
        run = self.srv.voice.run
        effect, text = "write", next((t for p, t in WHAT.items() if path.startswith(p)), f"{method} {path}")
        if path.startswith("/api/approvals") or body.get("auto_approve"):
            raise Denied("Voice cannot approve anything. Click it yourself.")
        if path.startswith(FREE):
            return
        if path.startswith("/api/conversations"):
            if method == "DELETE":
                conv = self.srv.core.db.conversation(path.rsplit("/", 1)[-1])
                effect, text = "delete", f"Delete the conversation {conv['title'] or 'with no title'}" if conv else "Delete a conversation"
            elif path.endswith("/call"):
                text = f"Run {body.get('tool')}"
            elif path.endswith("/send") and run and run.untrusted:
                effect, text = "send", "Ask in the chat"       # what voice just read may be behind it
            else:
                return
        elif method == "DELETE":
            effect, text = "delete", f"{text}: remove {path.rsplit('/', 1)[-1]}"
        await self.srv.core.approvals.ask(run, tool="voice", app=None, text=text, effect=effect,
                                          detail={"body": json.dumps(_shown(body), indent=2, ensure_ascii=False)[:4000]} if body else {})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD") or not from_voice(Headers(scope=scope)):
            return await self.app(scope, receive, send)
        raw, more = b"", True
        while more:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                return
            raw += msg.get("body", b"")
            more = msg.get("more_body", False)
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        try:
            await self.check(scope["method"], scope["path"], body if isinstance(body, dict) else {})
        except Denied as e:
            return await JSONResponse({"error": str(e)}, 403)(scope, receive, send)
        sent = False

        async def again():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": raw, "more_body": False}

        await self.app(scope, again, send)
