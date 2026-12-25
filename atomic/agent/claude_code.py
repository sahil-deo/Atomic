"""Claude Code as an agent backend: it runs its own loop and acts only through Atomic's tools.

Atomic serves the tools of one request to it over MCP at /mcp/claude, so permissions, approval cards, undo and the
untrusted-content rules apply as they do for any other model.
"""
from __future__ import annotations

import json
import logging
import secrets
import time

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .loop import ToolResult, Turn
from .providers import claude_code as cli
from .providers.base import ProviderError
from .run import BudgetExceeded, Cancelled, Run

log = logging.getLogger("atomic.agent")

PREFIX = "mcp__atomic__"


class ToolSession:
    """One backend's tool calls for one run: what it may call, and the messages to keep."""

    def __init__(self, run: Run, toolbox, db):
        self.run, self.toolbox, self.db = run, toolbox, db
        self.turn = Turn()
        self.text = ""                    # the reply since the last tool call
        self.calls = 0
        self.busy, self.since, self.tool_time = 0, 0.0, 0.0    # seconds with a tool running or an approval card up
        self.stop: Exception | None = None


async def call_tool(s: ToolSession, name: str, args: dict) -> ToolResult:
    """Run one tool for a backend with its own loop (Claude Code, live voice), with the usual events, log and telemetry."""
    run = s.run
    try:
        run.check()
        run.count_tool_call()
    except (Cancelled, BudgetExceeded) as e:
        s.stop = e
        return ToolResult(False, "Stopped.")
    s.calls += 1
    cid, before, s.text = f"call_{s.calls}", s.text, ""
    run.emit("tool_start", id=cid, name=name, args=args)
    started = time.monotonic()
    if not s.busy:
        s.since = started
    s.busy += 1
    try:
        res = await s.toolbox.call(run, name, args)
    except (Cancelled, BudgetExceeded) as e:
        s.stop = e
        res = ToolResult(False, "Stopped.")
    except Exception as e:   # a bug in a tool must not kill the run
        res = ToolResult(False, f"The tool failed: {type(e).__name__}: {e}"[:300])
    finally:
        s.busy -= 1
        if not s.busy:
            s.tool_time += time.monotonic() - s.since
    ms = round((time.monotonic() - started) * 1000, 1)
    (log.info if res.ok else log.warning)("tool %s run=%s ok=%s %.0f ms%s", name, run.id, res.ok, ms,
                                          "" if res.ok else ": " + res.content[:200])
    if s.db is not None:
        s.db.record_telemetry("tool", name, target=name.split("_", 1)[0], run_id=run.id, conversation=run.conversation,
                              ok=res.ok, duration_ms=ms, detail="" if res.ok else res.content[:200])
    run.calls.append({"name": name, "args": args, "ok": res.ok, "effect": res.effect, "content": res.content})
    run.emit("tool_end", id=cid, name=name, ok=res.ok, effect=res.effect, content=res.content[:2000], data=res.data,
             undo=res.undo)
    s.turn.messages += [
        {"role": "assistant", "content": before, "tool_calls": [{"id": cid, "name": name, "arguments": args}]},
        {"role": "tool", "tool_call_id": cid, "name": name, "content": res.content, "ok": res.ok, "undo": res.undo}]
    return res


