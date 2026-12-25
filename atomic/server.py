"""HTTP server: wires the core, agent, apps and UI, and serves the browser front end."""
from __future__ import annotations

import asyncio
import json
import contextlib
import logging
import time
from pathlib import Path

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .agent.providers import ProviderError, make_provider
from .agent.skills import check as check_skills
from . import config
from .agent.core_tools import memory_group, skills_group, terminal_group, ui_group
from .agent.memory import Memory
from .agent.runs import Runs
from .agent.voice_guard import VoiceGuard, from_voice
from .agent.tools import Group, app_groups
from .apps import load_apps
from .core import builtin, code, contacts, schedule_tools, terminal
from .core import layout as L
from .core.core import Core, Handle
from .core.errors import Denied, ToolError
from .core.timers import Timers
from .core.ui import UI
from .core.view import rendered
from .db import DB
from .events import Bus
from .own_page import OwnPageOnly

WEB = Path(__file__).parent / "web"
_BOOT = str(int(time.time()))
log = logging.getLogger("atomic")


class _NoCacheStaticFiles(StaticFiles):
    def file_response(self, full_path, stat_result, scope, status_code: int = 200) -> Response:
        return FileResponse(full_path, status_code=status_code, stat_result=stat_result, headers={"Cache-Control": "no-store"})


