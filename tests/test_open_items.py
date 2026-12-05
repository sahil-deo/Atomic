"""Asking for one item puts it on screen: each app's open tool points its panel at that item."""
from __future__ import annotations

import pytest

from atomic.agent.router import last_app, route
from atomic.agent.tools import app_groups
from atomic.core import layout as L
from atomic.core.api import ToolError

from conftest import make_run


async def call(srv, app, tool, args, run=None):
    value, _ = await srv.core.call_app_tool(app, tool, args, run=run or make_run(srv))
    return value


def shown(srv, app="gmail"):
    return next(p["params"] for p in L.panels(srv.ui.layout) if p["app"] == app)


def stub(srv, name, fn):
    async def handler(ctx, **args):
        return fn(**args)
    srv.core.registry.get(name).handler = handler


@pytest.fixture
def events(srv):
    seen = []
    publish = srv.core.bus.publish
    srv.core.bus.publish = lambda name, **data: (seen.append((name, data)), publish(name, **data))[1]
    return seen


@pytest.fixture
def mail(srv):
    msg = {"id": "18ab12", "threadId": "t1", "payload": {"headers": [{"name": "From", "value": "Sam <sam@x.test>"},
                                                                    {"name": "Subject", "value": "Invoice"}]}}

    def read(path, params=None, account=None):
        if path == "profile":
            return {"emailAddress": "me@x.test"}
        if path == "messages":
            return {"messages": [{"id": "18ab12"}] if "nothing" not in params["q"] else []}
        return msg

    stub(srv, "google.gmail.read", read)


async def test_open_mail_by_words_without_a_card_even_after_reading_mail(srv, mail, events):
    run = make_run(srv)
    run.mark_untrusted("google.gmail.read", "mail")
    tool = next(t for g in app_groups(srv.core) for t in g.tools if t.name == "gmail_open_mail")
    res = await tool.invoke(run, {"sender": "sam"})
    assert res.ok and res.render == "Opened “Invoice” from Sam."
    assert not srv.core.approvals.pending()
    assert shown(srv) == {"thread": "t1", "account": "me@x.test"}
    assert [n for n, _ in events if n in ("layout", "focus", "navigate")] == ["layout", "focus"]


async def test_open_the_same_item_again_asks_the_panel_to_show_it(srv, mail, events):
    await call(srv, "gmail", "open_mail", {"id": "18ab12"})
    events.clear()
    await call(srv, "gmail", "open_mail", {"id": "18ab12"})
    assert len([p for p in L.panels(srv.ui.layout) if p["app"] == "gmail"]) == 1
    assert [d["params"]["thread"] for n, d in events if n == "navigate"] == ["t1"]


async def test_no_matching_mail_opens_nothing(srv, mail):
    with pytest.raises(ToolError):
        await call(srv, "gmail", "open_mail", {"query": "nothing"})
    assert not [p for p in L.panels(srv.ui.layout) if p["app"] == "gmail"]


async def test_open_note_todo_and_file(srv, tmp_path):
    page = await call(srv, "notes", "create_page", {"title": "Trip plan"})
    await call(srv, "notes", "open_page", {"page": "trip"})
    assert shown(srv, "notes") == {"page": page["id"]}

    todo = await call(srv, "reminders", "add_todo", {"text": "call the dentist"})
    await call(srv, "reminders", "open_todo", {"todo": "dentist"})
    assert shown(srv, "reminders") == {"todo": todo["id"], "show": "open"}

    shared = tmp_path / "shared"
    (shared / "work").mkdir()
    (shared / "work" / "budget.txt").write_text("x")
    await call(srv, "files", "open_file", {"path": "budget"})
    got = shown(srv, "files")
    assert got["file"].endswith("budget.txt") and got["folder"] == str((shared / "work").resolve())
    await call(srv, "files", "open_file", {"path": "work"})
    assert shown(srv, "files") == {"folder": got["folder"], "file": None}


async def test_open_event_and_github_items(srv):
    event = {"id": "e1", "summary": "Standup", "start": {"dateTime": "2026-12-02T09:00:00+01:00"},
             "end": {"dateTime": "2026-12-02T09:15:00+01:00"}}
    stub(srv, "google.calendar.read", lambda **a: {"items": [event]})
    await call(srv, "gcal", "open_event", {"event": "standup"})
    assert shown(srv, "gcal") == {"event": "e1", "day": "2026-12-02"}

    stub(srv, "github.read", lambda path, **a: {"title": "Crash", **({"pull_request": {}} if path.endswith("/8") else {})})
    await call(srv, "github", "open_pr_or_issue", {"repo": "o/r", "number": 8})
    assert shown(srv, "github") == {"repo": "o/r", "kind": "prs", "number": 8}
    await call(srv, "github", "open_pr_or_issue", {"repo": "o/r"})
    assert shown(srv, "github") == {"repo": "o/r", "kind": "readme", "number": None}


async def test_open_chats(srv):
    stub(srv, "slack.read", lambda **a: {"channels": [{"id": "C1", "name": "general", "is_member": True}]})
    await call(srv, "slack", "open_channel", {"channel": "#general"})
    assert shown(srv, "slack") == {"channel": "C1", "ts": ""}

    stub(srv, "telegram.read", lambda **a: [{"id": "42", "name": "Priya", "username": "", "kind": "private"}])
    await call(srv, "telegram", "open_chat", {"chat": "priya"})
    assert shown(srv, "telegram") == {"chat": "42"}


async def test_automations_agents_and_jobs_open_in_one_panel(srv):
    stub(srv, "automation.list", lambda: [{"id": "a1", "name": "Inbox alert"}])
    stub(srv, "agent.list", lambda: [{"id": "g1", "name": "Morning digest"}])
    stub(srv, "schedule.jobs", lambda: [{"id": "j1", "name": "Backup"}])
    for app, tool, args, want in (("automations", "open_automation", {"automation": "inbox"}, "a1"),
                                  ("agents", "open_agent", {"agent": "digest"}, "g1"),
                                  ("scheduler", "open_job", {"job": "backup"}, "j1")):
        await call(srv, app, tool, args)
        assert [v for v in shown(srv, "automations").values() if v] == [want]


def test_openers_are_offered_only_to_requests_to_see_something(srv):
    def offered(text):
        return [t.name for t in route(text, srv.groups(None, True))]

    assert "gmail_open_mail" in offered("open the mail from Sam")
    assert "reminders_open_todo" in offered("open the dentist to-do")
    assert "gmail_open_mail" not in offered("reply to the mail from Sam")
    assert "reminders_open_todo" not in offered("open the reminders panel")


def test_openers_follow_the_wording_and_the_conversation(srv):
    def offered(text, rows=()):
        recent = last_app(list(rows))
        return [t.name for t in route(text, srv.groups(None, True), used=[recent] if recent else [])]

    def called(name, **arguments):
        return {"role": "assistant", "data": {"tool_calls": [{"name": name, "arguments": arguments}]}}

    in_panel = offered("open mail from Sahil in mail panel")
    assert "gmail_open_mail" in in_panel and not any(n.startswith("ui_") for n in in_panel)
    assert "gmail_open_mail" in offered("open the first one", [called("gmail_search_mail")])
    assert "automations_open_automation" in offered("open the first in app", [called("automations_list_automations")])
    assert "slack_open_channel" in offered("open development in app", [called("ui_open_panel", panel="slack")])
    assert "notes_open_page" not in offered("open the notes panel")
