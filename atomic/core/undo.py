"""Undo for local writes that run without a card (a reminder, a layout change, a note edit)."""
from __future__ import annotations

import time
from typing import Awaitable, Callable

from ..db import new_id
from ..events import Bus


class Undo:
    def __init__(self, bus: Bus):
        self.bus = bus
        self.records: dict[str, dict] = {}
        self.order: list[str] = []

    def add(self, label: str, fn: Callable[[], Awaitable[None]], conversation: str | None = None) -> str:
        uid = new_id()
        self.records[uid] = {"id": uid, "label": label, "fn": fn, "conversation": conversation, "time": time.time(), "done": False}
        self.order.append(uid)
        if len(self.order) > 300:
            self.records.pop(self.order.pop(0), None)
        self.bus.publish("undo_added", id=uid, label=label, conversation=conversation)
        return uid

    def last(self, conversation: str | None = None) -> dict | None:
        for uid in reversed(self.order):
            r = self.records.get(uid)
            if r and not r["done"] and (conversation is None or r["conversation"] == conversation):
                return r
        return None

    async def undo(self, uid: str | None = None, conversation: str | None = None) -> str | None:
        r = self.records.get(uid) if uid else self.last(conversation)
        if not r or r["done"]:
            return None
        await r["fn"]()
        r["done"] = True
        self.bus.publish("undone", id=r["id"], label=r["label"])
        return r["label"]
