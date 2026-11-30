"""One event bus for the browser: run progress, approvals, interface changes, notifications."""
from __future__ import annotations

import asyncio
import json


class Bus:
    def __init__(self):
        self.subs: set[asyncio.Queue] = set()

    def publish(self, kind: str, **data) -> None:
        msg = json.dumps({"kind": kind, **data})
        for q in list(self.subs):
            if q.qsize() < 2000:
                q.put_nowait(msg)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self.subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subs.discard(q)
