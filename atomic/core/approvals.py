"""Approval cards: anything that sends, deletes, runs commands or cannot be undone waits for the owner."""
from __future__ import annotations

import asyncio
import time

from ..db import new_id
from ..events import Bus
from .errors import Denied


class Approvals:
    def __init__(self, bus: Bus):
        self.bus = bus
        self.cards: dict[str, dict] = {}
        self.futures: dict[str, asyncio.Future] = {}
        self.auto = lambda run: False   # the core sets this: is auto-approve on for the run's chat

    def pending(self, conversation: str | None = None) -> list[dict]:
        return [c for c in self.cards.values() if c["status"] == "waiting" and (conversation is None or c["conversation"] == conversation)]

    async def ask(self, run, *, tool: str, app: str | None, text: str, effect: str, detail: dict | None = None) -> None:
        """Show a card and wait. Raises Denied if the owner says no or the run is stopped."""
        card = {"id": new_id(), "conversation": run.conversation if run else None, "run": run.id if run else None,
                "surface": getattr(run, "surface", None), "tool": tool, "app": app, "text": text, "effect": effect, "detail": detail or {},
                "untrusted": list(run.untrusted) if run else [], "status": "waiting", "created": time.time()}
        if self.auto(run):
            # Shown in the chat as an approved card, so the owner still sees what ran. Nothing waits or notifies.
            card.update(status="approved", auto=True)
            self.cards[card["id"]] = card
            run.emit("approval", card=card)
            return
        fut = asyncio.get_running_loop().create_future()
        self.cards[card["id"]] = card
        self.futures[card["id"]] = fut
        if run:
            run.waiting = True
            run.emit("approval", card=card)
        self.bus.publish("approval", card=card)
        if run is not None and getattr(run, "origin", "") == "job":
            from .notify import notify_owner   # a scheduled job is waiting: tell the owner outside the browser too
            asyncio.ensure_future(notify_owner(self.bus, "Atomic is waiting for your approval", text[:150],
                                               app=app, conversation=run.conversation, always=True))
        try:
            if run:
                stop = asyncio.ensure_future(run.cancelled.wait())
                done, _ = await asyncio.wait({fut, stop}, return_when=asyncio.FIRST_COMPLETED)
                stop.cancel()
                if fut not in done:
                    self._settle(card, "cancelled")
                    raise Denied("Stopped while waiting for approval.")
            else:
                await fut
        finally:
            if run:
                run.waiting = False
        if not fut.result():
            raise Denied(f"The owner denied this: {text}")

    def resolve(self, card_id: str, approved: bool) -> bool:
        card = self.cards.get(card_id)
        fut = self.futures.get(card_id)
        if not card or card["status"] != "waiting" or not fut or fut.done():
            return False
        fut.set_result(approved)
        self._settle(card, "approved" if approved else "denied")
        return True

    def _settle(self, card: dict, status: str) -> None:
        card["status"] = status
        self.bus.publish("approval_done", id=card["id"], conversation=card["conversation"], status=status)
        # Keep only recent history.
        if len(self.cards) > 500:
            for cid in [k for k, c in self.cards.items() if c["status"] != "waiting"][:250]:
                self.cards.pop(cid, None)
                self.futures.pop(cid, None)
