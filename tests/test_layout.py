"""Layout tree changes, validation and undo."""
from __future__ import annotations

import pytest

from atomic.core import layout as L
from atomic.core.errors import ToolError

APPS = {"chat", "reminders", "files", "notes", "terminal"}
NAMES = {"chat": "Chat", "reminders": "Reminders", "files": "Files", "terminal": "Terminal", "notes": "Notes"}


def apps_in(lay):
    return [p["app"] for p in L.panels(lay)]


def test_opening_a_panel_left_of_another_splits_that_panel():
    lay = L.default_layout()
    lay, _ = L.open_panel(lay, "reminders", "right", names=NAMES)
    lay, _ = L.open_panel(lay, "files", "left", "reminders", names=NAMES)
    root = lay["root"]
    assert root["dir"] == "row" and [c["app"] for c in root["children"]] == ["chat", "files", "reminders"]
    assert abs(sum(root["sizes"]) - 1) < 1e-6


def test_opening_at_the_bottom_makes_a_column_and_tabs_group_panels():
    lay, _ = L.open_panel(L.default_layout(), "terminal", "bottom", names=NAMES)
    assert lay["root"]["dir"] == "column" and apps_in(lay) == ["chat", "terminal"]
    lay, _ = L.open_panel(lay, "files", "tab", "terminal", names=NAMES)
    tabs = [n for n in lay["root"]["children"] if n["type"] == "tabs"]
    assert tabs and [c["app"] for c in tabs[0]["children"]] == ["terminal", "files"] and tabs[0]["active"] == 1


def test_moving_a_panel_keeps_its_identity_and_cleans_up():
    lay, _ = L.open_panel(L.default_layout(), "reminders", "right", names=NAMES)
    pid = L.find(lay, "reminders")["id"]
    lay = L.move_panel(lay, "Reminders", "left", "chat", names=NAMES)
    assert [c["app"] for c in lay["root"]["children"]] == ["reminders", "chat"]
    assert L.find(lay, "reminders")["id"] == pid
    lay = L.move_panel(lay, "reminders", "floating", names=NAMES)
    assert lay["floating"][0]["panel"]["id"] == pid
    assert apps_in(lay) == ["chat", "reminders"]


def test_the_chat_closes_like_any_panel_and_an_empty_screen_stays_empty():
    lay, _ = L.open_panel(L.default_layout(), "files", "right", names=NAMES)
    assert apps_in(L.close_panel(lay, "chat", NAMES)) == ["files"]
    assert apps_in(L.close_panel(lay, "files", NAMES)) == ["chat"]
    empty = L.close_panel(L.default_layout(), "chat", NAMES)
    assert apps_in(empty) == []
    assert empty["root"] == {"type": "split", "dir": "row", "sizes": [], "children": []}
    assert apps_in(L.validate(empty, APPS)) == []
    assert apps_in(L.open_panel(empty, "files", "right", names=NAMES)[0]) == ["files"]
    assert apps_in(L.open_panel(empty, "reminders", "tab", names=NAMES)[0]) == ["reminders"]


def test_resize_swap_and_maximize():
    lay, _ = L.open_panel(L.default_layout(), "files", "right", names=NAMES)
    lay = L.resize_panel(lay, "files", 0.3, NAMES)
    assert lay["root"]["sizes"] == [0.7, 0.3]
    lay = L.swap_panels(lay, "chat", "files", NAMES)
    assert [c["app"] for c in lay["root"]["children"]] == ["files", "chat"]
    lay = L.maximize_panel(lay, "files", NAMES)
    assert lay["maximized"] == L.find(lay, "files")["id"]


def test_unknown_panels_and_places_give_clear_errors():
    with pytest.raises(ToolError, match="No open panel matches 'mail'"):
        L.close_panel(L.default_layout(), "mail", NAMES)
    with pytest.raises(ToolError, match="Places are"):
        L.open_panel(L.default_layout(), "files", "diagonal", names=NAMES)


