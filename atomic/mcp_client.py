"""MCP servers the owner adds: stdio commands or Streamable HTTP URLs (with headers or OAuth2), managed at runtime.

Their tools join routing like an app's (by the server's name, description and keywords). A tool the server marks
read-only (readOnlyHint) runs at once; every other tool asks unless the owner set it to always allow. Results count as
untrusted content. Servers come from settings (mcp_servers) and from an optional mcp.json in the data folder
({"mcpServers": {"name": {"command", "args", "env"} | {"url", "headers", "oauth"}}}).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shlex
import time

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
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


class SecretTokenStorage:
    """MCP OAuth TokenStorage backed by Atomic's encrypted/keychain secret store."""

    def __init__(self, secrets, key: str, default_client: dict | None = None):
        self.secrets = secrets
        self.key = key
        self.default_client = default_client

    def _read(self) -> dict:
        raw = self.secrets.get(self.key)
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}

    def _write(self, data: dict) -> None:
        self.secrets.set(self.key, json.dumps(data))

    async def get_tokens(self):
        from mcp.shared.auth import OAuthToken
        t = self._read().get("tokens")
        return OAuthToken.model_validate(t) if t else None

    async def set_tokens(self, tokens) -> None:
        d = self._read()
        d["tokens"] = tokens.model_dump(mode="json") if tokens else None
        self._write(d)

    async def get_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull
        c = self._read().get("client_info") or self.default_client
        return OAuthClientInformationFull.model_validate(c) if c else None

    async def set_client_info(self, client_info) -> None:
        d = self._read()
        d["client_info"] = client_info.model_dump(mode="json") if client_info else None
        self._write(d)


