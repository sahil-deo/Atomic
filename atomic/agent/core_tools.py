"""Model tools the core offers itself: arranging the interface (ui_*), memory and skills. Not an app; they act on core state."""
from __future__ import annotations

import difflib

from ..core import layout as L
from ..core.errors import ToolError
from ..core.ui import ACCENTS, DENSITY, FONTS, is_settings, MODES, PARTS, STYLES
from . import skills as S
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

    def resolve_ref(ref: str | None) -> str | None:
        if not ref:
            return None
        try:
            return L.find(ui.layout, ref, ui.names())["id"]
        except ToolError:
            try:
                return ui.check_app(ref)
            except ToolError:
                return ref

    def settings_dialog(show: bool, section: str | None = None) -> ToolResult:
        srv.core.bus.publish("settings_dialog", open=show, section=section)
        return _ok("Opened Settings." if show else "Closed Settings.", None, None, "read")

    async def open_panel(run, args):
        if is_settings(args["panel"]):
            return settings_dialog(True, (args.get("params") or {}).get("section"))
        try:
            app = ui.check_app(args["panel"])
            lay = ui.layout
            existing = [p for p in L.panels(lay) if p["app"] == app]
            raw_where = args.get("where")
            where = norm_where(raw_where)
            if existing and (not raw_where or (where == "tab" and not args.get("of"))):
                new, leaf, changed = L.focus_panel(lay, existing[0]["id"], ui.names(), args.get("params"))
                undo = ui.set_layout(new, f"Focused {ui.names()[app]}", conv(run)) if changed else None
                srv.core.bus.publish("focus", panel=leaf["id"])
                msg = f"Switched to {ui.names()[app]}." if changed else f"Focused {ui.names()[app]}."
                return _ok(msg, undo, {"layout": changed, "focus": leaf["id"]}, "write" if changed else "read")
            of = resolve_ref(args.get("of"))
            if existing and app not in ("files", "terminal") and of != existing[0]["id"]:
                new = L.move_panel(lay, existing[0]["id"], where, of, args.get("size"), ui.names())
                if args.get("params"):
                    new = L.set_params(new, existing[0]["id"], {**existing[0].get("params", {}), **args["params"]})
                res = apply(run, new, f"Moved {ui.names()[app]} {where}")
                srv.core.bus.publish("focus", panel=existing[0]["id"])
                return res
            new, leaf = L.open_panel(lay, app, where, of, args.get("size"), args.get("params"), ui.names())
            res = apply(run, new, f"Opened {ui.names()[app]}")
            srv.core.bus.publish("focus", panel=leaf["id"])
            return res
        except ToolError as e:
            return ToolResult(False, str(e))

    async def focus_panel(run, args):
        return await open_panel(run, {"panel": args["panel"], "params": args.get("params")})

    async def move_panel(run, args):
        try:
            app = ui.check_app(args["panel"])
            if not any(p["app"] == app for p in L.panels(ui.layout)):
                return await open_panel(run, {**args, "where": args.get("where") or "right"})   # not open yet: open it there
            pid = resolve_ref(args["panel"])
            of = resolve_ref(args.get("of"))
            new = L.move_panel(ui.layout, pid, norm_where(args.get("where")), of, args.get("size"), ui.names())
            res = apply(run, new, f"Moved {args['panel']} {norm_where(args.get('where'))}" + (f" of {args['of']}" if args.get("of") else ""))
            srv.core.bus.publish("focus", panel=L.find(new, pid, ui.names())["id"])
            return res
        except ToolError as e:
            return ToolResult(False, str(e))

    async def resize_panel(run, args):
        try:
            size = float(args["size"])
            if size > 1:
                size = size / 100
            ref = resolve_ref(args["panel"])
            return apply(run, L.resize_panel(ui.layout, ref, size, ui.names()), f"Resized {args['panel']} to {round(size * 100)}%")
        except (ToolError, ValueError) as e:
            return ToolResult(False, str(e))

    async def swap_panels(run, args):
        try:
            a, b = resolve_ref(args["panel"]), resolve_ref(args["other"])
            return apply(run, L.swap_panels(ui.layout, a, b, ui.names()), f"Swapped {args['panel']} and {args['other']}")
        except ToolError as e:
            return ToolResult(False, str(e))

    async def close_panel(run, args):
        if is_settings(args["panel"]):
            return settings_dialog(False)
        try:
            ref = resolve_ref(args["panel"])
            if args.get("all_tabs"):
                return apply(run, L.close_group(ui.layout, ref, ui.names()), f"Closed {args['panel']} panel")
            return apply(run, L.close_panel(ui.layout, ref, ui.names()), f"Closed {args['panel']}")
        except ToolError as e:
            return ToolResult(False, str(e))

    async def close_other_panels(run, args):
        try:
            keep = args["keep"]
            app_id = ui.check_app(keep)
            ref = resolve_ref(keep)
            new, kept, closed = L.close_others(ui.layout, ref, ui.names(), app_id=app_id)
            kname = ui.names()[kept["app"]]
            if not closed:
                srv.core.bus.publish("focus", panel=kept["id"])
                return _ok(f"Only {kname}" + (" and Chat" if kept["app"] != "chat" else "") + " open.", None, {"focus": kept["id"]}, "read")
            note = " (kept Chat open)" if kept["app"] != "chat" else ""
            res = apply(run, new, f"Closed {', '.join(closed)}; kept {kname}{note}")
            srv.core.bus.publish("focus", panel=kept["id"])
            return res
        except ToolError as e:
            return ToolResult(False, str(e))

    async def maximize_panel(run, args):
        try:
            lay = ui.layout
            if args.get("restore"):
                return apply(run, L.maximize_panel(lay, None, ui.names()), "Restored the layout")
            raw = args.get("panel")
            if raw:
                ref = resolve_ref(raw)
                try:
                    leaf = L.find(lay, ref, ui.names())
                except ToolError:
                    app = ui.check_app(raw)
                    lay, leaf = L.open_panel(lay, app, "right", None, None, None, ui.names())
                new = L.maximize_panel(lay, leaf["id"], ui.names())
                res = apply(run, new, f"Maximised {ui.names()[leaf['app']]}")
                srv.core.bus.publish("focus", panel=leaf["id"])
                return res
            if lay.get("maximized"):
                return apply(run, L.maximize_panel(lay, None, ui.names()), "Restored the layout")
            focus_ref = getattr(run, "focus_panel", None)
            if focus_ref:
                leaf = L.find(lay, resolve_ref(focus_ref), ui.names())
                res = apply(run, L.maximize_panel(lay, leaf["id"], ui.names()), f"Maximised {ui.names()[leaf['app']]}")
                srv.core.bus.publish("focus", panel=leaf["id"])
                return res
            return ToolResult(False, "Say which panel to maximise, or set restore=true.")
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
            v = ui.save_layout(args["name"])
        except ToolError as e:
            return ToolResult(False, str(e))
        return _ok(f"Saved the layout as {v['name']}.", None)

    async def open_layout(run, args):
        try:
            v = ui.find_saved(args["name"])
        except ToolError as e:
            return ToolResult(False, str(e))
        return apply(run, v["layout"], f"Opened the {v['name']} layout")

    async def delete_layout(run, args):
        try:
            v = ui.delete_layout(args["name"])
        except ToolError as e:
            return ToolResult(False, str(e))
        return _ok(f"Deleted the {v['name']} layout.", None)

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
        k = args["key"].strip()
        if k.lower().startswith("leader "):
            seq = k.split(None, 1)[1].strip()
            prefs.setdefault("leader_keys", {})[seq] = cmd
        else:
            prefs["keys"][k] = cmd
        return _ok(f"Bound {k} to {cmd}.", ui.set_prefs(prefs, f"Bound {k} to {cmd}", conv(run)))

    panel = {"type": "string", "description": "app or panel name, like settings, chat, gcal, gmail, files"}
    t = [
        ModelTool("ui_open_panel", "Open an app or panel (chat, files, gcal, etc.) in a split, tab, or float, or the settings pop-up; not one email, note or file.",
                  {"properties": {"panel": panel, "where": WHERE, "of": {"type": "string", "description": "panel to place it next to or tab with"},
                                  "size": {"type": "number", "description": "share of space, 0.1 to 0.9"},
                                  "params": {"type": "object", "description": "optional view params like url, folder, day, mode"}},
                   "required": ["panel"]}, "ui", open_panel),
        ModelTool("ui_focus_panel", "Focus an open app or panel, or switch to its tab (opens it if closed).",
                  {"properties": {"panel": panel,
                                  "params": {"type": "object", "description": "optional view params like url, folder, day, mode"}},
                   "required": ["panel"]}, "ui", focus_panel),
        ModelTool("ui_move_panel", "Move or dock an open panel into a split, tab, or floating window.",
                  {"properties": {"panel": panel, "where": WHERE, "of": {"type": "string", "description": "panel to move next to; omit for whole screen"},
                                  "size": {"type": "number", "description": "share of space, 0.1 to 0.9"}}, "required": ["panel", "where"]}, "ui", move_panel),
        ModelTool("ui_close_panel", "Close an open app or panel (all_tabs closes its whole group).",
                  {"properties": {"panel": panel, "all_tabs": {"type": "boolean", "description": "true to close the panel and all its tabs"}},
                   "required": ["panel"]}, "ui", close_panel),
        ModelTool("ui_close_other_panels", "Close all other panels except one app to keep open.",
                  {"properties": {"keep": {"type": "string", "description": "panel or app name to keep open"}}, "required": ["keep"]},
                  "ui", close_other_panels),
        ModelTool("ui_resize_panel", "Set how much space a panel takes, as a share from 0.1 to 0.9.",
                  {"properties": {"panel": panel, "size": {"type": "number"}}, "required": ["panel", "size"]}, "ui", resize_panel),
        ModelTool("ui_swap_panels", "Swap the places of two panels that are both open.",
                  {"properties": {"panel": panel, "other": panel}, "required": ["panel", "other"]}, "ui", swap_panels),
        ModelTool("ui_maximize_panel", "Maximise or fullscreen a panel (opens it if closed), or restore layout.",
                  {"properties": {"panel": panel, "restore": {"type": "boolean", "description": "true to exit maximized mode and restore splits"}}},
                  "ui", maximize_panel),
        ModelTool("ui_set_layout", "Replace the whole layout with a tree of splits and panels.",
                  {"properties": {"root": {"type": "object", "description": 'like {"type":"split","dir":"row","children":[{"type":"panel","app":"chat"},{"type":"panel","app":"files"}]}'}},
                   "required": ["root"]}, "ui", set_layout),
        ModelTool("ui_save_layout", "Save the current layout under a name.", {"properties": {"name": {"type": "string"}}, "required": ["name"]}, "ui", save_layout),
        ModelTool("ui_open_layout", "Open a saved layout by name.", {"properties": {"name": {"type": "string"}}, "required": ["name"]}, "ui", open_layout),
        ModelTool("ui_delete_layout", "Delete a saved layout by name.", {"properties": {"name": {"type": "string"}}, "required": ["name"]}, "ui", delete_layout),
        ModelTool("ui_theme", "Change the design style (glass, matte or brutal), colours, font, text size, density, corners or light and dark mode.",
                  {"properties": {"style": {"type": "string", "enum": list(STYLES)}, "mode": {"type": "string", "enum": list(MODES)}, "accent": {"type": "string", "enum": list(ACCENTS)},
                                  "font": {"type": "string", "enum": list(FONTS)}, "font_size": {"type": "integer"},
                                  "density": {"type": "string", "enum": list(DENSITY)}, "radius": {"type": "integer"}}}, "ui", theme),
        ModelTool("ui_visibility", "Show or hide the sidebar or status bar.",
                  {"properties": {"part": {"type": "string", "enum": list(PARTS)}, "show": {"type": "boolean"}}, "required": ["part", "show"]}, "ui", visibility),
        ModelTool("ui_keys", "Bind a key to a command.",
                  {"properties": {"key": {"type": "string", "description": "like ctrl+shift+m"}, "command": {"type": "string"}}, "required": ["key", "command"]}, "ui", keys),
    ]
    for i, x in enumerate(t):
        x.order = i
    kw = ("panel", "panels", "app", "apps", "settings", "preferences", "config", "launch", "chat",
          "layout", "layouts", "open", "close", "put", "place", "focus", "switch", "activate", "bring", "move", "left", "right", "top", "bottom",
          "side", "split", "tab", "tabs", "except", "others", "float", "floating", "dock", "undock", "maximize", "maximise", "unmaximize",
          "unmaximise", "minimize", "minimise", "fullscreen", "full screen", "theme", "glass", "matte", "brutal", "brutalism", "brutalist", "dark", "light", "mode", "colour", "color", "accent",
          "font", "bigger", "smaller", "sidebar", "status", "bar", "hide", "show", "key", "shortcut", "bind", "swap", "resize",
          "wider", "narrower", "half", "screen", "save", "restore", "arrange", "tile", "workspace", "window", "windows")
    return Group("ui", "Interface", "Open, close, focus, move, and resize apps and panels (settings, chat, files, etc.), layouts, and theme.", kw, t)


