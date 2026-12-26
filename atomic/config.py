"""Where Atomic keeps its data, and the owner's settings file."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

from platformdirs import user_data_dir

DEFAULTS: dict = {
    "server": {"host": "127.0.0.1", "port": 5080, "names": []},   # names: other host names Atomic may be opened at
    "models": {"default": "", "saved": {}},
    "skills": {},   # name: {description, instructions}, run as /name
    "budgets": {"model_calls": 8, "tool_calls": 12, "wall_seconds": 300, "reply_chars": 12000,
                "first_token_seconds": 240, "idle_seconds": 60},
    "always_allow": [],
    # per app: "all" (pop-up and the bell list, the default), "bell" (list only) or "off"
    "notifications": {"desktop": True, "sound": "default", "apps": {}},
    # live voice chat (atomic/agent/voice.py); voice "" is the model's own default, or a Gemini voice name such as "Kore"
    "voice": {"model": "gemini-4-live", "voice": ""},
    # proactive suggestions (atomic/proactive.py): off until the owner turns them on; model "" means the default model
    "proactive": {"enabled": False, "model": "", "triage_model": "", "morning": "08:00", "daily_model_calls": 60,
                  "quiet_from": "22:00", "quiet_to": "08:00", "max_alerts_per_hour": 3},
}

RETIRED = ("search", "theme", "github")   # settings that are gone, dropped from an older settings.json


def home() -> Path:
    """The data folder: ATOMIC_HOME if set, else the OS's standard one."""
    env = os.environ.get("ATOMIC_HOME")
    p = Path(env).expanduser() if env else Path(user_data_dir("atomic", appauthor=False))
    p.mkdir(parents=True, exist_ok=True)
    return p


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


class Settings:
    """settings.json in the data folder, merged over DEFAULTS."""

    def __init__(self, root: Path):
        self.path = root / "settings.json"
        saved = {k: v for k, v in self._load().items() if k not in RETIRED}
        self.data = _merge(DEFAULTS, saved)

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text("utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def get(self, *keys, default=None):
        cur = self.data
        for k in keys:
            if not isinstance(cur, dict) or k not in cur:
                return default
            cur = cur[k]
        return cur

    def set(self, value, *keys) -> None:
        cur = self.data
        for k in keys[:-1]:
            cur = cur.setdefault(k, {})
        cur[keys[-1]] = value
        self.save()

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2), "utf-8")
        tmp.replace(self.path)
