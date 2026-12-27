"""Tests for the Whiteboard app: diagrams laid out from names, pictures, changes by name, and the panel's saves."""
from __future__ import annotations

import pytest

from atomic.apps.whiteboard.layout import arrange, box_size
from atomic.apps.whiteboard.pen import through, trace
from atomic.core.api import ToolError
from conftest import make_run

BOXES = [{"name": "User", "shape": "ellipse"}, {"name": "API server", "color": "blue"}, {"name": "Cache", "shape": "database"}, {"name": "Database", "shape": "cylinder"}]
ARROWS = [{"from": "User", "to": "API server", "label": "HTTPS"}, {"from": "API server", "to": "Cache"}, {"from": "api server", "to": "Database"}]


async def call(srv, tool, origin="agent", **args):
    return (await srv.core.call_app_tool("whiteboard", tool, args, run=make_run(srv), origin=origin))[0]


async def drawn(srv, title="Checkout"):
    made = await call(srv, "draw_diagram", title=title, boxes=BOXES, arrows=ARROWS)
    return made, await call(srv, "load", "owner", drawing_id=made["id"])


def by_text(d, text):
    return next(e for e in d["elements"] if e.get("text") == text)


def apart(rects):
    rects = list(rects)
    return all(a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1]
               for i, a in enumerate(rects) for b in rects[i + 1:])


@pytest.mark.parametrize("direction", ["down", "right"])
def test_layout_keeps_boxes_apart_and_follows_the_arrows(direction):
    names = [f"n{i}" for i in range(14)]
    # A fan, an arrow that skips rows, a loop back, an arrow to itself and two boxes on their own.
    edges = [(0, 1), (0, 2), (0, 3), (1, 4), (2, 4), (3, 5), (4, 6), (5, 6), (0, 6), (6, 0), (7, 8), (8, 9), (9, 7), (6, 10), (11, 11), (5, 10)]
    sizes = {n: box_size(n * (1 + i % 4)) for i, n in enumerate(names)}
    at = arrange(sizes, [(names[a], names[b], "label") for a, b in edges], direction)
    assert set(at) == set(names) and apart((*at[n], *sizes[n]) for n in names)
    along = 1 if direction == "down" else 0
    for a, b in ((0, 1), (1, 4), (4, 6), (6, 10)):
        assert at[names[a]][along] < at[names[b]][along]


async def test_draw_diagram(srv):
    made, d = await drawn(srv)
    assert made == {"drawing": "Checkout", "id": d["id"], "shapes": 4, "arrows": 3, "shown": True}
    user, api, cache = by_text(d, "User"), by_text(d, "API server"), by_text(d, "Cache")
    assert (user["type"], api["color"], cache["type"]) == ("ellipse", "blue", "cylinder")
    assert user["y"] < api["y"] < cache["y"]
    https = by_text(d, "HTTPS")
    assert (https["from"], https["to"]) == (user["id"], api["id"])

    again, _ = await drawn(srv)
    assert again["drawing"] == "Checkout 2"
    extra = await call(srv, "draw_diagram", title="Names", boxes=[{"name": "A"}], arrows=[{"from": "A", "to": "B"}])
    assert extra["shapes"] == 2                                     # an arrow to a box nobody listed makes that box
    with pytest.raises(ToolError, match="Two boxes"):
        await call(srv, "draw_diagram", title="x", boxes=[{"name": "A"}, {"name": "a"}])


async def test_draw_picture_forgives_words_but_not_missing_places(srv):
    made = await call(srv, "draw_picture", title="House", shapes=[
        {"type": "rectangle", "x": 100, "y": 200, "w": 200, "h": 150, "color": "brown", "fill": "solid"},
        {"type": "polygon", "points": [[80, 200], [200, 100], [320, 200]], "color": "#cc2222", "fill": "soft"},
        {"type": "circle", "x": 400, "y": 40, "w": 60, "h": 60, "color": "light yellow"}])
    d = await call(srv, "load", "owner", drawing_id=made["id"])
    assert [(e["type"], e["color"]) for e in d["elements"]] == [("rect", "orange"), ("path", "red"), ("ellipse", "yellow")]
    for bad, why in (({"type": "rect", "x": 1}, "y of the rect"), ({"type": "path", "points": [[1, 2]]}, "at least two"), ({"type": "blob", "x": 1, "y": 1}, "no shape 'blob'")):
        with pytest.raises(ToolError, match=why):
            await call(srv, "draw_picture", title="Bad", shapes=[bad])


