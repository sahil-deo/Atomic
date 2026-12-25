"""Logging setup: one format on the console, a rotating file in the data folder, and an access line per request.

ATOMIC_LOG_LEVEL (default INFO) sets the level; use DEBUG to see every outbound HTTP call. Logs never carry
secrets: only method, path (no query string), status and timing are written.
"""
from __future__ import annotations

import logging
import os
import time
from logging.handlers import RotatingFileHandler

FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_QUIET_PATHS = ("/static/", "/api/events")      # assets and the endless event stream would drown everything else


def setup(home, console: bool = True) -> None:
    """console=False: the terminal interface is drawn there, so log to the file only."""
    level = getattr(logging, os.environ.get("ATOMIC_LOG_LEVEL", "INFO").upper(), logging.INFO)
    fmt = logging.Formatter(FORMAT, "%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        root.removeHandler(h)
    if console:
        out = logging.StreamHandler()
        out.setFormatter(fmt)
        root.addHandler(out)
    try:
        d = home / "logs"
        d.mkdir(exist_ok=True)
        f = RotatingFileHandler(d / "atomic.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        f.setFormatter(logging.Formatter(FORMAT))
        root.addHandler(f)
    except OSError:
        if not console:
            root.addHandler(logging.NullHandler())
        logging.getLogger("atomic").warning("Could not open the log file in %s; logging to the console only.", home)
    # httpx logs every outbound request at INFO, with the full URL. Atomic's own lines say more, so keep it for DEBUG.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.DEBUG if level <= logging.DEBUG else logging.WARNING)


class AccessLog:
    """ASGI middleware: one line per HTTP request. Streams are logged when they end, not held up."""

    def __init__(self, app):
        self.app = app
        self.log = logging.getLogger("atomic.http")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        status = 0

        async def wrapped(msg):
            nonlocal status
            if msg["type"] == "http.response.start":
                status = msg["status"]
            await send(msg)

        t = time.monotonic()
        try:
            await self.app(scope, receive, wrapped)
        finally:
            path = scope["path"]
            if not path.startswith(_QUIET_PATHS):
                ms = (time.monotonic() - t) * 1000
                lvl = logging.WARNING if status >= 500 or status == 0 else logging.INFO
                self.log.log(lvl, "%s %s -> %s (%.0f ms)", scope["method"], path, status or "-", ms)
