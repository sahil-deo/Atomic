"""Model tools the core offers itself: arranging the interface (ui_*) and memory. Not an app; they act on core state."""
from __future__ import annotations

from ..core import layout as L
from ..core.errors import ToolError
from ..core.ui import ACCENTS, DENSITY, FONTS, MODES, PARTS
from .loop import ToolResult
from .tools import Group, ModelTool

WHERE = {"type": "string", "enum": list(L.PLACES), "description": "left, right, top, bottom, tab (as a tab with it) or floating"}


def _ok(text: str, undo: str | None, data=None, effect: str = "write") -> ToolResult:
    return ToolResult(True, text, effect, None, data, undo)


def ui_group(srv) -> Group:
    """srv is the Server: it holds core, ui and the command list the browser reported."""
    ui = srv.ui

    def conv(run):
        return run.conversation if run else None

    def apply(run, new: dict, label: str) -> ToolResult:
        undo = ui.set_layout(new, label, conv(run))
        return _ok(label + ".", undo, {"layout": True})

    def norm_where(where: str | None) -> str:
        w = (where or "right").lower().strip()
        return {"above": "top", "below": "bottom", "under": "bottom", "up": "top", "down": "bottom", "float": "floating",
                "beside": "right", "next": "right", "tabs": "tab", "with": "tab"}.get(w, w)

    async def open_panel(run, args):
        try:
            app = ui.check_app(args["panel"])
            lay = ui.layout
            existing = [p for p in L.panels(lay) if p["app"] == app]
            if existing and not args.get("where"):
                return _ok(f"{ui.names()[app]} is already open.", None, {"focus": existing[0]["id"]}, "read")
            of = ui.check_app(args["of"]) if args.get("of") else None
            new, leaf = L.open_panel(lay, app, norm_where(args.get("where")), of, args.get("size"), args.get("params"), ui.names())
            return apply(run, new, f"Opened {ui.names()[app]}")
        except ToolError as e:
            return ToolResult(False, str(e))

    async def move_panel(run, args):
        try:
            if not any(p["app"] == ui.check_app(args["panel"]) for p in L.panels(ui.layout)):
                return await open_panel(run, {**args, "where": args.get("where") or "right"})   # not open yet: open it there
            new = L.move_panel(ui.layout, args["panel"], norm_where(args.get("where")), args.get("of"), args.get("size"), ui.names())
            return apply(run, new, f"Moved {args['panel']} {norm_where(args.get('where'))}" + (f" of {args['of']}" if args.get("of") else ""))
        except ToolError as e:
            return ToolResult(False, str(e))

    async def resize_panel(run, args):
        try:
            size = float(args["size"])
            if size > 1:
                size = size / 100
            return apply(run, L.resize_panel(ui.layout, args["panel"], size, ui.names()), f"Resized {args['panel']} to {round(size * 100)}%")
        except (ToolError, ValueError) as e:
            return ToolResult(False, str(e))

    async def swap_panels(run, args):
        try:
            return apply(run, L.swap_panels(ui.layout, args["panel"], args["other"], ui.names()), f"Swapped {args['panel']} and {args['other']}")
        except ToolError as e:
            return ToolResult(False, str(e))

    async def close_panel(run, args):
        try:
            return apply(run, L.close_panel(ui.layout, args["panel"], ui.names()), f"Closed {args['panel']}")
        except ToolError as e:
            return ToolResult(False, str(e))

    async def maximize_panel(run, args):
        try:
            target = None if args.get("restore") else args.get("panel")
            label = "Restored the layout" if target is None else f"Maximised {target}"
            return apply(run, L.maximize_panel(ui.layout, target, ui.names()), label)
        except ToolError as e:
            return ToolResult(False, str(e))

    async def set_layout(run, args):
        try:
            lay = {"root": args["root"], "floating": [], "maximized": None}
            return apply(run, lay, "Replaced the layout")
        except (ToolError, KeyError, TypeError) as e:
            return ToolResult(False, f"Bad layout: {e}")

    async def save_layout(run, args):
        try:
            v = ui.save_layout(args["name"], run.project if run else None)
        except ToolError as e:
            return ToolResult(False, str(e))
        return _ok(f"Saved the layout as {v['name']}.", None)

    async def open_layout(run, args):
        try:
            v = ui.find_saved(args["name"])
        except ToolError as e:
            return ToolResult(False, str(e))
        return apply(run, v["layout"], f"Opened the {v['name']} layout")

    async def theme(run, args):
        try:
            t = ui.theme(args)
        except ToolError as e:
            return ToolResult(False, str(e))
        prefs = ui.prefs
        prefs["theme"].update(t)
        undo = ui.set_prefs(prefs, "Changed the theme: " + ", ".join(f"{k} {v}" for k, v in t.items()), conv(run))
        return _ok("Changed " + ", ".join(f"{k} to {v}" for k, v in t.items()) + ".", undo)

    async def visibility(run, args):
        part = args["part"].lower()
        if part not in PARTS:
            return ToolResult(False, f"Parts that can be shown or hidden: {', '.join(PARTS)}.")
        prefs = ui.prefs
        hidden = set(prefs["hidden"])
        hidden.discard(part) if args.get("show", True) else hidden.add(part)
        prefs["hidden"] = sorted(hidden)
        verb = "Showed" if args.get("show", True) else "Hid"
        return _ok(f"{verb} the {part}.", ui.set_prefs(prefs, f"{verb} the {part}", conv(run)))

    async def keys(run, args):
        cmd = args["command"]
        if cmd not in srv.commands:
            return ToolResult(False, f"There is no command {cmd!r}. Some commands: {', '.join(sorted(srv.commands)[:30])}.")
        prefs = ui.prefs
        prefs["keys"][args["key"]] = cmd
        return _ok(f"Bound {args['key']} to {cmd}.", ui.set_prefs(prefs, f"Bound {args['key']} to {cmd}", conv(run)))

    async def pins(run, args):
        cmd = args["command"]
        if cmd not in srv.commands:
            return ToolResult(False, f"There is no command {cmd!r}. Some commands: {', '.join(sorted(srv.commands)[:30])}.")
        prefs = ui.prefs
        pins = [p for p in prefs["pins"] if p != cmd]
        if args.get("add", True):
            pins.append(cmd)
        prefs["pins"] = pins
        verb = "Pinned" if args.get("add", True) else "Unpinned"
        return _ok(f"{verb} {cmd}.", ui.set_prefs(prefs, f"{verb} {cmd}", conv(run)))

    panel = {"type": "string", "description": "panel name, like chat, reminders, files"}
    t = [
        ModelTool("ui_open_panel", "Open a panel or put it in a place, like left of the chat.",
                  {"properties": {"panel": panel, "where": WHERE, "of": {"type": "string", "description": "the panel to place it next to"},
                                  "size": {"type": "number", "description": "share of the space, 0.1 to 0.9"}}, "required": ["panel"]}, "ui", open_panel),
        ModelTool("ui_move_panel", "Move an open panel to a new place.",
                  {"properties": {"panel": panel, "where": WHERE, "of": {"type": "string", "description": "the panel to move it next to; omit for the whole screen"},
                                  "size": {"type": "number", "description": "share of the space, 0.1 to 0.9"}}, "required": ["panel", "where"]}, "ui", move_panel),
        ModelTool("ui_close_panel", "Close an open panel.", {"properties": {"panel": panel}, "required": ["panel"]}, "ui", close_panel),
        ModelTool("ui_resize_panel", "Set how much space a panel takes, as a share from 0.1 to 0.9.",
                  {"properties": {"panel": panel, "size": {"type": "number"}}, "required": ["panel", "size"]}, "ui", resize_panel),
        ModelTool("ui_swap_panels", "Swap the places of two panels that are both open.",
                  {"properties": {"panel": panel, "other": panel}, "required": ["panel", "other"]}, "ui", swap_panels),
        ModelTool("ui_maximize_panel", "Maximise a panel, or restore the layout.",
                  {"properties": {"panel": panel, "restore": {"type": "boolean"}}}, "ui", maximize_panel),
        ModelTool("ui_set_layout", "Replace the whole layout with a tree of splits and panels.",
                  {"properties": {"root": {"type": "object", "description": 'like {"type":"split","dir":"row","children":[{"type":"panel","app":"chat"},{"type":"panel","app":"files"}]}'}},
                   "required": ["root"]}, "ui", set_layout),
        ModelTool("ui_save_layout", "Save the current layout under a name.", {"properties": {"name": {"type": "string"}}, "required": ["name"]}, "ui", save_layout),
        ModelTool("ui_open_layout", "Open a saved layout by name.", {"properties": {"name": {"type": "string"}}, "required": ["name"]}, "ui", open_layout),
        ModelTool("ui_theme", "Change colours, font, text size, density, corners or light and dark mode.",
                  {"properties": {"mode": {"type": "string", "enum": list(MODES)}, "accent": {"type": "string", "enum": list(ACCENTS)},
                                  "font": {"type": "string", "enum": list(FONTS)}, "font_size": {"type": "integer"},
                                  "density": {"type": "string", "enum": list(DENSITY)}, "radius": {"type": "integer"}}}, "ui", theme),
        ModelTool("ui_visibility", "Show or hide the sidebar, status bar or top bar.",
                  {"properties": {"part": {"type": "string", "enum": list(PARTS)}, "show": {"type": "boolean"}}, "required": ["part", "show"]}, "ui", visibility),
        ModelTool("ui_keys", "Bind a key to a command.",
                  {"properties": {"key": {"type": "string", "description": "like ctrl+shift+m"}, "command": {"type": "string"}}, "required": ["key", "command"]}, "ui", keys),
        ModelTool("ui_pins", "Add or remove a top-bar button for a command.",
                  {"properties": {"command": {"type": "string"}, "add": {"type": "boolean"}}, "required": ["command"]}, "ui", pins),
    ]
    for i, x in enumerate(t):
        x.order = i
    kw = ("panel", "panels", "layout", "open", "close", "move", "left", "right", "top", "bottom", "side", "split", "tab", "maximize",
          "maximise", "fullscreen", "theme", "dark", "light", "mode", "colour", "color", "accent", "font", "bigger", "smaller",
          "sidebar", "status", "bar", "hide", "show", "pin", "key", "shortcut", "bind", "swap", "resize", "wider", "narrower", "half", "screen", "save", "restore")
    return Group("ui", "Interface", "Arrange panels, layouts and the look of Atomic.", kw, t)


