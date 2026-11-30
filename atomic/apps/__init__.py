"""Loads every app folder: atomic/apps/<id>/app.py defines APP."""
from __future__ import annotations

import importlib
import re
from pathlib import Path

from ..core.app import App

HERE = Path(__file__).parent
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


def load_apps() -> dict[str, App]:
    apps: dict[str, App] = {}
    for d in sorted(HERE.iterdir()):
        if not (d / "app.py").is_file() or d.name.startswith("_"):
            continue
        mod = importlib.import_module(f"atomic.apps.{d.name}.app")
        app: App = mod.APP
        assert app.id == d.name, f"{d}: APP.id must match the folder name"
        for t in app.tools:
            assert _NAME.match(t.name), f"{app.id}: tool name {t.name!r} must be verb_noun"
        app.folder = d
        app.panel = (d / "panel.js").is_file()
        apps[app.id] = app
    return apps
