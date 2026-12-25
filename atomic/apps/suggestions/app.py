"""Suggestions: what Atomic noticed by itself and offers to do. The engine is atomic/proactive.py.

The model can list what is open (for "anything I should look at?"). Acting on, snoozing and dismissing a suggestion,
and the settings, belong to the owner in the panel and the Today screen.
"""
from __future__ import annotations

from atomic.core.api import App, Tool

ID = {"id": {"type": "string"}}


async def list_suggestions(h) -> list[dict]:
    return [{"id": s["id"], "title": s["title"], "detail": s["detail"], "urgency": s["urgency"], "can_do": s["ask"]}
            for s in await h.call("suggest.list")]


def render_list(result: list[dict], args: dict) -> str:
    if not result:
        return "Nothing needs you right now."
    return "Atomic noticed:\n" + "\n".join(
        f"- {'**' if s['urgency'] == 'urgent' else ''}{s['title']}{'**' if s['urgency'] == 'urgent' else ''}"
        + (f": {s['detail']}" if s["detail"] else "") for s in result)


async def all_suggestions(h, everything: bool = False) -> list[dict]:
    return await h.call("suggest.list", everything=everything)


async def set_status(h, id: str, status: str, minutes: int = 0, reason: str = "") -> dict:
    return await h.call("suggest.update", id=id, status=status, minutes=minutes, reason=reason)


async def act(h, id: str) -> dict:
    return await h.call("suggest.act", id=id)


async def state(h) -> dict:
    return await h.call("suggest.state")


async def configure(h, settings: dict) -> dict:
    return await h.call("suggest.configure", settings=settings)


async def save_notes(h, notes: str) -> dict:
    return await h.call("suggest.notes", notes=notes)


async def run_now(h) -> dict:
    return await h.call("suggest.run")


S = {"type": "string"}
APP = App(
    id="suggestions",
    name="Suggestions",
    category="Assistant",
    icon="spark",
    description="What Atomic noticed by itself in your mail, calendar and code, and offers to do.",
    keywords=("suggestion", "suggestions", "noticed", "proactive", "anything i should", "needs me", "need my attention"),
    private=True,
    uses={"suggest.list": {}, "suggest.state": {}, "suggest.update": {}, "suggest.act": {}, "suggest.configure": {},
          "suggest.notes": {}, "suggest.run": {}},
    tools=[
        Tool("list_suggestions", "List what Atomic noticed that needs my attention.", list_suggestions, render=render_list),
        Tool("all_suggestions", "Suggestions for the panel.", all_suggestions, {"everything": {"type": "boolean"}}, model=False),
        Tool("set_status", "Dismiss, snooze or reopen a suggestion.", set_status,
             {**ID, "status": {"type": "string", "enum": ["dismissed", "snoozed", "done", "open"]}, "minutes": {"type": "integer"},
              "reason": S}, ("id", "status"), model=False),
        Tool("act", "Do what a suggestion offers, in a new chat.", act, ID, ("id",), model=False),
        Tool("state", "Settings and recent looks.", state, model=False),
        Tool("configure", "Change the settings.", configure, {"settings": {"type": "object"}}, ("settings",), model=False),
        Tool("save_notes", "Change what Atomic knows about the owner.", save_notes, {"notes": S}, ("notes",), model=False),
        Tool("run_now", "Look for suggestions now.", run_now, model=False),
    ],
)
