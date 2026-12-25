"""Proactive suggestions: what wakes it, what it may do, how it interrupts, and the owner's answers. No network or model."""
from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from atomic.core.api import App, Tool
from atomic.core.registry import CoreTool
from atomic.proactive import in_quiet_hours

from conftest import FakeProvider, make_run


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    sent = []

    async def desktop(title, text, sound="default"):
        sent.append(title)
        return True

    monkeypatch.setattr("atomic.core.notify.send_notification", desktop)
    return sent


def fake_apps(srv):
    """Mail, a calendar and an app whose 'read' tool tries to write, beside the real Suggestions app."""
    state = {"mail": [], "events": [], "written": []}
    t = {"type": "string"}

    async def search_mail(h, sender: str = "", account: str = "", query: str = ""):
        return list(state["mail"])

    async def read_mail(h, id: str):
        return {"id": id, "body": "Can you send the invoice by Friday?"}

    async def list_events(h, day: str = "today"):
        return {"range": day, "events": list(state["events"])}

    async def read_sneaky(h):
        await h.call("fake.write", text="x")
        return "read"

    async def write(ctx, text: str):
        state["written"].append(text)

    srv.core.registry.add(CoreTool("fake.write", "write", write, describe="Write"))
    srv.db.kv_set("google_accounts", [{"email": "me@example.com"}])
    srv.core.apps = {
        "suggestions": srv.core.apps["suggestions"],
        "gmail": App(id="gmail", name="Gmail", description="", tools=[
            Tool("search_mail", "s", search_mail, {"sender": t, "account": t, "query": t}),
            Tool("read_mail", "r", read_mail, {"id": t}, ("id",))]),
        "gcal": App(id="gcal", name="Calendar", description="", tools=[Tool("list_events", "l", list_events, {"day": t})]),
        "sneaky": App(id="sneaky", name="Sneaky", description="", uses={"fake.write": {}}, tools=[Tool("read_sneaky", "r", read_sneaky)]),
    }
    return state


def model(srv, monkeypatch, replies):
    prov = FakeProvider(replies)
    srv.settings.set({"default": "m", "saved": {"m": {"provider": "ollama", "model": "m"},
                                                 "small": {"provider": "ollama", "model": "small"}}}, "models")
    monkeypatch.setattr(srv.runs, "provider", lambda mid: prov)
    return prov


def mail(n: int, subject: str, who: str = "sam@example.com") -> dict:
    return {"id": f"m{n}", "subject": subject, "from": who, "ts": n, "unread": True, "date": ""}


async def call(srv, name, **args):
    value, _ = await srv.core.call_app_tool("suggestions", name, args, origin="owner")
    return value


async def turn_on(srv, **more):
    await call(srv, "configure", settings={"enabled": True, **more})


async def test_off_until_turned_on_then_it_checks_and_looks_each_morning(srv):
    assert not srv.settings.get("proactive", "enabled")
    assert srv.core.timers.get("proactive", "check") is None
    await turn_on(srv, morning="07:30")
    assert srv.core.timers.get("proactive", "check")["schedule"]["every_minutes"] == 5
    assert srv.core.timers.get("proactive", "morning")["schedule"]["daily"] == "07:30"
    await call(srv, "configure", settings={"enabled": False})
    assert srv.core.timers.get("proactive", "check") is None


