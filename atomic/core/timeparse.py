"""Human phrases to schedules, in code, because a 4B model is poor at date arithmetic.

Tools take the owner's own words ("in 20 minutes", "at 4", "tomorrow 9am", "every Monday at 9") and this does the maths.
parse_when returns a timer schedule (see core.timers): {"at": iso} or a recurring spec.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from .errors import ToolError
from .timers import validate

DAYS = {"monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2, "thursday": 3, "thu": 3, "thur": 3,
        "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6}
SHORT = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_RE = "|".join(sorted(DAYS, key=len, reverse=True))
UNITS = {"second": 1 / 60, "sec": 1 / 60, "s": 1 / 60, "minute": 1, "min": 1, "m": 1, "hour": 60, "hr": 60, "h": 60,
         "day": 1440, "d": 1440, "week": 10080, "wk": 10080, "w": 10080}
PARTS = {"morning": (9, 0), "afternoon": (14, 0), "evening": (18, 0), "tonight": (20, 0), "night": (21, 0)}
UNIT_RE = r"(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|wks?|[smhdw])"
HELP = "Say when like: in 20 minutes, at 4pm, tomorrow 9am, friday 17:00, every monday at 9, every 2 hours, daily at 8."


def _unit(u: str) -> float:
    u = u.lower()
    return UNITS.get(u) or UNITS.get(u.rstrip("s")) or UNITS[u[0]]


def _time(text: str) -> tuple[int, int] | None:
    """A clock time in the text. A bare number counts only after "at"; "at 4" means 4 pm (no one sets 4 am reminders by accident)."""
    for word, hm in PARTS.items():
        if re.search(rf"\b{word}\b", text):
            hm_found = _clock_in(text)
            return hm_found or hm
    if re.search(r"\bnoon\b|\bmidday\b", text):
        return 12, 0
    if re.search(r"\bmidnight\b", text):
        return 0, 0
    return _clock_in(text)


def _clock_in(text: str) -> tuple[int, int] | None:
    m = re.search(r"\b(\d{1,2})(?::|\.)(\d{2})\s*(am|pm|a\.m\.|p\.m\.)?", text) or re.search(r"\b(\d{1,2})()\s*(am|pm|a\.m\.|p\.m\.)", text) \
        or re.search(r"\bat\s+(\d{1,2})()()\b(?!\s*(?:" + UNIT_RE[1:-1] + r")\b)", text)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(".", "")
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    elif not ap and not m.group(2) and 1 <= h <= 7:
        h += 12
    if not (0 <= h < 24 and 0 <= mi < 60):
        raise ToolError(f"{m.group(0).strip()} is not a time. {HELP}")
    return h, mi


def parse_when(text: str, now: datetime) -> dict:
    """Parse relative to now (an aware datetime). Returns a timer schedule or raises ToolError."""
    raw = (text or "").strip()
    t = re.sub(r"\s+", " ", raw.lower()).strip(" .,!")
    t = re.sub(r"^(remind me |please |on )", "", t)
    if not t:
        raise ToolError(HELP)
    if re.fullmatch(r"[\d*/,\-]+( [\d*/,\-a-z?]+){4}", t):
        return validate({"cron": t})

    # recurring
    m = re.fullmatch(rf"(?:every|each) (\d+|other) ?{UNIT_RE}", t)
    if m:
        n = 2 if m.group(1) == "other" else int(m.group(1))
        mins = n * _unit(m.group(2))
        if mins < 1:
            raise ToolError("The shortest repeat is every minute.")
        return {"every_minutes": int(mins)}
    m = re.fullmatch(r"(?:every|each) (minute|hour|day|week)", t) or re.fullmatch(r"(hourly)", t)
    if m and m.group(1) in ("minute", "hour", "hourly"):
        return {"every_minutes": 1 if m.group(1) == "minute" else 60}
    m = re.fullmatch(rf"(?:every|each) ?(day|weekday|weekend|{DAY_RE})s?(?:(?: and | ?, ?)({DAY_RE})s?)*(?: (.*))?|daily(?: (.*))?|weekly(?: on ({DAY_RE}))?(?: (.*))?", t)
    if m:
        rest = m.group(3) or m.group(4) or m.group(6) or ""
        hm = _time(rest) if rest else None
        if rest and hm is None:
            raise ToolError(f"I could not read a time in {rest!r}. {HELP}")
        h, mi = hm or (9, 0)
        hhmm = f"{h:02d}:{mi:02d}"
        if t.startswith("daily") or m.group(1) == "day":
            return {"daily": hhmm}
        if t.startswith("weekly"):
            return {"weekly": [SHORT[DAYS[m.group(5)]] if m.group(5) else SHORT[now.weekday()]], "time": hhmm}
        if m.group(1) == "weekday":
            return {"weekly": SHORT[:5], "time": hhmm}
        if m.group(1) == "weekend":
            return {"weekly": SHORT[5:], "time": hhmm}
        days = [SHORT[DAYS[d]] for d in re.findall(rf"\b({DAY_RE})s?\b", t.split(" at ")[0])]
        return {"weekly": sorted(set(days), key=SHORT.index), "time": hhmm}

    # one-off
    try:
        iso = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        iso = iso if iso.tzinfo else iso.replace(tzinfo=now.tzinfo)
        return _future({"at": iso.isoformat()}, now)
    except ValueError:
        pass
    m = re.fullmatch(rf"(?:in )?(\d+|an?|half an?) ?{UNIT_RE}(?: from now)?", t)
    if m and (t.startswith("in ") or m.group(1)[0].isdigit()):
        n = 1 if m.group(1) in ("a", "an") else 0.5 if m.group(1).startswith("half") else int(m.group(1))
        return _future({"at": (now + timedelta(minutes=n * _unit(m.group(2)))).replace(microsecond=0).isoformat()}, now)
    m = re.fullmatch(r"in (\d+) ?(?:hours?|hrs?|h),? (?:and )?(\d+) ?(?:minutes?|mins?|m)", t)
    if m:
        return _future({"at": (now + timedelta(hours=int(m.group(1)), minutes=int(m.group(2)))).replace(microsecond=0).isoformat()}, now)

    hm = _time(t)
    base = now.replace(second=0, microsecond=0)
    day = None
    if re.search(r"\btomorrow\b", t):
        day = (base + timedelta(days=1)).date()
    elif re.search(r"\b(today|tonight|this (morning|afternoon|evening))\b", t):
        day = base.date()
    elif dm := re.search(rf"\b(next |this )?({DAY_RE})\b", t):
        ahead = (DAYS[dm.group(2)] - base.weekday()) % 7
        if ahead == 0 and (dm.group(1) == "next " or hm is None or (base.hour, base.minute) >= hm):
            ahead = 7
        day = (base + timedelta(days=ahead)).date()
    elif re.search(r"\bnext week\b", t):
        day = (base + timedelta(days=7 - base.weekday())).date()
    elif dm := re.search(r"\b(\d{1,2}) (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* (\d{1,2})\b", t):
        months = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
        d = int(dm.group(1) or dm.group(4))
        mo = months.index(dm.group(2) or dm.group(3)) + 1
        y = base.year
        try:
            cand = base.replace(year=y, month=mo, day=d)
            if (cand.date(), hm or (9, 0)) < (base.date(), (base.hour, base.minute)):
                cand = cand.replace(year=y + 1)
        except ValueError:
            raise ToolError(f"{dm.group(0)} is not a date.")
        day = cand.date()
    if day is None and hm is None:
        raise ToolError(f"I could not understand {raw!r}. {HELP}")
    hm = hm or (9, 0)
    if day is None:
        day = base.date() if (base.hour, base.minute) < hm else (base + timedelta(days=1)).date()
    dt = datetime(day.year, day.month, day.day, hm[0], hm[1], tzinfo=now.tzinfo)
    return _future({"at": dt.isoformat()}, now)


def _future(spec: dict, now: datetime) -> dict:
    when = datetime.fromisoformat(spec["at"])
    if when <= now:
        raise ToolError(f"{when.strftime('%a %d %b %H:%M')} has already passed.")
    return spec


def human(when: datetime, now: datetime) -> str:
    """'today 17:00', 'tomorrow 09:00', 'Friday 15:00', 'Mon 12 Jan 15:00'."""
    d = (when.date() - now.date()).days
    clock = when.strftime("%H:%M")
    if d == 0:
        return f"today {clock}"
    if d == 1:
        return f"tomorrow {clock}"
    if d == -1:
        return f"yesterday {clock}"
    if 1 < d < 7:
        return when.strftime("%A ") + clock
    return when.strftime("%a %d %b ") + clock
