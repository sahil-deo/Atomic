"""Skills: saved in settings, run as /name."""
from __future__ import annotations

import asyncio

import pytest

from atomic.agent.skills import check, expand
from atomic.agent.router import route
from atomic.core.errors import ToolError
from conftest import FakeProvider, approve_next, make_run

SKILLS = {"standup": {"description": "", "instructions": "List my reminders."}}


def test_a_named_skill_is_expanded_and_other_text_is_left_alone():
    assert expand("/standup", SKILLS) == ("List my reminders.", "standup")
    assert expand("/standup for today", SKILLS) == ("List my reminders.\n\nfor today", "standup")
    for text in ("/standups", "/etc/hosts", "say /standup", "hello"):
        assert expand(text, SKILLS) == (text, None)


def test_bad_skills_are_refused():
    for bad in ({"Bad Name": {"instructions": "x"}}, {"a": {"instructions": " "}}, {"a": {"instructions": "x" * 5000}}):
        with pytest.raises(ToolError):
            check(bad)


async def test_the_model_gets_the_instructions_and_the_chat_keeps_what_was_typed(srv, monkeypatch):
    srv.settings.set({"default": "m", "saved": {"m": {"provider": "ollama", "model": "m"}}}, "models")
    srv.settings.set(SKILLS, "skills")
    model = FakeProvider(["Done."])
    monkeypatch.setattr(srv.runs, "provider", lambda mid: model)
    conv = srv.db.create_conversation("", None, None)
    await srv.runs.start(conv, "/standup please").task
    assert "List my reminders.\n\nplease" in model.calls[0]["messages"][-1]["content"]
    assert srv.db.messages(conv["id"])[0]["content"] == "/standup please"
    assert any(t["name"].startswith("reminders_") for t in model.calls[0]["tools"])


def _tool(srv, name):
    return next(t for g in srv.groups(None, True) for t in g.tools if t.name == f"skills_{name}")


async def test_the_agent_changes_skills_only_after_a_card_showing_the_text(srv):
    srv.settings.set(["skills_add_skill"], "always_allow")   # still asks
    add = asyncio.ensure_future(_tool(srv, "add_skill").invoke(make_run(srv), {"name": "/Standup", "instructions": "List reminders."}))
    card = await approve_next(srv, True)
    assert "List reminders." in card["detail"]["body"] and card["detail"]["once"]
    assert (await add).ok
    assert "/standup" in (await _tool(srv, "list_skills").invoke(make_run(srv), {})).content
    assert "List reminders." in (await _tool(srv, "read_skill").invoke(make_run(srv), {"name": "standup"})).content

    edit = asyncio.ensure_future(_tool(srv, "edit_skill").invoke(make_run(srv), {"name": "standup", "instructions": "List mail."}))
    assert "+List mail." in (await approve_next(srv, True))["detail"]["diff"]
    done = await edit
    assert srv.settings.get("skills", "standup", "instructions") == "List mail."
    await srv.core.undo.undo(done.undo)
    assert srv.settings.get("skills", "standup", "instructions") == "List reminders."

    delete = asyncio.ensure_future(_tool(srv, "delete_skill").invoke(make_run(srv), {"name": "standup"}))
    await approve_next(srv, False)
    assert not (await delete).ok and "standup" in srv.settings.get("skills")


def test_skill_tools_are_offered_only_when_skills_are_named(srv):
    groups = srv.groups(None, True)
    for text in ("add a reminder to call mum", "delete the note", "list my files", "read this page"):
        assert not [t for t in route(text, groups) if t.group == "skills"], text
    assert "skills_list_skills" in [t.name for t in route("what skills do I have", groups)]
