"""Model-facing tools, grouped for routing: one group per app, MCP server, the interface and memory."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Awaitable, Callable

from ..core.core import Core, clip
from ..core.errors import ToolError
from .loop import ToolResult

SEVERITY = ["read", "write", "delete", "send", "exec"]


@dataclass
class ModelTool:
    name: str                       # what the model sees: <group>_<tool>
    description: str
    parameters: dict
    group: str
    invoke: Callable[..., Awaitable[ToolResult]]   # async (run, args) -> ToolResult
    order: int = 0

    def schema(self, desc_chars: int = 400) -> dict:
        d = self.description if len(self.description) <= desc_chars else self.description[: desc_chars - 1].rsplit(" ", 1)[0] + "."
        params = {}
        for k, v in self.parameters.get("properties", {}).items():
            v = dict(v)
            if "description" in v and len(v["description"]) > desc_chars:
                v["description"] = v["description"][:desc_chars]
            params[k] = v
        return {"name": self.name, "description": d,
                "parameters": {"type": "object", "properties": params, "required": self.parameters.get("required", [])}}


@dataclass
class Group:
    id: str
    name: str
    description: str
    keywords: tuple[str, ...] = ()
    tools: list[ModelTool] = field(default_factory=list)
    private: bool = False


def worst(effects: list[str]) -> str:
    return max(effects, key=SEVERITY.index) if effects else "read"


def app_groups(core: Core) -> list[Group]:
    groups = []
    for app in core.apps.values():
        g = Group(app.id, app.name, app.description, tuple(app.keywords), private=app.private)
        for i, t in enumerate(app.tools):
            if not t.model:
                continue
            g.tools.append(ModelTool(f"{app.id}_{t.name}", t.description, t.schema(), app.id, _app_invoker(core, app.id, t), i))
        groups.append(g)
    return groups


def _app_invoker(core: Core, app_id: str, tool):
    async def invoke(run, args: dict) -> ToolResult:
        try:
            value, ctx = await core.call_app_tool(app_id, tool.name, args, run=run)
        except ToolError as e:
            return ToolResult(False, str(e))
        rendered = None
        if tool.render:
            try:
                rendered = tool.render(value, args)
            except Exception:
                rendered = None
        return ToolResult(True, clip(value), worst(ctx.effects), rendered, value, ctx.undo[-1] if ctx.undo else None)
    return invoke


class ToolSet:
    """The tools offered to one model call, executed with their own invokers."""

    def __init__(self, tools: list[ModelTool], desc_chars: int):
        self.tools = tools
        self.by_name = {t.name: t for t in tools}
        self.desc_chars = desc_chars

    def schemas(self) -> list[dict]:
        return [t.schema(self.desc_chars) for t in self.tools]

    async def call(self, run, name: str, args: dict) -> ToolResult:
        t = self.by_name.get(name)
        if not t:
            known = ", ".join(self.by_name) or "none"
            return ToolResult(False, f"There is no tool named {name}. Available tools: {known}.")
        return await t.invoke(run, args)
