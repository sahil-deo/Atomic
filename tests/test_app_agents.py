"""Agents: ask, wait for the owner, act, watch for replies and wake again. No network or model."""
from __future__ import annotations

import asyncio

import pytest

from atomic.core.api import App, Tool
from atomic.core.registry import CoreTool

from conftest import FakeProvider, approve_next


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    async def nothing(*args):
        return False

    monkeypatch.setattr("atomic.core.notify.send_notification", nothing)   # no real desktop notifications


def fake_slack(srv):
    state = {"messages": [], "sent": []}

    async def send_message(h, channel: str, text: str):
        await h.call("fake.send", text=text)
        ts = f"{h.now().timestamp() + 1:.6f}"
        state["messages"].append({"ts": ts, "from": "me", "text": text})
        return {"sent_to": f"#{channel}", "ts": ts}

    async def read_channel(h, channel: str = ""):
        return {"messages": state["messages"]}

    async def read_thread(h, channel: str, ts: str):
        return {"messages": [m for m in state["messages"] if m.get("thread", m["ts"]) == ts]}

    async def send(ctx, text: str):
        state["sent"].append(text)

    srv.core.registry.add(CoreTool("fake.send", "send", send, describe="Send"))
    t = {"type": "string"}
    srv.core.apps = {"agents": srv.core.apps["agents"], "slack": App(
        id="slack", name="Slack", description="", keywords=("slack",), uses={"fake.send": {}}, tools=[
            Tool("send_message", "s", send_message, {"channel": t, "text": t}, ("channel", "text")),
            Tool("read_channel", "r", read_channel, {"channel": t}),
            Tool("read_thread", "r", read_thread, {"channel": t, "ts": t}, ("channel", "ts"))])}
    return state


def model(srv, monkeypatch, replies):
    prov = FakeProvider(replies)
    srv.settings.set({"default": "m", "saved": {"m": {"provider": "ollama", "model": "m"}}}, "models")
    monkeypatch.setattr(srv.runs, "provider", lambda mid: prov)
    return prov


async def call(srv, name, origin="owner", **args):
    value, _ = await srv.core.call_app_tool("agents", name, args, origin=origin)
    return value


async def make(srv, allow=()):
    """A saved agent, turned on."""
    a = await call(srv, "save_agent", definition={"task": "Ask about standup, then post it in slack.", "schedule": "every day at 10am",
                                                  "allow": list(allow)})
    await call(srv, "enable_agent", agent=a["id"])
    return srv.agents.get(a["id"])


async def test_asks_then_acts_on_the_answer_and_wakes_on_a_reply(srv, monkeypatch):
    state = fake_slack(srv)
    prov = model(srv, monkeypatch, [
        [("agent_ask_owner", {"question": "Schedule today's standup?"}), ("slack_send_message", {"channel": "dev", "text": "too early"})],
        "Asked.",
    ])
    a = await make(srv, allow=["slack_send_message"])
    assert a["apps"] == ["slack"]
    await call(srv, "message_agent", agent=a["id"])
    await srv.agents.idle(a["id"])
    assert srv.agents.get(a["id"])["question"]["text"] == "Schedule today's standup?"
    assert state["sent"] == []                          # nothing happens while the question is open

    sent_ts = f"{srv.clock['now'].timestamp() + 1:.6f}"
    prov.replies += [[("slack_send_message", {"channel": "dev", "text": "Standup 11:30"})],
                     [("agent_watch", {"what": "slack", "target": "dev", "ts": sent_ts})], "Posted and watching."]
    await call(srv, "answer_agent", agent=a["id"], text="yes, 11:30")
    await srv.agents.idle(a["id"])
    assert state["sent"] == ["Standup 11:30"]           # pre-approved, so no card
    assert "yes, 11:30" in prov.calls[2]["messages"][1]["content"]

    await srv.agents.check(srv.agents.get(a["id"]))     # its own message does not wake it
    assert not prov.replies and len(prov.calls) == 5
    state["messages"].append({"ts": f"{srv.clock['now'].timestamp() + 9:.6f}", "thread": sent_ts, "from": "Priya", "text": "I can't make it"})
    prov.replies += ["Noted."]
    await srv.agents.check(srv.agents.get(a["id"]))
    await srv.agents.idle(a["id"])
    assert "Priya: I can't make it" in prov.calls[-1]["messages"][1]["content"]
    await srv.agents.check(srv.agents.get(a["id"]))     # seen once
    await srv.agents.idle(a["id"])
    assert len(prov.calls) == 6


async def test_sending_asks_unless_the_owner_allowed_it(srv, monkeypatch):
    state = fake_slack(srv)
    model(srv, monkeypatch, [[("slack_send_message", {"channel": "dev", "text": "hi"})], "Done."])
    a = await make(srv)
    await call(srv, "message_agent", agent=a["id"])
    await approve_next(srv, False)
    await srv.agents.idle(a["id"])
    assert state["sent"] == []


