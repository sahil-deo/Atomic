"""The layout tree: the whole screen as splits, tab groups and panels. Pure functions; every change is validated.

  layout = {"root": node, "floating": [{"panel": leaf, "x", "y", "w", "h"}], "maximized": panel id | None}
  node   = {"type": "split", "dir": "row" | "column", "sizes": [..], "children": [node, ..]}
         | {"type": "tabs", "active": i, "children": [leaf, ..]}
         | leaf
  leaf   = {"type": "panel", "id": "p3", "app": "reminders", "params": {...}}
"""
from __future__ import annotations

import copy
import itertools
import time

from .errors import ToolError

PLACES = ("left", "right", "top", "bottom", "tab", "floating")
_ids = itertools.count(int(time.time()) % 100000)


def new_panel(app: str, params: dict | None = None) -> dict:
    return {"type": "panel", "id": f"p{next(_ids)}", "app": app, "params": params or {}}


def default_layout() -> dict:
    return {"root": {"type": "split", "dir": "row", "sizes": [1.0], "children": [new_panel("chat")]}, "floating": [], "maximized": None}


def panels(layout: dict) -> list[dict]:
    out: list[dict] = []

    def walk(n):
        if n["type"] == "panel":
            out.append(n)
        else:
            for c in n["children"]:
                walk(c)

    walk(layout["root"])
    out += [f["panel"] for f in layout.get("floating", [])]
    return out


def find(layout: dict, ref: str, apps: dict[str, str] | None = None) -> dict:
    """A panel by id, app id or app name ("mail", "Gmail", "p12"). The first match wins."""
    ref_l = (ref or "").strip().lower()
    names = {k: v.lower() for k, v in (apps or {}).items()}
    ps = panels(layout)
    for match in (lambda p: p["id"] == ref, lambda p: p["app"] == ref_l, lambda p: names.get(p["app"]) == ref_l,
                  lambda p: ref_l in p["app"] or ref_l in names.get(p["app"], "")):
        for p in ps:
            if match(p):
                return p
    open_ = ", ".join(names.get(p["app"], p["app"]) for p in ps) or "none"
    raise ToolError(f"No open panel matches {ref!r}. Open panels: {open_}.")


def _parent(node: dict, pid: str) -> tuple[dict, int] | None:
    if node["type"] == "panel":
        return None
    for i, c in enumerate(node["children"]):
        if c["type"] == "panel" and c["id"] == pid:
            return node, i
        r = _parent(c, pid)
        if r:
            return r
    return None


def _normalize(node: dict) -> dict | None:
    """Drop empty containers, unwrap single-child splits, flatten same-direction splits, fix sizes."""
    if node["type"] == "panel":
        return node
    kids = [k for k in (_normalize(c) for c in node["children"]) if k is not None]
    if node["type"] == "tabs":
        if not kids:
            return None
        if len(kids) == 1:
            return kids[0]
        node["children"] = kids
        node["active"] = max(0, min(node.get("active", 0), len(kids) - 1))
        return node
    sizes = node.get("sizes") or []
    old = node["children"]
    pairs = []
    for c, s in zip(old, sizes + [None] * len(old)):
        k = _normalize(c)
        if k is not None:
            pairs.append((k, s if isinstance(s, (int, float)) and s > 0 else None))
    if not pairs:
        return None
    if len(pairs) == 1:
        return pairs[0][0]
    flat = []
    for k, s in pairs:
        share = s or 1 / len(pairs)
        if k["type"] == "split" and k["dir"] == node["dir"]:
            ks = k["sizes"]
            tot = sum(ks)
            flat += [(c, share * x / tot) for c, x in zip(k["children"], ks)]
        else:
            flat.append((k, share))
    total = sum(s for _, s in flat)
    node["children"] = [c for c, _ in flat]
    node["sizes"] = [round(s / total, 4) for _, s in flat]
    return node


