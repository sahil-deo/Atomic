"""To-dos: things to get done, each with an optional reminder (a system notification, once or repeating).
Reminders tell the owner something; the scheduler does something.

The app id and table stay "reminders", so reminders saved before to-dos existed carry over. A record is
open unless its status is "done"; "at" and "repeat" are empty when there is no reminder."""
from __future__ import annotations

import uuid
from datetime import datetime

from atomic.core.api import Action, App, Item, Tool, ToolError, View, describe_schedule, human, parse_when

TABLE = "reminders"


async def _all(h) -> list[dict]:
    return [r["value"] for r in await h.call("db.query", table=TABLE)]


def _open(r: dict) -> bool:
    return r["status"] != "done"


async def _find(h, ref: str, done_first: bool = False) -> dict:
    """A to-do by id or by words in its text; open ones first unless done_first."""
    items = await _all(h)
    ref_l = str(ref).strip().lower()
    for r in items:
        if r["id"] == ref_l:
            return r
    hits = sorted((r for r in items if ref_l and ref_l in r["text"].lower()), key=lambda r: _open(r) == done_first)
    if not hits:
        left = [r["text"] for r in items if _open(r)]
        raise ToolError(f"No to-do matches {ref!r}. Open: {'; '.join(left[:10]) or 'none'}.")
    return hits[0]


def _view(r: dict, now: datetime) -> dict:
    out = {"id": r["id"], "text": r["text"], "status": "open" if _open(r) else "done"}
    if r.get("at"):
        when = datetime.fromisoformat(r["at"])
        out["when"] = human(when, now)
        if _open(r) and when <= now:
            out["overdue"] = True
    if r.get("repeat"):
        out["repeats"] = describe_schedule(r["repeat"])
    return out


async def _cancel(h, rid: str) -> None:
    await h.call("schedule.cancel", key=rid)
    await h.call("schedule.cancel", key=f"{rid}-snooze")


async def _remind(h, r: dict, spec: dict) -> dict:
    """Set the to-do's timer and return the record with its reminder fields filled in."""
    timer = await h.call("schedule.set", key=r["id"], schedule=spec, payload={"id": r["id"]})
    at = datetime.fromtimestamp(timer["next_run"], h.now().tzinfo).isoformat()
    return {**r, "at": at, "repeat": None if "at" in spec else spec}


async def _save(h, r: dict) -> dict:
    await h.call("db.put", table=TABLE, key=r["id"], value=r)
    return _view(r, h.now())


async def add_todo(h, text: str, when: str = "") -> dict:
    text = text.strip()
    if not text:
        raise ToolError("Say what needs doing.")
    now = h.now()
    r = {"id": "r" + uuid.uuid4().hex[:8], "text": text, "at": None, "repeat": None, "status": "open", "created": now.isoformat()}
    if when.strip():
        r = await _remind(h, r, parse_when(when, now))
    return await _save(h, r)


async def list_todos(h, show: str = "open") -> list[dict]:
    items = await _all(h)
    if show == "done":
        items = sorted((r for r in items if not _open(r)), key=lambda r: r.get("completed") or r.get("at") or "", reverse=True)
    else:
        # Open first; those with a reminder by time, then the rest oldest first.
        items = sorted(items, key=lambda r: (not _open(r), not r.get("at"), r.get("at") or r.get("created") or ""))
        if show != "all":
            items = [r for r in items if _open(r)]
    now = h.now()
    return [_view(r, now) for r in items[:50]]


def render_list(result: list[dict], args: dict) -> View:
    show = args.get("show", "open")
    head = {"open": "Open to-dos", "done": "Done"}.get(show, "To-dos")
    lines, items = [], []
    for r in result:
        meta = ", ".join(x for x in (r.get("when"), r.get("repeats"), "overdue" if r.get("overdue") else None) if x)
        line = f"- {r['text']}" + (f" (**{r['when']}**" + (f", {r['repeats']}" if r.get("repeats") else "")
                                   + (", overdue" if r.get("overdue") else "") + ")" if r.get("when") else "")
        if show == "all" and r["status"] == "done":
            line += " ✓"
        lines.append(line)
        if r["status"] == "done":
            actions = [Action("Reopen", "reopen_todo", todo=r["id"])]
        else:
            actions = [Action("Done", "complete_todo", todo=r["id"])]
            if r.get("when"):
                actions.append(Action("Snooze", "snooze_reminder", todo=r["id"], minutes=10))
        items.append(Item(r["text"], meta=meta, actions=actions, muted=r["status"] == "done"))
    empty = "You have no open to-dos." if show == "open" else "No to-dos."
    return View(head, items, empty=empty, text=f"{head}:\n" + "\n".join(lines) if result else empty)


async def open_todo(h, todo: str) -> dict:
    r = await _find(h, todo)
    await h.call("ui.open", panel="reminders", params={"todo": r["id"], "show": "open" if _open(r) else "done"})
    return {"opened": r["text"], "id": r["id"]}


def render_opened(result: dict, args: dict) -> str:
    return f"Opened the to-do “{result['opened']}”."


async def complete_todo(h, todo: str) -> dict:
    r = await _find(h, todo)
    await _cancel(h, r["id"])
    return await _save(h, {**r, "status": "done", "completed": h.now().isoformat()})


