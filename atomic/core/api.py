"""The public core API for apps. An app imports only from here; everything it does goes through its Handle.

    from atomic.core.api import App, Tool, Setting, ToolError, parse_when, human

Handle (passed to every handler as `h`):
    await h.call("<core tool>", **args)   only the core tools the app declared in `uses`
    h.setting(key)                        the app's own non-secret settings
    h.now()                               the current time, time-zone aware (tests fix it)
    h.app_id, h.project, h.conversation

Helpers (pure functions): parse_when / human (times), extract_text / passages / bm25 (web pages and ranking).
"""
from __future__ import annotations

from .app import App, Setting, Tool
from .core import Handle
from .errors import Denied, ToolError
from .text import bm25, extract_text, passages
from .timeparse import human, parse_when
from .timers import describe as describe_schedule

__all__ = ["App", "Tool", "Setting", "Handle", "ToolError", "Denied", "parse_when", "human", "describe_schedule",
           "extract_text", "passages", "bm25"]
