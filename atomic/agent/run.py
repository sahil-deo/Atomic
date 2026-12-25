"""A run: one turn of the agent in one conversation, with its live event log and budgets."""
from __future__ import annotations

import asyncio
import time

from ..db import new_id
from ..events import Bus


class Cancelled(Exception):
    pass


class BudgetExceeded(Exception):
    pass


class Run:
    def __init__(self, conversation: str, bus: Bus, budgets: dict, project: str | None = None):
        self.id = new_id()
        self.conversation = conversation
        self.project = project
        self.bus = bus
        self.budgets = budgets
        self.events: list[dict] = []
        self.status = "running"
        self.started = time.monotonic()
        self.model_calls = 0
        self.tool_calls = 0
        self.cancelled = asyncio.Event()
        # Untrusted content read during this run: [{"source": "...", "what": "..."}]
        self.untrusted: list[dict] = []
        # Tools called so far, for duplicate-call guards and answer checking.
        self.calls: list[dict] = []
        self.task: asyncio.Task | None = None
        # Undo records produced by this run, newest last.
        self._wait_started: float | None = None
        self._waited = 0.0          # time spent waiting for the owner does not count against wall_seconds
        self.granted = False        # set by an automation while a step the owner pre-approved is running
        self.surface: str | None = None     # the interface it was asked from, "gui" or "tui"; None for background work
        self.read_only = False      # a background pass: any effect other than reading is refused

    @property
    def waiting(self) -> bool:
        return self._wait_started is not None

    @waiting.setter
    def waiting(self, on: bool) -> None:
        if on and self._wait_started is None:
            self._wait_started = time.monotonic()
        elif not on and self._wait_started is not None:
            self._waited += time.monotonic() - self._wait_started
            self._wait_started = None

    def emit(self, kind: str, **data) -> None:
        ev = {"kind": kind, **data}
        self.events.append(ev)
        self.bus.publish("run", conversation=self.conversation, run=self.id, event=ev, n=len(self.events))

    def check(self) -> None:
        if self.cancelled.is_set():
            raise Cancelled()
        if time.monotonic() - self.started - self._waited > self.budgets["wall_seconds"]:
            raise BudgetExceeded(f"This took longer than {self.budgets['wall_seconds']} seconds, so I stopped.")

    def count_model_call(self) -> None:
        self.model_calls += 1
        if self.model_calls > self.budgets["model_calls"]:
            raise BudgetExceeded(f"I reached the limit of {self.budgets['model_calls']} model calls for one request, so I stopped.")

    def count_tool_call(self) -> None:
        self.tool_calls += 1
        if self.tool_calls > self.budgets["tool_calls"]:
            raise BudgetExceeded(f"I reached the limit of {self.budgets['tool_calls']} tool calls for one request, so I stopped.")

    def mark_untrusted(self, source: str, what: str) -> None:
        if not any(u["source"] == source and u["what"] == what for u in self.untrusted):
            self.untrusted.append({"source": source, "what": what})
            self.emit("untrusted", source=source, what=what)

    def summary(self) -> dict:
        return {"id": self.id, "conversation": self.conversation, "status": self.status, "waiting": self.waiting,
                "events": self.events}
