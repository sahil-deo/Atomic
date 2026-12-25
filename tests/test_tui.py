"""The terminal interface (atomic/tui): its parts on their own, then the whole of it against a real server on this computer."""
from __future__ import annotations

import ast
import asyncio
import json
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from atomic.tui import lenses
from atomic.tui.app import Atomic
from atomic.tui.host import Host, HostError
from atomic.tui.lenses import from_markdown, to_markdown
from atomic.tui.line import split_todo
from atomic.tui.rows import Row, clean, search
from atomic.tui.stream import ToolCall, choices_from
from atomic.tui.theme import Ink, parse_colours
from conftest import NOW, FakeProvider


@pytest.mark.parametrize("text, what, when", [
    ("call mum tomorrow 9am", "call mum", "tomorrow 9am"),
    ("stand up every weekday at 9", "stand up", "every weekday at 9"),
    ("send the report by friday 17:00", "send the report", "friday 17:00"),
    ("look at 3 designs", "look at 3 designs", ""),
    ("buy milk", "buy milk", ""),
    ("tomorrow", "tomorrow", ""),
])
def test_a_todo_gives_up_only_its_time(text, what, when):
    assert split_todo(text, NOW)[:2] == (what, when)


def test_replies_come_from_a_question_with_a_short_list():
    assert choices_from("Which Sam?\n- Sam **Lee**\n- Sam Ray") == ["Sam Lee", "Sam Ray"]
    assert choices_from("1. Now\n2. Later\n\nWhen?") == ["Now", "Later"]
    assert choices_from("Done:\n- one\n- two") == []


def test_a_note_survives_the_editor():
    n = {"title": "Shop", "text": "for Sunday", "items": [{"text": "milk", "done": True}, {"text": "eggs", "done": False}]}
    assert from_markdown(to_markdown(n)) == (n["title"], n["text"], n["items"])


def test_outside_text_cannot_control_the_terminal():
    assert clean("a\x1b]52;c;x\x07b\u202ec\nd") == "a]52;c;xbc d"


def test_colours_follow_the_terminal():
    assert parse_colours("\x1b]11;rgb:ffff/ffff/ffff\x07\x1b]10;rgb:00/00/00\x07") == ("#ffffff", "#000000")
    assert parse_colours("\x1b[?62c") is None
    assert Ink.make(None, ("#ffffff", "#000000")).bg == "#ffffff"
    assert Ink.make({"theme": {"mode": "dark"}}, ("#ffffff", "#000000")).dark


def test_search_puts_the_closest_title_first():
    rows = [Row("1", "Automations"), Row("2", "Mail"), Row("h", "Heading", head=True), Row("3", "Notes", sub="email drafts")]
    assert [r.key for r in search(rows, "mai")] == ["2", "1", "3"]


def test_lenses_only_use_tools_and_arguments_that_exist(srv):
    """The deck calls the apps by name, so a renamed tool or argument must fail here and not on the owner's screen."""
    tree, seen = ast.parse(Path(lenses.__file__).read_text("utf-8")), 0
    for c in ast.walk(tree):
        if not isinstance(c, ast.Call) or len(c.args) < 2 or not all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in c.args[:2]):
            continue
        what = c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", "")
        if what not in ("tool", "call", "run_tool", "view"):
            continue
        app, name = c.args[0].value, c.args[1].value
        found = srv.core.apps[app].tool(name) if app in srv.core.apps else None
        assert found, f"{app}.{name} is not a tool"
        given = {k.arg for k in c.keywords if k.arg}
        dicts = [c.args[2]] if what == "view" and len(c.args) > 2 else c.args[2].elts if what == "run_tool" and isinstance(c.args[2], ast.List) else []
        given |= {k.value for d in dicts if isinstance(d, ast.Dict) for k in d.keys if isinstance(k, ast.Constant)}
        assert given <= set(found.params), f"{app}.{name} has no {given - set(found.params)}"
        seen += 1
    assert seen > 50


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def live(srv, tmp_path):
    """The server on a port, with a scripted model."""
    from atomic.__main__ import serve
    srv.settings.set({"default": "demo", "saved": {"demo": {"provider": "ollama", "model": "demo", "profile": "small"}}}, "models")
    srv.model = FakeProvider([])
    srv.runs.provider = lambda mid: srv.model
    srv.port = free_port()
    server = serve(srv, "127.0.0.1", srv.port)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    yield srv
    Host(f"http://127.0.0.1:{srv.port}", server, thread, srv).stop()