def test_a_whole_layout_is_validated_and_normalized():
    tree = {"root": {"type": "split", "dir": "row", "children": [
        {"type": "panel", "app": "chat"},
        {"type": "split", "dir": "row", "children": [{"type": "panel", "app": "files"}, {"type": "panel", "app": "reminders"}]}]}}
    lay = L.validate(tree, APPS)
    assert [c["app"] for c in lay["root"]["children"]] == ["chat", "files", "reminders"]   # same-direction splits flatten
    with pytest.raises(ToolError, match="no panel called"):
        L.validate({"root": {"type": "panel", "app": "nope"}}, APPS)
    assert apps_in(L.validate({"root": {"type": "panel", "app": "files"}}, APPS)) == ["files"]


async def test_agent_layout_changes_can_be_undone(srv):
    from atomic.agent.core_tools import ui_group
    from conftest import make_run
    tools = {t.name: t for t in ui_group(srv).tools}
    before = srv.ui.layout
    res = await tools["ui_open_panel"].invoke(make_run(srv), {"panel": "notes", "where": "left"})
    assert res.ok and res.undo
    assert apps_in(srv.ui.layout) == ["notes", "chat"]
    rev = srv.ui.layout_rev
    await srv.core.undo.undo(res.undo)
    assert srv.ui.layout == before
    assert srv.ui.layout_rev > rev   # an undone layout is newer, so pages take it


async def test_settings_is_a_pop_up_and_never_a_panel(srv):
    import json
    from atomic.agent.core_tools import ui_group
    from conftest import make_run
    tools = {t.name: t for t in ui_group(srv).tools}
    assert "settings" not in srv.ui.names()
    before, q = srv.ui.layout, srv.bus.subscribe()
    try:
        for tool, args in (("ui_open_panel", {"panel": "Preferences", "where": "left", "params": {"section": "models"}}), ("ui_close_panel", {"panel": "settings"})):
            assert (await tools[tool].invoke(make_run(srv), args)).ok
        said = [e for e in (json.loads(q.get_nowait()) for _ in range(q.qsize())) if e["kind"] == "settings_dialog"]
    finally:
        srv.bus.unsubscribe(q)
    assert [(e["open"], e["section"]) for e in said] == [(True, "models"), (False, None)]
    assert srv.ui.layout == before
    assert not (await tools["ui_maximize_panel"].invoke(make_run(srv), {"panel": "settings"})).ok
    # A layout from when it was a panel opens without it.
    old, _ = L.open_panel(L.default_layout(), "settings", "right", names={**NAMES, "settings": "Settings"})
    srv.core.db.kv_set("layout", old)
    srv.core.db.kv_set("layouts", {"Old": {"name": "Old", "layout": old}})
    assert apps_in(srv.ui.layout) == apps_in(srv.ui.find_saved("old")["layout"]) == ["chat"]


async def test_saved_layouts_record_what_panels_show(srv):
    lay, leaf = L.open_panel(srv.ui.layout, "notes", "right", params={"note": "n1"}, names=srv.ui.names())
    srv.ui.set_layout(lay)
    srv.ui.save_layout("Morning")
    srv.ui.set_layout(L.default_layout())
    saved = srv.ui.find_saved("morning")
    assert L.find(saved["layout"], "notes")["params"] == {"note": "n1"}


async def test_saved_layouts_do_not_keep_calendar_day(srv):
    lay, _ = L.open_panel(
        srv.ui.layout,
        "gcal",
        "right",
        params={"mode": "week", "account": "a@b.com", "day": "2026-01-15"},
        names=srv.ui.names(),
    )
    srv.ui.set_layout(lay)
    saved = srv.ui.save_layout("Work", conversation="conv-123")
    assert "conversation" not in saved
    assert L.find(saved["layout"], "gcal")["params"] == {"mode": "week", "account": "a@b.com"}

    # Even a previously saved layout with an older `day` strips it when opened.
    raw = srv.ui.saved()
    L.find(raw["Work"]["layout"], "gcal")["params"]["day"] = "2025-11-01"
    srv.core.db.kv_set("layouts", raw)
    opened = srv.ui.find_saved("work")
    assert L.find(opened["layout"], "gcal")["params"] == {"mode": "week", "account": "a@b.com"}