def terminal_group(srv) -> Group:
    """What the interface can do in the terminal, in place of ui_group: show or close the one app beside the chat. Nothing here touches the browser."""
    async def open_app(run, args):
        if is_settings(args["app"]):
            return ToolResult(False, "Settings are only in the web interface; the owner can type /web to open it.")
        try:
            app = srv.ui.check_app(args["app"])
        except ToolError as e:
            return ToolResult(False, str(e).replace("panel", "app").replace("Panel", "App"))
        app = {"agents": "automations", "scheduler": "automations"}.get(app, app)
        if app not in run.apps_shown:
            return ToolResult(False, f"{srv.ui.names()[app]} is only in the web interface; the owner can type /web to open it.")
        srv.core.bus.publish("show", surface="tui", conversation=run.conversation, app=app, params={})
        return _ok(f"Opened {srv.ui.names()[app]}.", None, None, "read")

    async def close_app(run, args):
        srv.core.bus.publish("show", surface="tui", conversation=run.conversation, app=None, params={})
        return _ok("Closed the app.", None, None, "read")

    t = [ModelTool("ui_open_app", "Show an app beside the chat, like mail, calendar, files or notes; not one email, note or file.",
                   {"properties": {"app": {"type": "string", "description": "app name, like gmail, gcal, files, notes"}}, "required": ["app"]}, "ui", open_app, 0),
         ModelTool("ui_close_app", "Close the app beside the chat.", {"properties": {}, "required": []}, "ui", close_app, 1)]
    return Group("ui", "Interface", "Show or close an app beside the chat.", ("app", "apps", "open", "show", "close", "launch", "switch"), t)


