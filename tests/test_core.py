"""Grants, approvals, the untrusted-content rule, project limits and undo."""
from __future__ import annotations

import asyncio

import pytest

from atomic.core.app import App, Tool
from atomic.core.errors import Denied, ToolError
from atomic.core.registry import CoreTool
from conftest import FakeProvider, approve_next, make_run


def _app(srv, uses, tools=None, app_id="t"):
    app = App(app_id, "Test", "a test app", uses=uses, tools=tools or [])
    srv.core.apps[app_id] = app
    return app


async def _sent(ctx, to: str) -> dict:
    return {"sent": to}


@pytest.fixture
def send_tool(srv):
    srv.core.registry.add(CoreTool("svc.send", "send", _sent, describe="Send to {to}"))


async def test_an_app_cannot_use_a_core_tool_it_did_not_declare(srv):
    app = _app(srv, {"db.get": {}})
    with pytest.raises(Denied, match="has not declared"):
        await srv.core.call(srv.core.ctx(app), "fs.read", {"path": "x"})


async def test_a_grant_limit_restricts_arguments(srv, send_tool):
    app = _app(srv, {"svc.send": {"to": ["sam@"]}})
    ctx = srv.core.ctx(app, origin="owner")
    assert await srv.core.call(ctx, "svc.send", {"to": "sam@example.com"}) == {"sent": "sam@example.com"}
    with pytest.raises(Denied, match="does not allow"):
        await srv.core.call(ctx, "svc.send", {"to": "eve@example.com"})


async def test_sending_waits_for_an_approval_card(srv, send_tool):
    app = _app(srv, {"svc.send": {}})
    run = make_run(srv)
    task = asyncio.ensure_future(srv.core.call(srv.core.ctx(app, run), "svc.send", {"to": "sam"}))
    card = await approve_next(srv, True)
    assert card["text"] == "Send to sam"
    assert await task == {"sent": "sam"}


async def test_a_denied_card_stops_the_call(srv, send_tool):
    app = _app(srv, {"svc.send": {}})
    run = make_run(srv)
    task = asyncio.ensure_future(srv.core.call(srv.core.ctx(app, run), "svc.send", {"to": "sam"}))
    await approve_next(srv, False)
    with pytest.raises(Denied):
        await task


async def test_stopping_a_run_cancels_its_waiting_card(srv, send_tool):
    app = _app(srv, {"svc.send": {}})
    run = make_run(srv)
    task = asyncio.ensure_future(srv.core.call(srv.core.ctx(app, run), "svc.send", {"to": "sam"}))
    await asyncio.sleep(0.05)
    run.cancelled.set()
    with pytest.raises(Denied, match="Stopped"):
        await task
    assert not srv.core.approvals.pending()


async def test_auto_approve_in_a_chat_runs_without_waiting(srv, send_tool):
    app = _app(srv, {"svc.send": {}})
    c = srv.db.create_conversation(auto_approve=True)
    run = make_run(srv, conversation=c["id"])
    assert await srv.core.call(srv.core.ctx(app, run), "svc.send", {"to": "sam"}) == {"sent": "sam"}
    assert not srv.core.approvals.pending()
    shown = [e for e in run.events if e["kind"] == "approval"]
    assert shown and shown[0]["card"]["status"] == "approved" and shown[0]["card"]["auto"]


async def test_auto_approve_also_covers_untrusted_content(srv, send_tool):
    app = _app(srv, {"svc.send": {}})
    c = srv.db.create_conversation(auto_approve=True)
    run = make_run(srv, conversation=c["id"])
    run.mark_untrusted("web.fetch", "a page")
    assert await srv.core.call(srv.core.ctx(app, run), "svc.send", {"to": "sam"}) == {"sent": "sam"}
    assert not srv.core.approvals.pending()


async def test_without_auto_approve_untrusted_content_still_asks(srv, send_tool):
    app = _app(srv, {"svc.send": {}})
    c = srv.db.create_conversation()
    run = make_run(srv, conversation=c["id"])
    run.mark_untrusted("web.fetch", "a page")
    task = asyncio.ensure_future(srv.core.call(srv.core.ctx(app, run), "svc.send", {"to": "sam"}))
    await approve_next(srv, True)
    assert await task == {"sent": "sam"}