async def test_theme_values_come_from_fixed_lists(srv):
    from atomic.agent.core_tools import ui_group
    from conftest import make_run
    tools = {t.name: t for t in ui_group(srv).tools}
    ok = await tools["ui_theme"].invoke(make_run(srv), {"accent": "teal", "mode": "dark"})
    assert ok.ok and srv.ui.prefs["theme"]["accent"] == "teal"
    custom = await tools["ui_theme"].invoke(make_run(srv), {"accent": "#ff0000"})
    assert custom.ok and srv.ui.prefs["theme"]["accent"] == "#ff0000"
    assert srv.ui.prefs["theme"]["style"] == "glass"
    style = await tools["ui_theme"].invoke(make_run(srv), {"style": "brutal"})
    assert style.ok and srv.ui.prefs["theme"]["style"] == "brutal"
    bad = await tools["ui_theme"].invoke(make_run(srv), {"accent": "neon-rainbow"})
    assert not bad.ok and "not allowed" in bad.content


async def test_last_docked_panel_cannot_float_and_prefs_support_leader_keys(srv):
    from atomic.agent.core_tools import ui_group
    from conftest import make_run
    lay = L.default_layout()
    with pytest.raises(ToolError, match="stay docked"):
        L.move_panel(lay, "chat", "floating", names=NAMES)

    lay, leaf = L.open_panel(lay, "files", "floating", names=NAMES)
    lay = L.set_float_pos(lay, leaf["id"], 145, 220)
    assert lay["floating"][0]["x"] == 145 and lay["floating"][0]["y"] == 220

    srv.commands = {"panel.close", "chat.new"}
    tools = {t.name: t for t in ui_group(srv).tools}
    res = await tools["ui_keys"].invoke(make_run(srv), {"key": "leader g c", "command": "panel.close"})
    assert res.ok and srv.ui.prefs["leader_keys"]["g c"] == "panel.close"
    await srv.core.undo.undo(res.undo)
    assert srv.ui.prefs["leader_keys"] == {}


def test_open_panel_clears_maximized_state():
    lay = L.maximize_panel(L.default_layout(), "chat", NAMES)
    assert lay["maximized"] is not None
    lay, _ = L.open_panel(lay, "notes", "right", names=NAMES)
    assert lay["maximized"] is None and apps_in(lay) == ["chat", "notes"]


def test_close_group_closes_all_tabs_including_the_chats():
    lay, _ = L.open_panel(L.default_layout(), "files", "right", names=NAMES)
    lay, _ = L.open_panel(lay, "reminders", "tab", "files", names=NAMES)
    lay, _ = L.open_panel(lay, "notes", "tab", "files", names=NAMES)
    assert apps_in(lay) == ["chat", "files", "reminders", "notes"]
    # Closing one tab keeps the rest.
    one = L.close_panel(lay, "reminders", NAMES)
    assert apps_in(one) == ["chat", "files", "notes"]
    # Closing the panel group closes all tabs on it.
    closed = L.close_group(lay, "files", NAMES)
    assert apps_in(closed) == ["chat"]
    # A tab group holding the chat closes too.
    lay, _ = L.open_panel(L.default_layout(), "files", "right", names=NAMES)
    lay, _ = L.open_panel(lay, "reminders", "tab", "chat", names=NAMES)
    assert apps_in(L.close_group(lay, "reminders", NAMES)) == ["files"]


def test_maximizing_and_closing_tabs_keeps_tab_group_consistent():
    lay, _ = L.open_panel(L.default_layout(), "files", "right", names=NAMES)
    lay, _ = L.open_panel(lay, "reminders", "tab", "files", names=NAMES)
    lay, _ = L.open_panel(lay, "notes", "tab", "files", names=NAMES)
    # Notes is active (index 2); maximizing files should also focus files (index 0).
    lay = L.maximize_panel(lay, "files", NAMES)
    tabs = next(c for c in lay["root"]["children"] if c["type"] == "tabs")
    assert lay["maximized"] == L.find(lay, "files")["id"]
    assert tabs["active"] == 0
    # Closing the active maximized tab keeps the group maximized onto the remaining tab.
    lay = L.close_panel(lay, "files", NAMES)
    assert lay["maximized"] == L.find(lay, "reminders")["id"]
    # Closing the entire tab group clears maximized.
    lay = L.close_group(lay, "reminders", NAMES)
    assert lay["maximized"] is None


