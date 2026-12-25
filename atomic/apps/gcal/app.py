"""Google Calendar: list, search, create, move, edit, answer and delete events, including recurring and all-day events, across Google accounts."""
from __future__ import annotations

import asyncio
import re
import uuid
from datetime import date, datetime, timedelta

from atomic.core.api import Action, App, Denied, Item, Tool, ToolError, View, human, parse_when

CAL = "calendars/primary/events"
_BYDAY = {"mon": "MO", "tue": "TU", "wed": "WE", "thu": "TH", "fri": "FR", "sat": "SA", "sun": "SU"}
_HAS_TIME = re.compile(
    r"(T\d{1,2}:\d{2}|\b\d{1,2}(?::|\.)\d{2}|\b\d{1,2}\s*(?:am|pm|a\.m\.|p\.m\.)|\bat\s+\d{1,2}\b|"
    r"\b(?:morning|afternoon|evening|tonight|night|noon|midday|midnight)\b)",
    re.I,
)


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


def _new_meet() -> dict:
    """conferenceData asking Google to make a Meet link; the request also needs conferenceDataVersion=1."""
    return {"createRequest": {"requestId": uuid.uuid4().hex, "conferenceSolutionKey": {"type": "hangoutsMeet"}}}


def _view(e: dict, now: datetime) -> dict:
    s, en = e.get("start") or {}, e.get("end") or {}
    if s.get("dateTime"):
        st, et = datetime.fromisoformat(s["dateTime"]), datetime.fromisoformat(en.get("dateTime", s["dateTime"]))
        when = f"{human(st.astimezone(now.tzinfo), now)}–{et.astimezone(now.tzinfo).strftime('%H:%M')}"
    else:
        when = f"{s.get('date')} (all day)"
    out: dict = {"id": e["id"], "title": e.get("summary") or "(no title)", "when": when, "start": s.get("dateTime") or s.get("date") or ""}
    if e.get("location"):
        out["where"] = e["location"]
    if e.get("hangoutLink"):
        out["meet_link"] = e["hangoutLink"]
    if e.get("attendees"):
        out["guests"] = [a.get("email") for a in e["attendees"]][:10]
    if e.get("recurringEventId") or e.get("recurrence"):
        out["recurring"] = True
    if e.get("recurringEventId"):
        out["series_id"] = e["recurringEventId"]
    if e.get("recurrence"):
        out["recurrence"] = e["recurrence"]
    return out


async def _events(h, start: datetime, end: datetime, account: str | None, query: str | None = None) -> list[dict]:
    params = {"timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true", "orderBy": "startTime", "maxResults": 250}
    if query:
        params["q"] = query
    r = await h.call("google.calendar.read", path=CAL, params=params, account=account)
    return [e for e in r.get("items") or [] if e.get("status") != "cancelled"]


async def list_events(h, day: str = "today", account: str | None = None) -> dict:
    now = h.now()
    start, end, label = day_range(day, now)
    return {"range": label, "events": [_view(e, now) for e in await _events(h, start, end, account)]}


def render_events(result: dict, args: dict) -> View:
    if not result["events"]:
        rng = result["range"]
        empty = f"No events {rng}." if rng.startswith("matching") else f"Nothing on your calendar {rng}." \
            if rng in ("today", "tomorrow", "this week", "next week") else f"Nothing on your calendar on {rng}."
        return View(f"Your calendar {result['range']}", [], empty=empty, text=empty)
    lines = [
        f"- **{e['when']}** {e['title']}" + (" (recurring)" if e.get("recurring") else "") + (f" ({e['where']})" if e.get("where") else "")
        + (f" [Meet]({e['meet_link']})" if e.get("meet_link") else "")
        for e in result["events"]
    ]
    account = args.get("account")
    items = [Item(e["title"], meta=e["when"], detail=" · ".join(x for x in (e.get("where"), "recurring" if e.get("recurring") else None) if x),
                  link=e.get("meet_link", ""),
                  actions=[Action("Open", "open_event", event=e["id"], day=args.get("day"), account=account),
                           Action("Delete", "delete_event", confirm=True, event=e["id"], account=account)])
             for e in result["events"]]
    return View(f"Your calendar {result['range']}", items, text=f"Your calendar {result['range']}:\n" + "\n".join(lines))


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


