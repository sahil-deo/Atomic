"""Tests for the Notes app: Keep-style notes and checklists with color, pin and archive."""
from __future__ import annotations

import pytest
from conftest import make_run

from atomic.core.api import ToolError


async def call(srv, tool, args, **kw):
    out, _ = await srv.core.call_app_tool("notes", tool, args, run=make_run(srv), **kw)
    return out


async def test_create_list_read_and_delete(srv):
    note = await call(srv, "create_note", {"title": "Trip Plan", "text": "Flight at 8am", "color": "blue"})
    assert note["title"] == "Trip Plan" and note["color"] == "blue" and not note["checklist"]

    assert [n["title"] for n in await call(srv, "list_notes", {})] == ["Trip Plan"]
    assert (await call(srv, "read_note", {"note": "trip"}))["id"] == note["id"]
    assert (await call(srv, "read_note", {"note": "8am"}))["id"] == note["id"]   # found by its text too

    assert await call(srv, "delete_note", {"note": "Trip Plan"}) == {"deleted": "Trip Plan"}
    assert await call(srv, "list_notes", {}) == []
    with pytest.raises(ToolError):
        await call(srv, "read_note", {"note": "trip"})


async def test_checklist_and_add_to_note(srv):
    shop = await call(srv, "create_note", {"title": "Shopping", "items": ["milk", "eggs"]})
    assert shop["checklist"] and [i["text"] for i in shop["items"]] == ["milk", "eggs"]

    added = await call(srv, "add_to_note", {"note": "shopping", "text": "bread\nbutter"})
    assert [i["text"] for i in added["items"]] == ["milk", "eggs", "bread", "butter"]

    await call(srv, "create_note", {"title": "Ideas", "text": "one"})
    plain = await call(srv, "add_to_note", {"note": "ideas", "text": "two"})
    assert plain["text"] == "one\ntwo"

    from atomic.apps.notes.app import render_note
    md = render_note(added, {})
    assert "# Shopping" in md and "- [ ] milk" in md

    with pytest.raises(ToolError):
        await call(srv, "create_note", {})
    with pytest.raises(ToolError):
        await call(srv, "add_to_note", {"note": "ideas"})


async def test_save_pin_archive_and_order(srv):
    a = await call(srv, "create_note", {"title": "A", "text": "a"})
    b = await call(srv, "create_note", {"title": "B", "text": "b"})

    saved = await call(srv, "save_note", {"note_id": a["id"], "fields": {
        "title": "  A2 ", "pinned": True, "color": "nope", "checklist": True,
        "items": [{"text": "x", "done": True}, "y"]}}, origin="owner")
    assert saved["title"] == "A2" and saved["pinned"] and saved["color"] == "default"
    assert saved["items"] == [{"text": "x", "done": True}, {"text": "y", "done": False}]

    assert [n["title"] for n in await call(srv, "list_notes", {})] == ["A2", "B"]   # pinned first

    await call(srv, "save_note", {"note_id": b["id"], "fields": {"archived": True}}, origin="owner")
    assert [n["title"] for n in await call(srv, "list_notes", {})] == ["A2"]
    assert [n["title"] for n in await call(srv, "list_notes", {"archived": True})] == ["B"]


async def test_reorder_and_new_note_goes_first(srv):
    a = await call(srv, "create_note", {"title": "A"})
    b = await call(srv, "create_note", {"title": "B"})
    c = await call(srv, "create_note", {"title": "C"})
    await call(srv, "reorder_notes", {"ids": [b["id"], c["id"], a["id"]]}, origin="owner")
    assert [n["title"] for n in await call(srv, "list_notes", {})] == ["B", "C", "A"]
    await call(srv, "create_note", {"title": "D"})
    assert [n["title"] for n in await call(srv, "list_notes", {})] == ["D", "B", "C", "A"]


def test_old_pages_become_notes():
    from atomic.apps.notes.app import _convert_page

    todo = _convert_page({"id": "p1", "title": "Todo", "blocks": [
        {"type": "list", "style": "toggle", "items": [{"text": "a", "done": True}]}]})
    assert todo["checklist"] and todo["items"] == [{"text": "a", "done": True}]
    doc = _convert_page({"id": "p2", "title": "Doc", "blocks": [
        {"type": "text", "text": "hello"}, {"type": "table", "rows": [["a", "b"], ["1", "2"]]}]})
    assert doc["text"] == "hello\n\na | b\n1 | 2"


async def test_tick_edit_pin_and_archive_by_words(srv):
    await call(srv, "create_note", {"title": "Shopping", "items": ["Milk", "Eggs"]})
    assert await call(srv, "check_item", {"note": "shopping", "item": "milk"}) == {"note": "Shopping", "item": "Milk", "done": True}
    n = await call(srv, "read_note", {"note": "shopping"})
    assert [x["done"] for x in n["items"]] == [True, False]
    with pytest.raises(ToolError, match="Items: Milk, Eggs"):
        await call(srv, "check_item", {"note": "shopping", "item": "bread"})

    await call(srv, "create_note", {"title": "Ideas", "text": "old"})
    edited = await call(srv, "edit_note", {"note": "ideas", "title": "Plans", "text": "new"})
    assert (edited["title"], edited["text"]) == ("Plans", "new")
    assert (await call(srv, "pin_note", {"note": "plans"}))["pinned"] is True
    await call(srv, "archive_note", {"note": "plans"})
    assert [x["title"] for x in await call(srv, "list_notes", {"archived": True})] == ["Plans"]
    assert (await call(srv, "read_note", {"note": "plans"}))["pinned"] is False   # an archived note is not pinned
    await call(srv, "archive_note", {"note": "plans", "restore": True})
    assert [x["title"] for x in await call(srv, "list_notes", {"archived": True})] == []
