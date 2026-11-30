"""Tests for the __NAME__ app: each tool's main path, with outside services stubbed."""
from __future__ import annotations

from conftest import make_run


async def test_add_list_and_delete_items(srv):
    core = srv.core
    item, ctx = await core.call_app_tool("__ID__", "add_item", {"text": "milk"}, run=make_run(srv))
    assert item["text"] == "milk" and ctx.undo                     # a local write, undoable
    items, _ = await core.call_app_tool("__ID__", "list_items", {}, run=make_run(srv))
    assert [i["text"] for i in items] == ["milk"]
    gone, _ = await core.call_app_tool("__ID__", "delete_item", {"item": "MILK"}, run=make_run(srv))
    assert gone == {"deleted": "milk"}
