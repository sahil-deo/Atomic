"""Reminders: text plus a time. At the time, a system notification. Reminders tell the owner something; the scheduler does something."""
from __future__ import annotations

import uuid
from datetime import datetime

from atomic.core.api import App, Tool, ToolError, describe_schedule, human, parse_when

TABLE = "reminders"


async def _all(h) -> list[dict]:
    return [r["value"] for r in await h.call("db.query", table=TABLE)]


async def _find(h, ref: str) -> dict:
    """A reminder by id or by words in its text."""
    items = await _all(h)
    ref_l = str(ref).strip().lower()
    for r in items:
        if r["id"] == ref_l:
            return r
    hits = [r for r in items if ref_l and ref_l in r["text"].lower() and r["status"] == "upcoming"] or \
           [r for r in items if ref_l and ref_l in r["text"].lower()]
    if not hits:
        up = [r["text"] for r in items if r["status"] == "upcoming"]
        raise ToolError(f"No reminder matches {ref!r}. Upcoming: {'; '.join(up[:10]) or 'none'}.")
    return hits[0]


def _view(r: dict, now: datetime) -> dict:
    when = datetime.fromisoformat(r["at"])
    out = {"id": r["id"], "text": r["text"], "when": human(when, now), "status": r["status"]}
    if r.get("repeat"):
        out["repeats"] = describe_schedule(r["repeat"])
    return out


async def add_reminder(h, text: str, when: str) -> dict:
    text = text.strip()
    if not text:
        raise ToolError("Say what to be reminded about.")
    now = h.now()
    spec = parse_when(when, now)
    rid = "r" + uuid.uuid4().hex[:8]
    timer = await h.call("schedule.set", key=rid, schedule=spec, payload={"id": rid})
    at = datetime.fromtimestamp(timer["next_run"], now.tzinfo).isoformat()
    r = {"id": rid, "text": text, "at": at, "repeat": None if "at" in spec else spec, "status": "upcoming", "created": now.isoformat()}
    await h.call("db.put", table=TABLE, key=rid, value=r)
    return _view(r, now)


async def list_reminders(h, show: str = "upcoming") -> list[dict]:
    now = h.now()
    items = sorted(await _all(h), key=lambda r: r["at"], reverse=show == "past")
    if show != "all":
        items = [r for r in items if r["status"] == ("upcoming" if show == "upcoming" else "done")]
    return [_view(r, now) for r in items[:50]]


def render_list(result: list[dict], args: dict) -> str:
    show = args.get("show", "upcoming")
    if not result:
        return "You have no upcoming reminders." if show == "upcoming" else "No reminders."
    head = {"upcoming": "Upcoming reminders:", "past": "Past reminders:"}.get(show, "Reminders:")
    lines = [f"- **{r['when']}**: {r['text']}" + (f" ({r['repeats']})" if r.get("repeats") else "") for r in result]
    return head + "\n" + "\n".join(lines)


async def snooze_reminder(h, reminder: str, minutes: int = 10) -> dict:
    r = await _find(h, reminder)
    if not 1 <= minutes <= 7 * 24 * 60:
        raise ToolError("Snooze for between 1 minute and a week.")
    now = h.now()
    spec = {"at": datetime.fromtimestamp(now.timestamp() + minutes * 60, now.tzinfo).replace(microsecond=0).isoformat()}
    if r.get("repeat"):
        # A repeating reminder keeps its schedule; the snooze is a one-off extra.
        key = f"{r['id']}-snooze"
        await h.call("schedule.set", key=key, schedule=spec, payload={"id": r["id"], "snooze": True})
        return {"id": r["id"], "text": r["text"], "snoozed_until": human(datetime.fromisoformat(spec["at"]), now)}
    await h.call("schedule.set", key=r["id"], schedule=spec, payload={"id": r["id"]})
    r = {**r, "at": spec["at"], "status": "upcoming"}
    await h.call("db.put", table=TABLE, key=r["id"], value=r)
    return _view(r, now)


async def delete_reminder(h, reminder: str) -> dict:
    r = await _find(h, reminder)
    await h.call("schedule.cancel", key=r["id"])
    await h.call("schedule.cancel", key=f"{r['id']}-snooze")
    await h.call("db.delete", table=TABLE, key=r["id"])
    return {"deleted": r["text"]}


async def on_timer(h, payload: dict) -> None:
    r = await h.call("db.get", table=TABLE, key=payload["id"])
    if not r:
        return
    await h.call("notify", title="Reminder", text=r["text"])
    if payload.get("snooze"):
        return
    if r.get("repeat"):
        nxt = await h.call("schedule.get", key=r["id"])
        if nxt and nxt.get("next_run"):
            now = h.now()
            r = {**r, "at": datetime.fromtimestamp(nxt["next_run"], now.tzinfo).isoformat()}
    else:
        r = {**r, "status": "done"}
    await h.call("db.put", table=TABLE, key=r["id"], value=r)


APP = App(
    id="reminders",
    name="Reminders",
    icon="bell",
    description="Reminders at a time, once or repeating, with a notification.",
    keywords=("remind", "reminder", "reminders", "nudge", "alert me"),
    uses={"db.get": {}, "db.query": {}, "db.put": {}, "db.delete": {}, "schedule.set": {}, "schedule.get": {},
          "schedule.cancel": {}, "notify": {}},
    tools=[
        Tool("add_reminder", "Add a reminder for a time, like 'in 20 minutes', 'at 4pm' or 'every monday at 9'.", add_reminder,
             {"text": {"type": "string", "description": "what to remind about"},
              "when": {"type": "string", "description": "the owner's own words for the time"}}, ("text", "when")),
        Tool("list_reminders", "List reminders.", list_reminders,
             {"show": {"type": "string", "enum": ["upcoming", "past", "all"]}}, render=render_list),
        Tool("snooze_reminder", "Snooze a reminder, named by words from it, for some minutes.", snooze_reminder,
             {"reminder": {"type": "string", "description": "words from the reminder"}, "minutes": {"type": "integer"}}, ("reminder",)),
        Tool("delete_reminder", "Delete a reminder, named by words from it.", delete_reminder,
             {"reminder": {"type": "string", "description": "words from the reminder"}}, ("reminder",)),
    ],
    on_timer=on_timer,
)
