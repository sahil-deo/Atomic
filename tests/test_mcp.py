"""MCP servers: start a real stdio server, route its tools, approvals by readOnlyHint, untrusted results, turning tools off."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from atomic.core.errors import Denied
from conftest import approve_next, make_run

SERVER = str(Path(__file__).parent / "mcp_notes_server.py")


@pytest.fixture
async def notes(srv):
    cfg = {"id": "notes", "name": "Notes", "description": "My notes server.", "keywords": ["note", "notes"], "transport": "stdio",
           "command": sys.executable, "args": [SERVER], "enabled": True, "tools_off": []}
    srv.settings.set([cfg], "mcp_servers")
    s = await srv.mcp.start(cfg)
    await asyncio.wait_for(s.ready.wait(), 30)
    assert s.state == "running", s.error
    yield s
    await srv.mcp.stop_all()


async def test_a_servers_tools_join_routing_under_its_name(srv, notes):
    from atomic.agent.router import route
    groups = srv.groups(None, True)
    names = [t.name for t in route("add a note saying hello", groups)]
    assert "notes_add_note" in names and not any(n.startswith("reminders_") for n in names)


async def test_read_only_tools_run_at_once_and_results_are_untrusted(srv, notes):
    run = make_run(srv)
    res = await srv.mcp.call(run, "notes", "list_notes", {})
    assert res.ok and "first note" in res.content
    assert run.untrusted == [{"source": "mcp:notes", "what": "results from Notes"}]


async def test_other_tools_ask_first_unless_always_allowed(srv, notes):
    run = make_run(srv)
    task = asyncio.ensure_future(srv.mcp.call(run, "notes", "add_note", {"text": "hi"}))
    card = await approve_next(srv, True)
    assert card["tool"] == "notes_add_note" and card["detail"]["fields"] == {"text": "hi"}
    assert (await task).content == "added: hi"
    srv.settings.set(["notes_add_note"], "always_allow")
    assert (await srv.mcp.call(make_run(srv), "notes", "add_note", {"text": "again"})).ok


async def test_a_tool_turned_off_is_not_offered_and_is_refused(srv, notes):
    notes.cfg["tools_off"] = ["add_note"]
    names = [t.name for g in srv.groups(None, True) if g.id == "notes" for t in g.tools]
    assert names == ["notes_list_notes"]
    with pytest.raises(Denied):
        await srv.mcp.call(make_run(srv), "notes", "add_note", {"text": "x"})


async def test_a_project_can_leave_out_a_global_server(srv, notes):
    srv.core.projects.save("p", {"name": "P", "mcp_global": []})
    assert not [g for g in srv.groups("p", True) if g.id == "notes"]
    with pytest.raises(Denied, match="not available in this project"):
        await srv.mcp.call(make_run(srv, project="p"), "notes", "list_notes", {})


async def test_a_failing_server_shows_its_error(srv):
    cfg = {"id": "broken", "name": "Broken", "transport": "stdio", "command": sys.executable, "args": ["-c", "import sys; sys.exit(3)"], "enabled": True}
    s = await srv.mcp.start(cfg)
    await asyncio.wait_for(s.ready.wait(), 30)
    assert s.state == "failed" and s.error
