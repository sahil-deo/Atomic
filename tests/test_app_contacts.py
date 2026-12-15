"""Contacts: add, find, change and delete, all undoable; resolving names lives in test_google.py with mail."""
from __future__ import annotations

import pytest

from atomic.core.api import ToolError
from conftest import make_run


async def call(srv, tool, args=None):
    value, ctx = await srv.core.call_app_tool("contacts", tool, args or {}, run=make_run(srv))
    return value, ctx


async def test_add_find_update_and_delete(srv):
    sam, ctx = await call(srv, "add_contact", {"name": "Samual Rao", "email": "samual@gmail.com"})
    assert sam["email"] == "samual@gmail.com" and ctx.undo
    await call(srv, "add_contact", {"name": "Priya", "email": "priya@example.com", "phone": "98765 43210"})
    found, _ = await call(srv, "find_contact", {"name": "sam"})
    assert [c["name"] for c in found] == ["Samual Rao"]

    changed, _ = await call(srv, "update_contact", {"contact": "sam", "email": "sam.rao@work.com"})
    assert changed["email"] == "sam.rao@work.com" and changed["name"] == "Samual Rao"
    gone, ctx = await call(srv, "delete_contact", {"contact": "samual"})
    assert gone == {"deleted": "Samual Rao"}
    await srv.core.undo.undo(ctx.undo[-1])
    assert [c["name"] for c in (await call(srv, "list_contacts"))[0]] == ["Priya", "Samual Rao"]


async def test_bad_or_repeated_addresses_and_unclear_names_are_refused(srv):
    await call(srv, "add_contact", {"name": "Sam Lee", "email": "sam@example.com"})
    with pytest.raises(ToolError, match="not an email address"):
        await call(srv, "add_contact", {"name": "X", "email": "nope"})
    with pytest.raises(ToolError, match="already saved for Sam Lee"):
        await call(srv, "add_contact", {"name": "Other", "email": "SAM@example.com"})
    await call(srv, "add_contact", {"name": "Samual", "email": "samual@gmail.com"})
    with pytest.raises(ToolError, match="Ask the owner which one"):
        await call(srv, "delete_contact", {"contact": "sam"})


async def test_the_list_is_a_view_with_delete_buttons(srv):
    from atomic.agent.tools import app_groups
    await call(srv, "add_contact", {"name": "Priya", "email": "priya@example.com"})
    tool = next(t for g in app_groups(srv.core) if g.id == "contacts" for t in g.tools if t.name == "contacts_list_contacts")
    res = await tool.invoke(make_run(srv), {})
    assert res.render == "Contacts:\n- Priya <priya@example.com>"
    assert res.view["items"][0]["actions"][0] == {"label": "Delete", "tool": "contacts_delete_contact",
                                                  "args": {"contact": res.data[0]["id"]}, "confirm": True}
