"""Today: one screen with what needs you now. Its panel reads the other apps, so it has no tools of its own."""
from __future__ import annotations

from atomic.core.api import App

APP = App(id="today", name="Today", category="Productivity", icon="sun", description="Your events, to-dos, unread mail and approvals on one screen.")