async def open_event(h, event: str, day: str = "", account: str | None = None) -> dict:
    now = h.now()
    if day:
        start, end, label = day_range(day, now)
        q = event.lower().strip()
        hits = [e for e in await _events(h, start, end, account) if e["id"] == event or q in (e.get("summary") or "").lower()]
        if not hits:
            raise ToolError(f"No event matching {event!r} {label}.")
        e = hits[0]
    else:
        e = await _find(h, event, account)
    await h.call("ui.open", panel="gcal", params={"event": e["id"], "day": _start(e)[:10], **({"account": account} if account else {})})
    return {"opened": e.get("summary") or "(no title)", "id": e["id"], "when": _view(e, now)["when"]}


def render_opened_event(result: dict, args: dict) -> str:
    return f"Opened “{result['opened']}” ({result['when']})."


def _first_from_spec(spec: dict, now: datetime) -> tuple[datetime, str]:
    """Turn a recurring parse_when spec into (first_start, RRULE)."""
    if "daily" in spec:
        h, mi = map(int, spec["daily"].split(":"))
        st = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if st <= now:
            st += timedelta(days=1)
        return st, "RRULE:FREQ=DAILY"
    if "weekly" in spec:
        days = spec["weekly"] if isinstance(spec["weekly"], list) else [spec["weekly"]]
        h, mi = map(int, spec.get("time", "09:00").split(":"))
        byday = ",".join(_BYDAY[d[:3].lower()] for d in days)
        want_wd = {list(_BYDAY).index(d[:3].lower()) for d in days}
        for i in range(8):
            cand = (now + timedelta(days=i)).replace(hour=h, minute=mi, second=0, microsecond=0)
            if cand.weekday() in want_wd and cand > now:
                return cand, f"RRULE:FREQ=WEEKLY;BYDAY={byday}"
        raise ToolError("Could not find the next day for that weekly event.")
    if "every_minutes" in spec:
        mins = int(spec["every_minutes"])
        if mins % 1440 == 0:
            iv = max(1, mins // 1440)
            return now.replace(second=0, microsecond=0) + timedelta(days=iv), f"RRULE:FREQ=DAILY;INTERVAL={iv}"
        if mins % 60 == 0:
            iv = max(1, mins // 60)
            return now.replace(second=0, microsecond=0) + timedelta(hours=iv), f"RRULE:FREQ=HOURLY;INTERVAL={iv}"
    raise ToolError("For repeating calendar events, use daily, weekly, weekdays, monthly, yearly, or a weekday like 'every Monday at 9'.")


def _rrule(repeat: str, start_dt: date | datetime, now: datetime) -> str:
    r = (repeat or "").strip()
    if r.upper().startswith("RRULE:"):
        return r.upper()
    low = r.lower()
    if low in ("daily", "every day"):
        return "RRULE:FREQ=DAILY"
    if low in ("weekdays", "every weekday"):
        return "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"
    if low in ("weekends", "every weekend"):
        return "RRULE:FREQ=WEEKLY;BYDAY=SA,SU"
    if low in ("weekly", "every week"):
        code = list(_BYDAY.values())[start_dt.weekday()]
        return f"RRULE:FREQ=WEEKLY;BYDAY={code}"
    if low in ("monthly", "every month"):
        return "RRULE:FREQ=MONTHLY"
    if low in ("yearly", "annually", "every year"):
        return "RRULE:FREQ=YEARLY"
    m = re.fullmatch(r"every (\d+) (day|week|month|year)s?", low)
    if m:
        freq = {"day": "DAILY", "week": "WEEKLY", "month": "MONTHLY", "year": "YEARLY"}[m.group(2)]
        return f"RRULE:FREQ={freq};INTERVAL={int(m.group(1))}"
    spec = parse_when(low if low.startswith(("every", "each", "daily", "weekly")) else f"every {low}", now)
    _, rule = _first_from_spec(spec, now)
    return rule


def _date_for(when: str, now: datetime) -> date:
    w = (when or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", w):
        return date.fromisoformat(w)
    d, _, _ = day_range(w, now)
    return d.date()


def _times(when: str, minutes: int, now: datetime) -> tuple[datetime, datetime, list[str] | None]:
    spec = parse_when(when, now)
    if "at" in spec:
        st = datetime.fromisoformat(spec["at"])
        return st, st + timedelta(minutes=minutes), None
    st, rule = _first_from_spec(spec, now)
    return st, st + timedelta(minutes=minutes), [rule]


async def create_event(h, when: str, title: str = "Meeting", minutes: int = 60, guests: list[str] | None = None, where: str = "",
                       description: str = "", repeat: str = "", all_day: bool = False, meet: bool | None = None, account: str | None = None) -> dict:
    now = h.now()
    guests = await _emails(h, guests, f"guest on {title}")
    is_date_only = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", (when or "").strip()))
    if all_day or (is_date_only and not _HAS_TIME.search(when or "")):
        d = _date_for(when, now)
        days = max(1, (minutes + 1439) // 1440) if minutes and minutes >= 1440 else 1
        body: dict = {"summary": title, "start": {"date": d.isoformat()}, "end": {"date": (d + timedelta(days=days)).isoformat()}}
        rules = [_rrule(repeat, d, now)] if repeat else None
        what = f"Add all-day event {title} on {d.isoformat()}"
    else:
        st, en, rules = _times(when, minutes, now)
        if repeat:
            rules = [_rrule(repeat, st, now)]
        body = {"summary": title, "start": {"dateTime": st.isoformat()}, "end": {"dateTime": en.isoformat()}}
        what = f"Add {title} to the calendar, {human(st, now)}"
    if rules:
        body["recurrence"] = rules
        what += f" ({rules[0].removeprefix('RRULE:').lower()})"
    if where:
        body["location"] = where
    if description:
        body["description"] = description
    if guests:
        body["attendees"] = [{"email": g} for g in guests]
    params = {"sendUpdates": "all" if guests else "none"}
    if meet is None:   # inviting someone to a timed event with no place means a video call
        meet = bool(guests) and not where and "dateTime" in body["start"]
    if meet:
        body["conferenceData"] = _new_meet()
        params["conferenceDataVersion"] = 1
        what += " with Google Meet"
    e = await h.call("google.calendar.write", path=CAL, body=body, params=params, account=account, what=what)
    out = _view(e, now)
    new = await _remember(h, guests)
    return {**out, "new_contacts": new} if new else out


async def move_event(h, event: str, when: str, minutes: int | None = None, all_day: bool | None = None,
                     all_repeats: bool = False, account: str | None = None) -> dict:
    now = h.now()
    e = await _find(h, event, account)
    s, en = e.get("start", {}), e.get("end", {})
    was_timed = bool(s.get("dateTime"))
    has_time = bool(_HAS_TIME.search(when or ""))
    want_all_day = all_day if all_day is not None else (not was_timed and not has_time)

    target_id = (e.get("recurringEventId") if all_repeats else None) or e["id"]
    if want_all_day:
        span_days = 1 if was_timed else max(1, (date.fromisoformat(en["date"]) - date.fromisoformat(s["date"])).days)
        d = _date_for(when, now)
        start_obj = {"date": d.isoformat(), **({"dateTime": None} if was_timed else {})}
        end_obj = {"date": (d + timedelta(days=span_days)).isoformat(), **({"dateTime": None} if was_timed else {})}
        what = f"Move {e.get('summary')} to {d.isoformat()} (all day)"
    else:
        if was_timed:
            length = minutes or max(15, int((datetime.fromisoformat(en["dateTime"]) - datetime.fromisoformat(s["dateTime"])).total_seconds() // 60))
        else:
            length = minutes or 60
        st, ent, _ = _times(when, length, now)
        start_obj = {"dateTime": st.isoformat(), **({} if was_timed else {"date": None})}
        end_obj = {"dateTime": ent.isoformat(), **({} if was_timed else {"date": None})}
        what = f"Move {e.get('summary')} to {human(st, now)}"

    body = {"start": start_obj, "end": end_obj, "summary": e.get("summary")}
    r = await h.call("google.calendar.write", path=f"{CAL}/{target_id}", method="PATCH", body=body,
                     params={"sendUpdates": "all" if e.get("attendees") else "none"}, account=account, what=what)
    return _view(r, now)


async def search_events(h, query: str, account: str | None = None) -> dict:
    """Events whose title, place or description has these words, from a month back to a year ahead."""
    now = h.now()
    found = await _events(h, now - timedelta(days=30), now + timedelta(days=365), account, query=query)
    return {"range": f"matching “{query}”", "events": [_view(e, now) for e in found[:25]]}


RESPONSES = {"accept": "accepted", "decline": "declined", "maybe": "tentative"}


async def respond_to_event(h, event: str, response: str, all_repeats: bool = False, account: str | None = None) -> dict:
    e = await _find(h, event, account)
    status = RESPONSES.get(response.strip().lower())
    if not status:
        raise ToolError("Answer with accept, decline or maybe.")
    guests = e.get("attendees") or []
    me = next((a for a in guests if a.get("self")), None)
    if not me:
        raise ToolError(f"You are not a guest on {e.get('summary')}, so there is nothing to answer.")
    target_id = (e.get("recurringEventId") if all_repeats else None) or e["id"]
    body = {"attendees": [{**a, "responseStatus": status} if a.get("self") else a for a in guests]}
    r = await h.call("google.calendar.write", path=f"{CAL}/{target_id}", method="PATCH", body=body, params={"sendUpdates": "all"},
                     account=account, what=f"{response.strip().capitalize()} {e.get('summary')}")
    return {"event": e.get("summary"), "response": status, **({"series": True} if target_id != e["id"] else {})}


async def _emails(h, names: list[str] | str | None, purpose: str) -> list[str]:
    """Guests as addresses: names come from Contacts, and a partial match ("sam" for Samual) asks the owner first."""
    items = [names] if isinstance(names, str) else list(names or [])
    parts = [x.strip() for part in items for x in str(part).split(",") if x.strip()]
    return await h.call("contacts.resolve", names=parts, purpose=purpose) if parts else []


async def _remember(h, emails: list[str]) -> list[str]:
    """Save guests who are not contacts yet."""
    if not emails:
        return []
    try:
        return (await h.call("contacts.remember", addresses=emails))["added"]
    except (ToolError, Denied):
        return []


async def edit_event(h, event: str, title: str | None = None, where: str | None = None, description: str | None = None,
                     add_guests: list[str] | None = None, remove_guests: list[str] | None = None, meet: bool | None = None,
                     all_repeats: bool = False, account: str | None = None) -> dict:
    now = h.now()
    e = await _find(h, event, account)
    target_id = (e.get("recurringEventId") if all_repeats else None) or e["id"]
    body: dict = {}
    changes: list[str] = []
    if title is not None and title.strip() and title.strip() != e.get("summary"):
        body["summary"] = title.strip()
        changes.append(f"title “{title.strip()}”")
    if where is not None:
        body["location"] = where.strip()
        changes.append(f"place “{where.strip()}”" if where.strip() else "no place")
    if description is not None:
        body["description"] = description
        changes.append("new description" if description.strip() else "no description")
    if add_guests or remove_guests:
        guests = [a for a in e.get("attendees") or [] if a.get("email")]
        have = {a["email"].lower() for a in guests}
        added = [g for g in await _emails(h, add_guests, f"guest on {e.get('summary')}") if g.lower() not in have]
        drop = [x.strip().lower() for x in ([remove_guests] if isinstance(remove_guests, str) else remove_guests or []) if x.strip()]
        removed = [a["email"] for a in guests if any(d in a["email"].lower() for d in drop)]
        if drop and not removed:
            raise ToolError(f"No guest on {e.get('summary')} matches {', '.join(drop)}. "
                            f"Guests: {', '.join(a['email'] for a in guests) or 'none'}.")
        body["attendees"] = [a for a in guests if a["email"] not in removed] + [{"email": g} for g in added]
        if added:
            changes.append(f"invite {', '.join(added)}")
        if removed:
            changes.append(f"remove {', '.join(removed)}")
    params = {"sendUpdates": "all" if (e.get("attendees") or body.get("attendees")) else "none"}
    if meet is not None and meet != bool(e.get("hangoutLink")):
        body["conferenceData"] = _new_meet() if meet else None
        params["conferenceDataVersion"] = 1
        changes.append("add Google Meet" if meet else "remove Google Meet")
    if not body:
        raise ToolError("Nothing to change. Give a new title, where, description, guests or meet; "
                        "to change the time, use move_event.")
    what = f"Edit {'series ' if all_repeats and e.get('recurringEventId') else ''}{e.get('summary')}: {'; '.join(changes)}"
    r = await h.call("google.calendar.write", path=f"{CAL}/{target_id}", method="PATCH", body=body, params=params,
                     account=account, what=what)
    out = _view(r, now)
    new = await _remember(h, added) if add_guests else []
    return {**out, "new_contacts": new} if new else out


async def delete_event(h, event: str, all_repeats: bool = False, account: str | None = None) -> dict:
    e = await _find(h, event, account)
    target_id = (e.get("recurringEventId") if all_repeats else None) or e["id"]
    is_series = bool(all_repeats and e.get("recurringEventId"))
    what = f"Delete {'series ' if is_series else ''}{e.get('summary')} ({_start(e)[:16]})"
    await h.call("google.calendar.delete", path=f"{CAL}/{target_id}", account=account, what=what)
    return {"deleted": e.get("summary"), **({"series": True} if is_series else {})}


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


def _panel_event(e: dict, now: datetime, account: str | None = None) -> dict:
    s, en = e.get("start") or {}, e.get("end") or {}
    out = {
        **_view(e, now),
        "start": _start(e),
        "end": en.get("dateTime") or en.get("date") or "",
        "all_day": not s.get("dateTime"),
        "description": e.get("description") or "",
        "attendees": [{"email": a.get("email", ""), "status": a.get("responseStatus", "")} for a in e.get("attendees") or [] if a.get("email")],
        "organizer": (e.get("organizer") or {}).get("email") or "",
        "html_link": e.get("htmlLink") or "",
    }
    if account:
        out["account"] = account
    return out


def _aware(dt_str: str, now: datetime) -> datetime:
    dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=now.tzinfo)


def _event_sort_key(e: dict, now: datetime) -> tuple[float, int, str]:
    raw = e.get("start") or ""
    try:
        dt = _aware(raw, now) if "T" in raw else datetime.fromisoformat(raw[:10]).replace(tzinfo=now.tzinfo)
        ts = dt.timestamp()
    except ValueError:
        ts = 0.0
    return (ts, 0 if e.get("all_day") else 1, (e.get("title") or "").lower())


async def week(h, start: str, days: int = 7, account: str | None = None, accounts: list[str] | None = None) -> dict:
    """Panel only: events from a date for some days, optionally combined across accounts."""
    now = h.now()
    st = datetime.fromisoformat(start).replace(tzinfo=now.tzinfo)
    end = st + timedelta(days=days)
    target = list(dict.fromkeys(a for a in (accounts or []) if a))
    if not target:
        evs = await _events(h, st, end, account)
        return {"events": [_panel_event(e, now, account) for e in evs]}
    results = await asyncio.gather(*(_events(h, st, end, acc) for acc in target), return_exceptions=True)
    merged: list[dict] = []
    errors: list[dict] = []
    for acc, r in zip(target, results):
        if isinstance(r, Exception):
            errors.append({"account": acc, "error": str(r)})
            continue
        merged.extend(_panel_event(e, now, acc) for e in r)
    if errors and not merged and len(errors) == len(target):
        raise ToolError(errors[0]["error"])
    merged.sort(key=lambda e: _event_sort_key(e, now))
    out: dict = {"events": merged}
    if errors:
        out["errors"] = errors
    return out


async def get_event(h, id: str, account: str | None = None) -> dict:
    """Panel only: fetch one event (or master recurring event) by ID."""
    now = h.now()
    e = await h.call("google.calendar.read", path=f"{CAL}/{id}", account=account)
    return _panel_event(e, now)


async def save_event(h, title: str, start: str, end: str = "", all_day: bool = False, where: str = "",
                     description: str = "", guests: list[str] | None = None, repeat: str = "",
                     meet: bool = False, account: str | None = None) -> dict:
    """Panel only: create an event from exact form fields."""
    if not title.strip():
        raise ToolError("Give the event a title.")
    now = h.now()
    if all_day:
        sd = date.fromisoformat(start[:10])
        ed = date.fromisoformat(end[:10]) if end else (sd + timedelta(days=1))
        if ed <= sd:
            ed = sd + timedelta(days=1)
        body: dict = {"summary": title.strip(), "start": {"date": sd.isoformat()}, "end": {"date": ed.isoformat()}}
        rules = [_rrule(repeat, sd, now)] if repeat else None
    else:
        st = _aware(start, now)
        et = _aware(end, now) if end else (st + timedelta(hours=1))
        if et <= st:
            et = st + timedelta(minutes=30)
        body = {"summary": title.strip(), "start": {"dateTime": st.isoformat()}, "end": {"dateTime": et.isoformat()}}
        rules = [_rrule(repeat, st, now)] if repeat else None
    if rules:
        body["recurrence"] = rules
    if where.strip():
        body["location"] = where.strip()
    if description.strip():
        body["description"] = description.strip()
    clean_guests = [g.strip() for g in (guests or []) if g.strip()]
    if clean_guests:
        body["attendees"] = [{"email": g} for g in clean_guests]
    params = {"sendUpdates": "all" if clean_guests else "none"}
    if meet:
        body["conferenceData"] = _new_meet()
        params["conferenceDataVersion"] = 1
    e = await h.call("google.calendar.write", path=CAL, body=body, params=params,
                     account=account, what=f"Add {title.strip()}")
    return _panel_event(e, now)


async def update_event(h, id: str, title: str | None = None, start: str | None = None, end: str | None = None,
                       all_day: bool | None = None, where: str | None = None, description: str | None = None,
                       guests: list[str] | None = None, repeat: str | None = None,
                       meet: bool | None = None, account: str | None = None) -> dict:
    """Panel only: edit an existing event (or series master) by ID."""
    now = h.now()
    cur = await h.call("google.calendar.read", path=f"{CAL}/{id}", account=account)
    was_timed = bool((cur.get("start") or {}).get("dateTime"))
    want_all_day = all_day if all_day is not None else not was_timed
    body: dict = {}
    if title is not None:
        if not title.strip():
            raise ToolError("Give the event a title.")
        body["summary"] = title.strip()
    if start is not None:
        if want_all_day:
            sd = date.fromisoformat(start[:10])
            ed = date.fromisoformat(end[:10]) if end else (sd + timedelta(days=1))
            if ed <= sd:
                ed = sd + timedelta(days=1)
            body["start"] = {"date": sd.isoformat(), **({"dateTime": None} if was_timed else {})}
            body["end"] = {"date": ed.isoformat(), **({"dateTime": None} if was_timed else {})}
        else:
            st = _aware(start, now)
            et = _aware(end, now) if end else (st + timedelta(hours=1))
            if et <= st:
                et = st + timedelta(minutes=30)
            body["start"] = {"dateTime": st.isoformat(), **({} if was_timed else {"date": None})}
            body["end"] = {"dateTime": et.isoformat(), **({} if was_timed else {"date": None})}
    if where is not None:
        body["location"] = where.strip()
    if description is not None:
        body["description"] = description
    if guests is not None:
        body["attendees"] = [{"email": g.strip()} for g in guests if g.strip()]
    if repeat is not None:
        if repeat == "":
            if cur.get("recurrence"):
                body["recurrence"] = []
        else:
            ref_dt = date.fromisoformat(start[:10]) if (start and want_all_day) else (_aware(start, now) if start else now)
            body["recurrence"] = [_rrule(repeat, ref_dt, now)]
    params = {"sendUpdates": "all" if (guests or cur.get("attendees")) else "none"}
    if meet is not None and meet != bool(cur.get("hangoutLink")):
        body["conferenceData"] = _new_meet() if meet else None
        params["conferenceDataVersion"] = 1
    r = await h.call("google.calendar.write", path=f"{CAL}/{id}", method="PATCH", body=body, params=params, account=account,
                     what=f"Update {body.get('summary') or cur.get('summary', 'event')}")
    return _panel_event(r, now)


async def delete_panel_event(h, id: str, title: str = "", account: str | None = None) -> dict:
    """Panel only: delete an event (or series master) by ID."""
    await h.call("google.calendar.delete", path=f"{CAL}/{id}", account=account, what=f"Delete {title or id}")
    return {"deleted": id}


ACCOUNT = {"type": "string", "description": "which Google account; empty for the first"}
WHEN = {"type": "string", "description": "the owner's words, like 'tomorrow 3pm' or 'every monday at 9'"}

APP = App(
    id="gcal",
    name="Calendar",
    category="Productivity",
    icon="calendar",
    description="Your Google Calendar: events, meetings and free time.",
    keywords=("calendar", "event", "events", "meet", "meeting", "meetings", "schedule", "appointment", "free time", "busy", "agenda",
              "invite", "invitation", "rsvp"),
    private=True,
    uses={"ui.open": {"panel": ["gcal"]}, "google.calendar.read": {}, "google.calendar.write": {}, "google.calendar.delete": {}, "contacts.resolve": {}, "contacts.remember": {}},
    tools=[
        Tool("list_events", "List calendar events and meetings I have on a day or week.", list_events,
             {"day": {"type": "string", "description": "today, tomorrow, this week, next week, a weekday or a date"}, "account": ACCOUNT},
             render=render_events),
        Tool("open_event", "Open one calendar event on screen in the Calendar panel.", open_event,
             {"event": {"type": "string", "description": "words from the event title"},
              "day": {"type": "string", "description": "its day, only if said"}, "account": ACCOUNT}, ("event",), render=render_opened_event),
        Tool("create_event", "Create a new event; to schedule a meet with someone, this adds a Google Meet link.", create_event,
             {"title": {"type": "string", "description": "default Meeting"}, "when": WHEN,
              "minutes": {"type": "integer", "description": "length, default 60"},
              "guests": {"type": "array", "items": {"type": "string"}, "description": "email addresses or contact names"}, "where": {"type": "string"},
              "description": {"type": "string"},
              "repeat": {"type": "string", "description": "optional repeat: daily, weekly, weekdays, monthly, yearly"},
              "all_day": {"type": "boolean", "description": "true for an all-day event"},
              "meet": {"type": "boolean", "description": "true for a meet or video call; on by default with guests"},
              "account": ACCOUNT},
             ("when",)),
        Tool("move_event", "Move a calendar event to a new time or day.", move_event,
             {"event": {"type": "string", "description": "words from the event title"}, "when": WHEN,
              "minutes": {"type": "integer", "description": "optional duration when moving an all-day event to a time"},
              "all_day": {"type": "boolean", "description": "true to make all-day, false to give a time"},
              "all_repeats": {"type": "boolean", "description": "true to move every repeat, false for just one"}, "account": ACCOUNT},
             ("event", "when")),
        Tool("edit_event", "Rename a calendar event, add or remove its Google Meet link, invite or remove guests, or change its place or description (not its time).", edit_event,
             {"event": {"type": "string", "description": "words from the event title"},
              "title": {"type": "string", "description": "the new title"},
              "where": {"type": "string", "description": "the new place; empty to remove it"},
              "description": {"type": "string", "description": "the new description"},
              "add_guests": {"type": "array", "items": {"type": "string"}, "description": "email addresses or contact names to invite"},
              "remove_guests": {"type": "array", "items": {"type": "string"}, "description": "guests to take off, by email or name"},
              "meet": {"type": "boolean", "description": "true to add a Google Meet link, false to remove it"},
              "all_repeats": {"type": "boolean", "description": "true to change every repeat, false for just one"}, "account": ACCOUNT},
             ("event",)),
        Tool("delete_event", "Delete a calendar event.", delete_event,
             {"event": {"type": "string", "description": "words from the event title"},
              "all_repeats": {"type": "boolean", "description": "true to delete the whole repeating series"}, "account": ACCOUNT},
             ("event",)),
        Tool("search_events", "Find calendar events by words, on any date (for 'when is my…').", search_events,
             {"query": {"type": "string", "description": "words from the event title"}, "account": ACCOUNT}, ("query",), render=render_events),
        Tool("respond_to_event", "Answer a meeting request: accept, decline or maybe.", respond_to_event,
             {"event": {"type": "string", "description": "words from the event title"},
              "response": {"type": "string", "enum": ["accept", "decline", "maybe"]},
              "all_repeats": {"type": "boolean", "description": "true to answer for every repeat"}, "account": ACCOUNT}, ("event", "response")),
        Tool("find_free_time", "Find free time in the calendar.", find_free_time,
             {"day": {"type": "string"}, "minutes": {"type": "integer"}, "account": ACCOUNT}, render=render_free),
        Tool("week", "Events for the panel.", week,
             {"start": {"type": "string"}, "days": {"type": "integer"}, "account": ACCOUNT,
              "accounts": {"type": "array", "items": {"type": "string"}}}, ("start",), model=False, cache=True),
        Tool("get_event", "Event details for the panel.", get_event, {"id": {"type": "string"}, "account": ACCOUNT}, ("id",), model=False),
        Tool("save_event", "Create event from panel.", save_event,
             {"title": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"}, "all_day": {"type": "boolean"},
              "where": {"type": "string"}, "description": {"type": "string"}, "guests": {"type": "array", "items": {"type": "string"}},
              "repeat": {"type": "string"}, "meet": {"type": "boolean"}, "account": ACCOUNT}, ("title", "start"), model=False),
        Tool("update_event", "Update event from panel.", update_event,
             {"id": {"type": "string"}, "title": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"},
              "all_day": {"type": "boolean"}, "where": {"type": "string"}, "description": {"type": "string"},
              "guests": {"type": "array", "items": {"type": "string"}}, "repeat": {"type": "string"}, "meet": {"type": "boolean"},
              "account": ACCOUNT},
             ("id",), model=False),
        Tool("delete_panel_event", "Delete event from panel.", delete_panel_event,
             {"id": {"type": "string"}, "title": {"type": "string"}, "account": ACCOUNT}, ("id",), model=False),
    ],
)