def memory_group(srv) -> Group:
    mem = srv.memory

    async def remember(run, args):
        text = (args.get("fact") or "").strip()
        if not text:
            return ToolResult(False, "Say what to remember.")
        mid = mem.add(text, source=f"conversation {run.conversation}" if run else "owner", project=run.project if run else None)

        async def undo():
            mem.delete(mid)

        return ToolResult(True, f"Remembered: {text}", "write", None, {"id": mid}, srv.core.undo.add(f"Remembered {text[:40]}", undo, run.conversation if run else None))

    async def forget(run, args):
        q = (args.get("fact") or "").lower().strip()
        facts = mem.all(run.project if run else None)
        hits = [f for f in facts if q and q in f["text"].lower()]
        if not hits:
            return ToolResult(False, "No remembered fact matches that. Remembered: " + "; ".join(f["text"] for f in facts[:20]))
        row = mem.delete(hits[0]["id"])

        async def undo():
            mem.restore(row)

        return ToolResult(True, f"Forgot: {row['text']}", "write", None, None, srv.core.undo.add(f"Forgot {row['text'][:40]}", undo, run.conversation if run else None))

    t = [ModelTool("memory_remember", "Remember a fact about the owner for later conversations.",
                   {"properties": {"fact": {"type": "string"}}, "required": ["fact"]}, "memory", remember, 0),
         ModelTool("memory_forget", "Forget a remembered fact.", {"properties": {"fact": {"type": "string"}}, "required": ["fact"]}, "memory", forget, 1)]
    return Group("memory", "Memory", "Remember or forget facts about the owner.", ("remember", "forget", "memorize", "memorise", "note that"), t)
