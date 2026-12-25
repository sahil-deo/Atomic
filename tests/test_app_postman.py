"""Postman: sending through net.request (stubbed transport), when a card appears, and saved requests."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from atomic.core import builtin
from atomic.core.api import ToolError
from conftest import approve_next, make_run


@pytest.fixture
def sent(monkeypatch):
    """Answers every request and records it, so nothing reaches the network."""
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/down":
            raise httpx.ConnectError("refused")
        if request.url.path == "/old":
            return httpx.Response(307, headers={"location": "/new"})
        if request.url.path == "/image":
            return httpx.Response(200, content=b"\x89PNG\0\0")
        return httpx.Response(404 if request.url.path == "/missing" else 200, json={"path": request.url.path})

    real = httpx.AsyncClient
    monkeypatch.setattr(builtin.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    return seen


async def owner(srv, tool, **args):
    return (await srv.core.call_app_tool("postman", tool, args, origin="owner"))[0]


async def test_the_panel_sends_any_method_without_a_card(srv, sent):
    r = await owner(srv, "send_request", url="localhost:3000/users", method="POST", headers={"X-A": "1"}, body='{"a": 1}')
    assert r["status"] == 200 and '"/users"' in r["body"]
    [req] = sent
    assert (req.method, str(req.url), req.content) == ("POST", "http://localhost:3000/users", b'{"a": 1}')
    assert req.headers["x-a"] == "1" and req.headers["content-type"] == "application/json"
    assert (await owner(srv, "send_request", url="example.com/missing"))["status"] == 404
    assert str(sent[-1].url) == "https://example.com/missing"


async def test_redirects_binary_answers_and_failures(srv, sent):
    assert (await owner(srv, "send_request", url="example.com/old"))["url"] == "https://example.com/new"
    assert (await owner(srv, "send_request", url="example.com/old", method="DELETE"))["status"] == 307   # not sent on elsewhere
    image = await owner(srv, "send_request", url="example.com/image")
    assert image["binary"] and image["body"] == "" and image["size"] == 6
    for args, why in (({"url": "example.com/down"}, "Could not connect"), ({"url": "ftp://x"}, "Only http"),
                      ({"url": " "}, "Enter the URL"), ({"url": "x.com", "headers": {"X-A": "é→"}}, "could not be sent")):
        with pytest.raises(ToolError, match=why):
            await owner(srv, "send_request", **args)


async def test_the_agent_reads_freely_but_asks_before_a_write(srv, sent):
    run = make_run(srv)
    await srv.core.call_app_tool("postman", "send_request", {"url": "https://example.com/a"}, run=run)
    assert run.untrusted
    # A response could steer the next request, so even a read asks from here on.
    task = asyncio.ensure_future(srv.core.call_app_tool("postman", "send_request", {"url": "https://example.com/b"}, run=run))
    await approve_next(srv)
    await task
    args = {"url": "https://example.com/c", "method": "POST", "headers": {"Authorization": "Bearer s3cret", "X-A": "1"}, "body": "hi"}
    task = asyncio.ensure_future(srv.core.call_app_tool("postman", "send_request", args, run=make_run(srv)))
    card = await approve_next(srv, False)
    assert card["text"] == "POST https://example.com/c" and card["detail"]["body"] == "hi"
    assert card["detail"]["fields"] == {"Authorization": "(hidden)", "X-A": "1"}
    with pytest.raises(ToolError):
        await task
    assert [r.url.path for r in sent] == ["/a", "/b"]


async def test_save_run_and_delete(srv, sent):
    saved = await owner(srv, "save_request", name="Get user", url="example.com/user", headers={"Authorization": "Bearer s3cret"})
    await owner(srv, "save_request", name="Get team", url="example.com/team")
    with pytest.raises(ToolError, match="already saved"):
        await owner(srv, "save_request", name="get USER", url="example.com/x")
    await owner(srv, "save_request", id=saved["id"], name="User", url="example.com/user2", headers=saved["headers"])

    listed, _ = await srv.core.call_app_tool("postman", "list_requests", {}, run=make_run(srv))
    assert [r["name"] for r in listed] == ["Get team", "User"] and "s3cret" not in str(listed)
    await srv.core.call_app_tool("postman", "run_request", {"name": "user"}, run=make_run(srv))
    assert sent[-1].url.path == "/user2" and sent[-1].headers["authorization"] == "Bearer s3cret"
    with pytest.raises(ToolError, match="Saved: Get team, User"):
        await owner(srv, "run_request", name="nope")

    _, ctx = await srv.core.call_app_tool("postman", "delete_request", {"id": saved["id"]}, origin="owner")
    assert [r["name"] for r in await owner(srv, "details")] == ["Get team"]
    await srv.core.undo.undo(ctx.undo[-1])
    assert len(await owner(srv, "details")) == 2