async def until(pilot, ok, what: str):
    for _ in range(200):
        await pilot.pause(0.02)
        if ok():
            return
    raise AssertionError(f"waited too long for {what}")


def tui(srv, folder) -> Atomic:
    return Atomic(f"http://127.0.0.1:{srv.port}", folder=str(folder))


async def test_point_at_a_file_ask_and_approve(live, tmp_path):
    (tmp_path / "shared" / "a.txt").write_text("one")
    app = tui(live, tmp_path)
    async with app.run_test(size=(140, 40)) as pilot:
        await until(pilot, lambda: app.state["apps"], "the server")
        await pilot.press(*"/files", "enter")
        await until(pilot, lambda: app.side.row, "the files")
        assert app.side.row.title == "a.txt"
        path = str(tmp_path / "shared" / "a.txt")
        live.model.replies = [[("files_write_file", {"path": path, "text": "two"})], "Changed **it**."]
        assert app.line.focused_here                # opening an app leaves the keyboard in the chat
        await pilot.press(*"change this file", "enter")
        await until(pilot, lambda: app.dock_.card, "the approval card")
        assert f'"this" is the file {path}' in live.model.calls[0]["messages"][-1]["content"]
        await pilot.press("ctrl+y")                 # too soon: nobody can have read it
        assert app.dock_.card and Path(path).read_text() == "one"
        app.dock_.since -= 1
        await pilot.press("ctrl+y")
        await until(pilot, lambda: not app.running and app.stream_.last_answer(), "the answer")
        assert Path(path).read_text() == "two" and app.stream_.last_answer() == "Changed **it**."
        assert app.stream_.query_one(ToolCall).verdict == "approved" and app.side.lens.app == "files"


async def test_todos_beside_the_chat(live, tmp_path):
    for text in ("buy milk", "call mum"):
        await live.core.call_app_tool("reminders", "add_todo", {"text": text}, origin="owner")
    app = tui(live, tmp_path)
    async with app.run_test(size=(120, 36)) as pilot:
        await until(pilot, lambda: app.state["apps"], "the server")
        await pilot.press(*"/todos", "enter")
        await until(pilot, lambda: len(app.side.items.rows) == 2, "the list")
        await pilot.press("tab", "space", "space", "x")    # select both, then finish them together
        await until(pilot, lambda: not app.side.items.rows, "both to be done")
        await pilot.press("u")
        await until(pilot, lambda: len(app.side.items.rows) == 1, "one to come back")
        await pilot.press("escape")
        assert app.side.lens is None and not app.side.display and app.line.focused_here


async def test_a_presentation_is_opened_turned_and_presented(live, tmp_path):
    deck = tmp_path / "shared" / "Presentations" / "Plan.md"
    deck.parent.mkdir()
    deck.write_text("# Plan\n\n---\n\n## Costs\n\n120\n\n<!-- say it slowly -->\n\n---\n\n## End\n")
    app = tui(live, tmp_path)
    async with app.run_test(size=(120, 36)) as pilot:
        await until(pilot, lambda: app.state["apps"], "the server")
        live.model.replies = [[("presentations_open_presentation", {"presentation": "plan", "slide": 2})], "Here."]
        await pilot.press(*"show slide 2 of the plan deck", "enter")
        await until(pilot, lambda: app.side.shown.notes == "say it slowly" and not app.running, "the slide")
        assert app.side.shown.text == "## Costs\n\n120" and app.line.focused_here
        await pilot.press("tab", "p")
        await until(pilot, lambda: app.presenting and app.side.row and app.side.row.title == "Costs" and app.side.turning, "the show")
        assert not app.line.region.width                   # nothing but the slide
        await pilot.press("space")
        await until(pilot, lambda: app.side.shown.text == "## End", "the next slide")
        await pilot.press("left", "escape")
        assert not app.presenting and app.side.row.title == "Costs"
        await pilot.press("d", "d")
        await until(pilot, lambda: "Costs" not in deck.read_text(), "the slide to go")
        assert deck.read_text().split() == ["#", "Plan", "---", "##", "End"]


