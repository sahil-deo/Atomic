"""Automations: only new items are handled, Test delivers nothing, and a Slack post asks first. No network or model."""
from __future__ import annotations

import asyncio

import pytest

from atomic.core.api import App, Tool

from conftest import FakeProvider, approve_next, make_run
from atomic.core.api import ToolError


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    async def nothing(*args):
        return False

    monkeypatch.setattr("atomic.core.notify.send_notification", nothing)   # no real desktop notifications


def fake_apps(srv):
    state = {"issues": [{"number": 1, "title": "old", "author": "a"}], "sent": []}

    async def list_issues(h, repo: str = ""):
        return {"issues": list(reversed(state["issues"]))}

    async def send_message(h, channel: str, text: str):
        return await h.call("fake.send", channel=channel, text=text)

    async def send(ctx, channel: str, text: str):
        state["sent"].append((channel, text))
        return {}

    from atomic.core.registry import CoreTool
    srv.core.registry.add(CoreTool("fake.send", "send", send, describe="Send to {channel}"))
    t = {"type": "string"}
    srv.core.apps["github"] = App(id="github", name="G", description="", tools=[Tool("list_issues", "l", list_issues, {"repo": t})])
    srv.core.apps["slack"] = App(id="slack", name="S", description="", uses={"fake.send": {}}, tools=[
        Tool("send_message", "s", send_message, {"channel": t, "text": t}, ("channel", "text"))])
    return state


async def call(srv, name, **args):
    value, _ = await srv.core.call_app_tool("automations", name, args, origin="owner")
    return value


async def test_only_new_issues_are_posted_and_posting_asks(srv):
    state = fake_apps(srv)
    a = await call(srv, "save_automation", definition={"when": {"type": "github_issue", "repo": "o/r"},
                                                       "then": {"type": "slack", "channel": "dev"}})
    assert (await call(srv, "run_automation", automation=a["id"]))["new_items"] == 0   # what is there already
    state["issues"].append({"number": 2, "title": "broken", "author": "b"})
    await call(srv, "test_automation", automation=a["id"])
    await asyncio.sleep(0.05)
    assert state["sent"] == []
    assert (await call(srv, "run_automation", automation=a["id"]))["new_items"] == 1
    await approve_next(srv, True)
    await asyncio.sleep(0.05)
    assert state["sent"] == [("dev", "#2 broken (by b)")]
    assert (await call(srv, "run_automation", automation=a["id"]))["new_items"] == 0


async def test_only_if_skips_what_the_model_says_no_to(srv, monkeypatch):
    state = fake_apps(srv)

    async def read_issue(h, number: int, repo: str = ""):
        return {"number": number}

    srv.core.apps["github"].tools.append(Tool("read_issue", "r", read_issue, {"number": {"type": "integer"}, "repo": {"type": "string"}}))
    prov = FakeProvider(["NO, nobody is assigned.", "**Yes** - it is urgent."])
    srv.settings.set({"default": "m", "saved": {"m": {"provider": "ollama", "model": "m"}}}, "models")
    monkeypatch.setattr(srv.runs, "provider", lambda mid: prov)
    a = await call(srv, "save_automation", definition={"when": {"type": "github_issue"}, "only_if": "it is urgent"})
    for expected in ("skipped", "done"):
        await srv.automations.run(srv.automations.get(a["id"]), state["issues"][0])
        assert srv.automations.runs(a["id"])[0]["status"] == expected


async def test_all_accounts_checks_each_and_a_new_account_reports_nothing_old(srv):
    mail = {"a@x.com": [{"id": "1", "ts": 1}], "b@x.com": [{"id": "2", "ts": 2}]}

    async def search_mail(h, account: str = "", sender: str = ""):
        return [{**m, "account": account} for m in mail[account]]

    text = {"type": "string"}
    srv.core.apps["gmail"] = App(id="gmail", name="M", description="", tools=[Tool("search_mail", "s", search_mail, {"account": text, "sender": text})])
    srv.db.kv_set("google_accounts", [{"email": "a@x.com"}])
    a = await call(srv, "save_automation", definition={"when": {"type": "email", "account": "*"}})
    await call(srv, "run_automation", automation=a["id"])
    srv.db.kv_set("google_accounts", [{"email": "a@x.com"}, {"email": "b@x.com"}])
    assert (await call(srv, "run_automation", automation=a["id"]))["new_items"] == 0
    mail["b@x.com"].append({"id": "3", "ts": 3})
    assert (await call(srv, "run_automation", automation=a["id"]))["new_items"] == 1
    await asyncio.gather(*srv.automations.tasks)


async def test_one_create_tool_makes_each_kind(srv):
    run = make_run(srv)
    make = lambda **args: srv.core.call_app_tool("automations", "create_automation", args, run=run)
    agent, _ = await make(task="Watch slack.")
    rule, _ = await make(watch="email", sender="priya")
    assert (agent["kind"], rule["kind"]) == ("agent", "rule") and not agent["enabled"]
    with pytest.raises(ToolError):
        await make(task="x", command="echo hi")
    with pytest.raises(ToolError):
        await make(command="echo hi")