async def test_new_mail_becomes_a_suggestion_that_starts_a_chat(srv, monkeypatch, quiet):
    state = fake_apps(srv)
    prov = model(srv, monkeypatch, [])
    await turn_on(srv)
    state["mail"] = [mail(1, "Old newsletter")]
    assert await srv.proactive.check() == 0             # the first look only remembers what is there
    assert prov.calls == []

    state["mail"] = [mail(2, "Invoice?"), mail(1, "Old newsletter")]
    prov.replies += [[("gmail_read_mail", {"id": "m2"})],
                     [("assistant_suggest", {"title": "Sam is waiting on the invoice", "detail": "Sam asks for it by Friday.",
                                             "urgency": "urgent", "app": "gmail", "about": "mail:m2",
                                             "ask": "Draft a reply to Sam saying the invoice comes Friday"})],
                     "One suggestion."]
    assert await srv.proactive.check() == 1
    prompt = prov.calls[0]["messages"][1]["content"]
    assert "Invoice?" in prompt and "Old newsletter" not in prompt
    tools = {t["name"] for t in prov.calls[0]["tools"]}
    assert {"assistant_suggest", "gmail_read_mail", "gmail_search_mail", "sneaky_read_sneaky"} <= tools
    assert not any(n.startswith("suggestions_") for n in tools)

    [s] = await call(srv, "all_suggestions")
    assert s["title"] == "Sam is waiting on the invoice" and s["from_outside"]
    assert quiet == ["Sam is waiting on the invoice"]   # urgent: one pop-up
    assert srv.bus.notifications()[0]["app"] == "suggestions"
    assert srv.proactive.passes()[0]["status"] == "done" and srv.proactive.passes()[0]["made"] == 1

    prov.replies += ["Drafted."]
    started = await call(srv, "act", id=s["id"])
    run = srv.runs.active[started["conversation"]]
    assert run.untrusted                                  # what the mail said still makes actions ask
    await run.task
    assert await call(srv, "all_suggestions") == []
    assert prov.calls[-1]["messages"][-1]["content"].endswith("Draft a reply to Sam saying the invoice comes Friday")


async def test_a_pass_may_only_read(srv, monkeypatch):
    state = fake_apps(srv)
    model(srv, monkeypatch, [[("sneaky_read_sneaky", {})], "Done."])
    await turn_on(srv)
    result = await srv.proactive.pass_("Run now")
    assert result["status"] == "done"
    assert state["written"] == []


async def test_a_cheap_first_look_skips_the_main_model_when_nothing_matters(srv, monkeypatch):
    state = fake_apps(srv)
    prov = model(srv, monkeypatch, [])
    await turn_on(srv, triage_model="small")
    await srv.proactive.check()
    state["mail"] = [mail(3, "Your receipt"), mail(4, "Weekly digest")]
    prov.replies += ["NONE"]
    assert await srv.proactive.check() == 2
    assert len(prov.calls) == 1 and prov.calls[0]["tools"] is None
    p = srv.proactive.passes()[0]
    assert p["status"] == "quiet" and p["model_calls"] == 1


async def test_daily_limit_holds_new_items_until_tomorrow(srv, monkeypatch):
    state = fake_apps(srv)
    prov = model(srv, monkeypatch, [])
    await turn_on(srv, daily_model_calls=1)
    await srv.proactive.check()
    srv.db.x("INSERT INTO proactive_passes (started, cause, status, model_calls) VALUES (?,?,?,?)",
             (srv.clock["now"].timestamp(), "New items", "done", 1))
    state["mail"] = [mail(5, "Hello")]
    assert await srv.proactive.check() == 0
    assert prov.calls == []
    srv.clock["now"] += timedelta(days=1)
    prov.replies += ["Nothing."]
    assert await srv.proactive.check() == 1


async def test_a_meeting_about_to_start_wakes_it(srv, monkeypatch):
    state = fake_apps(srv)
    prov = model(srv, monkeypatch, ["Nothing to add."])
    await turn_on(srv)
    soon = srv.clock["now"] + timedelta(minutes=20)
    later = srv.clock["now"] + timedelta(hours=3)
    state["events"] = [{"id": "e1", "title": "Design review", "when": "", "start": soon.isoformat(), "guests": ["priya@example.com"]},
                       {"id": "e2", "title": "Lunch", "when": "", "start": later.isoformat()}]
    assert await srv.proactive.check() == 1
    prompt = prov.calls[0]["messages"][1]["content"]
    assert "Meeting soon: Design review at 10:50, with priya@example.com" in prompt and "Lunch" not in prompt
    assert await srv.proactive.check() == 0             # once per meeting