async def test_saved_prompts_persist_via_prefs(srv):
    import httpx
    from atomic.server import create_app

    app = create_app(srv)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:5080") as client:
        r = await client.put("/api/prefs", json={"prompts": [
            {"title": "Today's mail", "text": "Check mails received today and summarize."},
            {"title": "", "text": "Review open PRs and CI failures in my repo"},
            {"title": "Empty", "text": "   "},
        ]})
        assert r.status_code == 200
        prompts = r.json()["prompts"]
        assert len(prompts) == 2
        assert prompts[0]["title"] == "Today's mail" and prompts[0]["id"]
        assert prompts[1]["title"].startswith("Review open PRs")
        # Reloading state returns persisted prompts.
        state = (await client.get("/api/state")).json()
        assert [p["title"] for p in state["prefs"]["prompts"]] == [p["title"] for p in prompts]
        # Deleting removes it.
        r2 = await client.put("/api/prefs", json={"prompts": [prompts[1]]})
        assert len(r2.json()["prompts"]) == 1 and r2.json()["prompts"][0]["id"] == prompts[1]["id"]
        # Per-app combined Google account toggles persist via GET/PUT /api/prefs and merge cleanly.
        r3 = await client.put("/api/prefs", json={"app_accounts": {"gmail": ["me@example.com", "work@example.com", "me@example.com"]}})
        assert r3.status_code == 200 and r3.json()["app_accounts"]["gmail"] == ["me@example.com", "work@example.com"]
        r4 = await client.put("/api/prefs", json={"app_accounts": {"gcal": ["work@example.com"]}})
        assert r4.json()["app_accounts"] == {"gmail": ["me@example.com", "work@example.com"], "gcal": ["work@example.com"]}
        assert (await client.get("/api/prefs")).json()["app_accounts"] == r4.json()["app_accounts"]


async def test_agent_full_ui_control_focus_tabs_maximize_and_close_others(srv):
    import json
    from atomic.agent.core_tools import ui_group
    from conftest import make_run

    tools = {t.name: t for t in ui_group(srv).tools}
    q = srv.bus.subscribe()
    try:
        # Aliases like "email" / "Google Calendar" work for open & layout ops.
        assert srv.ui.check_app("email") == "gmail"
        assert srv.ui.check_app("Google Calendar") == "gcal"

        # Open reminders next to chat, then add files and notes as tabs inside reminders.
        await tools["ui_open_panel"].invoke(make_run(srv), {"panel": "reminders", "where": "right"})
        await tools["ui_open_panel"].invoke(make_run(srv), {"panel": "files", "where": "tab", "of": "reminders"})
        await tools["ui_open_panel"].invoke(make_run(srv), {"panel": "notes", "where": "tab", "of": "reminders"})
        # Notes is active tab (index 2); focusing "reminders" activates tab 0 and publishes focus.
        res = await tools["ui_focus_panel"].invoke(make_run(srv), {"panel": "reminders"})
        tabs = next(c for c in srv.ui.layout["root"]["children"] if c["type"] == "tabs")
        evs = []
        while not q.empty():
            evs.append(json.loads(q.get_nowait()))
        focus_events = [e["panel"] for e in evs if e["kind"] == "focus"]
        assert res.ok and tabs["active"] == 0 and focus_events[-1] == L.find(srv.ui.layout, "reminders")["id"]

        # Even if a model calls ui_open_panel(where="tab") without "of" on an already-open tab, it switches tabs in place!
        await tools["ui_open_panel"].invoke(make_run(srv), {"panel": "files", "where": "tab"})
        tabs = next(c for c in srv.ui.layout["root"]["children"] if c["type"] == "tabs")
        assert tabs["active"] == 1 and apps_in(srv.ui.layout) == ["chat", "reminders", "files", "notes"]

        # Maximizing an app that isn't open yet ("gmail" via "email") opens & maximizes it.
        res = await tools["ui_maximize_panel"].invoke(make_run(srv), {"panel": "email"})
        assert res.ok and srv.ui.layout["maximized"] == L.find(srv.ui.layout, "gmail")["id"]

        # Focusing a panel behind another maximized panel unmaximizes to reveal it and activates its tab.
        await tools["ui_open_panel"].invoke(make_run(srv), {"panel": "reminders"})
        assert srv.ui.layout["maximized"] is None
        tabs = next(c for c in srv.ui.layout["root"]["children"] if c["type"] == "tabs")
        assert tabs["active"] == 0

        # Save & delete layout tool works.
        await tools["ui_save_layout"].invoke(make_run(srv), {"name": "Work"})
        assert srv.ui.find_saved("Work")
        del_res = await tools["ui_delete_layout"].invoke(make_run(srv), {"name": "Work"})
        assert del_res.ok and "Work" not in srv.ui.saved()

        # Closing all other panels except files keeps only Chat and Files.
        res = await tools["ui_close_other_panels"].invoke(make_run(srv), {"keep": "files"})
        assert res.ok and apps_in(srv.ui.layout) == ["chat", "files"]
        assert srv.ui.layout["maximized"] is None

        # Closing all other panels except chat leaves only Chat.
        res = await tools["ui_close_other_panels"].invoke(make_run(srv), {"keep": "chat"})
        assert res.ok and apps_in(srv.ui.layout) == ["chat"]
    finally:
        srv.bus.unsubscribe(q)


