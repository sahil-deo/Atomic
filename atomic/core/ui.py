"""The interface state the core owns: the layout tree, saved layouts, theme, visibility and keys.

The agent changes it through declarative ui_* tools; values come from fixed lists and ranges, never CSS or code.
"""
from __future__ import annotations

import copy
import re
import time
import uuid

from . import layout as L
from .errors import ToolError

ACCENTS = {"atomic": "#5a5cf0", "blue": "#3b6fe0", "teal": "#11867f", "green": "#2f8a3e", "amber": "#b7791f", "orange": "#d0602a",
           "red": "#c93c3c", "pink": "#c2417f", "purple": "#7a4fd0", "graphite": "#5b6270"}
FONTS = {"inter": "Inter, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif", "system": "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif", "serif": "Georgia, 'Times New Roman', serif",
         "mono": "ui-monospace, 'SF Mono', Menlo, Consolas, monospace", "rounded": "ui-rounded, 'SF Pro Rounded', system-ui, sans-serif"}
DENSITY = ("compact", "normal", "comfortable")
MODES = ("light", "dark", "auto")
STYLES = ("glass", "matte", "brutal")   # the design; each but glass is a file in web/css/themes
BACKDROPS = ("flat", "gradient")
GLASS = ("subtle", "normal", "frosted")
SURFACES = ("clean", "glass", "tinted")
PANEL_GAPS = ("flush", "tight", "airy")
SIDEBAR_WIDTHS = ("compact", "normal", "wide")
CHROME = ("full", "minimal")
ACCENT_LEVELS = ("none", "normal")
PARTS = ("sidebar", "statusbar")
DEFAULT_THEME = {"style": "glass", "mode": "auto", "accent": "atomic", "accent_level": "normal", "font": "inter", "font_size": 14, "density": "normal", "radius": 8,
                 "backdrop": "flat", "glass": "normal", "surface": "glass", "panel_gap": "tight",
                 "sidebar_width": "normal", "chrome": "full"}


def _strip_volatile_params(tree: dict) -> dict:
    """Drop ephemeral view state (like calendar date) when saving or restoring a named layout."""
    out = copy.deepcopy(tree)
    for p in L.panels(out):
        if p.get("app") == "gcal" and isinstance(p.get("params"), dict):
            p["params"].pop("day", None)
    return out


MOVED = {"agents": "automations", "scheduler": "automations"}   # panels that are now part of another


SETTINGS = {"settings", "prefs", "preferences", "config"}   # a pop-up over the page, never a panel


def is_settings(name: str) -> bool:
    return (name or "").strip().lower() in SETTINGS


def _moved(tree: dict) -> dict:
    """A layout saved with a panel that has since moved, pointed at where it is now, or without one that is gone."""
    out = copy.deepcopy(tree)
    for p in L.panels(out):
        if p.get("app") == "settings" and p.get("id"):
            out = L.close_panel(out, p["id"], {"settings": "Settings"})
    for p in L.panels(out):
        if p.get("app") in MOVED:
            p["app"], p["params"] = MOVED[p["app"]], {}
    return out


