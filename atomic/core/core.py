"""The core: runs every effect, enforces grants, project limits, approvals and the untrusted-content rule."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema

from ..config import Settings
from ..db import DB
from ..events import Bus
from .app import App
from .approvals import Approvals
from .errors import Denied, ToolError
from .registry import CoreTool, Registry
from .undo import Undo


# Core tools that publish their own event when something changes (app_data, files_changed, timers, agents...).
# A change by any other tool, such as a connector's, is announced as "app_changed" for the app that made it.
ANNOUNCED = ("db.", "fs.", "ui.", "cache.", "schedule.", "notify", "contacts.", "suggest.", "agent.", "automation.")


@dataclass
class CallCtx:
    """Who is calling a core tool, on whose behalf, and under which limits."""
    core: "Core"
    app: App | None
    run: Any = None                  # agent.run.Run, or None when the owner acts from a panel
    project: str | None = None
    origin: str = "agent"            # agent | owner | job | voice (live voice working a panel: the agent's rules, the panel's tools)
    model_tool: str | None = None    # the model-facing tool this call is part of
    client: str | None = None        # the interface the owner acts from without a run: "gui" or "tui"
    effects: list[str] = field(default_factory=list)
    changed: bool = False            # it changed something whose core tool does not announce it
    undo: list[str] = field(default_factory=list)

    @property
    def conversation(self) -> str | None:
        return self.run.conversation if self.run else None

    @property
    def surface(self) -> str | None:
        """The interface this came from, so what it opens is shown there and not in the other one."""
        return getattr(self.run, "surface", None) or self.client

    _pending: list = field(default_factory=list)

    def add_undo(self, label: str, fn) -> None:
        """Collect an undo step. A tool call's steps become one Undo; scheduled work keeps none."""
        if self.origin != "job":
            self._pending.append((label, fn))

    def commit_undo(self) -> str | None:
        if not self._pending:
            return None
        steps, self._pending = self._pending, []

        async def undo_all():
            for _, fn in reversed(steps):
                await fn()

        uid = self.core.undo.add(steps[0][0], undo_all, self.conversation)
        self.undo.append(uid)
        return uid

    def folders(self) -> list[Path]:
        return self.core.projects.folders(self.project)


class Handle:
    """What an app gets: calls to the core tools it declared, and its own settings. Nothing else."""

    def __init__(self, ctx: CallCtx):
        self._ctx = ctx

    @property
    def app_id(self) -> str:
        return self._ctx.app.id

    @property
    def project(self) -> str | None:
        return self._ctx.project

    @property
    def conversation(self) -> str | None:
        return self._ctx.conversation

    async def call(self, tool: str, /, **args) -> Any:
        return await self._ctx.core.call(self._ctx, tool, args)

    def setting(self, key: str, default=None):
        return self._ctx.core.app_setting(self._ctx.app, key, default)

    def now(self):
        return self._ctx.core.now()


def _allowed(uses: dict[str, dict], name: str) -> dict | None:
    if name in uses:
        return uses[name] or {}
    for k, v in uses.items():
        if k.endswith(".*") and name.startswith(k[:-1]):
            return v or {}
    return None


def check_limits(limits: dict, args: dict, where: str) -> None:
    for arg, allowed in limits.items():
        if arg not in args or allowed in (None, "*"):
            continue
        vals = args[arg] if isinstance(args[arg], list) else [args[arg]]
        for v in vals:
            if not any(str(v).startswith(str(a)) for a in allowed):
                raise Denied(f"{where} does not allow {arg}={v!r}.")