def test_pen_paths():
    near = lambda p, q: abs(p[0] - q[0]) < .01 and abs(p[1] - q[1]) < .01
    for path, end in (("M10 10 L20 10 30 40", (30, 40)), ("m10,10 l10,0 h5 v-5", (25, 5)), ("M0 0C0 10 10 10 10 0S20-10 20 0", (20, 0)),
                      ("M0 0Q5 10 10 0T20 0", (20, 0)), ("M0 0a5 5 0 01.5.5", (.5, .5)), ("M0 0 L50 0 L50 50 Z", (0, 0))):
        assert near(trace(path)[0][-1], end), path
    circle = trace("M100 50 A50 50 0 1 1 0 50 A50 50 0 1 1 100 50")[0]
    assert all(abs(((x - 50) ** 2 + (y - 50) ** 2) ** .5 - 50) < .01 for x, y in circle)
    assert min(y for _, y in circle) < 1 and max(y for _, y in circle) > 99
    assert [len(trace(p)) for p in ("M0 0L9 9M20 20L30 30", "M0 0L9 9L9 0ZL-9 -9", "M5 5")] == [2, 2, 0]
    for bad in ("", "L1 1", "M1", "M0 0 C1 1 2 2", "M0 0 X4", "hello"):
        with pytest.raises(ValueError):
            trace(bad)
    corners = [[0, 0], [50, 80], [100, 0]]
    assert all(any(near(p, c) for p in through(corners)) for c in corners)


async def test_draw_with_the_pen(srv):
    made = await call(srv, "draw_picture", title="Cat", shapes=[
        {"type": "pen", "name": "tail", "d": "M100 200 C150 100 250 100 300 200", "color": "orange", "width": 4},
        {"type": "pen", "name": "whiskers", "d": "M10 10 L60 20 M10 30 L60 30"},
        {"type": "curve", "d": "M400 100 a20 20 0 1 0 40 0 a20 20 0 1 0 -40 0 Z", "name": "eye", "fill": "solid"},
        {"type": "pencil", "points": [[0, 0], [50, 80], [100, 0]]}])
    load = lambda: call(srv, "load", "owner", drawing_id=made["id"])
    drawn = (await load())["elements"]
    assert [e.get("name") for e in drawn] == ["tail", "whiskers", "whiskers", "eye", None]
    assert all(e["type"] == "path" and e["smooth"] and len(e["points"]) > 5 for e in drawn)
    assert (drawn[0]["color"], drawn[0]["width"], drawn[3]["fill"]) == ("orange", 4, "solid")

    await call(srv, "edit_drawing", drawing="cat", shapes=[{"type": "pen", "name": "smile", "d": "M200 300 Q250 340 300 300"}],
               change=[{"shape": "tail", "color": "red", "x": 500, "w": 100}, {"shape": "eye", "d": "M0 0 L40 0"}])
    now = {e.get("name"): e for e in (await load())["elements"]}
    xs = [p[0] for p in now["tail"]["points"]]
    assert (now["tail"]["color"], now["tail"]["id"], min(xs), max(xs)) == ("red", drawn[0]["id"], 500, 600)
    assert now["eye"]["points"][-1] == [40, 0] and now["eye"]["id"] == drawn[3]["id"] and "smile" in now
    assert "smile" in [e.get("name") for e in (await call(srv, "read_drawing", drawing="cat"))["elements"]]
    for bad, why in (("a cat", "not an SVG path"), ("M5 5", "draws nothing")):
        with pytest.raises(ToolError, match=why):
            await call(srv, "draw_picture", title="Bad", shapes=[{"type": "pen", "d": bad}])


