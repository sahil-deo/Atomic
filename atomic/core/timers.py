"""Atomic's own scheduler: timers that survive restarts, checked inside the server (no cron, launchd or Task Scheduler).

A schedule is one of:
  {"at": "2026-12-01T16:00:00+01:00"}             once
  {"every_minutes": 30}                              every N minutes (hours are N*60)
  {"daily": "08:00"}                                 every day at a time
  {"weekly": ["mon", "fri"], "time": "09:00"}        on weekdays at a time
  {"cron": "0 8 * * 1-5"}                            cron syntax
Optional: "skip_missed": true (do not run once on start for runs missed while closed).
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta

from ..db import new_id
from .errors import ToolError

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS timers (
  id TEXT PRIMARY KEY, owner TEXT NOT NULL, key TEXT NOT NULL, project TEXT, schedule TEXT NOT NULL,
  payload TEXT NOT NULL, next_run REAL, last_run REAL, paused INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
  UNIQUE(owner, key));
"""


def _hm(s: str) -> tuple[int, int]:
    try:
        h, m = s.strip().split(":")
        h, m = int(h), int(m)
        assert 0 <= h < 24 and 0 <= m < 60
        return h, m
    except Exception:
        raise ToolError(f"Times are HH:MM, like 08:30. Got {s!r}.")


def validate(spec: dict) -> dict:
    kinds = [k for k in ("at", "every_minutes", "daily", "weekly", "cron") if k in spec]
    if len(kinds) != 1:
        raise ToolError("A schedule needs exactly one of: at, every_minutes, daily, weekly, cron.")
    k = kinds[0]
    if k == "at":
        try:
            datetime.fromisoformat(spec["at"])
        except (TypeError, ValueError):
            raise ToolError("'at' must be a date and time like 2026-12-01T16:00.")
    elif k == "every_minutes":
        if not isinstance(spec["every_minutes"], (int, float)) or spec["every_minutes"] < 1:
            raise ToolError("every_minutes must be 1 or more.")
    elif k == "daily":
        _hm(spec["daily"])
    elif k == "weekly":
        days = spec["weekly"] if isinstance(spec["weekly"], list) else [spec["weekly"]]
        if not days or any(str(d)[:3].lower() not in DAYS for d in days):
            raise ToolError("weekly takes day names like mon, tue.")
        _hm(spec.get("time", "09:00"))
    elif k == "cron":
        from cronsim import CronSim, CronSimError
        try:
            CronSim(spec["cron"], datetime.now())
        except CronSimError as e:
            raise ToolError(f"Bad cron expression: {e}")
    return spec


def next_time(spec: dict, after: datetime) -> datetime | None:
    """The first run strictly after `after` (an aware datetime), or None if there is no more."""
    if "at" in spec:
        t = datetime.fromisoformat(spec["at"])
        if t.tzinfo is None:
            t = t.replace(tzinfo=after.tzinfo)
        return t if t > after else None
    if "every_minutes" in spec:
        return after + timedelta(minutes=float(spec["every_minutes"]))
    if "daily" in spec:
        h, m = _hm(spec["daily"])
        t = after.replace(hour=h, minute=m, second=0, microsecond=0)
        return t if t > after else t + timedelta(days=1)
    if "weekly" in spec:
        days = spec["weekly"] if isinstance(spec["weekly"], list) else [spec["weekly"]]
        want = {DAYS.index(str(d)[:3].lower()) for d in days}
        h, m = _hm(spec.get("time", "09:00"))
        for i in range(8):
            t = (after + timedelta(days=i)).replace(hour=h, minute=m, second=0, microsecond=0)
            if t.weekday() in want and t > after:
                return t
        return None
    if "cron" in spec:
        from cronsim import CronSim
        return next(CronSim(spec["cron"], after.replace(second=0, microsecond=0)))
    return None


def describe(spec: dict) -> str:
    if "at" in spec:
        return "once at " + datetime.fromisoformat(spec["at"]).strftime("%a %d %b %H:%M")
    if "every_minutes" in spec:
        n = spec["every_minutes"]
        return f"every {int(n // 60)} hours" if n % 60 == 0 and n >= 60 else f"every {n} minutes"
    if "daily" in spec:
        return f"daily at {spec['daily']}"
    if "weekly" in spec:
        days = spec["weekly"] if isinstance(spec["weekly"], list) else [spec["weekly"]]
        return f"{', '.join(d[:3].title() for d in days)} at {spec.get('time', '09:00')}"
    return f"cron {spec.get('cron')}"