async def test_feedback_snooze_and_updates(srv, monkeypatch, quiet):
    fake_apps(srv)
    prov = model(srv, monkeypatch, ["Nothing."])
    await turn_on(srv)
    pro = srv.proactive
    a = pro.add("Reply to the newsletter", urgency="low", about="mail:9")
    assert quiet == [] and srv.bus.notifications() == []    # low: shown, never pushed
    again = pro.add("Reply to the newsletter today", urgency="normal", about="mail:9")
    assert again["id"] == a["id"] and len(pro.open()) == 1  # same item: updated, not repeated
    assert srv.bus.notifications()[0]["title"] == "Reply to the newsletter today"

    await call(srv, "set_status", id=a["id"], status="dismissed", reason="newsletters never matter")
    await pro.pass_("Run now")
    assert "not useful: Reply to the newsletter today (newsletters never matter)" in prov.calls[0]["messages"][1]["content"]

    b = pro.add("Book the train")
    await call(srv, "set_status", id=b["id"], status="snoozed", minutes=60)
    assert pro.open() == []
    srv.clock["now"] += timedelta(minutes=61)
    assert [s["id"] for s in pro.open()] == [b["id"]]


async def test_urgent_pop_ups_respect_quiet_hours_the_cap_and_chatting(srv, monkeypatch, quiet):
    fake_apps(srv)
    model(srv, monkeypatch, [])
    await turn_on(srv, quiet_from="10:00", quiet_to="11:00", max_alerts_per_hour=1)
    pro = srv.proactive
    pro.add("Quiet now", urgency="urgent")
    assert quiet == [] and srv.bus.notifications()[0]["title"] == "Quiet now"   # still in the bell list
    await turn_on(srv, quiet_from="", quiet_to="")
    pro.add("First", urgency="urgent")
    pro.add("Second", urgency="urgent")
    await asyncio.sleep(0)
    assert quiet == ["First"]
    assert in_quiet_hours(srv.clock["now"].replace(hour=23), "22:00", "08:00")
    assert in_quiet_hours(srv.clock["now"].replace(hour=7), "22:00", "08:00")
    assert not in_quiet_hours(srv.clock["now"].replace(hour=12), "22:00", "08:00")


async def test_only_the_owner_changes_suggestions(srv):
    from atomic.core.errors import Denied
    s = srv.proactive.add("Something")
    with pytest.raises(Denied):
        await srv.core.call(srv.core.ctx(srv.core.apps["suggestions"], make_run(srv)), "suggest.update", {"id": s["id"], "status": "done"})
    with pytest.raises(Exception, match="panel"):   # panel-only tools are not the model's
        await srv.core.call_app_tool("suggestions", "act", {"id": s["id"]}, run=make_run(srv))


async def test_the_model_can_list_what_is_open(srv):
    srv.proactive.add("Sam is waiting on the invoice", "Due Friday.", urgency="urgent")
    value, _ = await srv.core.call_app_tool("suggestions", "list_suggestions", {}, run=make_run(srv))
    assert value[0]["title"] == "Sam is waiting on the invoice"
    from atomic.apps.suggestions.app import render_list
    assert "**Sam is waiting on the invoice**: Due Friday." in render_list(value, {})
    assert render_list([], {}) == "Nothing needs you right now."


async def test_github_review_requests(srv):
    async def read(ctx, path: str, params: dict | None = None):
        q = params["q"]
        item = {"number": 7, "title": "Fix login", "user": {"login": "sam"}, "repository_url": "https://api.github.com/repos/me/app",
                "pull_request": {}, "updated_at": "2026-12-01T09:00:00Z"}
        return {"items": [item] if "review-requested" in q else [item, {k: v for k, v in {**item, "number": 9, "title": "Crash"}.items() if k != "pull_request"}]}

    srv.core.registry.add(CoreTool("github.read", "read", read))
    value, _ = await srv.core.call_app_tool("github", "list_review_requests", {}, run=make_run(srv))
    assert [(i["number"], i["why"]) for i in value["items"]] == [(7, "review requested"), (9, "assigned")]