async def test_edit_by_name_is_one_undo(srv):
    made, before = await drawn(srv)
    args = {"drawing": "checkout", "boxes": [{"name": "Queue"}], "arrows": [{"from": "API", "to": "Queue"}, {"from": "Queue", "to": "Database"}],
            "change": [{"shape": "cache", "text": "Redis", "color": "red"}], "remove": ["API -> Database"]}
    _, ctx = await srv.core.call_app_tool("whiteboard", "edit_drawing", args, run=make_run(srv))
    d = await call(srv, "load", "owner", drawing_id=made["id"])
    api, queue, db = by_text(d, "API server"), by_text(d, "Queue"), by_text(d, "Database")
    joins = {(e["from"], e["to"]) for e in d["elements"] if e["type"] == "arrow"}
    assert (api["id"], queue["id"]) in joins and (queue["id"], db["id"]) in joins and (api["id"], db["id"]) not in joins
    assert by_text(d, "Redis")["color"] == "red"
    assert (db["x"], db["y"]) == (by_text(before, "Database")["x"], by_text(before, "Database")["y"])   # what was there stays put
    assert apart((e["x"], e["y"], e["w"], e["h"]) for e in d["elements"] if "w" in e)

    assert len(ctx.undo) == 1
    await srv.core.undo.undo(ctx.undo[-1])
    assert (await call(srv, "load", "owner", drawing_id=made["id"]))["elements"] == before["elements"]

    await call(srv, "edit_drawing", drawing="checkout", remove=["API server"])                          # its arrows go with it
    assert not [e for e in (await call(srv, "load", "owner", drawing_id=made["id"]))["elements"] if e["type"] == "arrow"]
    with pytest.raises(ToolError, match="Nothing in the drawing is called 'Kafka'.*cache"):
        await call(srv, "edit_drawing", drawing="checkout", remove=["Kafka"])
    with pytest.raises(ToolError, match="already a box"):
        await call(srv, "edit_drawing", drawing="checkout", boxes=[{"name": "cache"}])


async def test_tidy_read_list_and_delete(srv):
    made, d = await drawn(srv)
    note = {"id": "note", "type": "text", "x": 300, "y": 10, "text": "Later: queues"}
    await call(srv, "save_changes", "owner", drawing_id=made["id"], put=[note], remove=[], order=[])
    await call(srv, "tidy_drawing", drawing="Checkout", direction="right")
    seen = await call(srv, "read_drawing", drawing="Checkout")
    at = {e.get("text"): e for e in seen["elements"]}
    assert at["User"]["x"] < at["API server"]["x"] < at["Database"]["x"]
    assert at["HTTPS"]["joins"] == "User -> API server"
    assert apart((e["x"], e["y"], e["w"], e["h"]) for e in seen["elements"] if "w" in e)

    assert [(x["title"], x["shapes"]) for x in await call(srv, "list_drawings")] == [("Checkout", 8)]
    assert await call(srv, "delete_drawing", drawing="checkout") == {"deleted": "Checkout"}
    with pytest.raises(ToolError, match="none yet"):
        await call(srv, "open_drawing", drawing="checkout")


async def test_panel_saves_only_what_changed(srv):
    box = {"id": "a", "type": "rect", "x": 0, "y": 0, "w": 100, "h": 50, "text": "Mine"}
    made = await call(srv, "new_drawing", "owner", elements=[box])
    assert made["title"] == "Untitled drawing"
    await call(srv, "edit_drawing", drawing="untitled", boxes=[{"name": "Theirs"}])          # drawn while the panel was open
    theirs = (await call(srv, "load", "owner", drawing_id=made["id"]))["rev"]
    pen = {"id": "p", "type": "path", "points": [[0, 0], [5, 5]], "smooth": True}
    arrow = {"id": "r", "type": "arrow", "x": 0, "y": 0, "x2": 9, "y2": 9, "from": "a", "to": "gone"}
    done = await call(srv, "save_changes", "owner", drawing_id=made["id"], put=[pen, arrow, {**box, "x": 40}], remove=[], order=["p", "a"])
    d = await call(srv, "load", "owner", drawing_id=made["id"])
    assert done == {"was": theirs, "rev": d["rev"]} and theirs != made["rev"]                # how the panel sees there is more to load
    assert [e["id"] for e in d["elements"][:2]] == ["p", "a"] and by_text(d, "Mine")["x"] == 40 and by_text(d, "Theirs")
    kept = next(e for e in d["elements"] if e["id"] == "r")
    assert kept["from"] == "a" and "to" not in kept and kept["x2"] == 9
    await call(srv, "rename_drawing", "owner", drawing_id=made["id"], title="Plan")
    with pytest.raises(ToolError, match="only be used from the"):
        await call(srv, "save_changes", drawing_id=made["id"], put=[], remove=[], order=[])
