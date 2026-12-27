"""Whiteboard: drawings made of shapes, arrows, text and pen strokes, by hand or by describing them.

A drawing is one record holding a list of elements, the ones at the back first:
    rect, ellipse, diamond, triangle, cylinder   x, y, w, h, text, fill
    text                                         x, y, text, size
    arrow, line                                  x, y, x2, y2, text; `from` and `to` hold an end on a shape
    path                                         points, smooth, fill: a pen stroke, or straight sides if not smooth
All have id, color and width, and may have a name. y grows downwards. For diagrams the model names boxes and arrows and
layout.py places them. It writes pen strokes as SVG paths, which pen.py turns into points.
"""
from __future__ import annotations

import math
import re
import uuid

from atomic.core.api import Action, App, Item, Tool, ToolError, View

from .layout import arrange, box_size, free_spot
from .pen import through, trace

TABLE = "drawings"
SHAPES = ("rect", "ellipse", "diamond", "triangle", "cylinder")
COLORS = {"black": (40, 38, 34), "gray": (130, 130, 130), "red": (214, 69, 65), "orange": (222, 125, 40), "yellow": (222, 180, 30),
          "green": (60, 150, 90), "blue": (60, 120, 210), "purple": (140, 95, 210), "pink": (215, 90, 150)}
FILLS = ("none", "soft", "solid")
MAX_ELEMENTS, MAX_POINTS, MAX_AT = 3000, 5000, 1_000_000

# Small models reach for other words; a drawing should not fail over one.
KINDS = {"rectangle": "rect", "box": "rect", "square": "rect", "circle": "ellipse", "oval": "ellipse", "database": "cylinder", "db": "cylinder",
         "decision": "diamond", "label": "text", "polygon": "path", "polyline": "path", "freehand": "curve", "pen": "curve",
         "pencil": "curve", "brush": "curve", "stroke": "curve", "sketch": "curve", "scribble": "curve"}
HUES = {"grey": "gray", "white": "gray", "silver": "gray", "brown": "orange", "teal": "green", "lime": "green", "cyan": "blue", "navy": "blue",
        "violet": "purple", "magenta": "pink", "gold": "yellow", "default": "black"}


# elements

def _id() -> str:
    return uuid.uuid4().hex[:8]


def _kind(name) -> str:
    name = str(name or "rect").strip().lower()
    return KINDS.get(name, name)


def _color(name) -> str:
    name = str(name or "black").strip().lower()
    if m := re.fullmatch(r"#?([0-9a-f]{6}|[0-9a-f]{3})", name):
        code = m[1] if len(m[1]) == 6 else "".join(c * 2 for c in m[1])
        rgb = [int(code[i:i + 2], 16) for i in (0, 2, 4)]
        return min(COLORS, key=lambda c: sum((a - b) ** 2 for a, b in zip(COLORS[c], rgb)))
    name = next((c for c in (*COLORS, *HUES) if name == c or name.split()[-1:] == [c]), "black")   # "light blue" is blue
    return HUES.get(name, name)