def test_move_group_moves_and_merges_entire_tab_groups():
    lay = L.default_layout()
    lay, files = L.open_panel(lay, "files", "right")
    lay, rem = L.open_panel(lay, "reminders", "bottom", files["id"])
    lay, notes = L.open_panel(lay, "notes", "tab", rem["id"])
    # Move the entire [reminders, notes] tab group to the left of Chat.
    lay = L.move_group(lay, rem["id"], "left", L.find(lay, "chat")["id"])
    left_group = lay["root"]["children"][0]
    assert left_group["type"] == "tabs" and [c["app"] for c in left_group["children"]] == ["reminders", "notes"]
    # Merge the entire [reminders, notes] tab group into Files -> all three tabs together!
    lay = L.move_group(lay, rem["id"], "tab", files["id"])
    merged = lay["root"]["children"][1]
    assert merged["type"] == "tabs" and [c["app"] for c in merged["children"]] == ["files", "reminders", "notes"]
    assert merged["children"][merged["active"]]["app"] == "notes"


def test_reordering_tabs_keeps_the_active_tab():
    lay, _ = L.open_panel(L.default_layout(), "terminal", "bottom", names=NAMES)
    lay, _ = L.open_panel(lay, "files", "tab", "terminal", names=NAMES)
    lay, _ = L.open_panel(lay, "reminders", "tab", "terminal", names=NAMES)
    tabs = next(n for n in lay["root"]["children"] if n["type"] == "tabs")
    ids = {c["app"]: c["id"] for c in tabs["children"]}
    active = tabs["children"][tabs["active"]]["app"]
    lay = L.reorder_tab(lay, ids["reminders"], ids["terminal"])
    tabs = next(n for n in lay["root"]["children"] if n["type"] == "tabs")
    assert [c["app"] for c in tabs["children"]][0] == "reminders"
    assert tabs["children"][tabs["active"]]["app"] == active
    lay = L.reorder_tab(lay, ids["reminders"], ids["files"], after=True)
    tabs = next(n for n in lay["root"]["children"] if n["type"] == "tabs")
    assert [c["app"] for c in tabs["children"]].index("reminders") == len(tabs["children"]) - 1
    with pytest.raises(ToolError):
        L.reorder_tab(lay, ids["reminders"], next(p["id"] for p in L.panels(lay) if p["app"] == "chat"))
