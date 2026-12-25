"""Panels must hear of every change the assistant makes, and never be given an answer from before it."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from atomic.core.core import CallCtx
from atomic.core.registry import CoreTool
from atomic.server import create_app


@pytest.fixture
def mailbox(srv):
    """Gmail's connector replaced by one label list, and the bus events as they are sent."""
    labels = ["INBOX", "UNREAD"]

    async def read(ctx, path="", **kw):
        if path == "messages":
            return {"messages": [{"id": "m1"}]}
        return {"id": "m1", "threadId": "t1", "labelIds": list(labels), "snippet": "", "emailAddress": "me@x.com",
                "payload": {"headers": [{"name": "Subject", "value": "Hi"}, {"name": "From", "value": "Sam <s@x.com>"}]}}

    async def modify(ctx, **kw):
        labels.remove("UNREAD")
        return {}

    srv.core.registry.tools.pop("google.gmail.read", None)
    srv.core.registry.tools.pop("google.gmail.modify", None)
    srv.core.registry.add(CoreTool("google.gmail.read", "read", read))
    srv.core.registry.add(CoreTool("google.gmail.modify", "write", modify, reversible=True))
    sent = []
    real = srv.bus.publish
    srv.bus.publish = lambda kind, **data: (sent.append((kind, data)), real(kind, **data))
    return sent


async def test_a_change_outside_is_announced_and_old_answers_are_dropped(srv, mailbox):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(srv)), base_url="http://127.0.0.1") as web:
        async def unread():
            r = await web.post("/api/apps/gmail/call/inbox", json={"args": {"account": "me@x.com"}})
            return r.json()["result"]["messages"][0]["unread"]

        assert await unread() is True
        await srv.core.call_app_tool("gmail", "mark_read", {"id": "m1"}, origin="agent")
        assert ("app_changed", {"app": "gmail", "origin": "agent"}) in mailbox
        assert await unread() is False


async def test_reads_and_changes_that_announce_themselves_are_not_announced_twice(srv, mailbox):
    await srv.core.call_app_tool("gmail", "search_mail", {}, origin="agent")
    await srv.core.call_app_tool("notes", "create_note", {"title": "x"}, origin="agent")
    kinds = [k for k, _ in mailbox]
    assert "app_changed" not in kinds and kinds.count("app_data") >= 1
    assert CallCtx(srv.core, None).changed is False
    await asyncio.sleep(0)
