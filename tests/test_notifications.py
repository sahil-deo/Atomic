"""The owner's notification choices. No real desktop notifications."""
from __future__ import annotations

import pytest

from atomic.core.notify import notify_owner


@pytest.fixture
def shown(monkeypatch):
    sent = []

    async def record(title, text, sound):
        sent.append(title)
        return True

    monkeypatch.setattr("atomic.core.notify.send_notification", record)
    return sent


async def send(srv, app, title, **kw):
    await notify_owner(srv.bus, title, "", app=app, **kw)
    srv.bus.publish("notification", title=title, text="", app=app, **kw)


def listed(srv):
    return [n["title"] for n in reversed(srv.bus.notifications())]


async def test_each_app_can_be_loud_quiet_or_off(srv, shown):
    srv.settings.set({"desktop": True, "apps": {"slack": "bell", "telegram": "off"}}, "notifications")
    for app in ("slack", "telegram", "reminders", None):
        await send(srv, app, str(app))
    assert shown == ["reminders", "None"]
    assert listed(srv) == ["slack", "reminders", "None"]


async def test_what_waits_for_the_owner_always_arrives(srv, shown):
    srv.settings.set({"desktop": False, "apps": {"automations": "off"}}, "notifications")
    await send(srv, "reminders", "quiet")
    await send(srv, "automations", "result")
    await send(srv, "automations", "question", always=True)
    assert shown == ["question"]
    assert listed(srv) == ["quiet", "question"]
    assert "always" not in srv.bus.notifications()[0]


async def test_the_chosen_sound_goes_with_the_pop_up(srv, shown):
    from atomic.core.notify import _command

    srv.settings.set({"sound": "ping"}, "notifications")
    page = srv.bus.subscribe(desktop=True)
    await notify_owner(srv.bus, "hi", "")
    assert '"sound": "ping"' in page.get_nowait()
    quiet = _command("t", "x", "none")
    assert quiet is None or "sound name" not in " ".join(quiet)