async def test_the_answer_to_an_approval_is_in_sight_in_a_small_terminal(live, tmp_path):
    (tmp_path / "shared" / "a.txt").write_text("\n".join(map(str, range(40))))
    app = tui(live, tmp_path)
    async with app.run_test(size=(80, 24)) as pilot:
        await until(pilot, lambda: app.state["apps"], "the server")
        app.go_app("files")
        live.model.replies = [[("files_write_file", {"path": str(tmp_path / "shared" / "a.txt"), "text": "x"})], "Done."]
        await pilot.press(*"empty it", "enter")
        await until(pilot, lambda: app.dock_.card and app.query_one("#keys").region.height, "the approval card")
        await pilot.pause(0.1)
        for part in ("#keys", "#editor"):
            assert app.screen.region.contains_region(app.query_one(part).region)
        await pilot.press("ctrl+n")


async def test_a_missing_detail_is_asked_on_the_line(live, tmp_path):
    app = tui(live, tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await until(pilot, lambda: app.state["apps"], "the server")
        live.model.replies = [[("reminders_add_todo", {})]]
        await pilot.press(*"add a to-do", "enter")
        await until(pilot, lambda: app.line.question, "the question")
        await pilot.press(*"water plants", "enter")
        await until(pilot, lambda: not app.line.question, "the answer")
        app.go_app("reminders")
        await until(pilot, lambda: [r.title for r in app.side.items.rows] == ["water plants"], "the to-do")


async def test_the_terminal_and_the_browser_do_not_move_each_other(live, tmp_path):
    await live.core.call_app_tool("reminders", "add_todo", {"text": "Buy milk"}, origin="owner")
    app, before, events = tui(live, tmp_path), json.dumps(live.ui.layout), live.bus.subscribe()
    async with app.run_test(size=(140, 40)) as pilot:
        await until(pilot, lambda: app.state["apps"], "the server")
        live.model.replies = [[("ui_open_app", {"app": "notes"})], "Here."]
        await pilot.press(*"open notes", "enter")
        await until(pilot, lambda: app.side.lens and app.side.lens.app == "notes" and not app.running, "Notes")
        offered = str(live.model.calls[0]["tools"])
        assert "ui_open_app" in offered and "ui_open_panel" not in offered
        assert "terminal interface" in live.model.calls[0]["messages"][0]["content"]
        live.model.replies = [[("reminders_open_todo", {"todo": "milk"})], "Here."]
        await pilot.press(*"open the milk to-do", "enter")
        await until(pilot, lambda: app.side.lens.app == "reminders" and app.side.has_class("reading") and not app.running, "the to-do")
        assert app.side.row.title == "Buy milk"
        seen = [json.loads(events.get_nowait())["kind"] for _ in range(events.qsize())]
        assert not {"layout", "focus", "navigate"} & set(seen) and json.dumps(live.ui.layout) == before

        live.model.replies = [[("ui_close_app", {})], "Closed."]
        await pilot.press(*"close it", "enter")
        await until(pilot, lambda: app.side.lens is None and not app.running, "the app to close")

        # What the browser opens, and what it is asked to approve, stays there.
        live.ui.show("files", {})
        card = asyncio.ensure_future(live.core.approvals.ask(SimpleNamespace(
            conversation="web", id="r", untrusted=[], surface="gui", waiting=False, emit=lambda *a, **k: None, cancelled=asyncio.Event()),
            tool="x", app=None, text="x", effect="write"))
        await until(pilot, lambda: app.state["approvals"], "the card's event")
        assert app.side.lens is None and not app.dock_.card
        card.cancel()


def test_it_will_not_join_another_data_folder(live, tmp_path, monkeypatch):
    assert Host.find_or_start("127.0.0.1", live.port).joined
    monkeypatch.setenv("ATOMIC_HOME", str(tmp_path / "other"))
    with pytest.raises(HostError, match="another data folder"):
        Host.find_or_start("127.0.0.1", live.port)