async def test_an_always_allowed_tool_runs_without_a_card(srv, send_tool):
    app = _app(srv, {"svc.send": {}})
    srv.settings.set(["svc.send"], "always_allow")
    assert await srv.core.call(srv.core.ctx(app, make_run(srv)), "svc.send", {"to": "sam"}) == {"sent": "sam"}


async def test_after_untrusted_content_even_always_allowed_tools_ask(srv, send_tool):
    app = _app(srv, {"svc.send": {}, "db.put": {}})
    srv.settings.set(["svc.send"], "always_allow")
    run = make_run(srv)
    run.mark_untrusted("net.fetch", "Fetch https://example.com")
    task = asyncio.ensure_future(srv.core.call(srv.core.ctx(app, run), "svc.send", {"to": "sam"}))
    card = await approve_next(srv, True)
    assert card["untrusted"] == [{"source": "net.fetch", "what": "Fetch https://example.com"}]
    await task
    # Undoable local writes ask too once the run has read untrusted content.
    task = asyncio.ensure_future(srv.core.call(srv.core.ctx(app, run), "db.put", {"table": "x", "key": "k", "value": 1}))
    await approve_next(srv, True)
    await task


async def test_reading_a_file_marks_the_run_untrusted(srv, tmp_path):
    (tmp_path / "shared" / "a.txt").write_text("hello")
    app = _app(srv, {"fs.read": {}})
    run = make_run(srv)
    r = await srv.core.call(srv.core.ctx(app, run), "fs.read", {"path": str(tmp_path / "shared" / "a.txt")})
    assert r["text"] == "hello"
    assert run.untrusted and run.untrusted[0]["source"] == "fs.read"


async def test_a_reversible_write_runs_now_and_can_be_undone(srv):
    async def put(h, key: str):
        await h.call("db.put", table="items", key=key, value={"text": key})
        await h.call("db.put", table="items", key=key + "2", value={"text": key})
        return "ok"

    _app(srv, {"db.put": {}, "db.get": {}}, [Tool("put_item", "Put.", put, {"key": {"type": "string"}})])
    value, ctx = await srv.core.call_app_tool("t", "put_item", {"key": "a"}, run=make_run(srv))
    assert value == "ok" and len(ctx.undo) == 1   # one tool call, one Undo
    assert srv.db.app_get("t", "items", "a") == {"text": "a"}
    await srv.core.undo.undo(ctx.undo[0])
    assert srv.db.app_get("t", "items", "a") is None and srv.db.app_get("t", "items", "a2") is None


async def test_the_owner_acting_from_a_panel_gets_no_card(srv, send_tool):
    app = _app(srv, {"svc.send": {}})
    assert await srv.core.call(srv.core.ctx(app, origin="owner"), "svc.send", {"to": "sam"}) == {"sent": "sam"}


async def test_a_project_is_a_folder_where_paths_start_and_nothing_is_cut_off(srv, tmp_path):
    _app(srv, {"fs.list": {}, "fs.read": {}, "project.open": {}})
    for name in ("proj", "other", "private"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "who.txt").write_text(name)
    (tmp_path / "shared" / "who.txt").write_text("shared")
    projects = srv.core.projects
    p, other = projects.add(str(tmp_path / "proj")), projects.add(str(tmp_path / "other"))
    assert (p["id"], p["name"], p["path"]) == ("proj", "proj", str((tmp_path / "proj").resolve()))
    assert projects.add(str(tmp_path / "proj" / ".." / "proj"))["id"] == "proj" and len(projects.list()) == 2

    async def read(path, project=None):
        return (await srv.core.call(srv.core.ctx(srv.core.apps["t"], project=project), "fs.read", {"path": path}))["text"]

    assert await read("who.txt") == "shared" and await read("who.txt", "proj") == "proj"
    assert await read(str(tmp_path / "shared" / "who.txt"), "proj") == "shared"
    assert await read(str(tmp_path / "other" / "who.txt")) == "other"
    with pytest.raises(Denied, match="outside your projects and shared folders"):
        await read(str(tmp_path / "private" / "who.txt"), "proj")
    with pytest.raises(Denied, match="outside"):
        await read("../private/who.txt", "proj")

    projects.remove(other["id"])                       # no longer shared, and its files are left alone
    assert (tmp_path / "other" / "who.txt").exists()
    with pytest.raises(Denied):
        await read(str(tmp_path / "other" / "who.txt"))