def normalize(layout: dict) -> dict:
    root = _normalize(layout["root"])
    if root is None:
        root = new_panel("chat")
    if root["type"] != "split":
        root = {"type": "split", "dir": "row", "sizes": [1.0], "children": [root]}
    layout["root"] = root
    ids = {p["id"] for p in panels(layout)}
    if layout.get("maximized") not in ids:
        layout["maximized"] = None
    layout.setdefault("floating", [])
    return layout


def validate(layout: dict, known_apps: set[str]) -> dict:
    if not isinstance(layout, dict) or "root" not in layout:
        raise ToolError("A layout needs a root.")
    seen = set()

    def check(n, depth=0):
        if depth > 12:
            raise ToolError("The layout is nested too deeply.")
        t = n.get("type") if isinstance(n, dict) else None
        if t == "panel":
            if n.get("app") not in known_apps:
                raise ToolError(f"There is no panel called {n.get('app')!r}. Panels: {', '.join(sorted(known_apps))}.")
            n.setdefault("id", new_panel(n["app"])["id"])
            n.setdefault("params", {})
            if n["id"] in seen:
                n["id"] = new_panel(n["app"])["id"]
            seen.add(n["id"])
        elif t == "split":
            if n.get("dir") not in ("row", "column") or not isinstance(n.get("children"), list) or not n["children"]:
                raise ToolError("A split needs dir (row or column) and children.")
            n.setdefault("sizes", [1 / len(n["children"])] * len(n["children"]))
            if len(n["sizes"]) != len(n["children"]):
                n["sizes"] = [1 / len(n["children"])] * len(n["children"])
            for c in n["children"]:
                check(c, depth + 1)
        elif t == "tabs":
            if not isinstance(n.get("children"), list) or not n["children"]:
                raise ToolError("A tab group needs children.")
            for c in n["children"]:
                if c.get("type") != "panel":
                    raise ToolError("A tab group can only hold panels.")
                check(c, depth + 1)
            n.setdefault("active", 0)
        else:
            raise ToolError("Each node is a split, tabs or panel.")

    check(layout["root"])
    for f in layout.get("floating", []):
        check(f["panel"])
    if not any(p["app"] == "chat" for p in panels(layout)):
        raise ToolError("The chat must stay open somewhere.")
    return normalize(layout)


def _detach(layout: dict, pid: str) -> dict:
    """Remove a panel from wherever it is and return it."""
    for i, f in enumerate(layout["floating"]):
        if f["panel"]["id"] == pid:
            return layout["floating"].pop(i)["panel"]
    r = _parent(layout["root"], pid)
    if not r:
        raise ToolError(f"No panel {pid}.")
    parent, i = r
    leaf = parent["children"].pop(i)
    if parent["type"] == "split":
        parent["sizes"].pop(i)
    return leaf


def _insert(layout: dict, leaf: dict, where: str, of: dict | None, size: float | None) -> None:
    if where == "floating":
        layout["floating"].append({"panel": leaf, "x": 80, "y": 80, "w": 520, "h": 420})
        return
    if where not in PLACES:
        raise ToolError(f"Places are: {', '.join(PLACES)}.")
    if of is None:
        target, parent, idx = layout["root"], None, None
    else:
        r = _parent(layout["root"], of["id"])
        if not r:   # the target floats: dock next to the whole screen instead
            target, parent, idx = layout["root"], None, None
        else:
            parent, idx = r
            target = parent if parent["type"] == "tabs" else of
            if parent["type"] == "tabs":
                pr = _parent_of_node(layout["root"], parent)
                parent, idx = pr if pr else (None, None)
    if where == "tab":
        if target["type"] == "tabs":
            target["children"].append(leaf)
            target["active"] = len(target["children"]) - 1
            return
        if target["type"] != "panel":
            raise ToolError("Say which panel to add it as a tab with.")
        group = {"type": "tabs", "active": 1, "children": [copy.deepcopy(target), leaf]}
        _replace(layout, parent, idx, target, group)
        return
    d = "row" if where in ("left", "right") else "column"
    before = where in ("left", "top")
    share = min(max(size or 0.5, 0.1), 0.9)
    sizes = [share, 1 - share] if before else [1 - share, share]
    kids = [leaf, copy.deepcopy(target)] if before else [copy.deepcopy(target), leaf]
    _replace(layout, parent, idx, target, {"type": "split", "dir": d, "sizes": sizes, "children": kids})


