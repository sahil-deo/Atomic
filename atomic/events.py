"""One event bus for the browser: run progress, approvals, interface changes, notifications."""
from __future__ import annotations

import asyncio
import json
import time
import uuid


class Bus:
    KEEP = 50   # notifications kept for the top bar's list

    def __init__(self, db=None):
        self.db = db
        self.subs: set[asyncio.Queue] = set()
        self.desktop_subs: set[asyncio.Queue] = set()   # pages allowed to show desktop notifications
        self.level = lambda app: "all"   # the owner's choice for an app's notifications: "all", "bell" or "off"
        self.sound = lambda: "default"     # the owner's choice of notification sound

    def notifications(self) -> list[dict]:
        """Newest first."""
        return self.db.kv_get("notifications", []) if self.db else []

    def mark_notifications(self, clear: bool = False) -> None:
        """Mark all as read, or remove them all, and tell every open page."""
        if self.db:
            self.db.kv_set("notifications", [] if clear else [{**n, "read": True} for n in self.notifications()])
            self.publish("notifications", items=self.notifications())

    def publish(self, kind: str, **data) -> None:
        if kind == "notification":
            if not data.pop("always", False) and self.level(data.get("app")) == "off":
                return
            # Kept, so one that arrives while no page is open is still seen later.
            data = {**data, "id": uuid.uuid4().hex[:8], "at": time.time(), "read": False}
            if self.db:
                self.db.kv_set("notifications", [data, *self.notifications()][:self.KEEP])
        msg = json.dumps({"kind": kind, **data})
        for q in list(self.subs):
            if q.qsize() < 2000:
                q.put_nowait(msg)

    def subscribe(self, desktop: bool = False) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self.subs.add(q)
        if desktop:
            self.desktop_subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subs.discard(q)
        self.desktop_subs.discard(q)
