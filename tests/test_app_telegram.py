"""Telegram with the client stubbed: no network, no account."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace as NS

import pytest

from atomic.core.api import ToolError
from atomic.core.core import Handle

from conftest import NOW, approve_next, make_run


class SessionPasswordNeededError(Exception):
    pass


class PhoneCodeInvalidError(Exception):
    pass


def message(mid, text, minutes_ago=60, out=False, sender="Priya", **extra):
    return NS(id=mid, date=NOW - timedelta(minutes=minutes_ago), out=out, raw_text=text, media=None,
              sender=NS(first_name=sender), sender_id=2, reply_to_msg_id=None, mentioned=False, **extra)


def dialog(cid, name, last, kind="private", unread=0, **entity):
    return NS(id=cid, name=name, input_entity=f"peer{cid}", message=last, unread_count=unread, unread_mentions_count=0,
              pinned=False, is_user=kind == "private", is_group=kind == "group",
              entity=NS(first_name=name, **entity), dialog=NS(notify_settings=NS(mute_until=None)))


class FakeClient:
    def __init__(self, state):
        self.state = state
        self.session = NS(save=lambda: "session-string")
        self.up = False

    async def connect(self):
        self.up = True

    async def disconnect(self):
        self.up = False

    def is_connected(self):
        return self.up

    async def is_user_authorized(self):
        return True

    async def send_code_request(self, phone):
        return NS(phone_code_hash="h1")

    async def sign_in(self, phone=None, code=None, password=None, phone_code_hash=None):
        if password is None:
            if code != "12345":
                raise PhoneCodeInvalidError()
            raise SessionPasswordNeededError()

    async def log_out(self):
        self.state["logged_out"] = True

    async def get_me(self):
        return NS(id=1, first_name="Me", last_name=None, username="me_user")

    async def iter_dialogs(self, limit=None, archived=None):
        for d in self.state["dialogs"][:limit]:
            yield d

    async def iter_messages(self, peer, limit=40, offset_id=0, search=None):
        found = [m for m in self.state["messages"] if (not offset_id or m.id < offset_id)
                 and (search is None or search in m.raw_text)]
        for m in sorted(found, key=lambda m: -m.id)[:limit]:
            yield m

    async def send_message(self, peer, text, reply_to=None, parse_mode="md"):
        self.state["sent"].append((peer, text, reply_to, parse_mode))
        return NS(id=99, date=NOW)


@pytest.fixture
def tg(srv):
    hello = message(2, "lunch at 1?", chat_id=10, chat=NS(first_name="Priya Shah"))
    state = {"sent": [], "messages": [message(1, "old news", 60 * 48, chat_id=10, chat=NS(first_name="Priya Shah")), hello],
             "dialogs": [dialog(10, "Priya Shah", hello, unread=1, username="priya"),
                         dialog(11, "Priya Nair", message(3, "hi", 60 * 72)),
                         dialog(-100, "News", message(4, "headline", 30), kind="channel", broadcast=True)]}
    srv.telegram.factory = lambda session, api_id, api_hash: FakeClient(state)
    for key, value in (("telegram:session", "s"), ("telegram:api_hash", "x")):
        srv.core.secrets.set(key, value)
    srv.db.kv_set("telegram_api_id", "1")
    return state


async def call(srv, tool, args=None, **kw):
    value, _ = await srv.core.call_app_tool("telegram", tool, args or {}, run=make_run(srv), **kw)
    return value


async def test_lists_reads_and_searches(srv, tg):
    chats = await call(srv, "list_chats")
    assert [(c["name"], c["kind"], c["can_send"]) for c in chats] == [
        ("Priya Shah", "private", True), ("Priya Nair", "private", True), ("News", "channel", False)]
    r = await call(srv, "read_chat", {"chat": "@priya"})
    assert r["chat"] == "Priya Shah" and [m["text"] for m in r["messages"]] == ["old news", "lunch at 1?"]
    assert len((await call(srv, "read_chat", {"chat": "10", "hours": 4}))["messages"]) == 1
    assert [m["id"] for m in (await call(srv, "load_older", {"chat": "10", "before": 2}, origin="owner"))["messages"]] == [1]
    found = await call(srv, "search_messages", {"query": "lunch"})
    assert found[0]["chat"] == "Priya Shah" and found[0]["chat_id"] == "10"
    caught = await call(srv, "catch_up", {"hours": 4})
    assert [c["chat"] for c in caught["chats"]] == ["Priya Shah", "News"]


async def test_never_guesses_between_two_chats(srv, tg):
    with pytest.raises(ToolError, match="Which one"):
        await call(srv, "send_message", {"chat": "Priya", "text": "hi"})
    with pytest.raises(ToolError, match="cannot write"):
        await call(srv, "send_message", {"chat": "News", "text": "hi"})
    assert not tg["sent"]


async def test_sending_and_replying_ask_first(srv, tg):
    task = asyncio.ensure_future(call(srv, "send_message", {"chat": "Priya Shah", "text": "[x](https://x.test)"}))
    card = await approve_next(srv)
    assert "Priya Shah (@priya)" in card["text"] and not tg["sent"]
    assert (await task)["sent_to"] == "Priya Shah"
    assert tg["sent"] == [("peer10", "[x](https://x.test)", None, None)]

    task = asyncio.ensure_future(call(srv, "reply_message", {"chat": "Priya Shah", "message_id": 2, "text": "yes"}))
    card = await approve_next(srv, approved=False)
    assert "lunch at 1?" in card["detail"]["fields"]["Replying to"]
    with pytest.raises(ToolError):
        await task
    assert len(tg["sent"]) == 1
    with pytest.raises(ToolError, match="not in this chat"):
        await call(srv, "reply_message", {"chat": "Priya Shah", "message_id": 50, "text": "yes"})


async def test_alerts_only_for_new_private_messages(srv, tg, monkeypatch):
    import atomic.core.builtin as builtin

    seen = []

    async def quiet(bus, title, text, **where):
        seen.append(text)
        return False

    monkeypatch.setattr(builtin, "notify_owner", quiet)
    app = srv.core.apps["telegram"]
    h = Handle(srv.core.ctx(app, origin="job"))
    await app.on_timer(h, {})
    assert seen == []
    tg["dialogs"][0].message = message(5, "are you there?", 1)
    tg["dialogs"][2].message = message(6, "channel post", 1)
    srv.telegram.listed = None
    await app.on_timer(h, {})
    await app.on_timer(h, {})
    assert seen == ["are you there?"]


async def test_sign_in_with_code_and_password_then_out(srv, tg):
    t = srv.telegram
    srv.core.secrets.delete("telegram:session")
    with pytest.raises(ToolError, match="not connected"):
        await call(srv, "list_chats")
    await t.send_code("123", "hash", "+10000000000")
    assert t.section()["pending"] == "code"
    with pytest.raises(ToolError, match="not right"):
        await t.verify(code="000")
    assert await t.verify(code="12345") == "password"
    assert not t.connected()
    assert await t.verify(password="pw") == "done"
    assert t.connected() and t.section()["login"] == "Me (@me_user)"
    assert "hash" not in str(t.section().values())
    await t.sign_out()
    assert tg["logged_out"] and not t.connected() and not srv.core.secrets.get("telegram:api_hash")


async def test_rules_see_only_incoming_and_sending_asks(srv, tg, monkeypatch):
    async def nothing(*args):
        return False

    monkeypatch.setattr("atomic.core.notify.send_notification", nothing)

    async def auto(tool, **args):
        value, _ = await srv.core.call_app_tool("automations", tool, args, origin="owner")
        return value

    a = await auto("save_automation", definition={"when": {"type": "telegram_message", "channel": "Priya Shah"},
                                                   "then": {"type": "telegram", "channel": "Saved Messages"}})
    tg["dialogs"].append(dialog(1, "Me", None, is_self=True))
    assert (await auto("run_automation", automation=a["id"]))["new_items"] == 0
    tg["messages"] += [message(5, "dinner?", 1), message(6, "my own", 1, out=True)]
    assert (await auto("run_automation", automation=a["id"]))["new_items"] == 1
    await approve_next(srv)
    await asyncio.gather(*srv.automations.tasks)
    assert tg["sent"] == [("peer1", "Priya: dinner?", None, None)]


async def test_agent_watch_wakes_for_replies_after_what_it_sent(srv, tg):
    task = asyncio.ensure_future(call(srv, "send_message", {"chat": "Priya Shah", "text": "free at 5?"}))
    await approve_next(srv)
    ts = (await task)["ts"]
    a = (await srv.core.call_app_tool("agents", "save_agent", {"definition": {"task": "Ask on telegram."}}, origin="owner"))[0]
    assert a["apps"] == ["telegram"]
    await srv.agents.watch(a["id"], "telegram", "Priya Shah", ts)
    tg["messages"] += [message(7, "yes", 0), message(8, "mine", 0, out=True)]
    woken = []
    srv.agents.post = lambda aid, text, *args, **kw: woken.append((text, kw))
    await srv.agents.check(srv.agents.get(a["id"]))
    await srv.agents.check(srv.agents.get(a["id"]))
    [(text, kw)] = woken
    assert "Priya: yes" in text and "mine" not in text and kw["apps"] == ["telegram"]