class Server:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.state = "off" if not cfg.get("enabled", True) else "starting"
        self.error = ""
        self.auth_url = ""
        self.oauth_future: asyncio.Future | None = None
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
        self.origin: str | None = None   # http://host:port of the Atomic server when known

    def _base_origin(self) -> str:
        if self.origin:
            return self.origin
        s = self.srv.settings.get("server") or {}
        host = s.get("host", "127.0.0.1")
        if host in ("0.0.0.0", "::"):
            host = "127.0.0.1"
        return f"http://{host}:{s.get('port', 5080)}"

    # config

    def free_id(self, name: str, taken: set[str]) -> str:
        """An id no other server, app or built-in tool group has: tool names and project limits go by it."""
        taken = taken | set(self.srv.core.apps) | {"ui", "memory", "skills", "tools"}
        sid = base = _slug(name)
        n = 2
        while sid in taken:
            sid, n = f"{base}{n}", n + 1
        return sid

    def configs(self) -> list[dict]:
        out = [dict(c) for c in (self.srv.settings.get("mcp_servers") or [])]
        f = self.srv.root / "mcp.json"
        if f.is_file():
            try:
                data = json.loads(f.read_text("utf-8")).get("mcpServers", {})
                have = {c["id"] for c in out}
                for name, c in data.items():
                    if _slug(name) in have:   # settings take precedence over the file
                        continue
                    sid = self.free_id(name, have)
                    have.add(sid)
                    out.append({"id": sid, "name": name, "description": c.get("description", ""), "keywords": c.get("keywords", []),
                                "transport": "http" if c.get("url") else "stdio", "command": c.get("command", ""), "args": c.get("args", []),
                                "url": c.get("url", ""), "env": c.get("env", {}), "headers": c.get("headers", {}),
                                "oauth": bool(c.get("oauth")), "source": "mcp.json"})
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
        if s:
            if s.oauth_future and not s.oauth_future.done():
                s.oauth_future.cancel()
            if s.task:
                s.stop.set()
                try:
                    await asyncio.wait_for(s.task, 5)
                except (asyncio.TimeoutError, Exception):
                    s.task.cancel()

    def _oauth_provider(self, s: Server):
        from mcp.client.auth.oauth2 import OAuthClientProvider
        from mcp.shared.auth import OAuthClientMetadata

        c = s.cfg
        redirect_uri = f"{self._base_origin()}/api/mcp/{s.id}/oauth/callback"
        default_client = None
        if c.get("client_id"):
            default_client = {"client_id": c["client_id"], "redirect_uris": [redirect_uri]}
            csec = self.srv.core.secrets.get(f"mcp_oauth_client:{s.id}")
            if csec:
                default_client["client_secret"] = csec
        storage = SecretTokenStorage(self.srv.core.secrets, f"mcp_oauth:{s.id}", default_client)

        async def on_redirect(url: str) -> None:
            s.auth_url = url
            s.state = "auth_needed"
            s.error = "Sign in required."
            s.ready.set()
            self.srv.bus.publish("mcp")

        async def on_callback():
            loop = asyncio.get_running_loop()
            fut = loop.create_future()
            s.oauth_future = fut
            stop_task = asyncio.ensure_future(s.stop.wait())
            try:
                done, _ = await asyncio.wait({fut, stop_task}, timeout=300, return_when=asyncio.FIRST_COMPLETED)
                if fut in done:
                    return fut.result()
                if stop_task in done:
                    raise ToolError("Server stopped before sign-in completed.")
                raise ToolError("OAuth sign-in timed out.")
            finally:
                stop_task.cancel()
                s.oauth_future = None

        meta = OAuthClientMetadata(client_name=f"Atomic ({c.get('name', s.id)})", redirect_uris=[redirect_uri],
                                   scope=c.get("oauth_scope") or None)
        return OAuthClientProvider(server_url=c["url"], client_metadata=meta, storage=storage,
                                   redirect_handler=on_redirect, callback_handler=on_callback)

    def _transport(self, s: Server):
        from mcp.client.stdio import StdioServerParameters
        c = s.cfg
        secrets = _secret_pairs(self.srv.core.secrets.get(f"mcp:{s.id}") or "")
        if c.get("transport") == "http":
            import httpx2
            from mcp.client.streamable_http import streamable_http_client
            headers = {**(c.get("headers") or {}), **secrets}
            auth = self._oauth_provider(s) if c.get("oauth") else None
            return streamable_http_client(c["url"], http_client=httpx2.AsyncClient(headers=headers, auth=auth,
                                                                                   timeout=httpx2.Timeout(30, read=300)))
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
                s.state, s.error, s.auth_url = "running", "", ""
                s.ready.set()
                self.srv.bus.publish("mcp")
                await s.stop.wait()
        except BaseException as e:  # noqa: BLE001 - the SDK raises exception groups; any failure is shown in settings
            if isinstance(e, asyncio.CancelledError):
                raise
            msg = _first_error(e)
            log.warning("MCP server %s failed: %s", s.id, msg)
            s.state, s.error, s.auth_url = "failed", msg[:300], ""
            s.ready.set()
            self.srv.bus.publish("mcp")
        finally:
            s.client = None
            if s.state == "running":
                s.state = "off"

    # tools for the agent

    def read_only(self, tool) -> bool:
        return bool(tool.annotations and tool.annotations.read_only_hint)

    @staticmethod
    def _inline_schema(schema: dict) -> dict:
        defs = {**(schema.get("definitions") or {}), **(schema.get("$defs") or {})}

        def resolve(node, seen: frozenset[str] = frozenset()):
            if isinstance(node, bool):
                return {}
            if isinstance(node, list):
                return [resolve(x, seen) for x in node]
            if not isinstance(node, dict):
                return node
            ref = node.get("$ref")
            if isinstance(ref, str):
                name = ref.rsplit("/", 1)[-1] if ref.startswith(("#/$defs/", "#/definitions/")) else ""
                extra = {k: resolve(v, seen) for k, v in node.items() if k != "$ref"}
                if name and name in defs and name not in seen:
                    resolved = resolve(defs[name], seen | {name})
                    if isinstance(resolved, dict):
                        return {**resolved, **extra}
                    return extra or {}
                return extra
            return {k: resolve(v, seen) for k, v in node.items() if k not in ("$defs", "definitions")}

        out = resolve(schema)
        return out if isinstance(out, dict) else {"type": "object", "properties": {}}

    @staticmethod
    def on_in(project: str | None, cfg: dict) -> bool:
        """A server may be kept to some projects: then it is there only while one of them is open."""
        return not cfg.get("projects") or project in cfg["projects"]

    def groups(self, project: str | None) -> list[Group]:
        out = []
        for s in self.servers.values():
            if s.state not in ("running", "failed", "auth_needed") or not self.on_in(project, s.cfg):
                continue
            off = set(s.cfg.get("tools_off") or [])
            g = Group(s.id, s.cfg.get("name") or s.id, s.cfg.get("description") or "", tuple(s.cfg.get("keywords") or ()))
            if s.state != "running":
                g.tools.append(self._offline_tool(s))
                out.append(g)
                continue
            for i, t in enumerate(s.tools):
                if t.name in off:
                    continue
                name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{s.id}_{t.name}")[:64]
                desc = (t.description or t.title or t.name).strip().split("\n")[0]
                schema = self._inline_schema(t.input_schema or {"type": "object", "properties": {}})
                g.tools.append(ModelTool(name, desc, {"properties": schema.get("properties", {}), "required": schema.get("required", [])},
                                         s.id, self._invoker(s.id, t.name), i))
            out.append(g)
        return out

    def _offline_tool(self, s: Server) -> ModelTool:
        """Stands in for a server that did not connect, so the model can say why instead of improvising."""
        name = s.cfg.get("name") or s.id

        async def invoke(run, args: dict) -> ToolResult:
            return ToolResult(False, f"{name} is not connected: {s.error or 'sign in required.'} Tell the owner this and that "
                                     "it can be fixed in Settings. Do not use another tool to do its job.")

        what = (s.cfg.get("description") or f"Use {name}").strip().split("\n")[0]
        return ModelTool(f"{s.id}_unavailable", f"{what} (not connected; call to learn why).",
                         {"properties": {}, "required": []}, s.id, invoke, 0)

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
        if not self.on_in(project, s.cfg):
            raise Denied(f"The MCP server {s.cfg.get('name', sid)} is not available in this project.")
        full = re.sub(r"[^A-Za-z0-9_-]", "_", f"{sid}_{tool_name}")[:64]
        if tool_name in (s.cfg.get("tools_off") or []):
            raise Denied(f"{full} is turned off.")
        tool = next((t for t in s.tools if t.name == tool_name), None)
        read_only = bool(tool and self.read_only(tool))
        untrusted = bool(run and run.untrusted)
        if not read_only and (untrusted or not core.always_allowed(full)):
            await core.approvals.ask(run, tool=full, app=None, text=f"Use {tool_name} on {s.cfg.get('name', sid)}", effect="write",
                                     detail={"fields": {k: json.dumps(v)[:400] if not isinstance(v, str) else v[:400] for k, v in args.items()}})
        t_mcp = time.monotonic()
        try:
            res = await s.client.call_tool(tool_name, args)
        except Exception as e:
            err = f"{s.cfg.get('name', sid)} failed: {_first_error(e)}"[:300]
            core.db.record_telemetry(
                "mcp",
                tool_name,
                target=s.cfg.get("name", sid),
                run_id=run.id if run else "",
                conversation=run.conversation if run else "",
                ok=False,
                duration_ms=(time.monotonic() - t_mcp) * 1000,
                detail=err,
            )
            raise ToolError(err)
        core.db.record_telemetry(
            "mcp",
            tool_name,
            target=s.cfg.get("name", sid),
            run_id=run.id if run else "",
            conversation=run.conversation if run else "",
            ok=True,
            duration_ms=(time.monotonic() - t_mcp) * 1000,
        )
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
                        "oauth": bool(c.get("oauth")),
                        "oauth_connected": bool(self.srv.core.secrets.get(f"mcp_oauth:{c['id']}")),
                        "auth_url": s.auth_url if s else "",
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

    def remember_origin(req: Request) -> None:
        if req.url.port:
            host = req.url.hostname if req.url.hostname in ("127.0.0.1", "localhost", "[::1]", "::1") else "127.0.0.1"
            mcp.origin = f"{req.url.scheme}://{host}:{req.url.port}"

    async def body(req: Request) -> dict:
        try:
            return await req.json()
        except Exception:
            return {}

    def _build_cfg(d: dict, sid: str, existing: dict | None = None) -> dict:
        name = (d.get("name") or "").strip()
        if not name:
            raise ToolError("Give the server a name.")
        transport = d.get("transport", "stdio")
        cfg = {
            "id": sid,
            "name": name,
            "description": d.get("description", ""),
            "keywords": d.get("keywords") or [],
            "transport": transport,
            "enabled": existing.get("enabled", True) if existing else True,
            "tools_off": existing.get("tools_off", []) if existing else [],
            "projects": d.get("projects") or [],
        }
        if transport == "http":
            if not str(d.get("url", "")).startswith(("http://", "https://")):
                raise ToolError("An HTTP server needs a URL starting with http:// or https://.")
            cfg["url"] = d["url"]
            cfg["oauth"] = bool(d.get("oauth"))
            if d.get("client_id"):
                cfg["client_id"] = str(d["client_id"]).strip()
            if d.get("client_secret"):
                srv.core.secrets.set(f"mcp_oauth_client:{sid}", str(d["client_secret"]).strip())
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
        return cfg

    async def servers(req: Request):
        remember_origin(req)
        if req.method == "POST":
            d = await body(req)
            name = (d.get("name") or "").strip()
            if not name:
                raise ToolError("Give the server a name.")
            cfgs = mcp.configs()
            sid = mcp.free_id(name, {c["id"] for c in cfgs})
            cfg = _build_cfg(d, sid)
            mcp._save(cfgs + [cfg])
            await mcp.start(cfg)
            return JSONResponse(cfg)
        return JSONResponse(mcp.status())

    async def server(req: Request):
        remember_origin(req)
        sid = req.path_params["sid"]
        action = req.path_params.get("action")
        d = await body(req)
        if req.method == "DELETE":
            await mcp.stop(sid)
            mcp._save([c for c in mcp.configs() if c["id"] != sid])
            srv.core.secrets.delete(f"mcp:{sid}")
            srv.core.secrets.delete(f"mcp_oauth:{sid}")
            srv.core.secrets.delete(f"mcp_oauth_client:{sid}")
            srv.bus.publish("mcp")
            return JSONResponse({"ok": True})
        if req.method == "PUT":
            cfgs = mcp.configs()
            existing = next((c for c in cfgs if c["id"] == sid), None)
            if not existing:
                raise ToolError(f"There is no MCP server {sid}.")
            cfg = _build_cfg(d, sid, existing=existing)
            mcp._save([cfg if c["id"] == sid else c for c in cfgs])
            if cfg["enabled"]:
                await mcp.start(cfg)
            else:
                await mcp.stop(sid)
                srv.bus.publish("mcp")
            return JSONResponse(cfg)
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
        elif action == "oauth_start":
            c = mcp._update(sid, oauth=True, enabled=True)
            s = await mcp.start(c)
            try:
                await asyncio.wait_for(s.ready.wait(), 10)
            except asyncio.TimeoutError:
                pass
            return JSONResponse({"ok": True, "state": s.state, "auth_url": s.auth_url, "error": s.error})
        elif action == "oauth_signout":
            srv.core.secrets.delete(f"mcp_oauth:{sid}")
            c = next((c for c in mcp.configs() if c["id"] == sid), None)
            if c:
                await mcp.start(c)
        else:
            raise ToolError("Unknown action.")
        return JSONResponse({"ok": True})

    async def oauth_callback(req: Request):
        from mcp.shared.auth import AuthorizationCodeResult
        sid = req.path_params["sid"]
        s = mcp.servers.get(sid)
        err = req.query_params.get("error")
        code = req.query_params.get("code")
        state = req.query_params.get("state")
        iss = req.query_params.get("iss")
        if not s or not s.oauth_future or s.oauth_future.done():
            return HTMLResponse("<p>No MCP sign-in is waiting for this server. Return to Atomic and try again.</p>", 400)
        if err:
            s.oauth_future.set_exception(ToolError(f"MCP sign-in was cancelled ({err})."))
            return HTMLResponse(f"<p>Sign-in cancelled ({err}). You can close this tab.</p>", 400)
        if not code:
            s.oauth_future.set_exception(ToolError("No authorization code was returned."))
            return HTMLResponse("<p>Missing authorization code.</p>", 400)
        s.oauth_future.set_result(AuthorizationCodeResult(code=code, state=state, iss=iss))
        srv.bus.publish("notification", title="MCP", text=f"Connected {s.cfg.get('name', sid)}.")
        return RedirectResponse("/")

    srv.routes_extra += [
        Route("/api/mcp", servers, methods=["GET", "POST"]),
        Route("/api/mcp/{sid}", server, methods=["DELETE", "PUT"]),
        Route("/api/mcp/{sid}/oauth/callback", oauth_callback, methods=["GET"]),
        Route("/api/mcp/{sid}/{action}", server, methods=["POST"]),
    ]
