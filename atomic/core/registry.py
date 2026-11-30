"""Core tools: every effect an app can cause goes through one of these fixed entries."""
from __future__ import annotations

import string
from dataclasses import dataclass, field
from typing import Awaitable, Callable

EFFECTS = ("read", "write", "delete", "send", "exec")


@dataclass
class CoreTool:
    name: str
    effect: str
    handler: Callable[..., Awaitable[object]]   # async (ctx: CallCtx, **args) -> value
    reversible: bool = False
    describe: str = ""            # approval card text, formatted with the real arguments
    limits: tuple[str, ...] = ()  # arguments a grant or project can restrict
    untrusted: bool = False       # reading it marks the run as having read untrusted content
    detail: Callable[[dict], Awaitable[dict]] | None = None   # extra card content: a diff, the full message
    classify: Callable[[dict, object], dict] | None = None   # per-call class (args, ctx): {"class": read|approve|refuse, "reason", "warnings"}

    def __post_init__(self):
        assert self.effect in EFFECTS, self.effect

    def text(self, args: dict) -> str:
        if not self.describe:
            return self.name
        return string.Formatter().vformat(self.describe, (), _Missing(args))


class _Missing(dict):
    def __missing__(self, key):
        return "?"


@dataclass
class Registry:
    tools: dict[str, CoreTool] = field(default_factory=dict)

    def add(self, tool: CoreTool) -> None:
        self.tools[tool.name] = tool

    def get(self, name: str) -> CoreTool | None:
        return self.tools.get(name)
