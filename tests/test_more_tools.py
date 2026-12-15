"""Small tools the model gained: to-do edits, turning agents and automations back on, scheduler runs, appending to
files, closing issues and Slack reactions."""
from __future__ import annotations

import asyncio

import pytest

from atomic.agent.tools import app_groups
from atomic.core.api import ToolError
from conftest import approve_next, make_run
from test_app_slack import TS, slack  # noqa: F401  (fixture)
from test_web_github import gh  # noqa: F401  (fixture)


def model_tools(srv) -> set[str]:
    return {t.name for g in app_groups(srv.core) for t in g.tools}


def test_the_model_can_now_reach_these_tools_but_not_job_commands(srv):
    names = model_tools(srv)
    for n in ("reminders_edit_todo", "automations_enable_automation", "agents_enable_agent", "agents_stop_agent",
              "agents_answer_agent", "scheduler_run_job_now", "scheduler_reschedule_job", "gmail_mark_read"):
        assert n in names, n
    assert "scheduler_update_job" not in names   # it can change a job's command; that stays in the panel


async def test_a_todo_can_be_reworded(srv):
    await srv.core.call_app_tool("reminders", "add_todo", {"text": "buy milk"}, run=make_run(srv))
    r, ctx = await srv.core.call_app_tool("reminders", "edit_todo", {"todo": "milk", "text": "buy oat milk"}, run=make_run(srv))
    assert r["text"] == "buy oat milk" and ctx.undo


async def test_append_file_keeps_what_is_there(srv, tmp_path):
    f = tmp_path / "shared" / "log.txt"
    f.write_text("one")
    task = asyncio.ensure_future(srv.core.call_app_tool("files", "append_file", {"path": str(f), "text": "two"}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert "+two" in card["detail"]["diff"]
    await task
    assert f.read_text() == "one\ntwo\n"
    task = asyncio.ensure_future(srv.core.call_app_tool("files", "append_file", {"path": str(tmp_path / "shared" / "new.txt"), "text": "hi"},
                                                        run=make_run(srv)))
    await approve_next(srv, True)
    await task
    assert (tmp_path / "shared" / "new.txt").read_text() == "hi\n"


async def test_closing_and_reopening_an_issue(srv, gh):
    task = asyncio.ensure_future(srv.core.call_app_tool("github", "close_issue", {"number": 7}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["text"] == "Close #7 in o/r"
    await task
    assert gh[-1] == ("PATCH", "/repos/o/r/issues/7", {"state": "closed"})
    task = asyncio.ensure_future(srv.core.call_app_tool("github", "close_issue", {"number": 7, "reopen": True}, run=make_run(srv)))
    await approve_next(srv, True)
    await task
    assert gh[-1][2] == {"state": "open"}


async def test_a_slack_reaction_is_undoable(srv, slack):  # noqa: F811
    # Finding the channel reads Slack, which others write to, so the reaction is shown on a card first.
    task = asyncio.ensure_future(srv.core.call_app_tool("slack", "react_message", {"channel": "general", "ts": TS, "emoji": ":thumbsup:"},
                                                        run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["text"] == "React :thumbsup: in Slack #general"
    r, ctx = await task
    assert r == {"reacted": "thumbsup", "in": "#general"} and ctx.undo
    await srv.core.undo.undo(ctx.undo[-1])
    assert [p["method"] for p in slack["posts"]] == ["reactions.add", "reactions.remove"]
    with pytest.raises(ToolError, match="which emoji"):
        await srv.core.call_app_tool("slack", "react_message", {"channel": "general", "ts": TS, "emoji": "::"}, run=make_run(srv))
