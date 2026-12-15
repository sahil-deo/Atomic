"""Slack with the Web API stubbed."""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta

import httpx
import pytest

from atomic.core.api import ToolError
from atomic.core.core import Handle

from conftest import NOW, approve_next, make_run

TS = f"{(NOW - timedelta(hours=1)).timestamp():.6f}"


@pytest.fixture
def slack(srv):
    state = {"posts": [], "matches": []}

    def handler(req):
        method = req.url.path.rsplit("/", 1)[-1]
        params = dict(req.url.params)
        if method == "auth.test":
            data = {"user_id": "U1", "user": "me", "team": "Acme"}
        elif method == "conversations.list":
            data = {"channels": [{"id": "C1", "name": "general", "is_channel": True, "is_member": True},
                                 {"id": "C2", "name": "not-joined", "is_channel": True, "is_member": False},
                                 {"id": "D1", "is_im": True, "user": "U2"}]}
        elif method == "users.info":
            data = {"user": {"real_name": {"U1": "Me", "U2": "Priya"}[params["user"]]}}
        elif method == "users.list":
            data = {"members": [{"id": "U2", "name": "priya", "real_name": "Priya Shah", "profile": {"display_name": "Priya"}},
                                {"id": "U3", "name": "bot", "is_bot": True}]}
        elif method in ("conversations.history", "conversations.replies"):
            data = {"messages": [{"ts": TS, "user": "U2", "text": "hey <@U1> see <https://x.test|the doc>", "reply_count": 2}]}
        elif method == "search.messages":
            data = {"messages": {"matches": state["matches"]}}
        elif method in ("reactions.add", "reactions.remove"):
            state["posts"].append({"method": method, **json.loads(req.content)})
            data = {}
        elif method == "chat.postMessage":
            state["posts"].append(json.loads(req.content))
            data = {}
        else:
            return httpx.Response(200, json={"ok": False, "error": "unknown_method"})
        return httpx.Response(200, json={"ok": True, **data})

    srv.slack.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    srv.core.secrets.set("slack:token", "xoxp-test")
    return state


async def call(srv, tool, args=None):
    value, _ = await srv.core.call_app_tool("slack", tool, args or {}, run=make_run(srv))
    return value


async def test_lists_and_reads_with_names_resolved(srv, slack):
    assert [c["name"] for c in await call(srv, "list_channels")] == ["general", "Priya"]
    r = await call(srv, "read_channel", {"channel": "#general"})
    assert r["channel"] == "#general"
    assert r["messages"][0]["from"] == "Priya"
    assert r["messages"][0]["text"] == "hey @Me see the doc (https://x.test)"
    assert (await call(srv, "read_thread", {"channel": "general", "ts": TS}))["messages"]
    caught = await call(srv, "catch_up", {"hours": 4})
    assert caught["looked_at"] == ["#general"] and caught["channels"][0]["messages"]
    with pytest.raises(ToolError, match="not-joined"):
        await call(srv, "read_channel", {"channel": "not-joined"})


async def test_search(srv, slack):
    slack["matches"] = [{"ts": TS, "user": "U2", "text": "deploy at 5", "channel": {"id": "C1", "name": "general"}}]
    found = await call(srv, "search_messages", {"query": "deploy"})
    assert found[0]["channel"] == "#general" and found[0]["from"] == "Priya"


async def test_sending_asks_first(srv, slack):
    task = asyncio.ensure_future(call(srv, "send_message", {"channel": "Priya", "text": "build is green <!channel>"}))
    card = await approve_next(srv)
    assert "Priya" in card["text"] and not slack["posts"]
    assert await task == {"sent_to": "Priya"}
    assert slack["posts"][0] == {"channel": "D1", "text": "build is green &lt;!channel>", "parse": "none"}

    task = asyncio.ensure_future(call(srv, "reply_thread", {"channel": "general", "ts": TS, "text": "ok"}))
    await approve_next(srv, approved=False)
    with pytest.raises(ToolError):
        await task
    assert len(slack["posts"]) == 1


async def test_at_names_become_mentions(srv, slack):
    task = asyncio.ensure_future(call(srv, "send_message", {"channel": "general", "text": "@Priya Shah and @priya, not a@priya.com or @nobody"}))
    card = await approve_next(srv)
    assert "Priya" in json.dumps(card["detail"]) and "<@" not in card["detail"]["body"]
    await task
    assert slack["posts"][0]["text"] == "<@U2> and <@U2>, not a@priya.com or @nobody"


async def test_alerts_only_for_new_messages_from_others(srv, slack):
    app = srv.core.apps["slack"]
    h = Handle(srv.core.ctx(app, origin="job"))
    seen = []
    srv.core.bus.publish, publish = (lambda kind, **kw: seen.append(kw) if kind == "notification" else None), srv.core.bus.publish
    import atomic.core.builtin as builtin

    async def quiet(bus, title, text, **where):
        return False

    real, builtin.notify_owner = builtin.notify_owner, quiet
    try:
        im = {"id": "D1", "name": "U2", "is_im": True}
        slack["matches"] = [{"ts": TS, "user": "U2", "text": "old", "channel": im}]
        await app.on_timer(h, {})
        assert seen == []
        later = f"{float(TS) + 60:.6f}"
        slack["matches"] += [{"ts": later, "user": "U2", "text": "are you there?", "channel": im},
                             {"ts": f"{float(TS) + 90:.6f}", "user": "U1", "text": "my own", "channel": im}]
        await app.on_timer(h, {})
        await app.on_timer(h, {})
        assert [n["text"] for n in seen] == ["are you there?"]
    finally:
        builtin.notify_owner = real
        srv.core.bus.publish = publish


async def test_not_connected(srv):
    with pytest.raises(ToolError, match="not connected"):
        await call(srv, "list_channels")
    await srv.core.apps["slack"].on_timer(Handle(srv.core.ctx(srv.core.apps["slack"], origin="job")), {})
