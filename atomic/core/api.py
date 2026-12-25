"""The public core API for apps. An app imports only from here; everything it does goes through its Handle.

    from atomic.core.api import App, Tool, Setting, ToolError, parse_when, human

Handle (passed to every handler as `h`):
    await h.call("<core tool>", **args)   only the core tools the app declared in `uses`
    h.setting(key)                        the app's own non-secret settings
    h.now()                               the current time, time-zone aware (tests fix it)
    h.app_id, h.project, h.conversation

Helpers (pure functions): parse_when / human (times), extract_text / passages / bm25 (web pages and ranking),
View / Item / Action: what render= may return instead of markdown, a list or details with buttons (see view.py).
DOCUMENT_EXTENSIONS / document_text (what the core tool doc.read returns, as plain text),
OCR_IMAGE_EXTENSIONS (the pictures the core tool doc.ocr can read),
markdown_tokens / markdown_html (a markdown document, and safe HTML for all or some of its blocks).
"""
from __future__ import annotations

from .app import App, Setting, Tool
from .core import Handle
from .documents import EXTENSIONS as DOCUMENT_EXTENSIONS
from .documents import to_text as document_text
from .errors import Denied, ToolError
from .markdown import markdown_html, markdown_tokens
from .ocr import IMAGE_EXTENSIONS as OCR_IMAGE_EXTENSIONS
from .text import bm25, extract_text, passages
from .timeparse import human, parse_when
from .timers import describe as describe_schedule
from .view import Action, Item, View

__all__ = ["App", "Tool", "Setting", "Handle", "ToolError", "Denied", "View", "Item", "Action", "parse_when", "human", "describe_schedule",
           "extract_text", "passages", "bm25",
           "DOCUMENT_EXTENSIONS", "document_text", "OCR_IMAGE_EXTENSIONS", "markdown_tokens", "markdown_html"]