def _num(v, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > MAX_AT:
        raise ToolError(f"{what} must be a number.")
    return round(v, 1)


def _points(raw) -> list[list[float]]:
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_POINTS or not all(isinstance(p, (list, tuple)) and len(p) == 2 for p in raw):
        raise ToolError("points must be a list of at least two [x, y] pairs.")
    return [[_num(p[0], "A point"), _num(p[1], "A point")] for p in raw]


def _element(raw: dict) -> dict:
    """One element with only the fields its type has, all of them valid."""
    kind = _kind(raw.get("type"))
    smooth = kind == "curve" or bool(raw.get("smooth"))
    kind = "path" if kind == "curve" else kind
    el = {"id": str(raw.get("id") or _id())[:40], "type": kind, "color": _color(raw.get("color")),
          "width": max(1, min(_num(raw.get("width", 2), "width"), 20))}
    if name := " ".join(str(raw.get("name") or "").split())[:80]:
        el["name"] = name
    text = str(raw.get("text") or "")[:5000]
    fill = raw.get("fill")
    fill = fill if fill in FILLS else "soft" if fill else "none"
    if kind == "path":
        return {**el, "points": _points(raw.get("points")), "smooth": smooth, "fill": fill}
    for k in ("x", "y"):
        el[k] = _num(raw.get(k), f"{k} of the {kind}")
    if kind in SHAPES:
        w, h = box_size(text, kind)
        return {**el, "w": max(1, _num(raw.get("w", w), "w")), "h": max(1, _num(raw.get("h", h), "h")), "text": text, "fill": fill}
    if kind == "text":
        if not text.strip():
            raise ToolError("A text needs its words in text.")
        return {**el, "text": text, "size": max(8, min(_num(raw.get("size", 20), "size"), 200))}
    if kind in ("arrow", "line"):
        el.update({k: _num(raw.get(k), f"{k} of the {kind}") for k in ("x2", "y2")}, text=text)
        el.update({k: str(raw[k])[:40] for k in ("from", "to") if raw.get(k)})
        return el
    raise ToolError(f"There is no shape {kind!r}. Use pen, {', '.join(SHAPES)}, text, line, arrow or path.")


def _drawn(raw: dict) -> list[dict]:
    """The elements for one shape from the model. A pen stroke becomes one for each time the pen is put down."""
    kind = _kind(raw.get("type"))
    if kind not in ("path", "curve"):
        return [_element(raw)]
    smooth = bool(raw.get("smooth", kind == "curve"))
    if path := raw.get("d"):
        try:
            strokes = trace(path)
        except ValueError as e:
            raise ToolError(f"The pen stroke {path[:40]!r} is not an SVG path: {e}. For example: M100 200 C150 100 250 100 300 200") from None
        if not strokes:
            raise ToolError(f"The pen stroke {path[:40]!r} draws nothing. Add a line or curve after M.")
    else:
        points = _points(raw.get("points"))
        strokes = [through(points) if smooth else points]
    return [_element({**raw, "id": raw.get("id") if i == 0 else None, "type": "path", "smooth": smooth, "points": s}) for i, s in enumerate(strokes)]


def _fitted(el: dict, to: dict) -> dict:
    """A stroke moved to x, y and stretched to w, h, whichever of them are given."""
    x, y, w, h = _bounds(el)
    nx, ny, nw, nh = (_num(to.get(k, v), k) for k, v in zip("xywh", (x, y, w, h)))
    return {**el, "points": [[nx + (px - x) * (nw / w if w else 1), ny + (py - y) * (nh / h if h else 1)] for px, py in el["points"]]}


def _bounds(el: dict) -> tuple[float, float, float, float]:
    """(x, y, w, h). A text's size is a guess: only the panel can measure letters."""
    if el["type"] == "path":
        xs, ys = [p[0] for p in el["points"]], [p[1] for p in el["points"]]
        return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    if el["type"] in ("arrow", "line"):
        return min(el["x"], el["x2"]), min(el["y"], el["y2"]), abs(el["x2"] - el["x"]), abs(el["y2"] - el["y"])
    if el["type"] == "text":
        lines = el["text"].split("\n")
        return el["x"], el["y"], max(map(len, lines)) * el["size"] * .56, len(lines) * el["size"] * 1.3
    return el["x"], el["y"], el["w"], el["h"]


def _middle(el: dict) -> tuple[float, float]:
    x, y, w, h = _bounds(el)
    return x + w / 2, y + h / 2


def _attach(elements: list[dict]) -> list[dict]:
    """Arrows let go of shapes that are gone, and the stored ends of the others follow their shapes."""
    shapes = {e["id"]: e for e in elements if e["type"] in (*SHAPES, "text")}
    for e in elements:
        for end, x, y in (("from", "x", "y"), ("to", "x2", "y2")):
            if end in e and e[end] not in shapes:
                del e[end]
            elif end in e:
                e[x], e[y] = (round(v, 1) for v in _middle(shapes[e[end]]))
    return elements


# finding things

async def _all(h) -> list[dict]:
    """Newest first."""
    return sorted((r["value"] for r in await h.call("db.query", table=TABLE)), key=lambda d: d["updated"], reverse=True)


async def _find(h, drawing: str) -> dict:
    want = drawing.strip().strip("`'\"").lower()
    if not want:
        raise ToolError("Say which drawing.")
    drawings = await _all(h)
    hits = [d for d in drawings if d["id"] == want] or [d for d in drawings if d["title"].lower() == want] or [d for d in drawings if want in d["title"].lower()]
    if len(hits) > 1:
        raise ToolError("Several drawings match. Use one of these: " + ", ".join(d["title"] for d in hits[:8]))
    if not hits:
        raise ToolError(f"No drawing matches {drawing!r}. " + (f"There are: {', '.join(d['title'] for d in drawings[:8])}." if drawings else "There are none yet."))
    return hits[0]


def _name(el: dict, elements: list[dict]) -> str:
    """How an element is called: its words, its name, or "A -> B" for an arrow."""
    if el["type"] in ("arrow", "line") and ("from" in el or "to" in el):
        names = {e["id"]: " ".join(e.get("text", "").split()) or e["id"] for e in elements}
        return f"{names.get(el.get('from'), '?')} -> {names.get(el.get('to'), '?')}"
    return " ".join((el.get("text") or el.get("name") or "").split())


def _pick(elements: list[dict], ref: str, among=None) -> dict:
    """The element with this id, this name, or these words on it."""
    pool = [e for e in elements if among is None or e["type"] in among]
    want = " ".join(str(ref).split()).lower().replace("→", "->")
    if hit := next((e for e in pool if e["id"] == want), None):
        return hit
    named = [(e, re.sub(r"\s*->\s*", " -> ", _name(e, elements).lower())) for e in pool]
    want = re.sub(r"\s*->\s*", " -> ", want)
    hits = [e for e, n in named if n == want]
    if not hits and " -> " in want:
        a, b = want.split(" -> ", 1)
        hits = [e for e, n in named if " -> " in n and a in n.split(" -> ")[0] and b in n.split(" -> ")[1]]
    elif not hits and want:
        hits = [e for e, n in named if want in n and " -> " not in n]
    if len(hits) > 1:
        raise ToolError(f"Several shapes say {ref!r}. Use an id: " + ", ".join(e["id"] for e in hits[:8]))
    if not hits:
        raise ToolError(f"Nothing in the drawing is called {ref!r}. There are: {', '.join(n for _, n in named if n)[:600] or 'only shapes without words or names'}.")
    return hits[0]


# building

async def _save(h, d: dict) -> dict:
    if len(d["elements"]) > MAX_ELEMENTS:
        raise ToolError(f"A drawing holds at most {MAX_ELEMENTS} elements. Start another one.")
    d = {**d, "elements": _attach(d["elements"]), "updated": h.now().isoformat(), "rev": _id()}
    await h.call("db.put", table=TABLE, key=d["id"], value=d)
    return d


async def _new(h, title: str, elements: list[dict]) -> dict:
    title = " ".join(title.split())[:120] or "Untitled drawing"
    taken = {d["title"].lower() for d in await _all(h)}
    name, n = title, 2
    while name.lower() in taken:
        name, n = f"{title} {n}", n + 1
    return await _save(h, {"id": _id(), "title": name, "elements": elements, "created": h.now().isoformat()})


async def _show(h, d: dict) -> dict:
    await h.call("ui.open", panel="whiteboard", params={"drawing": d["id"]})
    kinds = [e["type"] for e in d["elements"]]
    arrows = kinds.count("arrow") + kinds.count("line")
    return {"drawing": d["title"], "id": d["id"], "shapes": len(kinds) - arrows, "arrows": arrows, "shown": True}


def _boxes(raw: list[dict]) -> list[dict]:
    """The shapes for named boxes, not placed yet."""
    out: list[dict] = []
    for b in raw:
        text = str(b.get("name") or "").strip()
        if not text:
            raise ToolError("Every box needs a name.")
        kind = _kind(b.get("shape"))
        if kind not in SHAPES:
            raise ToolError(f"A box cannot be a {kind}. Use {', '.join(SHAPES)}.")
        if any(o["text"].lower() == text.lower() for o in out):
            raise ToolError(f"Two boxes are called {text!r}. Give each its own name.")
        out.append(_element({"type": kind, "x": 0, "y": 0, "text": text, "color": b.get("color"), "fill": "soft"}))
    return out


def _arrows(raw: list[dict], elements: list[dict], new: list[dict]) -> list[dict]:
    """Arrows between named boxes. A name that is not there yet becomes a box, added to `new`."""
    out = []
    for a in raw:
        ends = {}
        for end in ("from", "to"):
            ref = str(a.get(end) or "").strip()
            if not ref:
                raise ToolError("Every arrow needs from and to, the names of two boxes.")
            pool, want = [e for e in [*elements, *new] if e["type"] in (*SHAPES, "text")], " ".join(ref.split()).lower()
            hit = next((e for e in pool if ref == e["id"] or " ".join(e["text"].split()).lower() == want), None)
            if not hit:     # "API" is the "API server" already in the drawing, if only one box says so
                close = [e for e in elements if e in pool and want in e["text"].lower()]
                hit = close[0] if len(close) == 1 else None
            if not hit:
                hit = _boxes([{"name": ref}])[0]
                new.append(hit)
            ends[end] = hit["id"]
        out.append(_element({"type": "arrow", "x": 0, "y": 0, "x2": 0, "y2": 0, "text": a.get("label"), "color": a.get("color"), **ends}))
    return out


def _place(shapes: list[dict], arrows: list[dict], direction: str) -> None:
    at = arrange({s["id"]: (s["w"], s["h"]) for s in shapes}, [(a["from"], a["to"], a["text"]) for a in arrows], direction)
    for s in shapes:
        s["x"], s["y"] = at[s["id"]]


def _place_beside(new: list[dict], arrows: list[dict], elements: list[dict]) -> None:
    """New boxes in a drawing that is already arranged: near what they are joined to, and nothing else moves."""
    placed = {e["id"]: e for e in elements if e["type"] not in ("arrow", "line")}
    waiting = list(new)
    while waiting:
        near = {s["id"]: [placed[o] for a in arrows for o in ((a["to"],) if a["from"] == s["id"] else (a["from"],) if a["to"] == s["id"] else ()) if o in placed] for s in waiting}
        s = max(waiting, key=lambda x: len(near[x["id"]]))
        waiting.remove(s)
        taken = [_bounds(e) for e in placed.values()]
        if near[s["id"]]:
            mids = [_middle(e) for e in near[s["id"]]]
            spot = (sum(m[0] for m in mids) / len(mids), sum(m[1] for m in mids) / len(mids))
        elif taken:
            spot = (min(t[0] for t in taken) + s["w"] / 2, max(t[1] + t[3] for t in taken) + 48 + s["h"] / 2)
        else:
            spot = (s["w"] / 2, s["h"] / 2)
        s["x"], s["y"] = free_spot((s["w"], s["h"]), spot, taken)
        placed[s["id"]] = s


# tools for the model

async def open_drawing(h, drawing: str) -> dict:
    return await _show(h, await _find(h, drawing))


async def draw_diagram(h, title: str, boxes: list[dict], arrows: list[dict] | None = None, direction: str = "down") -> dict:
    shapes = _boxes(boxes)
    lines = _arrows(arrows or [], [], shapes)
    if not shapes:
        raise ToolError("Name at least one box.")
    _place(shapes, lines, direction)
    return await _show(h, await _new(h, title, [*lines, *shapes]))


async def draw_picture(h, title: str, shapes: list[dict]) -> dict:
    if not shapes:
        raise ToolError("Give at least one shape.")
    return await _show(h, await _new(h, title, [e for s in shapes for e in _drawn({**s, "id": None})]))


async def edit_drawing(h, drawing: str, boxes: list[dict] | None = None, arrows: list[dict] | None = None, shapes: list[dict] | None = None,
                       change: list[dict] | None = None, remove: list[str] | None = None) -> dict:
    if not any((boxes, arrows, shapes, change, remove)):
        raise ToolError("Say what to add, change or remove.")
    d = await _find(h, drawing)
    elements = d["elements"]
    gone = {_pick(elements, r)["id"] for r in remove or []}
    for c in change or []:
        el = _pick(elements, c.get("shape", ""))
        new = {**el, **{k: v for k, v in c.items() if k != "shape"}, "id": el["id"]}
        if el["type"] in SHAPES and "text" in c and not {"w", "h"} & set(c):     # grow for longer words, never shrink
            w, tall = box_size(str(c["text"]), _kind(new["type"]))
            new.update(w=max(w, el["w"]), h=max(tall, el["h"]))
        if el["type"] == "path" and not {"d", "points"} & set(c):
            made = [_element(_fitted(new, c))]
        else:
            made = _drawn(new)
        at = elements.index(el)
        elements[at:at + 1] = made
    elements = [e for e in elements if e["id"] not in gone and not {e.get("from"), e.get("to")} & gone]
    known = {" ".join(e.get("text", "").split()).lower() for e in elements if e["type"] in SHAPES}
    if again := next((b["name"] for b in boxes or [] if str(b.get("name", "")).strip().lower() in known), None):
        raise ToolError(f"There is already a box called {again!r}. Use change to alter it, or only arrows to join it.")
    added = _boxes(boxes or [])
    lines = _arrows(arrows or [], elements, added)
    _place_beside(added, lines, elements)
    elements = [*lines, *elements, *added, *(e for s in shapes or [] for e in _drawn({**s, "id": None}))]
    return await _show(h, await _save(h, {**d, "elements": elements}))


async def tidy_drawing(h, drawing: str, direction: str = "down") -> dict:
    """Lay the joined boxes out again. Anything else keeps its place, moved below if the boxes now need the room."""
    d = await _find(h, drawing)
    ids = {e["id"] for e in d["elements"] if e["type"] in SHAPES}
    arrows = [e for e in d["elements"] if e.get("from") in ids and e.get("to") in ids]
    joined = {a[k] for a in arrows for k in ("from", "to")}
    shapes = [e for e in d["elements"] if e["id"] in joined]
    if len(shapes) < 2:
        raise ToolError("Only boxes joined by arrows can be tidied, and this drawing has none.")
    left, top = min(s["x"] for s in shapes), min(s["y"] for s in shapes)
    _place(shapes, arrows, direction)
    for s in shapes:
        s["x"], s["y"] = s["x"] + left, s["y"] + top
    rest = [e for e in d["elements"] if e["id"] not in joined and e not in arrows]
    right, low = max(s["x"] + s["w"] for s in shapes), max(s["y"] + s["h"] for s in shapes)
    boxes = [_bounds(e) for e in rest]
    if any(x < right and x + w > left and y < low and y + tall > top for x, y, w, tall in boxes):
        by = low + 60 - min(b[1] for b in boxes)
        for e in rest:
            for k in ("y", "y2"):
                if k in e:
                    e[k] += by
            if "points" in e:
                e["points"] = [[x, y + by] for x, y in e["points"]]
    return await _show(h, await _save(h, d))


async def read_drawing(h, drawing: str) -> dict:
    d = await _find(h, drawing)
    out = []
    for e in d["elements"]:
        x, y, w, tall = _bounds(e)
        item = {"id": e["id"], "type": e["type"], "color": e["color"]}
        if e["type"] in ("arrow", "line") and ("from" in e or "to" in e):
            item["joins"] = _name(e, d["elements"])
        else:
            item.update(x=round(x), y=round(y), w=round(w), h=round(tall))
        if e.get("text"):
            item["text"] = e["text"]
        if e.get("name"):
            item["name"] = e["name"]
        out.append(item)
    return {"drawing": d["title"], "elements": out}


async def list_drawings(h) -> list[dict]:
    return [{"id": d["id"], "title": d["title"], "shapes": len(d["elements"]), "updated": d["updated"]} for d in await _all(h)]


def render_list(result: list[dict], args: dict) -> View:
    return View("Drawings", [Item(d["title"], meta=f"{d['shapes']} element{'' if d['shapes'] == 1 else 's'}",
                                  actions=[Action("Open", "open_drawing", drawing=d["id"])]) for d in result],
                empty="You have no drawings yet.")


async def delete_drawing(h, drawing: str) -> dict:
    d = await _find(h, drawing)
    await h.call("db.delete", table=TABLE, key=d["id"])
    return {"deleted": d["title"]}


# panel only

async def _get(h, drawing_id: str) -> dict:
    d = await h.call("db.get", table=TABLE, key=drawing_id)
    if not d:
        raise ToolError("That drawing no longer exists.")
    return d


async def load(h, drawing_id: str) -> dict:
    return await _get(h, drawing_id)


async def new_drawing(h, title: str = "", elements: list[dict] | None = None) -> dict:
    return await _new(h, title, [_element(e) for e in elements or []])


async def save_changes(h, drawing_id: str, put: list[dict], remove: list[str], order: list[str]) -> dict:
    """What the owner just changed, element by element, so it cannot undo what the assistant drew meanwhile."""
    d = await _get(h, drawing_id)
    now = {e["id"]: e for e in d["elements"]}
    now.update((e["id"], e) for e in map(_element, put))
    for i in remove:
        now.pop(i, None)
    place = {i: n for n, i in enumerate(order)}
    elements = sorted(now.values(), key=lambda e: place.get(e["id"], len(place)))
    return {"was": d["rev"], "rev": (await _save(h, {**d, "elements": elements}))["rev"]}   # was: what the changes were added to


async def rename_drawing(h, drawing_id: str, title: str) -> dict:
    title = " ".join(title.split())[:120]
    if not title:
        raise ToolError("Give it a name.")
    d = await _save(h, {**await _get(h, drawing_id), "title": title})
    return {"title": d["title"]}


S, N = {"type": "string"}, {"type": "number"}
DRAWING = {"type": "string", "description": "the drawing's title, as in the request or on screen"}
COLOR = {"type": "string", "description": ", ".join(COLORS)}
DIRECTION = {"type": "string", "enum": ["down", "right"], "description": "which way the arrows run"}
BOXES = {"type": "array", "description": "the boxes; they are placed by themselves", "items": {"type": "object", "required": ["name"], "properties": {
    "name": {"type": "string", "description": "the words in it, for example: API server"},
    "shape": {"type": "string", "description": "rect, cylinder for a database or store, diamond for a decision, ellipse for a person, start or end"},
    "color": COLOR}}}
ARROWS = {"type": "array", "description": "arrows between boxes, by name", "items": {"type": "object", "required": ["from", "to"], "properties": {
    "from": S, "to": S, "label": {"type": "string", "description": "a few words on the arrow"}, "color": COLOR}}}
LOOK = {"d": {"type": "string", "description": "a pen stroke, as an SVG path on the canvas: M100 200 C150 100 250 100 300 200"},
        "name": {"type": "string", "description": "what it is, for example: tail"}, "x": N, "y": N, "w": N, "h": N, "x2": {"type": "number", "description": "where a line or arrow ends"}, "y2": N, "text": S, "color": COLOR,
        "fill": {"type": "string", "enum": list(FILLS)}, "size": {"type": "number", "description": "letter size of a text, 20 is normal"},
        "width": {"type": "number", "description": "line thickness, 2 is normal"},
        "points": {"type": "array", "items": {"type": "array", "items": N}, "description": "[x, y] pairs, instead of d"}}
PICTURE = {"type": "array", "description": "pen strokes and shapes on a canvas about 800 wide and 600 high; x, y is the top left corner, y grows downwards; later ones cover earlier ones",
           "items": {"type": "object", "required": ["type"], "properties": {
               "type": {"type": "string", "description": "pen draws freehand along d: use it for animals, people, plants and anything without a plain shape. Or rect, ellipse, triangle, diamond, cylinder, text, line, arrow, path (straight sides)"}, **LOOK}}}

APP = App(
    id="whiteboard",
    name="Whiteboard",
    category="Productivity",
    icon="shapes",
    description="A canvas for drawings and diagrams: shapes, arrows, text and a pen.",
    keywords=("whiteboard", "draw", "drawing", "drawings", "diagram", "diagrams", "canvas", "sketch", "doodle", "freehand", "flowchart", "flow chart", "system design", "mind map"),
    private=True,
    uses={"ui.open": {"panel": ["whiteboard"]}, "db.get": {}, "db.query": {}, "db.put": {}, "db.delete": {}},
    tools=[
        Tool("open_drawing", "Open or show the named drawing. Finds it by name itself.", open_drawing, {"drawing": DRAWING}, ("drawing",),
             render=lambda r, a: f"Opened {r['drawing']}."),
        Tool("draw_diagram", "Draw a new diagram of boxes joined by arrows: a system design, architecture, flowchart, process or mind map.", draw_diagram,
             {"title": S, "boxes": BOXES, "arrows": ARROWS, "direction": DIRECTION}, ("title", "boxes")),
        Tool("draw_picture", "Draw a new picture or sketch, freehand with the pen and with shapes: an animal, a face, a house, a floor plan. Not for diagrams.", draw_picture,
             {"title": S, "shapes": PICTURE}, ("title", "shapes")),
        Tool("edit_drawing", "Add, change or remove boxes, arrows, shapes or pen strokes in the owner's drawing or diagram. Finds it by name itself.", edit_drawing,
             {"drawing": DRAWING, "boxes": BOXES, "arrows": ARROWS, "shapes": PICTURE,
              "change": {"type": "array", "description": "new values for shapes that are there", "items": {"type": "object", "required": ["shape"], "properties": {
                  "shape": {"type": "string", "description": "its words, its name, its id, or A -> B for an arrow"}, "type": {"type": "string"}, **LOOK}}},
              "remove": {"type": "array", "items": S, "description": "what to remove: its words, its name, its id, or A -> B for an arrow"}}, ("drawing",)),
        Tool("tidy_drawing", "Arrange the boxes of a drawing neatly again, downwards or to the right.", tidy_drawing, {"drawing": DRAWING, "direction": DIRECTION}, ("drawing",)),
        Tool("read_drawing", "Explain or describe what the owner's drawing or diagram shows. Finds it by name itself.", read_drawing, {"drawing": DRAWING}, ("drawing",), result_chars=12_000),
        Tool("list_drawings", "Show which drawings exist, when the owner asks for all of them.", list_drawings, render=render_list),
        Tool("delete_drawing", "Delete a whole drawing.", delete_drawing, {"drawing": DRAWING}, ("drawing",)),
        Tool("load", "A drawing for the panel.", load, {"drawing_id": S}, ("drawing_id",), model=False),
        Tool("new_drawing", "Start a drawing.", new_drawing, {"title": S, "elements": {"type": "array"}}, model=False),
        Tool("save_changes", "Save what was drawn.", save_changes, {"drawing_id": S, "put": {"type": "array"}, "remove": {"type": "array"}, "order": {"type": "array"}},
             ("drawing_id", "put", "remove", "order"), model=False),
        Tool("rename_drawing", "Rename a drawing.", rename_drawing, {"drawing_id": S, "title": S}, ("drawing_id", "title"), model=False),
    ],
)
