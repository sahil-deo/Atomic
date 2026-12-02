"""The agent loop and its guards, with a scripted model."""
from __future__ import annotations

from atomic.agent import guards
from atomic.agent.loop import ToolResult, run_agent
from atomic.agent.router import route
from atomic.agent.tools import Group, ModelTool, ToolSet
from conftest import FakeProvider, make_run


class Box:
    """A toolbox that records calls. read_* tools are reads; others write."""

    def __init__(self, results=None):
        self.calls = []
        self.results = results or {}

    def schemas(self):
        return [{"name": n, "description": "", "parameters": {"type": "object", "properties": {}}} for n in ("read_items", "add_item")]

    async def call(self, run, name, args):
        self.calls.append((name, args))
        if name not in ("read_items", "add_item"):
            return ToolResult(False, f"There is no tool named {name}.")
        r = self.results.get(name)
        if r:
            return r
        return ToolResult(True, '{"items":["milk"]}' if name == "read_items" else '{"added":true}',
                          "read" if name == "read_items" else "write", render="- milk" if name == "read_items" else None)


async def go(srv, replies, box=None, text="hi"):
    run = make_run(srv)
    prov = FakeProvider(replies)
    turn = await run_agent(run, prov, [{"role": "user", "content": text}], box, text)
    return turn, run, prov


async def test_a_tool_call_then_an_answer(srv):
    box = Box()
    turn, run, prov = await go(srv, [[("add_item", {"x": 1})], "I added the item."], box, "add an item")
    assert box.calls == [("add_item", {"x": 1})]
    assert turn.answer == "I added the item."
    assert [m["role"] for m in turn.messages] == ["assistant", "tool"]


async def test_a_plain_lookup_is_answered_by_render_without_a_second_model_call(srv):
    turn, run, prov = await go(srv, [[("read_items", {})], "should not be used"], Box(), "list my items")
    assert turn.answer == "- milk"
    assert len(prov.calls) == 1


async def test_an_identical_read_returns_the_earlier_result_and_a_repeated_write_is_refused(srv):
    box = Box({"read_items": ToolResult(True, "[]", "read")})
    turn, run, _ = await go(srv, [[("add_item", {"a": 1})], [("add_item", {"a": 1})], [("read_items", {})], [("read_items", {})], "done"], box)
    assert box.calls == [("add_item", {"a": 1}), ("read_items", {})]
    assert run.calls[1]["ok"] is False and "already made this exact call" in run.calls[1]["content"]
    assert run.calls[3]["ok"] is True


async def test_narration_gets_one_nudge(srv):
    box = Box()
    turn, run, prov = await go(srv, ["I'll add the item to your list now.", [("add_item", {})], "Added."], box)
    assert box.calls == [("add_item", {})]
    assert "Call the tool now" in prov.calls[1]["messages"][-1]["content"]
    assert turn.answer == "Added."


async def test_a_claimed_change_with_no_tool_goes_back_once(srv):
    turn, run, prov = await go(srv, ["I've created the file for you.", "I could not create it; no tool was used."])
    assert "no tool made one" in prov.calls[1]["messages"][-1]["content"]
    assert turn.answer.startswith("I could not")


async def test_an_answer_naming_a_file_no_tool_returned_goes_back_once(srv):
    box = Box({"read_items": ToolResult(True, '["notes.txt"]', "read")})
    turn, run, prov = await go(srv, [[("read_items", {})], "Your files: notes.txt and secret_plan.md", "Your files: notes.txt"], box)
    assert "secret_plan.md" in prov.calls[2]["messages"][-1]["content"]
    assert turn.answer == "Your files: notes.txt"


async def test_repetition_is_cut_off_retried_then_ended_with_a_notice(srv):
    loop_text = "The weather is nice today. " * 10
    turn, run, prov = await go(srv, [loop_text, loop_text])
    assert len(prov.calls) == 2 and prov.calls[1]["options"]["repeat_penalty"] > 1.2
    assert "repeating" in turn.notice
    assert turn.answer.count("The weather is nice today.") < 6


async def test_unknown_tools_go_back_as_short_errors(srv):
    box = Box()
    turn, run, _ = await go(srv, [[("delete_everything", {})], "Sorry, I cannot do that."], box)
    assert run.calls[0]["ok"] is False and "There is no tool named delete_everything" in run.calls[0]["content"]


async def test_budgets_end_a_run_with_a_clear_message(srv):
    box = Box({"add_item": ToolResult(True, "{}", "read")})
    replies = [[("add_item", {"n": i})] for i in range(20)]
    turn, run, _ = await go(srv, replies, box)
    assert "limit of" in turn.notice


async def test_a_stopped_run_says_so(srv):
    run = make_run(srv)
    run.cancelled.set()
    turn = await run_agent(run, FakeProvider(["hello"]), [{"role": "user", "content": "x"}], None, "x")
    assert turn.notice == "Stopped."