class ClaudeCode:
    def __init__(self, srv):
        self.srv = srv
        self.sessions: dict[str, ToolSession] = {}     # bearer token -> the request it serves

    def address(self) -> str:
        host = self.srv.settings.get("server", "host")
        host, port = self.srv.address or (host, self.srv.settings.get("server", "port"))
        host = {"0.0.0.0": "127.0.0.1", "::": "[::1]", "::1": "[::1]"}.get(host, host)
        return f"http://{host}:{port}"

    async def ask(self, run: Run, cfg: dict, messages: list[dict], toolbox, db=None) -> Turn:
        """One request, like run_agent: returns the answer and the tool messages to keep."""
        token = secrets.token_urlsafe(24)
        s = self.sessions[token] = ToolSession(run, toolbox, db)
        server = {"type": "http", "url": f"{self.address()}/mcp/claude", "timeout": cli.TOOL_TIMEOUT_MS,
                  "headers": {"Authorization": "Bearer ${ATOMIC_MCP_TOKEN}"}}   # not in the command line
        args = ["--mcp-config", json.dumps({"mcpServers": {"atomic": server}}), "--allowedTools", "mcp__atomic"]
        system, prompt = cli.transcript(messages)
        model, started, usage, failed = cfg.get("model", ""), time.monotonic(), {}, ""

        def check():
            if s.stop:
                raise s.stop
            run.check()

        try:
            stream = cli.events(model, system, prompt, args, {"ATOMIC_MCP_TOKEN": token}, check)
            try:
                async for ev in stream:
                    check()
                    kind = (ev.get("event") or {}).get("type")
                    if ev.get("type") == "system" and ev.get("subtype") == "init":
                        down = [m for m in ev.get("mcp_servers") or [] if m.get("status") == "failed"]
                        if down:
                            raise ProviderError(f"Claude Code could not reach Atomic's tools at {self.address()}.")
                    elif kind == "message_start":
                        run.count_model_call()
                        s.text = ""
                        run.emit("model_start", attempt=0)
                    elif text := cli.text_of(ev):
                        s.text += text
                        run.emit("token", text=text)
                        if len(s.text) > run.budgets["reply_chars"]:
                            raise BudgetExceeded("The reply hit the length limit, so it was cut off.")
                    elif ev.get("type") == "result":
                        usage = ev.get("usage") or {}
                check()
            finally:
                await stream.aclose()
        except Cancelled:
            s.turn.notice = failed = "Stopped."
        except (BudgetExceeded, ProviderError) as e:
            s.turn.notice = failed = str(e)
        finally:
            del self.sessions[token]
        if db is not None:
            ended = time.monotonic()     # the wait for tools and approvals is not the model's
            waited = s.tool_time + (ended - s.since if s.busy else 0)
            ms, out = max(ended - started - waited, 0.001) * 1000, int(usage.get("output_tokens") or 0)
            db.record_telemetry("model", model or "claude-code", target="claude-code", run_id=run.id,
                                conversation=run.conversation, ok=not failed, duration_ms=ms, tokens=out,
                                tok_per_sec=round(out / (ms / 1000), 1) if out else 0.0, detail=failed)
        s.turn.answer = s.text
        if s.turn.notice:
            run.emit("notice", text=s.turn.notice)
        return s.turn

    async def mcp(self, req: Request) -> Response:
        """The few MCP methods Claude Code needs, answered as plain JSON."""
        s = self.sessions.get(req.headers.get("authorization", "").removeprefix("Bearer "))
        if not s:
            return JSONResponse({"error": "No request is waiting for this."}, 403)
        try:
            msg = await req.json()
            method, params = msg["method"], msg.get("params") or {}
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"error": "Not a JSON-RPC message."}, 400)
        if "id" not in msg:
            return Response(status_code=202)
        reply = {"jsonrpc": "2.0", "id": msg["id"]}
        if method == "initialize":
            reply["result"] = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                               "serverInfo": {"name": "atomic", "version": "1"}}
        elif method == "tools/list":
            reply["result"] = {"tools": [{"name": t["name"], "description": t["description"], "inputSchema": t["parameters"]}
                                         for t in s.toolbox.schemas()]}
        elif method == "tools/call":
            name = str(params.get("name", "")).removeprefix(PREFIX)
            res = await call_tool(s, name, params.get("arguments") or {})
            reply["result"] = {"content": [{"type": "text", "text": res.content}], "isError": not res.ok}
        elif method == "ping":
            reply["result"] = {}
        else:
            reply["error"] = {"code": -32601, "message": f"Unknown method {method}."}
        return JSONResponse(reply)


def setup(srv) -> None:
    srv.claude_code = ClaudeCode(srv)
    srv.routes_extra.append(Route("/mcp/claude", srv.claude_code.mcp, methods=["POST"]))