class Core:
    def __init__(self, root: Path, settings: Settings, db: DB, bus: Bus):
        from .projects import Projects
        from .secrets import Secrets
        self.root = root
        self.settings = settings
        self.db = db
        self.bus = bus
        self.registry = Registry()
        self.approvals = Approvals(bus)
        self.approvals.auto = self.auto_approves
        self.undo = Undo(bus)
        self.secrets = Secrets(root)
        self.projects = Projects(self)
        self.apps: dict[str, App] = {}
        self.app_changed = lambda app_id: None   # the server sets this: drop what it kept of the app's slow reads
        self.clock = None   # tests replace with a fixed datetime factory

    def now(self):
        from datetime import datetime
        return self.clock() if self.clock else datetime.now().astimezone()

    def ctx(self, app: App | None, run=None, project: str | None = None, origin: str = "agent", model_tool: str | None = None,
            client: str | None = None) -> CallCtx:
        if run is not None and project is None:
            project = run.project
        if app is None or "project.open" not in app.uses:
            project = None      # the open project is Code's alone; other apps start in the shared folders
        return CallCtx(self, app, run, project, origin, model_tool, client)

    def app_setting(self, app: App, key: str, default=None):
        spec = next((s for s in app.settings if s.key == key), None)
        if spec and spec.kind == "secret":
            raise ToolError("Secret settings are used by the core, never given to apps.")
        val = self.settings.get("apps", app.id, key)
        if val is None:
            return spec.default if spec and default is None else default
        return val

    # approvals policy

    def always_allowed(self, *names: str | None) -> bool:
        allow = set(self.settings.get("always_allow") or [])
        return any(n and n in allow for n in names)

    def auto_approves(self, run) -> bool:
        """The owner turned on auto-approve for this chat: its actions run without a card, after untrusted content too."""
        if run is None or not run.conversation:
            return False
        c = self.db.conversation(run.conversation)
        return bool(c and c.get("auto_approve"))

    def needs_card(self, ctx: CallCtx, tool: CoreTool, effect: str | None = None) -> bool:
        if (effect or tool.effect) == "read":
            return False
        if ctx.origin == "owner":
            return False           # the owner clicked it in a panel
        if ctx.run is not None and ctx.run.granted:
            return False           # the owner approved this exact automation step beforehand
        if ctx.run is not None and ctx.run.untrusted:
            return True            # after untrusted content, nothing changes without a card
        if self.always_allowed(tool.name, ctx.model_tool):
            return False
        if tool.effect == "write" and tool.reversible:
            return False           # runs now, with Undo
        return True

    async def call(self, ctx: CallCtx, name: str, args: dict) -> Any:
        tool = self.registry.get(name)
        if not tool:
            raise ToolError(f"There is no core tool named {name}.")
        if ctx.app is not None:
            limits = _allowed(ctx.app.uses, name)
            if limits is None:
                raise Denied(f"The {ctx.app.name} app has not declared {name}, so it cannot use it.")
            check_limits(limits, args, f"The {ctx.app.name} app's grant")
        if ctx.run is not None:
            ctx.run.check()
        effect = tool.effect
        cls = tool.classify(args, ctx) if tool.classify else None
        if cls:
            if cls["class"] == "refuse":
                raise Denied(cls["reason"])
            if cls["class"] == "read":
                effect = "read"
        if ctx.run is not None and getattr(ctx.run, "read_only", False) and effect != "read":
            raise Denied("This runs in the background and may only read. Suggest it to the owner instead.")
        if self.needs_card(ctx, tool, effect):
            detail = await tool.detail(args) if tool.detail else {}
            if cls and cls.get("warnings"):
                detail = {**detail, "warnings": cls["warnings"]}
            await self.approvals.ask(ctx.run, tool=ctx.model_tool or name, app=ctx.app.id if ctx.app else None,
                                     text=tool.text(args), effect=effect, detail=detail)
        value = await tool.handler(ctx, **args)
        ctx.effects.append(effect)
        if effect != "read" and not name.startswith(ANNOUNCED):
            ctx.changed = True
        if tool.untrusted and ctx.run is not None and ctx.origin != "voice":   # a panel shows it; the model has not read it
            ctx.run.mark_untrusted(name, tool.text(args))
        return value

    # app tools

    def validate(self, schema: dict, args: dict) -> None:
        try:
            jsonschema.validate(args, schema)
        except jsonschema.ValidationError as e:
            path = ".".join(str(p) for p in e.path) or "arguments"
            raise ToolError(f"Bad {path}: {e.message}"[:300])

    async def call_app_tool(self, app_id: str, tool_name: str, args: dict, *, run=None, project: str | None = None,
                            origin: str = "agent", client: str | None = None) -> tuple[Any, CallCtx]:
        app = self.apps.get(app_id)
        if not app:
            raise ToolError(f"There is no app named {app_id}.")
        tool = app.tool(tool_name)
        if not tool:
            raise ToolError(f"The {app.name} app has no tool named {tool_name}.")
        ctx = self.ctx(app, run, project, origin, f"{app_id}_{tool_name}", client)
        if origin not in ("owner", "voice") and not tool.model:
            raise ToolError(f"{tool_name} can only be used from the {app.name} panel.")
        args = {k: v for k, v in (args or {}).items() if v is not None}
        self.validate(tool.schema(), args)
        try:
            value = await tool.handler(Handle(ctx), **args)
        finally:
            ctx.commit_undo()
            if ctx.changed:
                self.app_changed(app_id)
                self.bus.publish("app_changed", app=app_id, origin=origin)
        return value, ctx


def clip(value: Any, limit: int = 4000) -> str:
    """The model's view of a result: compact JSON or text, clipped."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(text) > limit:
        text = text[:limit] + f"... [clipped, {len(text) - limit} more characters]"
    return text
