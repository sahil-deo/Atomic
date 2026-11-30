"""The interface state the core owns: the layout tree, saved layouts, theme, visibility, keys and pins.

The agent changes it through declarative ui_* tools; values come from fixed lists and ranges, never CSS or code.
"""
from __future__ import annotations

import copy

from . import layout as L
from .errors import ToolError

ACCENTS = {"blue": "#3b6fe0", "teal": "#11867f", "green": "#2f8a3e", "amber": "#b7791f", "orange": "#d0602a",
           "red": "#c93c3c", "pink": "#c2417f", "purple": "#7a4fd0", "graphite": "#5b6270"}
FONTS = {"system": "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif", "serif": "Georgia, 'Times New Roman', serif",
         "mono": "ui-monospace, 'SF Mono', Menlo, Consolas, monospace", "rounded": "ui-rounded, 'SF Pro Rounded', system-ui, sans-serif"}
DENSITY = ("compact", "normal", "comfortable")
MODES = ("light", "dark", "auto")
PARTS = ("sidebar", "statusbar", "topbar")
DEFAULT_THEME = {"mode": "auto", "accent": "blue", "font": "system", "font_size": 14, "density": "normal", "radius": 8}


class UI:
    def __init__(self, core):
        self.core = core

    # layout

    def names(self) -> dict[str, str]:
        n = {"chat": "Chat", "settings": "Settings"}
        n.update({a.id: a.name for a in self.core.apps.values() if a.panel})
        return n

    def panel_apps(self) -> set[str]:
        return set(self.names())

    @property
    def layout(self) -> dict:
        lay = self.core.db.kv_get("layout")
        if not lay:
            lay = L.default_layout()
            self.core.db.kv_set("layout", lay)
        return lay

    def set_layout(self, lay: dict, label: str | None = None, conversation: str | None = None, undoable: bool = True) -> str | None:
        before = copy.deepcopy(self.layout)
        lay = L.validate(copy.deepcopy(lay), self.panel_apps())
        self.core.db.kv_set("layout", lay)
        self.core.bus.publish("layout", layout=lay)
        if not undoable:
            return None

        async def undo():
            self.core.db.kv_set("layout", before)
            self.core.bus.publish("layout", layout=before)

        return self.core.undo.add(label or "Changed the layout", undo, conversation)

    def check_app(self, app: str) -> str:
        app = (app or "").strip().lower()
        names = self.names()
        if app in names:
            return app
        for k, v in names.items():
            if v.lower() == app or app in (k, v.lower()) or (len(app) > 2 and (app in k or app in v.lower())):
                return k
        raise ToolError(f"There is no panel called {app!r}. Panels: {', '.join(sorted(names))}.")

    # saved layouts

    def saved(self) -> dict[str, dict]:
        return self.core.db.kv_get("layouts", {})

    def save_layout(self, name: str, project: str | None = None, conversation: str | None = None) -> dict:
        name = name.strip()
        if not name:
            raise ToolError("Give the layout a name.")
        allv = self.saved()
        allv[name] = {"name": name, "layout": copy.deepcopy(self.layout), "project": project, "conversation": conversation}
        self.core.db.kv_set("layouts", allv)
        self.core.bus.publish("layouts")
        return allv[name]

    def find_saved(self, name: str) -> dict:
        allv = self.saved()
        for k, v in allv.items():
            if k.lower() == name.strip().lower():
                return v
        raise ToolError(f"No saved layout called {name!r}. Saved: {', '.join(allv) or 'none'}.")

    def rename_layout(self, old: str, new: str) -> None:
        allv = self.saved()
        v = self.find_saved(old)
        allv.pop(v["name"])
        v["name"] = new
        allv[new] = v
        self.core.db.kv_set("layouts", allv)
        self.core.bus.publish("layouts")

    def delete_layout(self, name: str) -> dict:
        allv = self.saved()
        v = self.find_saved(name)
        allv.pop(v["name"])
        self.core.db.kv_set("layouts", allv)
        self.core.bus.publish("layouts")
        return v

    # theme and the rest

    @property
    def prefs(self) -> dict:
        p = self.core.db.kv_get("ui_prefs", {})
        return {"theme": {**DEFAULT_THEME, **p.get("theme", {})}, "hidden": p.get("hidden", []), "keys": p.get("keys", {}),
                "pins": p.get("pins", [])}

    def set_prefs(self, prefs: dict, label: str, conversation: str | None = None) -> str:
        before = self.core.db.kv_get("ui_prefs", {})
        self.core.db.kv_set("ui_prefs", prefs)
        self.core.bus.publish("prefs", prefs=self.prefs)

        async def undo():
            self.core.db.kv_set("ui_prefs", before)
            self.core.bus.publish("prefs", prefs=self.prefs)

        return self.core.undo.add(label, undo, conversation)

    def theme(self, values: dict) -> dict:
        t = {}
        for k, v in values.items():
            if v is None:
                continue
            if k == "mode" and v in MODES:
                t[k] = v
            elif k == "accent" and str(v).lower() in ACCENTS:
                t[k] = str(v).lower()
            elif k == "font" and v in FONTS:
                t[k] = v
            elif k == "font_size" and isinstance(v, (int, float)) and 11 <= v <= 22:
                t[k] = int(v)
            elif k == "density" and v in DENSITY:
                t[k] = v
            elif k == "radius" and isinstance(v, (int, float)) and 0 <= v <= 16:
                t[k] = int(v)
            else:
                raise ToolError(f"{k}={v!r} is not allowed. Accents: {', '.join(ACCENTS)}; fonts: {', '.join(FONTS)}; "
                                f"font_size 11-22; density: {', '.join(DENSITY)}; radius 0-16; mode: {', '.join(MODES)}.")
        if not t:
            raise ToolError("Say what to change: mode, accent, font, font_size, density or radius.")
        return t
