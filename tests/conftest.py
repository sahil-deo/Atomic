from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from atomic.agent.providers.base import Provider
from atomic.agent.run import Run

# A fixed clock: Tuesday 1 December 2026, 10:30 at UTC+1. Tests never read the real date or time zone.
NOW = datetime(2026, 12, 1, 10, 30, tzinfo=timezone(timedelta(hours=1)))


@pytest.fixture
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("ATOMIC_HOME", str(tmp_path))
    monkeypatch.setenv("ATOMIC_SECRETS", "file")
    from atomic.server import Server
    s = Server(tmp_path)
    clock = {"now": NOW}
    s.core.clock = lambda: clock["now"]
    s.clock = clock
    s.settings.set([str(tmp_path / "shared")], "folders")
    (tmp_path / "shared").mkdir()
    return s


def make_run(srv, conversation="c1", project=None) -> Run:
    return Run(conversation, srv.bus, dict(srv.settings.get("budgets")), project)


class FakeProvider(Provider):
    """Replays scripted replies. Each reply is a string (text) or a list of (tool_name, args)."""

    def __init__(self, replies):
        super().__init__({"provider": "fake", "profile": "small"})
        self.replies = list(replies)
        self.calls: list[dict] = []

    async def stream(self, messages, tools=None, options=None):
        self.calls.append({"messages": list(messages), "tools": tools, "options": options})
        if not self.replies:
            yield {"content": "(no more replies)"}
            return
        r = self.replies.pop(0)
        if isinstance(r, str):
            for i in range(0, len(r), 7):
                yield {"content": r[i:i + 7]}
                await asyncio.sleep(0)
        else:
            yield {"tool_calls": [{"name": n, "arguments": a} for n, a in r]}
        yield {"usage": {}, "truncated": False}


async def approve_next(srv, approved=True, timeout=2.0):
    """Wait for a card and answer it."""
    for _ in range(int(timeout / 0.01)):
        cards = srv.core.approvals.pending()
        if cards:
            srv.core.approvals.resolve(cards[0]["id"], approved)
            return cards[0]
        await asyncio.sleep(0.01)
    raise AssertionError("no approval card appeared")
