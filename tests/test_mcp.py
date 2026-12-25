"""MCP servers: start a real stdio server, route its tools, approvals by readOnlyHint, untrusted results, turning tools off."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from atomic.core.errors import Denied
from conftest import approve_next, make_run

SERVER = str(Path(__file__).parent / "mcp_notes_server.py")


@pytest.fixture
async def notes(srv):
    cfg = {"id": "mynotes", "name": "My Notes", "description": "My notes server.", "keywords": ["note", "notes"], "transport": "stdio",
           "command": sys.executable, "args": [SERVER], "enabled": True, "tools_off": []}
    srv.settings.set([cfg], "mcp_servers")
    s = await srv.mcp.start(cfg)
    await asyncio.wait_for(s.ready.wait(), 30)
    assert s.state == "running", s.error
    yield s
    await srv.mcp.stop_all()


async def test_a_servers_tools_join_routing_under_its_name(srv, notes):
    from atomic.agent.router import route
    groups = srv.groups(None, True)
    names = [t.name for t in route("add a note saying hello", groups)]
    assert "mynotes_add_note" in names and not any(n.startswith("reminders_") for n in names)


async def test_read_only_tools_run_at_once_and_results_are_untrusted(srv, notes):
    run = make_run(srv)
    res = await srv.mcp.call(run, "mynotes", "list_notes", {})
    assert res.ok and "first note" in res.content
    assert run.untrusted == [{"source": "mcp:mynotes", "what": "results from My Notes"}]


async def test_other_tools_ask_first_unless_always_allowed(srv, notes):
    run = make_run(srv)
    task = asyncio.ensure_future(srv.mcp.call(run, "mynotes", "add_note", {"text": "hi"}))
    card = await approve_next(srv, True)
    assert card["tool"] == "mynotes_add_note" and card["detail"]["fields"] == {"text": "hi"}
    assert (await task).content == "added: hi"
    srv.settings.set(["mynotes_add_note"], "always_allow")
    assert (await srv.mcp.call(make_run(srv), "mynotes", "add_note", {"text": "again"})).ok


async def test_a_tool_turned_off_is_not_offered_and_is_refused(srv, notes):
    notes.cfg["tools_off"] = ["add_note"]
    names = [t.name for g in srv.groups(None, True) if g.id == "mynotes" for t in g.tools]
    assert names == ["mynotes_list_notes"]
    with pytest.raises(Denied):
        await srv.mcp.call(make_run(srv), "mynotes", "add_note", {"text": "x"})


async def test_a_server_can_be_kept_to_some_projects(srv, notes):
    srv.mcp.servers["mynotes"].cfg["projects"] = ["q"]
    assert not [g for g in srv.groups("p", True) if g.id == "mynotes"] and [g for g in srv.groups("q", True) if g.id == "mynotes"]
    with pytest.raises(Denied, match="not available in this project"):
        await srv.mcp.call(make_run(srv, project="p"), "mynotes", "list_notes", {})


async def test_a_failing_server_shows_its_error(srv):
    cfg = {"id": "broken", "name": "Broken", "transport": "stdio", "command": sys.executable, "args": ["-c", "import sys; sys.exit(3)"], "enabled": True}
    s = await srv.mcp.start(cfg)
    await asyncio.wait_for(s.ready.wait(), 30)
    assert s.state == "failed" and s.error


def test_a_server_never_takes_the_id_of_a_built_in_group(srv):
    assert srv.mcp.free_id("Notes", set()) == "notes2"
    assert srv.mcp.free_id("Memory", {"memory2"}) == "memory3"
    (srv.root / "mcp.json").write_text('{"mcpServers": {"notes": {"command": "x"}}}')
    assert [c["id"] for c in srv.mcp.configs()] == ["notes2"]


async def _start_asgi(app):
    import socket
    import uvicorn
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(32)
    port = sock.getsockname()[1]
    cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(cfg)
    task = asyncio.create_task(server.serve(sockets=[sock]))
    for _ in range(100):
        if server.started:
            break
        await asyncio.sleep(0.02)
    assert server.started

    async def stop():
        server.should_exit = True
        await asyncio.wait_for(task, 5)
        sock.close()

    return port, stop


def _notes_mcp_app():
    from mcp.server.mcpserver import MCPServer
    from mcp.server.transport_security import TransportSecuritySettings
    from mcp.types import ToolAnnotations
    ms = MCPServer("httpnotes")
    items = ["http note"]

    @ms.tool(description="List HTTP notes.", annotations=ToolAnnotations(read_only_hint=True))
    def list_notes() -> str:
        return "\n".join(items)

    @ms.tool(description="Add HTTP note.")
    def add_note(text: str) -> str:
        items.append(text)
        return f"added: {text}"

    return ms.streamable_http_app(transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))


async def test_streamable_http_mcp_server_connects_and_enforces_approvals(srv):
    port, stop_http = await _start_asgi(_notes_mcp_app())
    try:
        cfg = {"id": "httpnotes", "name": "HTTP Notes", "description": "Notes over HTTP.", "keywords": ["note"],
               "transport": "http", "url": f"http://127.0.0.1:{port}/mcp", "enabled": True, "tools_off": []}
        srv.settings.set([cfg], "mcp_servers")
        s = await srv.mcp.start(cfg)
        await asyncio.wait_for(s.ready.wait(), 15)
        assert s.state == "running", s.error
        run = make_run(srv)
        res = await srv.mcp.call(run, "httpnotes", "list_notes", {})
        assert res.ok and "http note" in res.content and run.untrusted
        task = asyncio.ensure_future(srv.mcp.call(run, "httpnotes", "add_note", {"text": "over http"}))
        card = await approve_next(srv, True)
        assert card["tool"] == "httpnotes_add_note"
        assert (await task).content == "added: over http"
    finally:
        await srv.mcp.stop_all()
        await stop_http()


async def test_streamable_http_mcp_oauth_flow_and_token_storage(srv):
    import base64
    import contextlib
    import hashlib
    import json
    import urllib.parse
    import httpx
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse, Response
    from starlette.routing import Mount, Route
    from atomic.server import create_app

    mcp_app = _notes_mcp_app()
    seen_auth: list[str] = []
    codes: dict[str, str] = {}
    base_holder: dict[str, str] = {}

    async def prm(req):
        base = base_holder["url"]
        return JSONResponse({"resource": f"{base}/mcp", "authorization_servers": [base], "scopes_supported": ["notes"]})

    async def as_meta(req):
        base = base_holder["url"]
        return JSONResponse({"issuer": base, "authorization_endpoint": f"{base}/authorize",
                             "token_endpoint": f"{base}/token", "registration_endpoint": f"{base}/register",
                             "response_types_supported": ["code"], "code_challenge_methods_supported": ["S256"]})

    async def register(req):
        d = await req.json()
        return JSONResponse({"client_id": "mcp-dyn-cid", "client_secret": "mcp-dyn-sec",
                             "redirect_uris": d.get("redirect_uris", []),
                             "token_endpoint_auth_method": "client_secret_post"}, status_code=201)

    async def token(req):
        form = dict(urllib.parse.parse_qsl((await req.body()).decode()))
        if form.get("grant_type") == "authorization_code":
            expected_ch = codes.pop(form.get("code", ""), None)
            verifier = form.get("code_verifier", "")
            got_ch = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            if not expected_ch or got_ch != expected_ch:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
        return JSONResponse({"access_token": "mcp-tok-1", "token_type": "Bearer", "expires_in": 3600,
                             "refresh_token": "mcp-ref-1", "scope": "notes"})

    class AuthGuard:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] == "http" and scope["path"] == "/mcp":
                hdrs = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
                auth = hdrs.get("authorization", "")
                seen_auth.append(auth)
                if auth != "Bearer mcp-tok-1":
                    base = base_holder["url"]
                    resp = Response(status_code=401, headers={"WWW-Authenticate": f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource"'})
                    await resp(scope, receive, send)
                    return
            await self.app(scope, receive, send)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with mcp_app.router.lifespan_context(mcp_app):
            yield

    outer = Starlette(routes=[
        Route("/.well-known/oauth-protected-resource", prm),
        Route("/.well-known/oauth-protected-resource/mcp", prm),
        Route("/.well-known/oauth-authorization-server", as_meta),
        Route("/register", register, methods=["POST"]),
        Route("/token", token, methods=["POST"]),
        Mount("/", app=AuthGuard(mcp_app)),
    ], lifespan=lifespan)

    port, stop_http = await _start_asgi(outer)
    base_holder["url"] = f"http://127.0.0.1:{port}"
    try:
        srv.mcp.origin = "http://127.0.0.1:5080"
        cfg = {"id": "httpoauth", "name": "OAuth Notes", "description": "OAuth MCP", "keywords": ["note"],
               "transport": "http", "url": f"http://127.0.0.1:{port}/mcp", "oauth": True, "enabled": True, "tools_off": []}
        srv.settings.set([cfg], "mcp_servers")
        s = await srv.mcp.start(cfg)
        await asyncio.wait_for(s.ready.wait(), 15)
        assert s.state == "auth_needed" and s.auth_url

        parsed = urllib.parse.urlparse(s.auth_url)
        qs = dict(urllib.parse.parse_qsl(parsed.query))
        assert qs["redirect_uri"] == "http://127.0.0.1:5080/api/mcp/httpoauth/oauth/callback"
        codes["auth-code-1"] = qs["code_challenge"]

        asgi_app = create_app(srv)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=asgi_app), base_url="http://127.0.0.1:5080") as client:
            r = await client.get("/api/mcp/httpoauth/oauth/callback", params={"code": "auth-code-1", "state": qs["state"]})
            assert r.status_code in (200, 307)

        for _ in range(100):
            if s.state == "running":
                break
            await asyncio.sleep(0.05)
        assert s.state == "running", s.error
        saved = json.loads(srv.core.secrets.get("mcp_oauth:httpoauth"))
        assert saved["tokens"]["access_token"] == "mcp-tok-1" and saved["client_info"]["client_id"] == "mcp-dyn-cid"
        res = await srv.mcp.call(make_run(srv), "httpoauth", "list_notes", {})
        assert res.ok and "http note" in res.content
        assert "Bearer mcp-tok-1" in seen_auth
    finally:
        await srv.mcp.stop_all()
        await stop_http()


async def test_edit_mcp_server_config(srv):
    import httpx
    from atomic.server import create_app

    cfg = {
        "id": "demo",
        "name": "Demo",
        "description": "Old desc",
        "keywords": ["old"],
        "transport": "stdio",
        "command": "echo",
        "args": ["hello"],
        "enabled": False,
        "tools_off": ["secret_tool"],
        "projects": [],
    }
    srv.settings.set([cfg], "mcp_servers")

    asgi_app = create_app(srv)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=asgi_app), base_url="http://127.0.0.1:5080") as client:
        r = await client.put(
            "/api/mcp/demo",
            json={
                "name": "Demo Updated",
                "description": "New desc",
                "keywords": ["new", "mcp"],
                "transport": "http",
                "url": "https://example.com/mcp",
                "oauth": True,
                "client_id": "cid-123",
                "projects": ["p1"],
            },
        )
        assert r.status_code == 200, r.text
        updated = r.json()
        assert updated["id"] == "demo"
        assert updated["name"] == "Demo Updated"
        assert updated["description"] == "New desc"
        assert updated["keywords"] == ["new", "mcp"]
        assert updated["transport"] == "http"
        assert updated["url"] == "https://example.com/mcp"
        assert updated["oauth"] is True
        assert updated["client_id"] == "cid-123"
        assert updated["enabled"] is False
        assert updated["tools_off"] == ["secret_tool"]
        assert updated["projects"] == ["p1"]
        assert "command" not in updated

        missing = await client.put("/api/mcp/unknown", json={"name": "X", "command": "echo"})
        assert missing.status_code == 400


def test_mcp_inline_schema_resolves_defs_and_refs():
    from atomic.mcp_client import MCP

    raw = {
        "type": "object",
        "$defs": {
            "JsonValue": {"description": "Any JSON value", "anyOf": [{"type": "string"}, {"$ref": "#/$defs/JsonValue"}]},
            "Filter": {"type": "object", "properties": {"tag": {"type": "string"}}},
        },
        "properties": {
            "state": {"$ref": "#/$defs/JsonValue"},
            "filter": {"$ref": "#/$defs/Filter"},
            "dangling": {"$ref": "#/$defs/Missing"},
        },
        "required": ["state"],
    }
    inlined = MCP._inline_schema(raw)
    import json

    dumped = json.dumps(inlined)
    assert "$ref" not in dumped
    assert "$defs" not in dumped
    assert inlined["properties"]["filter"]["properties"]["tag"]["type"] == "string"
    assert inlined["properties"]["state"]["description"] == "Any JSON value"


async def test_a_server_that_did_not_connect_says_why(srv):
    from atomic.agent.router import route
    from atomic.mcp_client import Server

    s = Server({"id": "websearch", "name": "Web Search", "description": "it can perform web search"})
    s.state, s.error = "failed", "rate limit reached."
    srv.mcp.servers["websearch"] = s
    groups = srv.mcp.groups(None)
    picked = route("what is speddit", groups)
    assert [t.name for t in picked] == ["websearch_unavailable"]
    res = await picked[0].invoke(None, {})
    assert not res.ok and "rate limit reached" in res.content
    del srv.mcp.servers["websearch"]
