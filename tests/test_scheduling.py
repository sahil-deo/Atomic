"""Time parsing, timer schedules, missed runs and the To-dos app."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from atomic.core.errors import ToolError
from atomic.core.timeparse import parse_when
from atomic.core.timers import next_time
from conftest import NOW


@pytest.mark.parametrize("text,want", [
    ("in 20 minutes", {"at": "2026-12-01T10:50:00+01:00"}),
    ("at 4", {"at": "2026-12-01T16:00:00+01:00"}),
    ("tomorrow 9am", {"at": "2026-12-02T09:00:00+01:00"}),
    ("friday 17:00", {"at": "2026-12-04T17:00:00+01:00"}),
    ("at 9", {"at": "2026-12-02T09:00:00+01:00"}),          # 9:00 has passed today
    ("next tuesday", {"at": "2026-12-08T09:00:00+01:00"}),
    ("every monday at 9", {"weekly": ["mon"], "time": "09:00"}),
    ("every weekday at 8:30", {"weekly": ["mon", "tue", "wed", "thu", "fri"], "time": "08:30"}),
    ("every 2 hours", {"every_minutes": 120}),
    ("daily at 8", {"daily": "08:00"}),
])
def test_phrases_become_schedules(text, want):
    assert parse_when(text, NOW) == want


def test_unclear_or_past_times_are_refused():
    with pytest.raises(ToolError, match="could not understand"):
        parse_when("whenever", NOW)
    with pytest.raises(ToolError, match="already passed"):
        parse_when("2026-11-30T09:00", NOW)


def test_next_times():
    assert next_time({"daily": "08:00"}, NOW) == NOW.replace(hour=8, minute=0) + timedelta(days=1)
    assert next_time({"weekly": ["mon"], "time": "09:00"}, NOW).date().isoformat() == "2026-12-07"
    assert next_time({"cron": "0 12 * * *"}, NOW) == NOW.replace(hour=12, minute=0)
    assert next_time({"at": "2026-12-01T09:00:00+01:00"}, NOW) is None


async def test_a_missed_recurring_run_fires_once_on_start(srv):
    fired = []

    async def on_fire(row, missed):
        fired.append((row["key"], missed))

    srv.core.timers.on_fire = on_fire
    srv.core.timers.set("job", "daily", {"daily": "11:00"}, {})
    srv.core.timers.set("job", "quiet", {"daily": "11:00", "skip_missed": True}, {})
    srv.clock["now"] = NOW + timedelta(days=3)          # Atomic was closed for three days
    assert await srv.core.timers.tick(startup=True) == 1
    import asyncio
    await asyncio.sleep(0)
    assert fired == [("daily", True)]
    nxt = srv.core.timers.get("job", "daily")["next_run"]
    assert datetime.fromtimestamp(nxt, NOW.tzinfo) > srv.clock["now"]
    assert await srv.core.timers.tick() == 0


async def test_todos_add_list_snooze_complete_delete(srv):
    from conftest import make_run
    core = srv.core

    async def call(tool, **args):
        return (await core.call_app_tool("reminders", tool, args, run=make_run(srv)))[0]

    r = await call("add_todo", text="call Sam", when="at 4")
    assert r["when"] == "today 16:00"
    milk = await call("add_todo", text="buy milk")
    assert "when" not in milk and core.timers.get("app:reminders", milk["id"]) is None
    await call("add_todo", text="stand-up", when="every weekday at 9")
    items = await call("list_todos")
    assert [i["text"] for i in items] == ["call Sam", "stand-up", "buy milk"]   # by reminder time, then the rest
    from atomic.apps.reminders.app import render_list
    assert "- call Sam (**today 16:00**)" in render_list(items, {}).markdown()
    assert (await call("snooze_reminder", todo="sam", minutes=30))["when"] == "today 11:00"

    assert (await call("complete_todo", todo="sam"))["status"] == "done"
    assert core.timers.get("app:reminders", r["id"]) is None
    assert [i["text"] for i in await call("list_todos", show="done")] == ["call Sam"]
    assert (await call("reopen_todo", todo="sam"))["status"] == "open"
    assert core.timers.get("app:reminders", r["id"])

    assert (await call("change_reminder", todo="milk", when="at 5pm"))["when"] == "today 17:00"
    assert "when" not in await call("change_reminder", todo="milk", when="none")
    assert core.timers.get("app:reminders", milk["id"]) is None

    assert await call("delete_todo", todo="Sam") == {"deleted": "call Sam"}
    assert core.timers.get("app:reminders", r["id"]) is None


async def test_a_reminder_saved_before_todos_is_open(srv):
    srv.db.app_put("reminders", "reminders", "r1", {"id": "r1", "text": "old", "at": "2026-12-02T09:00:00+01:00", "repeat": None, "status": "upcoming"})
    items, _ = await srv.core.call_app_tool("reminders", "list_todos", {}, origin="owner")
    assert [(i["text"], i["status"]) for i in items] == [("old", "open")]


async def test_a_reminder_notifies_at_its_time_and_stays_open(srv, monkeypatch):
    import asyncio
    sent = []

    async def fake_notify(title, text, sound):
        sent.append((title, text))
        return True

    monkeypatch.setattr("atomic.core.notify.send_notification", fake_notify)
    r, _ = await srv.core.call_app_tool("reminders", "add_todo", {"text": "tea", "when": "in 5 minutes"}, origin="owner")
    undo_before = len(srv.core.undo.order)
    srv.clock["now"] = NOW + timedelta(minutes=6)
    await srv.core.timers.tick()
    for _ in range(20):
        await asyncio.sleep(0.01)
    assert sent == [("Reminder", "tea")]
    assert srv.db.app_get("reminders", "reminders", r["id"])["status"] == "open"   # only the owner completes it
    assert len(srv.core.undo.order) == undo_before   # scheduled work leaves nothing for Undo to take back


async def test_edit_todo_keeps_the_reminder(srv):
    async def call(tool, **args):
        return (await srv.core.call_app_tool("reminders", tool, args, origin="owner"))[0]

    r = await call("add_todo", text="cal Sam", when="at 4")
    edited = await call("edit_todo", todo=r["id"], text=" call Sam ")
    assert edited["text"] == "call Sam" and edited["when"] == r["when"]