def _parent_of_node(node: dict, target: dict) -> tuple[dict, int] | None:
    if node["type"] == "panel":
        return None
    for i, c in enumerate(node["children"]):
        if c is target:
            return node, i
        r = _parent_of_node(c, target)
        if r:
            return r
    return None


def _replace(layout: dict, parent: dict | None, idx: int | None, old: dict, new: dict) -> None:
    if parent is None:
        layout["root"] = new
    else:
        parent["children"][idx] = new


# operations (each returns a new layout)

def open_panel(layout: dict, app: str, where: str = "right", of: str | None = None, size: float | None = None,
               params: dict | None = None, names: dict | None = None) -> tuple[dict, dict]:
    lay = copy.deepcopy(layout)
    target = find(lay, of, names) if of else None
    leaf = new_panel(app, params)
    _insert(lay, leaf, where, target, size)
    return normalize(lay), leaf


def move_panel(layout: dict, panel: str, where: str, of: str | None = None, size: float | None = None, names: dict | None = None) -> dict:
    lay = copy.deepcopy(layout)
    leaf = find(lay, panel, names)
    target = find(lay, of, names) if of else None
    if target and target["id"] == leaf["id"]:
        raise ToolError("A panel cannot be moved next to itself.")
    leaf = _detach(lay, leaf["id"])
    lay = normalize(lay)
    if target:
        target = find(lay, target["id"])
    _insert(lay, leaf, where, target, size)
    return normalize(lay)


def close_panel(layout: dict, panel: str, names: dict | None = None) -> dict:
    lay = copy.deepcopy(layout)
    leaf = find(lay, panel, names)
    if leaf["app"] == "chat" and sum(p["app"] == "chat" for p in panels(lay)) == 1:
        raise ToolError("The chat cannot be closed. Move it instead.")
    _detach(lay, leaf["id"])
    return normalize(lay)


def resize_panel(layout: dict, panel: str, size: float, names: dict | None = None) -> dict:
    """Set a panel's share of its split (0.1 to 0.9)."""
    lay = copy.deepcopy(layout)
    leaf = find(lay, panel, names)
    for f in lay["floating"]:
        if f["panel"]["id"] == leaf["id"]:
            f["w"], f["h"] = int(900 * size), int(700 * size)
            return lay
    node: dict = leaf
    r = _parent(lay["root"], leaf["id"])
    parent, idx = r
    if parent["type"] == "tabs":
        node = parent
        r = _parent_of_node(lay["root"], parent)
        if not r:
            raise ToolError("That panel fills the screen; there is nothing to resize against.")
        parent, idx = r
    if len(parent["children"]) < 2:
        raise ToolError("That panel fills the screen; there is nothing to resize against.")
    size = min(max(float(size), 0.1), 0.9)
    rest = 1 - size
    others = sum(s for i, s in enumerate(parent["sizes"]) if i != idx) or 1
    parent["sizes"] = [size if i == idx else round(s / others * rest, 4) for i, s in enumerate(parent["sizes"])]
    return lay


def swap_panels(layout: dict, a: str, b: str, names: dict | None = None) -> dict:
    lay = copy.deepcopy(layout)
    pa, pb = find(lay, a, names), find(lay, b, names)
    if pa["id"] == pb["id"]:
        raise ToolError("Those are the same panel.")
    sa, sb = copy.deepcopy(pa), copy.deepcopy(pb)
    pa.clear(); pa.update(sb)
    pb.clear(); pb.update(sa)
    return lay


def maximize_panel(layout: dict, panel: str | None, names: dict | None = None) -> dict:
    lay = copy.deepcopy(layout)
    lay["maximized"] = find(lay, panel, names)["id"] if panel else None
    return lay


def set_params(layout: dict, pid: str, params: dict) -> dict:
    lay = copy.deepcopy(layout)
    for p in panels(lay):
        if p["id"] == pid:
            p["params"] = params
    return lay
