"""Views, forms and owner calls: chat UI that the model never has to write."""
from __future__ import annotations

from atomic.agent.loop import run_agent
from atomic.agent.tools import ToolSet, app_groups
from atomic.core.view import Action, Item, View
from conftest import FakeProvider, make_run


def reminders_tools(srv):
    g = next(g for g in app_groups(srv.core) if g.id == "reminders")
    return ToolSet(g.tools, 400)


def test_a_view_keeps_buttons_to_its_own_app_and_makes_markdown(srv):
    app = srv.core.apps["reminders"]
    v = View("Open to-dos", [Item("buy milk", meta="today 17:00", actions=[Action("Done", "complete_todo", todo="r1"),
                                                                       Action("Hack", "no_such_tool")])])
    d = v.to_dict(app)
    assert d["items"][0]["actions"] == [{"label": "Done", "tool": "reminders_complete_todo", "args": {"todo": "r1"}}]
    assert v.markdown() == "Open to-dos:\n- buy milk (today 17:00)"
    assert View("X", [], empty="None.").markdown() == "None."


async def test_a_plain_lookup_with_a_view_ends_the_turn_with_it(srv):
    tools = reminders_tools(srv)
    run = make_run(srv)
    await tools.call(run, "reminders_add_todo", {"text": "buy milk"})
    prov = FakeProvider([[("reminders_list_todos", {})], "unused"])
    turn = await run_agent(run, prov, [{"role": "user", "content": "list my to-dos"}], tools, "list my to-dos")
    assert len(prov.calls) == 1
    assert turn.answer == "Open to-dos:\n- buy milk"
    item = turn.view["items"][0]
    assert item["title"] == "buy milk" and item["actions"][0]["tool"] == "reminders_complete_todo"
    assert turn.messages[-1]["view"] is None   # the answer shows it; the tool's chip does not repeat it


async def test_a_call_missing_required_details_ends_with_a_form(srv):
    run = make_run(srv)
    prov = FakeProvider([[("reminders_add_todo", {"when": "at 5pm"})], "unused"])
    turn = await run_agent(run, prov, [{"role": "user", "content": "remind me at 5pm"}], reminders_tools(srv), "remind me at 5pm")
    assert len(prov.calls) == 1
    assert turn.form["tool"] == "reminders_add_todo"
    fields = {f["name"]: f for f in turn.form["fields"]}
    assert fields["text"]["required"] and "value" not in fields["text"]
    assert fields["when"]["value"] == "at 5pm"
    value, _ = await srv.core.call_app_tool("reminders", "list_todos", {})
    assert value == []


async def test_an_owner_call_runs_the_tool_and_is_kept_in_the_conversation(srv):
    cid = srv.db.create_conversation("t")["id"]
    form_msg = srv.db.add_message(cid, "assistant", "I need a few more details.", {"form": {"tool": "reminders_add_todo", "fields": []}})
    r = await srv.runs.owner_call(cid, "reminders_add_todo", {"text": "buy milk"}, form_message=form_msg)
    assert r["name"] == "reminders_add_todo" and r["undo"]
    msgs = srv.db.messages(cid)
    assert msgs[0]["data"]["form_done"] is True
    assert msgs[1]["data"]["tool_calls"][0]["name"] == "reminders_add_todo" and msgs[2]["role"] == "tool"
    # A read with a view also leaves its markdown as an answer, so the model sees it next turn.
    r = await srv.runs.owner_call(cid, "reminders_list_todos", {})
    assert r["view"]["items"][0]["title"] == "buy milk"
    assert srv.db.messages(cid)[-1]["content"] == "Open to-dos:\n- buy milk"
