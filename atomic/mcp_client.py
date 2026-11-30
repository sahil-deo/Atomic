"""MCP servers the owner adds: stdio commands or Streamable HTTP URLs, added, removed, restarted and turned off at runtime.

Their tools join routing like an app's (by the server's name, description and keywords). A tool the server marks
read-only (readOnlyHint) runs at once; every other tool asks unless the owner set it to always allow. Results count as
untrusted content. Servers come from settings (mcp_servers) and from an optional mcp.json in the data folder
({"mcpServers": {"name": {"command", "args", "env"} | {"url", "headers"}}}).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shlex

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .agent.loop import ToolResult
from .agent.tools import Group, ModelTool
from .core.errors import Denied, ToolError

log = logging.getLogger("atomic.mcp")


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "", name.lower())[:20]
    return s or "server"


def _secret_pairs(text: str) -> dict[str, str]:
    out = {}
    for line in (text or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            if k.strip():
                out[k.strip()] = v.strip()
    return out


class Server:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.state = "off" if not cfg.get("enabled", True) else "starting"
        self.error = ""
        self.tools: list = []
        self.client = None
        self.task: asyncio.Task | None = None
        self.stop = asyncio.Event()
        self.ready = asyncio.Event()

    @property
    def id(self) -> str:
        return self.cfg["id"]


class MCP:
    def __init__(self, srv):
        self.srv = srv
        self.servers: dict[str, Server] = {}

    # config

    def configs(self) -> list[dict]:
        out = [dict(c) for c in (self.srv.settings.get("mcp_servers") or [])]
        f = self.srv.root / "mcp.json"
        if f.is_file():
            try:
                data = json.loads(f.read_text("utf-8")).get("mcpServers", {})
                have = {c["id"] for c in out}
                for name, c in data.items():
                    sid = _slug(name)
                    if sid in have:
                        continue
                    out.append({"id": sid, "name": name, "description": c.get("description", ""), "keywords": c.get("keywords", []),
                                "transport": "http" if c.get("url") else "stdio", "command": c.get("command", ""), "args": c.get("args", []),
                                "url": c.get("url", ""), "env": c.get("env", {}), "headers": c.get("headers", {}), "source": "mcp.json"})
            except (OSError, json.JSONDecodeError) as e:
                log.warning("mcp.json could not be read: %s", e)
        return out

    def _save(self, cfgs: list[dict]) -> None:
        self.srv.settings.set([c for c in cfgs if c.get("source") != "mcp.json"], "mcp_servers")

    def _update(self, sid: str, **fields) -> dict:
        cfgs = self.configs()
        c = next((c for c in cfgs if c["id"] == sid), None)
        if not c:
            raise ToolError(f"There is no MCP server {sid}.")
        if c.get("source") == "mcp.json":
            # Changing a server from mcp.json copies it into settings, which then take precedence.
            c.pop("source")
        c.update(fields)
        self._save(cfgs)
        return c

    # lifecycle

    async def start_all(self) -> None:
        for c in self.configs():
            await self.start(c)

    async def stop_all(self) -> None:
        for sid in list(self.servers):
            await self.stop(sid)

    async def start(self, cfg: dict) -> Server:
        await self.stop(cfg["id"])
        s = Server(cfg)
        self.servers[s.id] = s
        if cfg.get("enabled", True):
            s.task = asyncio.ensure_future(self._hold(s))
        self.srv.bus.publish("mcp")
        return s

    async def stop(self, sid: str) -> None:
        s = self.servers.pop(sid, None)
        if s and s.task:
            s.stop.set()
            try:
                await asyncio.wait_for(s.task, 5)
            except (asyncio.TimeoutError, Exception):
                s.task.cancel()

    def _transport(self, s: Server):
        from mcp.client.stdio import StdioServerParameters
        c = s.cfg
        secrets = _secret_pairs(self.srv.core.secrets.get(f"mcp:{s.id}") or "")
        if c.get("transport") == "http":
            import httpx2
            from mcp.client.streamable_http import streamable_http_client
            headers = {**(c.get("headers") or {}), **secrets}
            return streamable_http_client(c["url"], http_client=httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30, read=300)))
        if not c.get("command"):
            raise ToolError("A stdio server needs a command.")
        return StdioServerParameters(command=c["command"], args=list(c.get("args") or []), env={**(c.get("env") or {}), **secrets} or None)

    async def _hold(self, s: Server) -> None:
        """Keep one session open until stopped. The SDK's context managers must be entered and left in one task."""
        from mcp import Client
        try:
            target = self._transport(s)
            async with Client(target, read_timeout_seconds=120) as client:
                s.client = client
                listing = await client.list_tools()
                tools = list(listing.tools)
                while listing.next_cursor:
                    listing = await client.list_tools(cursor=listing.next_cursor)
                    tools += listing.tools
                s.tools = tools
                s.state, s.error = "running", ""
                s.ready.set()
                self.srv.bus.publish("mcp")
                await s.stop.wait()
        except BaseException as e:  # noqa: BLE001 - the SDK raises exception groups; any failure is shown in settings
            if isinstance(e, asyncio.CancelledError):
                raise
            msg = _first_error(e)
            log.warning("MCP server %s failed: %s", s.id, msg)
            s.state, s.error = "failed", msg[:300]
            s.ready.set()
            self.srv.bus.publish("mcp")
        finally:
            s.client = None
            if s.state == "running":
                s.state = "off"

    # tools for the agent

    def read_only(self, tool) -> bool:
        return bool(tool.annotations and tool.annotations.read_only_hint)

    def groups(self, project: str | None) -> list[Group]:
        out = []
        for s in self.servers.values():
            if s.state != "running" or not self.srv.core.projects.mcp_on(project, s.cfg):
                continue
            off = set(s.cfg.get("tools_off") or [])
            g = Group(s.id, s.cfg.get("name") or s.id, s.cfg.get("description") or "", tuple(s.cfg.get("keywords") or ()))
            for i, t in enumerate(s.tools):
                if t.name in off:
                    continue
                name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{s.id}_{t.name}")[:64]
                desc = (t.description or t.title or t.name).strip().split("\n")[0]
                schema = t.input_schema or {"type": "object", "properties": {}}
                g.tools.append(ModelTool(name, desc, {"properties": schema.get("properties", {}), "required": schema.get("required", [])},
                                         s.id, self._invoker(s.id, t.name), i))
            out.append(g)
        return out

    def _invoker(self, sid: str, tool_name: str):
        async def invoke(run, args: dict) -> ToolResult:
            try:
                return await self.call(run, sid, tool_name, args)
            except ToolError as e:
                return ToolResult(False, str(e))
        return invoke

    async def call(self, run, sid: str, tool_name: str, args: dict) -> ToolResult:
        core = self.srv.core
        s = self.servers.get(sid)
        if not s or s.state != "running" or not s.client:
            raise ToolError(f"The MCP server {sid} is not running.")
        project = run.project if run else None
        if not core.projects.mcp_on(project, s.cfg):
            raise Denied(f"The MCP server {s.cfg.get('name', sid)} is not available in this project.")
        full = re.sub(r"[^A-Za-z0-9_-]", "_", f"{sid}_{tool_name}")[:64]
        core.projects.check_tool(project, full)
        if tool_name in (s.cfg.get("tools_off") or []):
            raise Denied(f"{full} is turned off.")
        tool = next((t for t in s.tools if t.name == tool_name), None)
        read_only = bool(tool and self.read_only(tool))
        untrusted = bool(run and run.untrusted)
        if not read_only and (untrusted or not core.always_allowed(full)):
            await core.approvals.ask(run, tool=full, app=None, text=f"Use {tool_name} on {s.cfg.get('name', sid)}", effect="write",
                                     detail={"fields": {k: json.dumps(v)[:400] if not isinstance(v, str) else v[:400] for k, v in args.items()}})
        try:
            res = await s.client.call_tool(tool_name, args)
        except Exception as e:
            raise ToolError(f"{s.cfg.get('name', sid)} failed: {_first_error(e)}"[:300])
        if run:
            run.mark_untrusted(f"mcp:{sid}", f"results from {s.cfg.get('name', sid)}")
        parts = []
        for c in res.content or []:
            if getattr(c, "type", "") == "text":
                parts.append(c.text)
            elif getattr(c, "type", "") == "resource" and getattr(c.resource, "text", None):
                parts.append(c.resource.text)
            else:
                parts.append(f"[{getattr(c, 'type', 'content')} omitted]")
        if not parts and res.structured_content is not None:
            parts.append(json.dumps(res.structured_content))
        text = "\n".join(parts) or "(no output)"
        if len(text) > 4000:
            text = text[:4000] + f"... [clipped, {len(text) - 4000} more characters]"
        return ToolResult(not res.is_error, text, "read" if read_only else "write", None, None)

    def status(self) -> list[dict]:
        out = []
        for c in self.configs():
            s = self.servers.get(c["id"])
            off = set(c.get("tools_off") or [])
            out.append({**{k: v for k, v in c.items() if k not in ("env", "headers")},
                        "state": "off" if not c.get("enabled", True) else (s.state if s else "off"), "error": s.error if s else "",
                        "tools": [{"name": t.name, "description": (t.description or "")[:200], "read_only": self.read_only(t), "off": t.name in off}
                                  for t in (s.tools if s else [])]})
        return out