async def test_choosing_a_project_folder(srv, tmp_path):
    from pathlib import Path
    (tmp_path / "code" / "app" / ".git").mkdir(parents=True)
    (tmp_path / "code" / "docs").mkdir()
    (tmp_path / "code" / ".hidden").mkdir()
    projects = srv.core.projects
    seen = projects.browse(str(tmp_path / "code"))
    assert [(f["name"], f["project"]) for f in seen["folders"]] == [("app", True), ("docs", False)]
    assert seen["parent"] == str(tmp_path.resolve())
    for bad in ("", str(tmp_path / "nope"), "/", str(Path.home())):
        with pytest.raises(ToolError):
            projects.add(bad)
    outer, inner = projects.add(str(tmp_path / "code")), projects.add(str(tmp_path / "code" / "app"))
    assert projects.holding(tmp_path / "code" / "app" / "x.py")["id"] == inner["id"]
    assert projects.holding(tmp_path / "code" / "docs" / "x.md")["id"] == outer["id"]
    assert projects.holding(tmp_path / "x.md") is None
    (tmp_path / "code" / "docs").rename(tmp_path / "moved")
    # Projects saved before they were folders: the first folder is kept.
    srv.db.kv_set("projects", {"old": {"name": "Old", "folders": [str(tmp_path / "gone")], "apps": ["notes"]}, "empty": {"name": "E", "folders": []}})
    assert projects.list() == [{"id": "old", "name": "Old", "path": str(tmp_path / "gone"), "missing": True}]


async def test_apps_never_see_secret_settings(srv):
    from atomic.core.app import Setting
    from atomic.core.core import Handle
    from atomic.core.errors import ToolError
    app = _app(srv, {})
    app.settings = [Setting("key", "Key", "secret")]
    with pytest.raises(ToolError):
        Handle(srv.core.ctx(app)).setting("key")


async def test_bad_arguments_are_refused_with_a_short_message(srv):
    async def needs(h, count: int):
        return count

    _app(srv, {}, [Tool("count_things", "Count.", needs, {"count": {"type": "integer"}}, ("count",))])
    from atomic.core.errors import ToolError
    with pytest.raises(ToolError, match="Bad count"):
        await srv.core.call_app_tool("t", "count_things", {"count": "many"})


def test_a_new_setup_has_no_models(srv):
    from atomic.agent.providers import ProviderError
    assert srv.settings.get("models") == {"default": "", "saved": {}}
    with pytest.raises(ProviderError, match="No model is set up"):
        srv.runs.model_cfg(srv.runs.model_id({}))


async def test_a_server_refusing_an_invented_tool_gets_one_correction(srv):
    from atomic.agent.loop import run_agent
    from atomic.agent.providers import ProviderError

    class Refuses(FakeProvider):
        async def stream(self, messages, tools=None, options=None):
            if not self.calls:
                self.calls.append(messages)
                raise ProviderError("tool call validation failed: attempted to call tool 'tool_search' which was not in request.tools")
            async for chunk in super().stream(messages, tools, options):
                yield chunk

    prov = Refuses(["Done."])
    turn = await run_agent(make_run(srv), prov, [{"role": "user", "content": "hi"}], None, "hi")
    assert turn.answer == "Done." and "no tool called tool_search" in prov.calls[1]["messages"][-1]["content"]


def test_notifications_are_kept_until_cleared(srv):
    for i in range(52):
        srv.bus.publish("notification", title=f"n{i}")
    items = srv.state()["notifications"]
    assert len(items) == 50 and items[0]["title"] == "n51" and not items[0]["read"]
    srv.bus.mark_notifications()
    assert all(n["read"] for n in srv.bus.notifications())
    srv.bus.mark_notifications(clear=True)
    assert srv.bus.notifications() == []


async def test_desktop_notification_goes_to_one_place(monkeypatch):
    from atomic.core import notify
    from atomic.events import Bus

    system = []

    async def fake(title, text, sound):
        system.append(title)
        return True

    monkeypatch.setattr(notify, "send_notification", fake)
    bus = Bus()
    plain = bus.subscribe()
    await notify.notify_owner(bus, "no allowed page", "")
    assert system == ["no allowed page"] and plain.empty()

    allowed = bus.subscribe(desktop=True)
    await notify.notify_owner(bus, "allowed page", "", app="reminders")
    assert system == ["no allowed page"] and '"app": "reminders"' in allowed.get_nowait()

    bus.unsubscribe(allowed)
    await notify.notify_owner(bus, "page closed", "")
    assert system[-1] == "page closed"
