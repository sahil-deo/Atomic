"""Starts runs: picks the model, routes tools, assembles the prompt, runs the loop and keeps the result.

Several conversations can run at once; each run lives in a background task and its events can be replayed.
"""
from __future__ import annotations

import asyncio

from ..core.core import clip
from ..core.errors import ToolError
from ..core.view import rendered
from ..db import new_id
from . import prompt as P
from . import skills
from .loop import run_agent
from .providers import ProviderError, make_provider, profile_for
from .providers.fallback import FallbackProvider
from .router import last_app, named, rank_for_dropping, route
from .run import Run
from .tools import ToolSet


# Reading, changing and checking several files takes more steps than other requests. Small local models keep the
# usual limits, since more steps do not help them.
CODING = {"model_calls": 40, "tool_calls": 80, "wall_seconds": 1800}


class Runs:
    def __init__(self, srv):
        self.srv = srv
        self.active: dict[str, Run] = {}
        self.providers: dict[str, object] = {}

    # models

    def model_id(self, conversation: dict) -> str:
        return conversation.get("model") or self.srv.settings.get("models", "default") or ""

    def model_cfg(self, mid: str) -> dict:
        if not mid:
            raise ProviderError("No model is set up yet. Add one in Settings → Models.")
        cfg = self.srv.settings.get("models", "saved", mid)
        if not cfg:
            raise ProviderError(f"There is no saved model called {mid}. Choose one in settings.")
        return {**cfg, "id": mid}

    def provider(self, mid: str):
        cfg = self.model_cfg(mid)
        key = f"{mid}:{hash(repr(sorted(cfg.items())))}"
        if key not in self.providers:
            secret = self.srv.core.secrets.get(f"model:{mid}") if cfg.get("provider") != "ollama" else None
            self.providers[key] = make_provider(cfg, secret=secret)
        return self.providers[key]

    def is_local(self, mid: str) -> bool:
        cfg = self.srv.settings.get("models", "saved", mid) or {}
        if cfg.get("provider") == "ollama":
            return True
        ep = str(cfg.get("endpoint", ""))
        return cfg.get("provider") == "openai" and any(h in ep for h in ("localhost", "127.0.0.1", "[::1]"))

    def fallbacks(self, mid: str, project: str | None = None) -> list[str]:
        """The owner's fallback models that may stand in for this one, in order."""
        saved = self.srv.settings.get("models", "saved") or {}
        # Data meant to stay on this computer must not leave it because a model was down.
        stay_local = self.is_local(mid) and bool(self.srv.settings.get("local_only_apps"))
        return [m for m in self.srv.settings.get("models", "fallbacks", default=[]) or []
                if m != mid and m in saved and saved[m].get("provider") != "claude-code" and (not stay_local or self.is_local(m))]

    def provider_with_fallbacks(self, mid: str, project: str | None = None, on_switch=None):
        others = self.fallbacks(mid, project)
        if not others:
            return self.provider(mid)
        return FallbackProvider([(m, lambda m=m: self.provider(m)) for m in (mid, *others)], on_switch)

    # runs

    def start(self, conversation: dict, text: str, screen: dict | None = None, origin: str = "agent", surface: str | None = None) -> Run:
        cid = conversation["id"]
        if cid in self.active and self.active[cid].status == "running":
            raise ToolError("This conversation is still working. Stop it or wait.")
        core = self.srv.core
        now = core.now()
        on_screen = (screen or {}).get("describe", "")
        asked, skill = skills.expand(text, self.srv.settings.get("skills") or {})
        model_text = P.user_prefix(now, on_screen) + asked
        core.db.add_message(cid, "user", text, {"model": model_text})
        if not conversation.get("title"):
            core.db.update_conversation(cid, title=text.strip().splitlines()[0][:60])
        run = Run(cid, self.srv.bus, dict(self.srv.settings.get("budgets")), conversation.get("project"))
        run.origin = origin
        run.surface = surface
        run.apps_shown = (screen or {}).get("opens") or []      # what the terminal interface can show
        if "code" in (screen or {}).get("apps", []) and not self.is_local(self.model_id(conversation)):
            for k, least in CODING.items():
                run.budgets[k] = max(run.budgets.get(k) or 0, least)
        run.skill = skill
        run.focus_panel = (screen or {}).get("focus_id") or (screen or {}).get("focus")
        self.active[cid] = run
        self.srv.bus.publish("run_started", conversation=cid, run=run.id)
        run.task = asyncio.ensure_future(self._go(run, conversation, asked, model_text, screen or {}))
        return run

    def stop(self, cid: str) -> bool:
        run = self.active.get(cid)
        if not run or run.status != "running":
            return False
        run.cancelled.set()
        return True

    async def _go(self, run: Run, conversation: dict, text: str, model_text: str, screen: dict) -> None:
        core, srv = self.srv.core, self.srv
        cid = conversation["id"]
        answer, notice, turn = "", None, None
        try:
            mid = self.model_id(conversation)
            cfg = self.model_cfg(mid)
            run.emit("model", id=mid, local=self.is_local(mid))
            if cfg.get("provider") == "claude-code":
                turn = await self._claude_code(run, conversation, text, model_text, cfg)
            else:
                turn = await self._local_loop(run, conversation, text, model_text, screen, mid, cfg)
            answer, notice = turn.answer, turn.notice
        except ProviderError as e:
            notice = str(e)
            run.emit("notice", text=notice)
        except Exception as e:   # never leave a run hanging
            notice = f"Something went wrong: {type(e).__name__}: {e}"[:300]
            run.emit("notice", text=notice)
        view, form = (turn.view, turn.form) if turn else (None, None)
        data = {k: v for k, v in {"notice": notice, "untrusted": run.untrusted, "view": view, "form": form}.items() if v}
        mid = core.db.add_message(cid, "assistant", answer, data or None)
        run.status = "done"
        run.emit("done", answer=answer, notice=notice, view=view, form=form, message=mid)
        self.srv.bus.publish("run_done", conversation=cid, run=run.id)

    async def _local_loop(self, run, conversation, text, model_text, screen, mid, cfg):
        core, srv = self.srv.core, self.srv
        cid = conversation["id"]
        def switched(failed, using, why):
            run.emit("model", id=using, local=self.is_local(using))
            run.emit("notice", text=f"{failed} could not answer ({why.rstrip('.')}). Using {using} instead.")

        provider = self.provider_with_fallbacks(mid, run.project, switched)
        profile = profile_for(cfg)
        local = self.is_local(mid)
        groups = srv.groups(run.project, local, run.surface)
        rows = core.db.messages(cid)[:-1]   # history before this message
        on_screen = [a for a in screen.get("apps", []) if a != "chat"]
        recent = last_app(rows)
        tools = route(text, groups, on_screen=on_screen, used=[recent] if recent else [], max_tools=profile["max_tools"])
        proj_text = core.projects.about(run.project)
        system = P.system_prompt(proj_text, srv.memory.block(), P.TERMINAL if run.surface == "tui" else "")
        hist = P.history_messages(rows, profile["context"] * 3 // 2)
        drop = rank_for_dropping(tools, text, groups)
        hist, tools = P.fit(system, hist, model_text, tools, lambda t: t.schema(profile["desc_chars"]), profile, drop)
        meta_off = set((srv.settings.get("tools_off") or {}).get("tools") or [])
        if not local and "tools" in (srv.settings.get("local_only_apps") or []):
            meta_off.update(("list_categories", "load_category"))
        toolset = ToolSet(tools, profile["desc_chars"], groups=groups, tools_off=meta_off)
        run.emit("tools", names=[t.name for t in toolset.tools])
        messages = [{"role": "system", "content": system}, *hist, {"role": "user", "content": model_text}]
        turn = await run_agent(run, provider, messages, toolset if toolset.tools else None, text, db=core.db)
        return self._keep(cid, turn, toolset)

    async def _claude_code(self, run, conversation, text, model_text, cfg):
        """Claude Code runs its own loop and has the room for every tool, so nothing is routed."""
        core, srv = self.srv.core, self.srv
        cid = conversation["id"]
        groups = [g for g in srv.groups(run.project, False, run.surface) if not g.named_only or named(g, text)]
        profile = profile_for(cfg)
        toolset = ToolSet([t for g in groups for t in g.tools], profile["desc_chars"])
        run.emit("tools", names=[t.name for t in toolset.tools])
        system = P.system_prompt(core.projects.about(run.project), srv.memory.block(), P.TERMINAL if run.surface == "tui" else "", discovery=False)
        hist = P.history_messages(core.db.messages(cid)[:-1], profile["context"] * 3 // 2)
        messages = [{"role": "system", "content": system}, *hist, {"role": "user", "content": model_text}]
        turn = await srv.claude_code.ask(run, cfg, messages, toolset, db=core.db)
        return self._keep(cid, turn, toolset)

    def _keep(self, cid, turn, toolset):
        """Save the turn's tool calls and results as history."""
        core = self.srv.core
        group_of = {t.name: t.group for t in toolset.tools}
        for m in turn.messages:
            if m["role"] == "assistant":
                core.db.add_message(cid, "assistant", m.get("content", ""), {"tool_calls": m["tool_calls"]})
            else:
                core.db.add_message(cid, "tool", m["content"], {"tool_call_id": m["tool_call_id"], "name": m["name"],
                                                                "group": group_of.get(m["name"]), "ok": m.get("ok", True),
                                                                **({"view": m["view"]} if m.get("view") else {})})
        return turn

    async def owner_call(self, cid: str, name: str, args: dict, form_message: int | None = None, client: str | None = None) -> dict:
        """The owner pressed a button in a view or sent a form in the chat: run that app tool as the owner, as a panel
        does (no model call, no approval card), and keep it in the conversation so the model knows it happened."""
        core = self.srv.core
        conv = core.db.conversation(cid)
        if not conv:
            raise ToolError("No such conversation.")
        if cid in self.active and self.active[cid].status == "running":
            raise ToolError("Wait for the current answer to finish.")
        app_id, _, tool_name = name.partition("_")
        app = core.apps.get(app_id)
        tool = app.tool(tool_name) if app else None
        if not tool:
            raise ToolError(f"There is no tool named {name}.")
        value, ctx = await core.call_app_tool(app_id, tool_name, args or {}, project=conv.get("project"), origin="owner", client=client)
        if ctx.changed:
            core.bus.publish("app_changed", app=app_id, origin="chat")
        text, view = rendered(app, tool, value, args or {})
        content = clip(value)
        call_id = "owner_" + new_id()
        core.db.add_message(cid, "assistant", "", {"tool_calls": [{"id": call_id, "name": name, "arguments": args or {}}], "by": "owner"})
        core.db.add_message(cid, "tool", content, {"tool_call_id": call_id, "name": name, "group": app_id, "ok": True})
        mid = core.db.add_message(cid, "assistant", text, {"view": view} if view else None) if text else None
        if form_message:
            core.db.patch_message_data(cid, form_message, {"form_done": True})
        return {"id": call_id, "name": name, "args": args or {}, "content": content[:2000], "text": text, "view": view,
                "message": mid, "undo": ctx.undo[-1] if ctx.undo else None}