def test_guard_patterns():
    assert guards.repeating("ab" * 60)
    assert not guards.repeating("A normal answer with several different sentences. It ends here. Nothing repeats.")
    assert guards.narrates("Sure! Let me check your calendar for tomorrow.")
    assert not guards.narrates("You have two meetings tomorrow.")


def _groups():
    def t(name, desc, group, i):
        return ModelTool(name, desc, {"properties": {}}, group, None, i)
    return [
        Group("reminders", "Reminders", "Reminders at a time.", ("remind", "reminder"),
              [t("reminders_add_reminder", "Add a reminder for a time.", "reminders", 0), t("reminders_list_reminders", "List reminders.", "reminders", 1)]),
        Group("files", "Files", "Your files.", ("file", "folder"),
              [t("files_list_files", "List files in a folder.", "files", 0), t("files_read_file", "Read a file.", "files", 1)]),
        Group("ui", "Interface", "Panels.", ("panel", "layout"), [t("ui_open_panel", "Open a panel.", "ui", 0)]),
    ]


def test_routing_offers_only_the_named_app_and_plain_chat_gets_nothing():
    names = [t.name for t in route("remind me to call Sam at 4", _groups())]
    assert names == ["reminders_add_reminder", "reminders_list_reminders"]
    assert route("hello, how are you?", _groups()) == []
    # Nothing named: the few best matches.
    assert "files_read_file" in [t.name for t in route("read todo.txt", _groups())]


def test_routing_includes_the_app_on_screen_when_the_request_is_about_it():
    names = [t.name for t in route("list them", _groups(), on_screen=["files"])]
    assert names == ["files_list_files"]


def test_routing_ranks_all_groups_without_used_blocking_new_groups():
    groups = [
        *_groups(),
        Group("gcal", "Calendar", "Google Calendar.", ("calendar", "event"),
              [ModelTool("gcal_list_events", "List events on a day.", {"properties": {}}, "gcal", None, 0)]),
    ]
    names = [t.name for t in route("list upcoming events", groups, on_screen=["reminders"], used=["files"], max_tools=4)]
    assert "gcal_list_events" in names


async def test_category_discovery_tools_load_on_demand(srv):
    async def list_events(run, args):
        return ToolResult(True, '{"events":["Dentist 10am"]}')

    gcal = Group(
        "gcal",
        "Calendar",
        "Google Calendar events.",
        ("calendar",),
        [ModelTool("gcal_list_events", "List events on a day.", {"properties": {"day": {"type": "string"}}}, "gcal", list_events, 0)],
    )
    toolset = ToolSet([], 200, groups=[gcal])
    turn, run, prov = await go(
        srv,
        [
            [("tools_list_categories", {})],
            [("tools_load_category", {"category": "gcal"})],
            [("gcal_list_events", {"day": "2026-12-12"})],
            "You have Dentist at 10am.",
        ],
        toolset,
        "for 12th dec",
    )
    assert turn.answer == "You have Dentist at 10am."
    assert "gcal" in run.calls[0]["content"]
    assert "gcal_list_events" in [t["name"] for t in prov.calls[2]["tools"]]
    assert run.calls[2]["ok"] is True


def test_app_tools_off_setting_filters_groups_and_state_lists_tools(srv):
    apps_state = {a["id"]: a for a in srv.state()["apps"]}
    assert "files" in apps_state and any(t["name"] == "read_file" for t in apps_state["files"]["tools"])
    srv.settings.set({"files": ["read_file"]}, "tools_off")
    file_tools = [t.name for g in srv.groups(None, True) if g.id == "files" for t in g.tools]
    assert "files_read_file" not in file_tools
    assert "files_list_files" in file_tools
    assert "tools" in apps_state and [t["name"] for t in apps_state["tools"]["tools"]] == ["list_categories", "load_category"]
    g = Group("gcal", "Calendar", "Google Calendar.", ("calendar",), [ModelTool("gcal_list_events", "List events.", {"properties": {}}, "gcal", None, 0)])
    ts = ToolSet([], 200, groups=[g], tools_off={"list_categories"})
    assert [t.name for t in ts.tools] == ["tools_load_category"]
    assert guards.refuses("I can't open the 'settings' app as it's not a recognized app.")


def test_tool_order_is_stable_between_turns():
    a = [t.name for t in route("remind me and list reminders", _groups())]
    b = [t.name for t in route("list reminders and remind me", _groups())]
    assert a == b


async def test_followup_requests_skip_single_render_so_the_model_can_summarize(srv):
    turn, run, prov = await go(srv, [[("read_items", {})], "Summary: just milk."], Box(), "check my items and summerize")
    assert turn.answer == "Summary: just milk."
    assert len(prov.calls) == 2


async def test_false_refusal_is_nudged_to_call_tool(srv):
    turn, run, prov = await go(
        srv,
        ["I cannot use the web search tool as it is not available to me.", [("read_items", {})], "Found milk."],
        Box(),
        "use the web search tool",
    )
    assert turn.answer == "Found milk."
    assert len(prov.calls) == 3
    assert any(ev.get("kind") == "discard" and ev.get("reason") == "refusal" for ev in run.events)