class UI:
    def __init__(self, core):
        self.core = core
        core.ui = self
        # Rises with every layout change, across restarts too, so a page can tell a late reply from a newer layout.
        self.layout_rev = int(time.time() * 1000)

    # layout

    def names(self) -> dict[str, str]:
        n = {"chat": "Chat"}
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
        return _moved(lay)

    def _put_layout(self, lay: dict) -> None:
        self.core.db.kv_set("layout", lay)
        self.layout_rev += 1
        self.core.bus.publish("layout", layout=lay, layout_rev=self.layout_rev)

    def set_layout(self, lay: dict, label: str | None = None, conversation: str | None = None, undoable: bool = True) -> str | None:
        before = copy.deepcopy(self.layout)
        lay = L.validate(_moved(lay), self.panel_apps())
        self._put_layout(lay)
        if not undoable:
            return None

        async def undo():
            self._put_layout(before)

        return self.core.undo.add(label or "Changed the layout", undo, conversation)

    def check_app(self, app: str) -> str:
        app = (app or "").strip().lower()
        if is_settings(app):
            raise ToolError("Settings is a pop-up, not a panel: it can be opened and closed, not placed.")
        names = self.names()
        if app in names:
            return app
        for k, v in names.items():
            if v.lower() == app:
                return k
        aliases = {
            "email": "gmail", "mail": "gmail", "inbox": "gmail",
            "cal": "gcal", "calendar": "gcal", "agenda": "gcal",
            "ide": "code", "editor": "code", "code editor": "code", "vscode": "code", "vs code": "code",
            "shell": "terminal", "bash": "terminal", "zsh": "terminal", "console": "terminal",
            "automation": "automations", "workflows": "automations", "agent": "automations", "agents": "automations",
            "scheduler": "automations", "cron": "automations", "jobs": "automations", "schedule": "automations",
            "repos": "github", "git": "github",
            "todo": "reminders", "todos": "reminders", "to-do": "reminders", "to-dos": "reminders", "tasks": "reminders",
        }
        if aliases.get(app) in names:
            return aliases[app]
        for k, v in names.items():
            if len(app) > 2 and (app in k or app in v.lower() or (len(v) > 2 and v.lower() in app)):
                return k
        raise ToolError(f"There is no panel called {app!r}. Panels: {', '.join(sorted(names))}.")

    def show(self, app: str, params: dict) -> None:
        """Bring an app's panel into view (opening it if needed) and point it at one item."""
        app = self.check_app(app)
        lay, names = self.layout, self.names()
        there = next((p for p in L.panels(lay) if p["app"] == app), None)
        if there:
            same = all(there.get("params", {}).get(k) == v for k, v in params.items())
            new, leaf, changed = L.focus_panel(lay, there["id"], names, params)
        else:
            same, changed = False, True
            new, leaf = L.open_panel(lay, app, "right", params=params, names=names)
        if changed:
            self.set_layout(new, undoable=False)
        self.core.bus.publish("focus", panel=leaf["id"])
        if same:   # the layout says it is already there, but the owner may have moved on inside the panel
            self.core.bus.publish("navigate", panel=leaf["id"], params=params)

    # saved layouts

    def saved(self) -> dict[str, dict]:
        return self.core.db.kv_get("layouts", {})

    def save_layout(self, name: str, conversation: str | None = None) -> dict:
        name = name.strip()
        if not name:
            raise ToolError("Give the layout a name.")
        allv = self.saved()
        allv[name] = {"name": name, "layout": _strip_volatile_params(self.layout)}
        self.core.db.kv_set("layouts", allv)
        self.core.bus.publish("layouts")
        return allv[name]

    def find_saved(self, name: str) -> dict:
        allv = self.saved()
        for k, v in allv.items():
            if k.lower() == name.strip().lower():
                out = {k2: v2 for k2, v2 in v.items() if k2 != "conversation"}
                out["layout"] = _moved(_strip_volatile_params(v["layout"]))
                return out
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
        return {"theme": {**DEFAULT_THEME, **p.get("theme", {})}, "hidden": [x for x in p.get("hidden", []) if x in PARTS], "keys": p.get("keys", {}),
                "leader": p.get("leader"), "leader_keys": p.get("leader_keys", {}),
                "prompts": p.get("prompts", []), "app_accounts": p.get("app_accounts", {})}

    @staticmethod
    def clean_app_accounts(raw) -> dict[str, list[str]]:
        """Validate per-app enabled account email lists."""
        if not isinstance(raw, dict):
            raise ToolError("App account preferences must be an object.")
        out: dict[str, list[str]] = {}
        for k, v in raw.items():
            app = str(k or "").strip()
            if not app or not isinstance(v, list):
                continue
            out[app] = list(dict.fromkeys(str(x).strip() for x in v if str(x or "").strip()))
        return out

    @staticmethod
    def clean_prompts(raw) -> list[dict]:
        """Validate and normalize saved chat prompt buttons."""
        if not isinstance(raw, list):
            raise ToolError("Saved prompts must be a list.")
        out = []
        seen: set[str] = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                first_line = text.splitlines()[0].strip()
                title = first_line[:28] + ("…" if len(first_line) > 28 or "\n" in text else "")
            pid = str(item.get("id") or "").strip() or uuid.uuid4().hex[:8]
            while pid in seen:
                pid = uuid.uuid4().hex[:8]
            seen.add(pid)
            out.append({"id": pid, "title": title[:60], "text": text})
        return out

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
            elif k == "style" and v in STYLES:
                t[k] = v
            elif k == "accent" and (str(v).lower() in ACCENTS or re.fullmatch(r"#[0-9a-f]{6}", str(v).strip().lower())):
                t[k] = str(v).strip().lower()
            elif k == "accent_level" and v in ACCENT_LEVELS:
                t[k] = v
            elif k == "font" and v in FONTS:
                t[k] = v
            elif k == "font_size" and isinstance(v, (int, float)) and 11 <= v <= 22:
                t[k] = int(v)
            elif k == "density" and v in DENSITY:
                t[k] = v
            elif k == "radius" and isinstance(v, (int, float)) and 0 <= v <= 16:
                t[k] = int(v)
            elif k == "backdrop" and v in BACKDROPS:
                t[k] = v
            elif k == "glass" and v in GLASS:
                t[k] = v
            elif k == "surface" and v in SURFACES:
                t[k] = v
            elif k == "panel_gap" and v in PANEL_GAPS:
                t[k] = v
            elif k == "sidebar_width" and v in SIDEBAR_WIDTHS:
                t[k] = v
            elif k == "chrome" and v in CHROME:
                t[k] = v
            else:
                raise ToolError(f"{k}={v!r} is not allowed. style: {', '.join(STYLES)}; accents: {', '.join(ACCENTS)}; accent_level: {', '.join(ACCENT_LEVELS)}; fonts: {', '.join(FONTS)}; "
                                f"font_size 11-22; density: {', '.join(DENSITY)}; radius 0-16; mode: {', '.join(MODES)}; "
                                f"backdrop: {', '.join(BACKDROPS)}; surface: {', '.join(SURFACES)}; "
                                f"panel_gap: {', '.join(PANEL_GAPS)}; sidebar_width: {', '.join(SIDEBAR_WIDTHS)}; chrome: {', '.join(CHROME)}.")
        if not t:
            raise ToolError("Say what to change: style, mode, accent, font, font_size, density or radius.")
        return t