def _first_error(e: BaseException) -> str:
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        e = e.exceptions[0]
    return f"{type(e).__name__}: {e}" if str(e) else type(e).__name__


def setup(srv) -> None:
    mcp = MCP(srv)
    srv.mcp = mcp
    srv.extra_groups.append(mcp.groups)

    async def body(req: Request) -> dict:
        try:
            return await req.json()
        except Exception:
            return {}

    async def servers(req: Request):
        if req.method == "POST":
            d = await body(req)
            name = (d.get("name") or "").strip()
            if not name:
                raise ToolError("Give the server a name.")
            sid = _slug(name)
            cfgs = mcp.configs()
            base, n = sid, 2
            while any(c["id"] == sid for c in cfgs):
                sid, n = f"{base}{n}", n + 1
            transport = d.get("transport", "stdio")
            cfg = {"id": sid, "name": name, "description": d.get("description", ""), "keywords": d.get("keywords") or [],
                   "transport": transport, "enabled": True, "tools_off": [], "projects": d.get("projects") or []}
            if transport == "http":
                if not str(d.get("url", "")).startswith(("http://", "https://")):
                    raise ToolError("An HTTP server needs a URL starting with http:// or https://.")
                cfg["url"] = d["url"]
            else:
                cmd = d.get("command") or ""
                args = d.get("args")
                if args is None:
                    parts = shlex.split(cmd)
                    cmd, args = (parts[0], parts[1:]) if parts else ("", [])
                if not cmd:
                    raise ToolError("A command server needs a command, like npx -y @modelcontextprotocol/server-memory.")
                cfg["command"], cfg["args"] = cmd, args
            if d.get("secrets"):
                srv.core.secrets.set(f"mcp:{sid}", d["secrets"])
            mcp._save(cfgs + [cfg])
            await mcp.start(cfg)
            return JSONResponse(cfg)
        return JSONResponse(mcp.status())

    async def server(req: Request):
        sid = req.path_params["sid"]
        action = req.path_params.get("action")
        d = await body(req)
        if req.method == "DELETE":
            await mcp.stop(sid)
            mcp._save([c for c in mcp.configs() if c["id"] != sid])
            srv.core.secrets.delete(f"mcp:{sid}")
            srv.bus.publish("mcp")
            return JSONResponse({"ok": True})
        if action == "restart":
            c = next((c for c in mcp.configs() if c["id"] == sid), None)
            if not c:
                raise ToolError(f"There is no MCP server {sid}.")
            await mcp.start(c)
        elif action == "enable":
            c = mcp._update(sid, enabled=bool(d.get("on")))
            if c["enabled"]:
                await mcp.start(c)
            else:
                await mcp.stop(sid)
                srv.bus.publish("mcp")
        elif action == "tool":
            c = next((c for c in mcp.configs() if c["id"] == sid), {})
            off = set(c.get("tools_off") or [])
            off.discard(d["tool"]) if d.get("on") else off.add(d["tool"])
            c = mcp._update(sid, tools_off=sorted(off))
            if sid in mcp.servers:
                mcp.servers[sid].cfg = c
            srv.bus.publish("mcp")
        else:
            raise ToolError("Unknown action.")
        return JSONResponse({"ok": True})

    srv.routes_extra += [
        Route("/api/mcp", servers, methods=["GET", "POST"]),
        Route("/api/mcp/{sid}", server, methods=["DELETE"]),
        Route("/api/mcp/{sid}/{action}", server, methods=["POST"]),
    ]