def memory_group(srv) -> Group:
    mem = srv.memory

    async def remember(run, args):
        text = (args.get("fact") or "").strip()
        if not text:
            return ToolResult(False, "Say what to remember.")
        mid = mem.add(text, source=f"conversation {run.conversation}" if run else "owner")

        async def undo():
            mem.delete(mid)

        return ToolResult(True, f"Remembered: {text}", "write", None, {"id": mid}, srv.core.undo.add(f"Remembered {text[:40]}", undo, run.conversation if run else None))

    async def forget(run, args):
        q = (args.get("fact") or "").lower().strip()
        facts = mem.all()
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


def skills_group(srv) -> Group:
    """The owner's skills. A skill is followed later as an instruction, so every change shows its full text on a card
    first, whatever is always allowed: content from outside must not be able to plant one."""
    def saved() -> dict:
        return dict(srv.settings.get("skills") or {})

    def key(args) -> str:
        return str(args.get("name") or "").strip().lstrip("/").lower()

    def missing(name: str) -> ToolResult:
        known = ", ".join(sorted(saved())) or "none"
        return ToolResult(False, f"There is no skill called {name!r}. Skills: {known}.")

    def write(skills: dict) -> None:
        srv.settings.set(skills, "skills")
        srv.bus.publish("settings")

    async def change(run, tool: str, name: str, new: dict | None, label: str, effect: str, **detail) -> ToolResult:
        try:
            if new is not None:
                new = S.check({name: new})[name]
            await srv.core.approvals.ask(run, tool=tool, app=None, text=f"{label} the skill /{name}", effect=effect,
                                         detail={**detail, "once": True})
        except ToolError as e:
            return ToolResult(False, str(e))

        def put(value):   # only this skill: others may have changed while the card waited
            now = saved()
            now.pop(name, None) if value is None else now.update({name: value})
            write(now)

        old = saved().get(name)
        put(new)

        async def undo():
            put(old)

        done = {"Add": "Added", "Change": "Changed", "Delete": "Deleted"}[label]
        return _ok(f"{done} the skill /{name}.", srv.core.undo.add(f"{done} /{name}", undo, run.conversation if run else None), effect=effect)

    async def list_skills(run, args):
        lines = [f"- /{n}: {s.get('description') or s['instructions'][:80]}" for n, s in sorted(saved().items())]
        return ToolResult(True, "\n".join(lines) or "No skills yet.")

    async def read_skill(run, args):
        s = saved().get(key(args))
        if not s:
            return missing(key(args))
        return ToolResult(True, f"/{key(args)}\nDescription: {s.get('description') or '(none)'}\nInstructions:\n{s['instructions']}")

    async def add_skill(run, args):
        name = key(args)
        if name in saved():
            return ToolResult(False, f"There is already a skill called {name}. Use skills_edit_skill to change it.")
        new = {"description": str(args.get("description") or ""), "instructions": str(args.get("instructions") or "")}
        return await change(run, "skills_add_skill", name, new, "Add", "write",
                            body=f"{new['description']}\n\n{new['instructions']}".strip())

    async def edit_skill(run, args):
        name = key(args)
        old = saved().get(name)
        if not old:
            return missing(name)
        new = {k: str(args.get(k) or old.get(k) or "") for k in ("description", "instructions")}
        show = lambda s: f"description: {s.get('description', '')}\n{s['instructions']}".splitlines()
        diff = "\n".join(difflib.unified_diff(show(old), show(new), lineterm="", n=50))
        if not diff:
            return ToolResult(False, "Give new instructions or a new description.")
        return await change(run, "skills_edit_skill", name, new, "Change", "write", diff=diff)

    async def delete_skill(run, args):
        name = key(args)
        old = saved().get(name)
        if not old:
            return missing(name)
        return await change(run, "skills_delete_skill", name, None, "Delete", "delete", body=old["instructions"])

    text = {"type": "string"}
    name = {"type": "string", "description": "lower-case, dashes for spaces"}
    t = [ModelTool("skills_list_skills", "List the owner's skills.", {"properties": {}, "required": []}, "skills", list_skills, 0),
         ModelTool("skills_read_skill", "Read one skill's instructions.", {"properties": {"name": text}, "required": ["name"]}, "skills", read_skill, 1),
         ModelTool("skills_add_skill", "Save a new skill.",
                   {"properties": {"name": name, "instructions": text, "description": text}, "required": ["name", "instructions"]}, "skills", add_skill, 2),
         ModelTool("skills_edit_skill", "Change a skill's instructions or description.",
                   {"properties": {"name": text, "instructions": text, "description": text}, "required": ["name"]}, "skills", edit_skill, 3),
         ModelTool("skills_delete_skill", "Delete a skill.", {"properties": {"name": text}, "required": ["name"]}, "skills", delete_skill, 4)]
    return Group("skills", "Skills", "List, read, add, change or delete the owner's skills.", ("skill", "skills"), t, named_only=True)
