"""Errors that reach the model and the owner as short, plain messages."""
from __future__ import annotations


class ToolError(Exception):
    """Something the caller can fix: say what is wrong and what to do."""


class Denied(ToolError):
    """The owner denied an approval card, or a rule refused the call."""