async def test_the_model_cannot_turn_one_on_or_let_it_skip_cards(srv):
    automations = srv.core.apps["automations"]
    fake_slack(srv)
    srv.core.apps["automations"] = automations
    await srv.core.call_app_tool("automations", "create_automation", {"task": "Watch slack."}, origin="agent")
    a = srv.agents.all()[0]
    assert not a["enabled"] and a["allow"] == []
    with pytest.raises(Exception):
        await call(srv, "enable_agent", origin="agent", agent=a["id"])
    assert (await call(srv, "enable_agent", agent=a["id"]))["enabled"]
    assert srv.core.timers.get("agent", a["id"]) is None    # no schedule: only run by hand


async def test_off_stops_it_and_nothing_starts_it(srv, monkeypatch):
    fake_slack(srv)
    model(srv, monkeypatch, [[("agent_watch", {"what": "slack", "target": "dev"})], "Watching."])
    a = await make(srv)
    await call(srv, "message_agent", agent=a["id"])
    await srv.agents.idle(a["id"])
    await call(srv, "enable_agent", agent=a["id"], enabled=False)
    assert srv.agents.get(a["id"])["watches"] == []
    assert srv.core.timers.get("agent", a["id"]) is None and srv.core.timers.get("agent", f"{a['id']}:watch") is None
    with pytest.raises(Exception, match="is off"):
        await call(srv, "message_agent", agent=a["id"])


async def test_runs_keep_their_outputs(srv, monkeypatch):
    fake_slack(srv)
    model(srv, monkeypatch, [[("slack_read_channel", {"channel": "dev"})], "Nothing there."])
    a = await make(srv)
    await call(srv, "message_agent", agent=a["id"], message="check")
    await srv.agents.idle(a["id"])
    data = await call(srv, "agent_activity", agent=a["id"])
    [run] = data["runs"]
    assert (run["cause"], run["status"]) == ("Your message", "done")
    mine = [e for e in data["entries"] if e["run"] == run["id"]]
    assert [e["kind"] for e in mine] == ["said", "read", "owner"] and "messages" in mine[1]["data"]["result"]


async def test_a_long_task_is_kept_whole_and_too_long_is_refused(srv):
    fake_slack(srv)
    task = "slack " * 2000
    a = await call(srv, "save_agent", definition={"task": task})
    assert a["task"] == task.strip()
    with pytest.raises(Exception, match="keep it under"):
        await call(srv, "save_agent", definition={"task": "slack " * 3000})


async def test_scheduled_prompts_and_automations_become_agents(srv, monkeypatch):
    from atomic.agents import migrate

    timers = srv.core.timers
    srv.settings.set({"brief": {"instructions": "Summarise my day."}}, "skills")
    timers.set("job", "j1", {"daily": "08:00"}, {"kind": "agent", "name": "Brief", "prompt": "/brief", "model": None})
    timers.set("job", "j2", {"daily": "02:00"}, {"kind": "script", "name": "Backup", "command": "echo"})
    srv.db.x("INSERT INTO job_runs (job, started, finished, status, output) VALUES ('j1', 1, 2, 'done', 'All quiet.')")
    srv.automations.put({"id": "a1", "name": "every day at 9", "when": {"type": "schedule", "when": "every day at 9", "spec": {"daily": "09:00"}},
                         "ask": "write a greeting", "only_if": "", "then": {"type": "note", "page": "Journal"}, "enabled": False,
                         "project": None, "created": 1})
    migrate(srv)
    migrate(srv)   # once only
    brief, greet = sorted(srv.agents.all(), key=lambda a: a["name"])
    assert (brief["task"], brief["enabled"], brief["report"]) == ("Summarise my day.", True, True)
    assert timers.get("agent", brief["id"])["schedule"] == {"daily": "08:00"}
    assert srv.agents.history(brief["id"])[0]["text"] == "All quiet."
    assert "Journal" in greet["task"] and not greet["enabled"] and greet["allow"] == ["notes_add_to_note"]
    assert [j["name"] for j in srv.jobs.all()] == ["Backup"] and srv.automations.all() == []
    # editing keeps the schedule it came with
    edited = await call(srv, "save_agent", definition={"task": "New words.", "schedule": brief["schedule"]}, id=brief["id"])
    assert edited["spec"] == {"daily": "08:00"}

    # and its result still reaches the owner
    model(srv, monkeypatch, ["Nothing new today."])
    await srv.agents.on_timer(timers.get("agent", brief["id"]))
    await srv.agents.idle(brief["id"])
    assert srv.bus.notifications()[0]["text"] == "Nothing new today."
