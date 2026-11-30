"""Google Calendar: list, create, move and delete events, and find free time, across several Google accounts."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from atomic.core.api import App, Tool, ToolError, human, parse_when

CAL = "calendars/primary/events"


def day_range(text: str, now: datetime) -> tuple[datetime, datetime, str]:
    """'today', 'tomorrow', 'this week', 'next week', a weekday or a date -> (start, end, label)."""
    t = (text or "today").lower().strip()
    base = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if t in ("today", ""):
        return base, base + timedelta(days=1), "today"
    if t == "tomorrow":
        return base + timedelta(days=1), base + timedelta(days=2), "tomorrow"
    if t in ("this week", "week"):
        start = base - timedelta(days=base.weekday())
        return max(start, base), start + timedelta(days=7), "this week"
    if t == "next week":
        start = base - timedelta(days=base.weekday()) + timedelta(days=7)
        return start, start + timedelta(days=7), "next week"
    m = re.fullmatch(r"(?:next|coming) (\d+) days", t)
    if m:
        return base, base + timedelta(days=int(m.group(1))), f"the next {m.group(1)} days"
    try:
        spec = parse_when(t if re.search(r"\d|day|mon|tue|wed|thu|fri|sat|sun", t) else f"{t} 00:00", now)
        d = datetime.fromisoformat(spec["at"]).replace(hour=0, minute=0)
    except (ToolError, KeyError):
        try:
            d = datetime.fromisoformat(t).replace(tzinfo=now.tzinfo)
        except ValueError:
            raise ToolError(f"Say which day: today, tomorrow, this week, a weekday or a date. Got {text!r}.")
    return d, d + timedelta(days=1), d.strftime("%A %d %B")


def _start(e: dict) -> str:
    s = e.get("start") or {}
    return s.get("dateTime") or s.get("date") or ""


def _view(e: dict, now: datetime) -> dict:
    s, en = e.get("start") or {}, e.get("end") or {}
    if s.get("dateTime"):
        st, et = datetime.fromisoformat(s["dateTime"]), datetime.fromisoformat(en.get("dateTime", s["dateTime"]))
        when = f"{human(st.astimezone(now.tzinfo), now)}–{et.astimezone(now.tzinfo).strftime('%H:%M')}"
    else:
        when = f"{s.get('date')} (all day)"
    out = {"id": e["id"], "title": e.get("summary") or "(no title)", "when": when}
    if e.get("location"):
        out["where"] = e["location"]
    if e.get("attendees"):
        out["guests"] = [a.get("email") for a in e["attendees"]][:10]
    return out


async def _events(h, start: datetime, end: datetime, account: str | None, query: str | None = None) -> list[dict]:
    params = {"timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true", "orderBy": "startTime", "maxResults": 100}
    if query:
        params["q"] = query
    r = await h.call("google.calendar.read", path=CAL, params=params, account=account)
    return [e for e in r.get("items") or [] if e.get("status") != "cancelled"]


async def list_events(h, day: str = "today", account: str | None = None) -> dict:
    now = h.now()
    start, end, label = day_range(day, now)
    return {"range": label, "events": [_view(e, now) for e in await _events(h, start, end, account)]}


def render_events(result: dict, args: dict) -> str:
    if not result["events"]:
        return f"Nothing on your calendar {result['range']}." if result["range"] in ("today", "tomorrow", "this week", "next week") \
            else f"Nothing on your calendar on {result['range']}."
    lines = [f"- **{e['when']}** {e['title']}" + (f" ({e['where']})" if e.get("where") else "") for e in result["events"]]
    return f"Your calendar {result['range']}:\n" + "\n".join(lines)


async def _find(h, event: str, account: str | None) -> dict:
    now = h.now()
    items = await _events(h, now - timedelta(days=1), now + timedelta(days=60), account)
    q = event.lower().strip()
    for e in items:
        if e["id"] == event:
            return e
    hits = [e for e in items if q and q in (e.get("summary") or "").lower()]
    if not hits:
        raise ToolError(f"No upcoming event matches {event!r}. Upcoming: {'; '.join((e.get('summary') or '') for e in items[:8]) or 'none'}.")
    return hits[0]


def _times(when: str, minutes: int, now: datetime) -> tuple[datetime, datetime]:
    spec = parse_when(when, now)
    if "at" not in spec:
        raise ToolError("Give one time for the event, like 'tomorrow 3pm'. Repeating events are not supported yet.")
    st = datetime.fromisoformat(spec["at"])
    return st, st + timedelta(minutes=minutes)


async def create_event(h, title: str, when: str, minutes: int = 60, guests: list[str] | None = None, where: str = "",
                       account: str | None = None) -> dict:
    now = h.now()
    st, en = _times(when, minutes, now)
    body = {"summary": title, "start": {"dateTime": st.isoformat()}, "end": {"dateTime": en.isoformat()}}
    if where:
        body["location"] = where
    if guests:
        body["attendees"] = [{"email": g} for g in guests]
    e = await h.call("google.calendar.write", path=CAL, body=body, params={"sendUpdates": "all" if guests else "none"}, account=account,
                     what=f"Add {title} to the calendar, {human(st, now)}")
    return _view(e, now)


async def move_event(h, event: str, when: str, account: str | None = None) -> dict:
    now = h.now()
    e = await _find(h, event, account)
    s, en = e.get("start", {}), e.get("end", {})
    if not s.get("dateTime"):
        raise ToolError("All-day events cannot be moved to a time yet.")
    length = int((datetime.fromisoformat(en["dateTime"]) - datetime.fromisoformat(s["dateTime"])).total_seconds() // 60)
    st, ent = _times(when, length, now)
    body = {"start": {"dateTime": st.isoformat()}, "end": {"dateTime": ent.isoformat()}, "summary": e.get("summary")}
    r = await h.call("google.calendar.write", path=f"{CAL}/{e['id']}", method="PATCH", body=body,
                     params={"sendUpdates": "all" if e.get("attendees") else "none"}, account=account,
                     what=f"Move {e.get('summary')} to {human(st, now)}")
    return _view(r, now)


async def delete_event(h, event: str, account: str | None = None) -> dict:
    e = await _find(h, event, account)
    await h.call("google.calendar.delete", path=f"{CAL}/{e['id']}", account=account, what=f"Delete {e.get('summary')} ({_start(e)[:16]})")
    return {"deleted": e.get("summary")}


async def find_free_time(h, day: str = "today", minutes: int = 30, account: str | None = None) -> dict:
    now = h.now()
    start, end, label = day_range(day, now)
    day_from, day_to = 9, 18
    busy = []
    for e in await _events(h, start, end, account):
        s, en = e.get("start", {}), e.get("end", {})
        if s.get("dateTime"):
            busy.append((datetime.fromisoformat(s["dateTime"]).astimezone(now.tzinfo), datetime.fromisoformat(en["dateTime"]).astimezone(now.tzinfo)))
    slots = []
    d = start
    while d < end:
        lo, hi = d.replace(hour=day_from), d.replace(hour=day_to)
        cur = max(lo, now) if lo < now < hi else lo
        if cur.minute % 15:
            cur = cur.replace(second=0, microsecond=0) + timedelta(minutes=15 - cur.minute % 15)
        for bs, be in sorted(b for b in busy if b[1] > lo and b[0] < hi):
            if (bs - cur).total_seconds() >= minutes * 60:
                slots.append((cur, bs))
            cur = max(cur, be)
        if (hi - cur).total_seconds() >= minutes * 60:
            slots.append((cur, hi))
        d += timedelta(days=1)
    return {"range": label, "minutes": minutes, "free": [f"{human(a, now)}–{b.strftime('%H:%M')}" for a, b in slots[:12]]}


def render_free(result: dict, args: dict) -> str:
    if not result["free"]:
        return f"No free {result['minutes']}-minute slot between 9:00 and 18:00 {result['range']}."
    return f"Free {result['range']} (9:00–18:00):\n" + "\n".join(f"- {s}" for s in result["free"])


async def week(h, start: str, days: int = 7, account: str | None = None) -> dict:
    """Panel only: events from a date for some days."""
    now = h.now()
    st = datetime.fromisoformat(start).replace(tzinfo=now.tzinfo)
    evs = await _events(h, st, st + timedelta(days=days), account)
    return {"events": [{**_view(e, now), "start": _start(e), "end": (e.get("end") or {}).get("dateTime") or (e.get("end") or {}).get("date")} for e in evs]}


ACCOUNT = {"type": "string", "description": "which Google account; empty for the first"}
WHEN = {"type": "string", "description": "the owner's words, like 'tomorrow 3pm' or 'friday 10:30'"}

APP = App(
    id="gcal",
    name="Calendar",
    icon="calendar",
    description="Your Google Calendar: events, meetings and free time.",
    keywords=("calendar", "event", "events", "meeting", "meetings", "schedule", "appointment", "free time", "busy", "agenda"),
    private=True,
    uses={"google.calendar.read": {}, "google.calendar.write": {}, "google.calendar.delete": {}},
    tools=[
        Tool("list_events", "List calendar events for a day or week.", list_events,
             {"day": {"type": "string", "description": "today, tomorrow, this week, next week, a weekday or a date"}, "account": ACCOUNT},
             render=render_events),
        Tool("create_event", "Create a calendar event.", create_event,
             {"title": {"type": "string"}, "when": WHEN, "minutes": {"type": "integer", "description": "length, default 60"},
              "guests": {"type": "array", "items": {"type": "string"}, "description": "email addresses"}, "where": {"type": "string"}, "account": ACCOUNT},
             ("title", "when")),
        Tool("move_event", "Move a calendar event to a new time.", move_event,
             {"event": {"type": "string", "description": "words from the event title"}, "when": WHEN, "account": ACCOUNT}, ("event", "when")),
        Tool("delete_event", "Delete a calendar event.", delete_event,
             {"event": {"type": "string", "description": "words from the event title"}, "account": ACCOUNT}, ("event",)),
        Tool("find_free_time", "Find free time in the calendar.", find_free_time,
             {"day": {"type": "string"}, "minutes": {"type": "integer"}, "account": ACCOUNT}, render=render_free),
        Tool("week", "Events for the panel.", week, {"start": {"type": "string"}, "days": {"type": "integer"}, "account": ACCOUNT}, ("start",), model=False),
    ],
)