class Server:
    def __init__(self, root: Path | None = None, apps: dict | None = None):
        self.root = root or config.home()
        self.settings = config.Settings(self.root)
        self.db = DB(self.root / "atomic.db")
        self.bus = Bus(self.db)
        self.bus.level = self.notification_level
        self.bus.sound = lambda: self.settings.get("notifications", "sound") or "default"
        self.core = Core(self.root, self.settings, self.db, self.bus)
        builtin.register(self.core.registry)
        schedule_tools.register(self.core.registry)
        contacts.register(self.core.registry)
        terminal.register(self.core.registry)
        code.register(self.core.registry)
        self.core.timers = Timers(self.core, self._on_timer)
        self.core.apps = load_apps() if apps is None else apps
        self.ui = UI(self.core)
        self.memory = Memory(self.db)
        self.runs = Runs(self)
        self.commands: set[str] = set()
        self.ptys: set = set()                 # open terminal shells, closed on shutdown
        self.stopping = asyncio.Event()        # set on shutdown so endless streams end
        self.extra_groups: list = []      # filled by MCP and connectors
        self.oauth_callbacks: list = []     # async (request) -> response | None, for sign-in redirects that land on "/"
        self.account_sections: list = []    # () -> dict, merged into GET /api/accounts
        self.closers: list = []             # async () to run at shutdown (open connections)
        self.claude_code = None
        self.address: tuple | None = None   # (host, port) being served, when started by `atomic`
        self.mcp = None
        self._extensions()

    def notification_level(self, app: str | None) -> str:
        """Atomic's own messages (no app) cannot be turned off; the pop-up switch still covers them."""
        chosen = self.settings.get("notifications") or {}
        level = (chosen.get("apps") or {}).get(app, "all") if app else "all"
        return "bell" if level == "all" and chosen.get("desktop") is False else level

    def _extensions(self) -> None:
        """Optional parts that register core tools, tool groups or routes. Each is a module with setup(srv)."""
        import importlib
        self.routes_extra: list = terminal.routes(self)
        for name in ("atomic.connectors", "atomic.mcp_client", "atomic.mcp_server", "atomic.jobs", "atomic.automations", "atomic.flows", "atomic.agents", "atomic.proactive", "atomic.agent.claude_code", "atomic.agent.voice"):
            try:
                mod = importlib.import_module(name)
            except ModuleNotFoundError as e:
                if e.name == name:
                    continue
                raise
            mod.setup(self)

    # tool groups for routing

    def groups(self, project: str | None, local: bool, surface: str | None = None) -> list[Group]:
        local_only_apps = set(self.settings.get("local_only_apps") or [])
        tools_off = self.settings.get("tools_off") or {}
        out = []
        for g in app_groups(self.core) + [terminal_group(self) if surface == "tui" else ui_group(self), memory_group(self), skills_group(self)] + [g for g in self.extra_groups_for(project)]:
            if not local and g.id in local_only_apps:
                continue
            off = set(tools_off.get(g.id) or [])
            g.tools = [t for t in g.tools if t.name.removeprefix(f"{g.id}_") not in off]
            if g.tools:
                out.append(g)
        return out

    def extra_groups_for(self, project):
        for source in self.extra_groups:
            yield from source(project)

    # timers

    async def _on_timer(self, row: dict, missed: bool) -> None:
        owner = row["owner"]
        if owner.startswith("app:"):
            app = self.core.apps.get(owner[4:])
            if app and app.on_timer:
                ctx = self.core.ctx(app, None, row["project"], origin="job")
                await app.on_timer(Handle(ctx), {**row["payload"], "_key": row["key"], "_missed": missed})
        elif owner == "job" and self.jobs_fire:
            await self.jobs_fire(row, missed)
        elif owner == "automation":
            await self.automations.on_timer(row, missed)
        elif owner == "agent":
            await self.agents.on_timer(row, missed)
        elif owner == "proactive":
            await self.proactive.on_timer(row, missed)

    jobs_fire = None

    async def startup(self) -> None:
        self.core.timers.start()
        self.agents.start()
        for app in self.core.apps.values():
            if app.on_start:
                try:
                    await app.on_start(Handle(self.core.ctx(app, origin="job")))
                except Exception as e:
                    log.warning("app %s failed to start: %s", app.id, e)
        if self.mcp:
            asyncio.ensure_future(self.mcp.start_all())

    async def shutdown(self) -> None:
        self.stopping.set()
        for pty in list(self.ptys):
            pty.close()
        if self.core.timers.task:
            self.core.timers.task.cancel()
        for run in [*self.runs.active.values(), *self.automations.active.values(), *self.agents.active.values(),
                    *(r for _, r in self.flows.live.values()), *([self.proactive.run] if self.proactive.run else [])]:
            run.cancelled.set()
        for task in [*self.automations.tasks, *self.agents.workers.values(), *self.flows.tasks.values(), *self.flows.later, *self.proactive.tasks]:
            task.cancel()
        for close in self.closers:
            await close()
        if self.mcp:
            try:
                await asyncio.wait_for(self.mcp.stop_all(), 3)
            except asyncio.TimeoutError:
                pass

    # state for the browser

    def state(self) -> dict:
        s = self.settings
        return {
            "home": str(self.root),
            "apps": [{"id": a.id, "name": a.name, "icon": a.icon, "category": a.category, "description": a.description, "panel": a.panel, "private": a.private,
                      "notifies": "notify" in a.uses or a.id == "automations",
                      "listing": next((t.name for t in a.tools if t.render and not t.required and t.name.startswith("list_")), None),
                      "settings": [vars(x) | {"choices": list(x.choices)} for x in a.settings],
                      "tools": [{"name": t.name, "description": t.description} for t in a.tools if t.model]} for a in self.core.apps.values()] + [
                {"id": "tools", "name": "Tool discovery", "icon": "", "description": "On-demand tool category discovery for the model.",
                 "panel": False, "private": False, "settings": [],
                 "tools": [{"name": "list_categories", "description": "List all available tool categories so you can load the ones it needs."},
                           {"name": "load_category", "description": "Fetch and enable all tools for a category (e.g. gcal, gmail, notes, reminders)."}]}
            ],
            "panels": self.ui.names(),
            "layout": self.ui.layout,
            "layout_rev": self.ui.layout_rev,
            "layouts": list(self.ui.saved().values()),
            "prefs": self.ui.prefs,
            "projects": self.core.projects.list(),
            "models": {"default": s.get("models", "default"), "saved": {k: {**v, "local": self.runs.is_local(k)} for k, v in s.get("models", "saved").items()}},
            "skills": [{"name": n, "description": v.get("description", "")} for n, v in sorted((s.get("skills") or {}).items())],
            "approvals": self.core.approvals.pending(),
            "notifications": self.bus.notifications(),
            "running": {cid: {"run": r.id, "waiting": r.waiting} for cid, r in self.runs.active.items() if r.status == "running"},
        }


def _json_error(status: int, msg: str) -> JSONResponse:
    return JSONResponse({"error": msg}, status)


