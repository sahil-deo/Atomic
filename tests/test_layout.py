"""Layout tree changes, validation and undo."""
from __future__ import annotations

import pytest

from atomic.core import layout as L
from atomic.core.errors import ToolError

APPS = {"chat", "reminders", "files", "settings", "terminal"}
NAMES = {"chat": "Chat", "reminders": "Reminders", "files": "Files", "terminal": "Terminal", "settings": "Settings"}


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


def test_the_chat_cannot_be_closed_but_other_panels_can():
    lay, _ = L.open_panel(L.default_layout(), "files", "right", names=NAMES)
    with pytest.raises(ToolError, match="chat cannot be closed"):
        L.close_panel(lay, "chat", NAMES)
    assert apps_in(L.close_panel(lay, "files", NAMES)) == ["chat"]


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
    with pytest.raises(ToolError, match="chat must stay open"):
        L.validate({"root": {"type": "panel", "app": "files"}}, APPS)


async def test_agent_layout_changes_can_be_undone(srv):
    from atomic.agent.core_tools import ui_group
    from conftest import make_run
    tools = {t.name: t for t in ui_group(srv).tools}
    before = srv.ui.layout
    res = await tools["ui_open_panel"].invoke(make_run(srv), {"panel": "settings", "where": "left"})
    assert res.ok and res.undo
    assert apps_in(srv.ui.layout) == ["settings", "chat"]
    await srv.core.undo.undo(res.undo)
    assert srv.ui.layout == before


async def test_saved_layouts_record_what_panels_show(srv):
    lay, leaf = L.open_panel(srv.ui.layout, "settings", "right", params={"section": "models"}, names=srv.ui.names())
    srv.ui.set_layout(lay)
    srv.ui.save_layout("Morning")
    srv.ui.set_layout(L.default_layout())
    saved = srv.ui.find_saved("morning")
    assert L.find(saved["layout"], "settings")["params"] == {"section": "models"}


async def test_theme_values_come_from_fixed_lists(srv):
    from atomic.agent.core_tools import ui_group
    from conftest import make_run
    tools = {t.name: t for t in ui_group(srv).tools}
    ok = await tools["ui_theme"].invoke(make_run(srv), {"accent": "teal", "mode": "dark"})
    assert ok.ok and srv.ui.prefs["theme"]["accent"] == "teal"
    bad = await tools["ui_theme"].invoke(make_run(srv), {"accent": "#ff0000"})
    assert not bad.ok and "not allowed" in bad.content