class Timers:
    """Fires due timers. owner is "app:<id>" or "job"; the core routes each firing to its handler."""

    def __init__(self, core, on_fire):
        self.core = core
        self.db = core.db
        self.db.conn.executescript(SCHEMA)
        self.on_fire = on_fire          # async (row: dict, missed: bool)
        self.task: asyncio.Task | None = None
        self.wake = asyncio.Event()

    def set(self, owner: str, key: str, spec: dict, payload: dict, project: str | None = None) -> dict:
        validate(spec)
        now = self.core.now()
        nxt = next_time(spec, now)
        if nxt is None:
            raise ToolError("That time has already passed.")
        old = self.get(owner, key)
        tid = old["id"] if old else new_id()
        self.db.x("INSERT OR REPLACE INTO timers (id, owner, key, project, schedule, payload, next_run, last_run, paused, created) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (tid, owner, key, project, json.dumps(spec), json.dumps(payload), nxt.timestamp(),
                   old["last_run"] if old else None, 0, old["created"] if old else time.time()))
        self.wake.set()
        return self.get(owner, key)

    def _row(self, r: dict) -> dict:
        r["schedule"] = json.loads(r["schedule"])
        r["payload"] = json.loads(r["payload"])
        r["paused"] = bool(r["paused"])
        r["describe"] = describe(r["schedule"])
        return r

    def get(self, owner: str, key: str) -> dict | None:
        rows = self.db.q("SELECT * FROM timers WHERE owner=? AND key=?", (owner, key))
        return self._row(rows[0]) if rows else None

    def list(self, owner: str | None = None) -> list[dict]:
        if owner:
            rows = self.db.q("SELECT * FROM timers WHERE owner=? ORDER BY next_run", (owner,))
        else:
            rows = self.db.q("SELECT * FROM timers ORDER BY next_run")
        return [self._row(r) for r in rows]

    def cancel(self, owner: str, key: str) -> bool:
        return self.db.x("DELETE FROM timers WHERE owner=? AND key=?", (owner, key)) > 0

    def pause(self, owner: str, key: str, paused: bool) -> bool:
        return self.db.x("UPDATE timers SET paused=? WHERE owner=? AND key=?", (int(paused), owner, key)) > 0

    def restore(self, row: dict) -> None:
        self.db.x("INSERT OR REPLACE INTO timers (id, owner, key, project, schedule, payload, next_run, last_run, paused, created) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (row["id"], row["owner"], row["key"], row["project"], json.dumps(row["schedule"]), json.dumps(row["payload"]),
                   row["next_run"], row["last_run"], int(row["paused"]), row["created"]))
        self.wake.set()

    async def tick(self, startup: bool = False) -> int:
        """Fire everything due. On startup, a missed recurring run fires once, then the schedule moves on."""
        now = self.core.now()
        due = self.db.q("SELECT * FROM timers WHERE paused=0 AND next_run IS NOT NULL AND next_run<=?", (now.timestamp(),))
        fired = 0
        for r in map(self._row, due):
            missed = startup and r["next_run"] < now.timestamp() - 120
            nxt = next_time(r["schedule"], now)
            if nxt is None:
                self.db.x("DELETE FROM timers WHERE id=?", (r["id"],))
            else:
                self.db.x("UPDATE timers SET next_run=?, last_run=? WHERE id=?", (nxt.timestamp(), now.timestamp(), r["id"]))
            if missed and r["schedule"].get("skip_missed"):
                continue
            fired += 1
            asyncio.ensure_future(self._fire(r, missed))
        return fired

    async def _fire(self, row: dict, missed: bool) -> None:
        try:
            await self.on_fire(row, missed)
        except Exception as e:
            self.core.bus.publish("notification", title="A scheduled item failed", text=f"{row['key']}: {e}"[:200])

    async def loop(self) -> None:
        await self.tick(startup=True)
        while True:
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), 15)
            except asyncio.TimeoutError:
                pass
            await self.tick()

    def start(self) -> None:
        self.task = asyncio.ensure_future(self.loop())