def create_app(srv: Server | None = None) -> Starlette:
    srv = srv or Server()

    async def body(req: Request) -> dict:
        try:
            data = await req.json()
        except Exception:
            raise HTTPException(400, "The request body must be JSON.")
        if not isinstance(data, dict):
            raise HTTPException(400, "The request body must be a JSON object.")
        return data

    async def index(req):
        if req.query_params.get("state"):
            for cb in srv.oauth_callbacks:
                resp = await cb(req)
                if resp is not None:
                    return resp
        html = (WEB / "index.html").read_text("utf-8")
        html = html.replace("/static/css/app.css", f"/static/css/app.css?v={_BOOT}").replace("/static/js/main.js", f"/static/js/main.js?v={_BOOT}")
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    async def panel_js(req):
        app = srv.core.apps.get(req.path_params["app"])
        if not app or not app.panel:
            return _json_error(404, "No such panel.")
        return FileResponse(app.folder / "panel.js", media_type="text/javascript", headers={"Cache-Control": "no-store"})

    async def state(req):
        return JSONResponse(srv.state())

    async def events(req):
        q = srv.bus.subscribe(desktop=req.query_params.get("desktop") == "1")

        async def gen():
            try:
                yield "event: hello\ndata: {}\n\n"
                stop = asyncio.ensure_future(srv.stopping.wait())
                try:
                    while True:
                        get = asyncio.ensure_future(q.get())
                        done, _ = await asyncio.wait({get, stop}, timeout=20, return_when=asyncio.FIRST_COMPLETED)
                        if stop in done:
                            get.cancel()
                            return
                        if get in done:
                            yield f"data: {get.result()}\n\n"
                        else:
                            get.cancel()
                            yield ": ping\n\n"
                finally:
                    stop.cancel()
            finally:
                srv.bus.unsubscribe(q)

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    # conversations

    async def conversations(req):
        if req.method == "POST":
            data = await body(req)
            c = srv.db.create_conversation(data.get("title", ""), data.get("project"), data.get("model"),
                                           bool(data.get("auto_approve")))
            srv.bus.publish("conversations")
            return JSONResponse(c)
        return JSONResponse(srv.db.conversations())

    async def conversation(req):
        cid = req.path_params["cid"]
        c = srv.db.conversation(cid)
        if not c:
            return _json_error(404, "No such conversation.")
        if req.method == "DELETE":
            srv.runs.stop(cid)
            srv.db.delete_conversation(cid)
            srv.bus.publish("conversations")
            return JSONResponse({"ok": True})
        if req.method == "PATCH":
            data = await body(req)
            fields = {k: data[k] for k in ("title", "project", "model") if k in data}
            if "auto_approve" in data:
                fields["auto_approve"] = 1 if data["auto_approve"] else 0
            if "model" in fields and fields["model"] and not srv.settings.get("models", "saved", fields["model"]):
                return _json_error(400, "There is no saved model with that name.")
            if fields:
                srv.db.update_conversation(cid, **fields)
            srv.bus.publish("conversations")
            return JSONResponse(srv.db.conversation(cid))
        run = srv.runs.active.get(cid)
        model = srv.runs.model_id(c)
        return JSONResponse({**c, "messages": srv.db.messages(cid), "run": run.summary() if run else None,
                             "effective_model": model, "local": srv.runs.is_local(model),
                             "fallbacks": srv.runs.fallbacks(model, c.get("project"))})

    def client_of(req) -> str:
        return "tui" if req.headers.get("x-atomic-client") == "tui" else "gui"

    async def send(req):
        cid = req.path_params["cid"]
        c = srv.db.conversation(cid)
        if not c:
            return _json_error(404, "No such conversation.")
        data = await body(req)
        text = (data.get("text") or "").strip()
        if not text:
            return _json_error(400, "Type a message first.")
        if "project" in data and data["project"] != c["project"]:      # the project open now, not when the chat began
            c["project"] = data["project"] if srv.core.projects.get(data["project"]) else None
            srv.db.update_conversation(cid, project=c["project"])
        run = srv.runs.start(c, text, data.get("screen"), surface=client_of(req))
        return JSONResponse({"run": run.id})

    async def call(req):
        # A button in a view or a form in the chat: the owner runs one app tool directly.
        data = await body(req)
        name = str(data.get("tool") or "")
        args = data.get("args") if isinstance(data.get("args"), dict) else {}
        msg = data.get("form_message")
        return JSONResponse(await srv.runs.owner_call(req.path_params["cid"], name, args, int(msg) if msg else None, client_of(req)))

    async def stop(req):
        cid = req.path_params["cid"]
        stopped = srv.runs.stop(cid)
        for card in srv.core.approvals.pending(cid):
            srv.core.approvals.resolve(card["id"], False)
        return JSONResponse({"stopped": stopped})

    # approvals and undo

    async def approval(req):
        data = await body(req)
        cid = req.path_params["id"]
        card = srv.core.approvals.cards.get(cid)
        if card and data.get("always") and data.get("approved"):
            allow = list(srv.settings.get("always_allow") or [])
            if card["tool"] not in allow:
                srv.settings.set(allow + [card["tool"]], "always_allow")
        ok = srv.core.approvals.resolve(cid, bool(data.get("approved")))
        return JSONResponse({"ok": ok}) if ok else _json_error(409, "That card is no longer waiting.")

    async def undo(req):
        data = await body(req)
        label = await srv.core.undo.undo(data.get("id"), data.get("conversation"))
        last_reads.clear()   # what was undone may be in any app's saved results
        return JSONResponse({"undone": label}) if label else _json_error(409, "There is nothing to undo.")

    async def notifications(req):
        data = await body(req)
        if data.get("op") not in ("read", "clear"):
            return _json_error(400, "op is 'read' or 'clear'.")
        srv.bus.mark_notifications(clear=data["op"] == "clear")
        return JSONResponse({"ok": True})

    # layout and interface

    def offer_undo(uid, label):
        """Tell the page the owner can take this layout change back."""
        if uid:
            srv.bus.publish("layout_undo", id=uid, label=label)

    async def layout_put(req):
        data = await body(req)
        label = data.get("label") or "Changed the layout"
        offer_undo(srv.ui.set_layout(data["layout"], label, undoable=data.get("undoable", True)), label)
        return JSONResponse({"layout": srv.ui.layout, "layout_rev": srv.ui.layout_rev})

    async def layout_op(req):
        data = await body(req)
        op, a = data.get("op"), data.get("args") or {}
        names = srv.ui.names()
        lay = srv.ui.layout
        if op == "open":
            app = srv.ui.check_app(a["app"])
            lay, leaf = L.open_panel(lay, app, a.get("where", "right"), a.get("of"), a.get("size"), a.get("params"), names)
            label = f"Opened {names[app]}"
        elif op == "close":
            lay, label = L.close_panel(lay, a["panel"], names), "Closed a panel"
        elif op == "close_group":
            lay, label = L.close_group(lay, a["panel"], names), "Closed a panel"
        elif op == "move":
            lay, label = L.move_panel(lay, a["panel"], a["where"], a.get("of"), a.get("size"), names), "Moved a panel"
        elif op == "move_group":
            lay, label = L.move_group(lay, a["panel"], a["where"], a.get("of"), a.get("size"), names), "Moved a panel"
        elif op == "reorder_tab":
            lay, label = L.reorder_tab(lay, a["panel"], a["of"], bool(a.get("after"))), None
        elif op == "maximize":
            lay, label = L.maximize_panel(lay, a.get("panel"), names), "Maximised a panel"
        elif op == "focus":
            lay, label = L.focus_panel(lay, a["panel"], names, a.get("params"))[0], None
        elif op == "params":
            lay, label = L.set_params(lay, a["panel"], a.get("params") or {}), None
        elif op == "sizes":
            lay = _set_sizes(lay, a["path"], a["sizes"])
            label = None
        elif op == "tab":
            lay = _set_active_tab(lay, a["panel"])
            label = None
        elif op == "float_pos":
            lay, label = L.set_float_pos(lay, a["panel"], a["x"], a["y"], a.get("w"), a.get("h")), None
        else:
            return _json_error(400, f"Unknown layout operation {op!r}.")
        uid = srv.ui.set_layout(lay, label, undoable=label is not None)
        if op in ("close", "close_group", "move", "move_group"):
            offer_undo(uid, label)
        return JSONResponse({"layout": srv.ui.layout, "layout_rev": srv.ui.layout_rev})

    async def layouts(req):
        if req.method == "POST":
            data = await body(req)
            if data.get("rename"):
                srv.ui.rename_layout(data["rename"], data["name"])
                return JSONResponse({"ok": True})
            if data.get("open"):
                v = srv.ui.find_saved(data["open"])
                label = f"Opened the {v['name']} layout"
                offer_undo(srv.ui.set_layout(v["layout"], label), label)
                return JSONResponse(v)
            return JSONResponse(srv.ui.save_layout(data.get("name", "")))
        if req.method == "DELETE":
            data = await body(req)
            return JSONResponse(srv.ui.delete_layout(data.get("name", "")))
        return JSONResponse(list(srv.ui.saved().values()))

    async def prefs(req):
        if req.method == "GET":
            return JSONResponse(srv.ui.prefs)
        data = await body(req)
        cur = srv.ui.prefs
        if "theme" in data:
            cur["theme"].update(srv.ui.theme(data["theme"]))
        if "leader" in data:
            cur["leader"] = (data["leader"] or "").strip() or None
        if "prompts" in data:
            cur["prompts"] = srv.ui.clean_prompts(data["prompts"])
        if "app_accounts" in data:
            cur["app_accounts"] = {**cur.get("app_accounts", {}), **srv.ui.clean_app_accounts(data["app_accounts"])}
        for k in ("hidden", "keys", "leader_keys"):
            if k in data:
                cur[k] = data[k]
        srv.ui.set_prefs(cur, "Changed the interface")
        return JSONResponse(srv.ui.prefs)

    async def commands(req):
        data = await body(req)
        srv.commands = set(data.get("ids") or [])
        return JSONResponse({"ok": True})

    # apps (owner acting from a panel)

    # Slow reads (Tool.cache) answer at once from the last result; a newer one is fetched behind it and, if it differs,
    # announced as "app_fresh" so the panel redraws. Any other call to the same app drops that app's saved results.
    last_reads: dict[tuple, tuple[float, object]] = {}
    refreshing: set[tuple] = set()
    changes: dict[str, int] = {}     # app -> how often it changed; an answer asked for before a change is not kept

    def forget_reads(app_id: str) -> None:
        changes[app_id] = changes.get(app_id, 0) + 1
        for k in [k for k in last_reads if k[0] == app_id]:
            del last_reads[k]

    srv.core.app_changed = forget_reads

    async def refetch(key, app_id, tool, args, project):
        try:
            before = changes.get(app_id)
            value, _ = await srv.core.call_app_tool(app_id, tool, args, project=project, origin="owner")
            if changes.get(app_id) != before:
                return
            old = last_reads.get(key)
            last_reads[key] = (time.monotonic(), value)
            if old and old[1] != value:
                srv.bus.publish("app_fresh", app=app_id, tool=tool)
        except Exception:
            pass   # the panel already has an answer; the next call will show the problem
        finally:
            refreshing.discard(key)

    async def app_call(req):
        data = await body(req)
        app_id, tool = req.path_params["app"], req.path_params["tool"]
        args, project = data.get("args") or {}, data.get("project")
        app = srv.core.apps.get(app_id)
        spec = app.tool(tool) if app else None
        who = {"origin": "voice", "run": srv.voice.run} if from_voice(req.headers) else {"origin": "owner", "client": client_of(req)}
        if spec and spec.cache:
            key = (app_id, tool, project, json.dumps(args, sort_keys=True, default=str))
            hit = last_reads.get(key)
            if hit and time.monotonic() - hit[0] < 6 * 3600:
                if time.monotonic() - hit[0] > 15 and key not in refreshing:
                    refreshing.add(key)
                    asyncio.ensure_future(refetch(key, app_id, tool, args, project))
                return JSONResponse({"result": hit[1], "undo": None}, headers={"Cache-Control": "no-store"})
            before = changes.get(app_id)
            value, ctx = await srv.core.call_app_tool(app_id, tool, args, project=project, **who)
            if len(last_reads) > 300:
                last_reads.clear()
            if changes.get(app_id) == before:
                last_reads[key] = (time.monotonic(), value)
            return JSONResponse({"result": value, "undo": ctx.undo[-1] if ctx.undo else None}, headers={"Cache-Control": "no-store"})
        value, ctx = await srv.core.call_app_tool(app_id, tool, args, project=project, **who)
        forget_reads(app_id)
        return JSONResponse({"result": value, "undo": ctx.undo[-1] if ctx.undo else None}, headers={"Cache-Control": "no-store"})

    async def app_view(req):
        # A read tool's own rendering (core/view.py), for the terminal interface, which has no panel.js.
        data = await body(req)
        app_id, name = req.path_params["app"], req.path_params["tool"]
        app = srv.core.apps.get(app_id)
        tool = app.tool(name) if app else None
        if not tool or not tool.render:
            return _json_error(404, "No such view.")
        args = data.get("args") or {}
        value, _ = await srv.core.call_app_tool(app_id, name, args, project=data.get("project"), origin="owner")
        text, view = rendered(app, tool, value, args)
        return JSONResponse({"text": text, "view": view}, headers={"Cache-Control": "no-store"})

    # settings, secrets, memory, projects

    async def settings(req):
        if req.method == "PUT":
            data = await body(req)
            if "skills" in data:
                data["skills"] = check_skills(data["skills"])
            for k in ("skills", "models", "budgets", "search", "always_allow", "folders", "server", "apps", "local_only_apps", "tools_off", "mcp_servers", "google", "github", "notifications"):
                if k in data:
                    srv.settings.set(data[k], k)
            if "models" in data:   # the default always names a saved model, if there is one
                saved = srv.settings.get("models", "saved") or {}
                if srv.settings.get("models", "default") not in saved:
                    srv.settings.set(next(iter(saved), ""), "models", "default")
            srv.runs.providers.clear()
            srv.bus.publish("settings")
        from .agent.providers.base import PROFILES
        d = dict(srv.settings.data)
        d["secrets"] = {"names": srv.core.secrets.names(), "note": srv.core.secrets.note}
        d["profiles"] = PROFILES
        d["prefs"] = srv.ui.prefs
        return JSONResponse(d)

    async def secrets(req):
        data = await body(req)
        name = data.get("name", "")
        if not name:
            return _json_error(400, "A secret needs a name.")
        if req.method == "DELETE" or data.get("value") in (None, ""):
            srv.core.secrets.delete(name)
        else:
            srv.core.secrets.set(name, data["value"])
        srv.runs.providers.clear()
        return JSONResponse({"names": srv.core.secrets.names()})

    async def memory(req):
        if req.method == "POST":
            data = await body(req)
            srv.memory.add(data.get("text", ""), "owner", data.get("app"))
        return JSONResponse(srv.memory.all())

    async def memory_item(req):
        mid = int(req.path_params["mid"])
        if req.method == "DELETE":
            srv.memory.delete(mid)
        else:
            srv.memory.update(mid, (await body(req)).get("text", ""))
        return JSONResponse(srv.memory.all())

    async def projects(req):
        if req.method == "POST":
            return JSONResponse(srv.core.projects.add((await body(req)).get("path")))
        return JSONResponse(srv.core.projects.list())

    async def project(req):
        srv.core.projects.remove(req.path_params["pid"])
        return JSONResponse({"ok": True})

    async def browse(req):
        return JSONResponse(srv.core.projects.browse(req.query_params.get("path")))

    async def accounts(req):
        out = {}
        for section in srv.account_sections:
            out.update(section())
        return JSONResponse(out)

    async def model_health(req):
        async def check(mid, cfg):
            try:
                return await srv.runs.provider(mid).health()
            except Exception as e:
                return {"ok": False, "error": str(e)}

        # All at once: the chat's model list waits for this, and one dead server can take seconds.
        saved = srv.settings.get("models", "saved") or {}
        return JSONResponse(dict(zip(saved, await asyncio.gather(*(check(m, c) for m, c in saved.items())))))

    async def model_discover(req):
        """The models a provider offers, before anything is saved."""
        data = await body(req)
        cfg = {"provider": str(data.get("provider", "")), "model": ""}
        if data.get("endpoint"):
            cfg["endpoint"] = str(data["endpoint"]).strip()
        key = str(data.get("key") or "").strip()
        old = srv.settings.get("models", "saved", str(data.get("id") or "")) or {}
        # A stored key only ever goes back to the server it was saved for.
        if not key and (old.get("provider"), old.get("endpoint")) == (cfg["provider"], cfg.get("endpoint")):
            key = srv.core.secrets.get(f"model:{data['id']}") or ""
        try:
            return JSONResponse({"models": await make_provider(cfg, secret=key or None).list_models()})
        except ProviderError as e:
            return JSONResponse({"models": [], "error": str(e)})

    async def on_error(req, exc):
        if isinstance(exc, HTTPException):
            return _json_error(exc.status_code, exc.detail)
        if isinstance(exc, Denied):
            return _json_error(403, str(exc))
        if isinstance(exc, ToolError):
            return _json_error(400, str(exc))
        if isinstance(exc, (KeyError, TypeError, ValueError)):
            return _json_error(400, f"Bad request: {exc}")
        log.exception("unhandled error")
        return _json_error(500, "Something went wrong on the server. The details are in its log.")

    routes = [
        Route("/", index),
        Route("/apps/{app}/panel.js", panel_js),
        Route("/api/state", state),
        Route("/api/events", events),
        Route("/api/conversations", conversations, methods=["GET", "POST"]),
        Route("/api/conversations/{cid}", conversation, methods=["GET", "PATCH", "DELETE"]),
        Route("/api/conversations/{cid}/send", send, methods=["POST"]),
        Route("/api/conversations/{cid}/stop", stop, methods=["POST"]),
        Route("/api/conversations/{cid}/call", call, methods=["POST"]),
        Route("/api/approvals/{id}", approval, methods=["POST"]),
        Route("/api/undo", undo, methods=["POST"]),
        Route("/api/notifications", notifications, methods=["POST"]),
        Route("/api/layout", layout_put, methods=["PUT"]),
        Route("/api/layout/op", layout_op, methods=["POST"]),
        Route("/api/layouts", layouts, methods=["GET", "POST", "DELETE"]),
        Route("/api/prefs", prefs, methods=["GET", "PUT"]),
        Route("/api/ui/commands", commands, methods=["POST"]),
        Route("/api/apps/{app}/call/{tool}", app_call, methods=["POST"]),
        Route("/api/apps/{app}/view/{tool}", app_view, methods=["POST"]),
        Route("/api/settings", settings, methods=["GET", "PUT"]),
        Route("/api/secrets", secrets, methods=["POST", "DELETE"]),
        Route("/api/memory", memory, methods=["GET", "POST"]),
        Route("/api/memory/{mid:int}", memory_item, methods=["PUT", "DELETE"]),
        Route("/api/projects", projects, methods=["GET", "POST"]),
        Route("/api/projects/{pid}", project, methods=["DELETE"]),
        Route("/api/browse", browse),
        Route("/api/models/health", model_health),
        Route("/api/models/discover", model_discover, methods=["POST"]),
        Route("/api/accounts", accounts),
        *srv.routes_extra,
        Mount("/static", _NoCacheStaticFiles(directory=WEB)),
    ]
    @contextlib.asynccontextmanager
    async def lifespan(app):
        await srv.startup()
        yield
        await srv.shutdown()

    app = Starlette(routes=routes, middleware=[Middleware(OwnPageOnly, srv=srv), Middleware(VoiceGuard, srv=srv)], exception_handlers={Exception: on_error, HTTPException: on_error, ToolError: on_error,
                                                      KeyError: on_error, TypeError: on_error, ValueError: on_error}, lifespan=lifespan)
    app.state.srv = srv
    return app


def _walk_path(lay: dict, path: list[int]) -> dict:
    node = lay["root"]
    for i in path:
        node = node["children"][i]
    return node


def _set_sizes(lay: dict, path: list[int], sizes: list[float]) -> dict:
    import copy
    lay = copy.deepcopy(lay)
    node = _walk_path(lay, path)
    if node["type"] != "split" or len(sizes) != len(node["children"]):
        raise ToolError("Those sizes do not match the split.")
    tot = sum(sizes) or 1
    node["sizes"] = [max(0.05, s / tot) for s in sizes]
    return lay


def _set_active_tab(lay: dict, pid: str) -> dict:
    import copy
    lay = copy.deepcopy(lay)

    def walk(n):
        if n["type"] == "tabs":
            for i, c in enumerate(n["children"]):
                if c["id"] == pid:
                    n["active"] = i
                    if lay.get("maximized") and any(x["id"] == lay["maximized"] for x in n["children"]):
                        lay["maximized"] = pid
        if n["type"] != "panel":
            for c in n["children"]:
                walk(c)

    walk(lay["root"])
    return lay
