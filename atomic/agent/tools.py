"""Model-facing tools, grouped for routing: one group per app, MCP server, the interface and memory."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Awaitable, Callable

from ..core.core import Core, clip
from ..core.errors import ToolError
from ..core.view import form_for, rendered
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
    opens: bool = False             # shows one item in its panel; offered only when the request asks to see something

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
    named_only: bool = False   # offered only when the request names the group


def worst(effects: list[str]) -> str:
    return max(effects, key=SEVERITY.index) if effects else "read"


def app_groups(core: Core) -> list[Group]:
    groups = []
    for app in core.apps.values():
        g = Group(app.id, app.name, app.description, tuple(app.keywords), private=app.private)
        for i, t in enumerate(app.tools):
            if not t.model:
                continue
            g.tools.append(ModelTool(f"{app.id}_{t.name}", t.description, t.schema(), app.id, _app_invoker(core, app.id, t), i,
                                     opens=t.name.startswith("open_")))
        groups.append(g)
    return groups


def _app_invoker(core: Core, app_id: str, tool):
    async def invoke(run, args: dict) -> ToolResult:
        app = core.apps[app_id]
        missing = [k for k in tool.required if (args or {}).get(k) in (None, "")]
        if missing:
            # Small models often call before they have every detail: the owner fills them in on a form instead.
            return ToolResult(False, f"Missing {', '.join(missing)}. The owner was shown a form to fill in; do not ask again.",
                              form=form_for(app, tool, args or {}))
        try:
            value, ctx = await core.call_app_tool(app_id, tool.name, args, run=run)
        except ToolError as e:
            return ToolResult(False, str(e))
        text, view = rendered(app, tool, value, args)
        return ToolResult(True, clip(value, tool.result_chars), worst(ctx.effects), text, value, ctx.undo[-1] if ctx.undo else None, view)
    return invoke


class ToolSet:
    """The tools offered to one model call, executed with their own invokers."""

    def __init__(self, tools: list[ModelTool], desc_chars: int, groups: list[Group] | None = None,
                 tools_off: set[str] | list[str] | None = None):
        self.tools = list(tools)
        self.by_name = {t.name: t for t in self.tools}
        self.desc_chars = desc_chars
        self.groups = [g for g in (groups or []) if g.tools]
        off = set(tools_off or ())
        if self.groups:
            for meta in (self._list_categories_tool(), self._load_category_tool()):
                short = meta.name.removeprefix("tools_")
                if meta.name not in self.by_name and short not in off and meta.name not in off:
                    self.tools.append(meta)
                    self.by_name[meta.name] = meta

    def _list_categories_tool(self) -> ModelTool:
        async def invoke(run, args: dict) -> ToolResult:
            lines = [f"- {g.id} ({g.name}): {g.description} [tools: {', '.join(t.name for t in g.tools)}]" for g in self.groups]
            return ToolResult(True, "Available tool categories:\n" + "\n".join(lines)
                              + "\nNow call tools_load_category with one category id.")

        return ModelTool(
            name="tools_list_categories",
            description="List all available tool categories and their tool names.",
            parameters={"type": "object", "properties": {}, "required": []},
            group="tools",
            invoke=invoke,
            order=900,
        )

    def _load_category_tool(self) -> ModelTool:
        async def invoke(run, args: dict) -> ToolResult:
            cat = str(args.get("category") or "").strip().lower()
            match = next(
                (g for g in self.groups if g.id.lower() == cat or g.name.lower() == cat or cat in [k.lower() for k in g.keywords]),
                None,
            )
            if not match:
                known = ", ".join(g.id for g in self.groups)
                return ToolResult(False, f"Unknown category {cat!r}. Available categories: {known}.")
            added = []
            for t in match.tools:
                if t.name not in self.by_name:
                    self.tools.append(t)
                    self.by_name[t.name] = t
                added.append(t.name)
            return ToolResult(True, f"Loaded {match.id} tools: {', '.join(added)}.")

        return ModelTool(
            name="tools_load_category",
            description="Load all tools for a category (e.g. ui, gcal, gmail, notes).",
            parameters={
                "type": "object",
                "properties": {"category": {"type": "string", "description": "Category id from tools_list_categories."}},
                "required": ["category"],
            },
            group="tools",
            invoke=invoke,
            order=901,
        )

    def schemas(self) -> list[dict]:
        return [t.schema(self.desc_chars) for t in self.tools]

    async def call(self, run, name: str, args: dict) -> ToolResult:
        t = self.by_name.get(name)
        if not t:
            known = ", ".join(self.by_name) or "none"
            return ToolResult(False, f"There is no tool named {name}. Available tools: {known}.")
        return await t.invoke(run, args)
