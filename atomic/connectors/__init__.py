"""Connectors: sign-in and access to outside services, written once in the core. Apps never see tokens.

Each service is split into core-tool entries per API and access level (google.gmail.read, google.gmail.send), so one
sign-in does not give every app everything. An app declares the entries it uses like any other core tool.
"""
from __future__ import annotations

from . import generic, github, google, slack, telegram


def setup(srv) -> None:
    for mod in (google, github, slack, telegram, generic):
        mod.setup(srv)
