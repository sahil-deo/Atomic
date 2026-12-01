"""Tests for the Notes app: pages and text, list, toggle, and table blocks."""
from __future__ import annotations

import pytest
from conftest import make_run

from atomic.core.api import ToolError


async def test_create_list_read_and_delete_page(srv):
    core = srv.core
    page, ctx = await core.call_app_tool(
        "notes",
        "create_page",
        {"title": "Trip Plan", "text": "Flight at 8am"},
        run=make_run(srv),
    )
    assert page["title"] == "Trip Plan"
    assert len(page["blocks"]) == 1
    assert page["blocks"][0]["type"] == "text"
    assert ctx.undo

    pages, _ = await core.call_app_tool("notes", "list_pages", {}, run=make_run(srv))
    assert [p["title"] for p in pages] == ["Trip Plan"]
    assert pages[0]["block_count"] == 1

    fetched, _ = await core.call_app_tool("notes", "read_page", {"page": "trip"}, run=make_run(srv))
    assert fetched["id"] == page["id"]

    gone, _ = await core.call_app_tool("notes", "delete_page", {"page": "Trip Plan"}, run=make_run(srv))
    assert gone == {"deleted": "Trip Plan"}

    pages_after, _ = await core.call_app_tool("notes", "list_pages", {}, run=make_run(srv))
    assert pages_after == []


async def test_add_blocks_all_types_and_render(srv):
    core = srv.core
    page, _ = await core.call_app_tool("notes", "create_page", {"title": "Meeting Notes"}, run=make_run(srv))

    await core.call_app_tool(
        "notes",
        "add_block",
        {"page": page["id"], "kind": "text", "style": "h1", "text": "Overview"},
        run=make_run(srv),
    )
    await core.call_app_tool(
        "notes",
        "add_block",
        {"page": page["id"], "kind": "text", "text": "Agenda overview"},
        run=make_run(srv),
    )
    await core.call_app_tool(
        "notes",
        "add_block",
        {"page": "Meeting Notes", "kind": "list", "style": "bullet", "items": ["Intro", "Demo"]},
        run=make_run(srv),
    )
    await core.call_app_tool(
        "notes",
        "add_block",
        {"page": "Meeting Notes", "kind": "list", "style": "toggle", "text": "Send follow-up email\nBook room"},
        run=make_run(srv),
    )
    updated, _ = await core.call_app_tool(
        "notes",
        "add_block",
        {
            "page": "Meeting Notes",
            "kind": "table",
            "rows": [["Owner", "Task"], ["Alice", "Slides"]],
        },
        run=make_run(srv),
    )

    types = [b["type"] for b in updated["blocks"]]
    assert types == ["text", "text", "list", "list", "table"]

    from atomic.apps.notes.app import render_page

    md = render_page(updated, {})
    assert "# Meeting Notes" in md
    assert "# Overview" in md
    assert "Agenda overview" in md
    assert "- Intro\n- Demo" in md
    assert "- [ ] Send follow-up email\n- [ ] Book room" in md
    assert "| Owner | Task |\n| --- | --- |\n| Alice | Slides |" in md


async def test_save_page_normalizes_blocks_and_validation(srv):
    core = srv.core
    with pytest.raises(ToolError):
        await core.call_app_tool("notes", "create_page", {"title": "   "}, run=make_run(srv))

    page, _ = await core.call_app_tool("notes", "create_page", {"title": "Draft"}, run=make_run(srv))
    saved, _ = await core.call_app_tool(
        "notes",
        "save_page",
        {
            "page_id": page["id"],
            "title": "  Project Spec  ",
            "blocks": [
                {"type": "text", "style": "h2", "text": "Section"},
                {"type": "list", "style": "numbered", "items": ["One", "Two"]},
                {"type": "list", "style": "toggle", "items": [{"text": "Task A", "done": True}, "Task B"]},
                {"type": "table", "rows": [["A", "B"], ["1"]]},
            ],
        },
        run=make_run(srv),
        origin="owner",
    )
    assert saved["title"] == "Project Spec"
    assert saved["blocks"][0]["style"] == "h2"
    assert saved["blocks"][1]["style"] == "numbered"
    assert saved["blocks"][2]["style"] == "toggle"
    assert saved["blocks"][2]["items"] == [
        {"text": "Task A", "done": True},
        {"text": "Task B", "done": False},
    ]
    assert saved["blocks"][3]["rows"] == [["A", "B"], ["1", ""]]