async def reopen_todo(h, todo: str) -> dict:
    r = await _find(h, todo, done_first=True)
    r = {**r, "status": "open", "completed": None}
    # A repeat starts again; a one-off reminder only if its time is still ahead.
    if r.get("repeat"):
        r = await _remind(h, r, r["repeat"])
    elif r.get("at") and datetime.fromisoformat(r["at"]) > h.now():
        r = await _remind(h, r, {"at": r["at"]})
    return await _save(h, r)


async def change_reminder(h, todo: str, when: str) -> dict:
    r = await _find(h, todo)
    spec = None if when.strip().lower() in ("", "none", "off", "never") else parse_when(when, h.now())
    await _cancel(h, r["id"])
    r = {**r, "status": "open", "completed": None}
    r = await _remind(h, r, spec) if spec else {**r, "at": None, "repeat": None}
    return await _save(h, r)


async def snooze_reminder(h, todo: str, minutes: int = 10) -> dict:
    r = await _find(h, todo)
    if not 1 <= minutes <= 7 * 24 * 60:
        raise ToolError("Snooze for between 1 minute and a week.")
    now = h.now()
    spec = {"at": datetime.fromtimestamp(now.timestamp() + minutes * 60, now.tzinfo).replace(microsecond=0).isoformat()}
    if r.get("repeat") and _open(r):
        # A repeating reminder keeps its schedule; the snooze is a one-off extra.
        key = f"{r['id']}-snooze"
        await h.call("schedule.set", key=key, schedule=spec, payload={"id": r["id"], "snooze": True})
        return {"id": r["id"], "text": r["text"], "snoozed_until": human(datetime.fromisoformat(spec["at"]), now)}
    return await _save(h, await _remind(h, {**r, "status": "open", "completed": None}, spec))


async def edit_todo(h, todo: str, text: str) -> dict:
    r = await _find(h, todo)
    if not text.strip():
        raise ToolError("Say what needs doing.")
    return await _save(h, {**r, "text": text.strip()})


async def delete_todo(h, todo: str) -> dict:
    r = await _find(h, todo)
    await _cancel(h, r["id"])
    await h.call("db.delete", table=TABLE, key=r["id"])
    return {"deleted": r["text"]}


async def clear_done(h) -> dict:
    gone = [r for r in await _all(h) if not _open(r)]
    for r in gone:
        await h.call("db.delete", table=TABLE, key=r["id"])
    return {"cleared": len(gone)}


async def on_timer(h, payload: dict) -> None:
    r = await h.call("db.get", table=TABLE, key=payload["id"])
    if not r or not _open(r):
        return
    await h.call("notify", title="Reminder", text=r["text"])
    if not payload.get("snooze") and r.get("repeat"):
        nxt = await h.call("schedule.get", key=r["id"])
        if nxt and nxt.get("next_run"):
            now = h.now()
            await h.call("db.put", table=TABLE, key=r["id"], value={**r, "at": datetime.fromtimestamp(nxt["next_run"], now.tzinfo).isoformat()})


APP = App(
    id="reminders",
    name="To-dos",
    category="Productivity",
    icon="check",
    description="A to-do list, with optional reminders once or repeating.",
    keywords=("todo", "todos", "to-do", "to-dos", "to do list", "task list", "remind", "reminder", "reminders", "nudge", "alert me"),
    uses={"ui.open": {"panel": ["reminders"]}, "db.get": {}, "db.query": {}, "db.put": {}, "db.delete": {}, "schedule.set": {}, "schedule.get": {},
          "schedule.cancel": {}, "notify": {}},
    tools=[
        Tool("add_todo", "Add a new to-do. Use for 'remind me to…' and 'set a reminder to…'; give 'when' only if a time was said.", add_todo,
             {"text": {"type": "string", "description": "what needs doing"},
              "when": {"type": "string", "description": "the owner's own words for the reminder time, like 'at 4pm' or 'every monday at 9'"}}, ("text",)),
        Tool("list_todos", "List to-dos and their reminders.", list_todos,
             {"show": {"type": "string", "enum": ["open", "done", "all"]}}, render=render_list),
        Tool("open_todo", "Open one to-do: show it on screen.", open_todo,
             {"todo": {"type": "string", "description": "words from the to-do"}}, ("todo",), render=render_opened),
        Tool("complete_todo", "Mark a to-do as done.", complete_todo, {"todo": {"type": "string", "description": "words from the to-do"}}, ("todo",)),
        Tool("reopen_todo", "Mark a done to-do as open again (not done, uncomplete).", reopen_todo, {"todo": {"type": "string", "description": "words from the to-do"}}, ("todo",)),
        Tool("change_reminder", "Move or remove ('none') the reminder on a to-do that is already in the list.", change_reminder,
             {"todo": {"type": "string", "description": "words from the to-do"}, "when": {"type": "string", "description": "the owner's own words for the time"}}, ("todo", "when")),
        Tool("snooze_reminder", "Snooze a to-do's reminder for some minutes.", snooze_reminder,
             {"todo": {"type": "string", "description": "words from the to-do"}, "minutes": {"type": "integer"}}, ("todo",)),
        Tool("edit_todo", "Change the words of a to-do.", edit_todo,
             {"todo": {"type": "string", "description": "words from the to-do"}, "text": {"type": "string", "description": "the new words"}},
             ("todo", "text")),
        Tool("clear_done", "Delete every done to-do.", clear_done, {}, model=False),
        Tool("delete_todo", "Delete a to-do.", delete_todo, {"todo": {"type": "string", "description": "words from the to-do"}}, ("todo",)),
    ],
    on_timer=on_timer,
)
