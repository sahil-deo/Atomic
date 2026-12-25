"""Claude Code backend: a stand-in for the CLI, no network and no login."""
from __future__ import annotations

import asyncio
import sys

import httpx
import pytest
from conftest import make_run

from atomic.agent.claude_code import ClaudeCode, call_tool
from atomic.agent.loop import ToolResult
from atomic.agent.providers import ProviderError, make_provider
from atomic.agent.providers import claude_code as cli
from atomic.server import create_app


def delta(text):
    return {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}}


START = {"type": "stream_event", "event": {"type": "message_start"}}


async def test_a_request_uses_atomics_tools_over_mcp(srv, monkeypatch):
    srv.settings.set({"default": "cc", "saved": {"cc": {"provider": "claude-code", "model": "sonnet", "profile": "large"}}}, "models")
    web = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(srv)), base_url="http://127.0.0.1")
    seen = {}

    async def fake(model, system, prompt, args=(), env=None, check=None):
        auth = {"Authorization": f"Bearer {env['ATOMIC_MCP_TOKEN']}"}

        async def rpc(method, params=None):
            r = await web.post("/mcp/claude", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers=auth)
            return r.json()["result"]

        seen.update(model=model, system=system, prompt=prompt, auth=auth,
                    tools=[t["name"] for t in (await rpc("tools/list"))["tools"]])
        yield START
        yield delta("Saving it.")
        seen["result"] = await rpc("tools/call", {"name": "notes_create_note", "arguments": {"title": "buy milk"}})
        yield START
        yield delta("Saved.")
        yield {"type": "result", "is_error": False, "usage": {"output_tokens": 5}}

    monkeypatch.setattr(cli, "events", fake)
    c = srv.db.create_conversation("t")
    run = srv.runs.start(c, "note down: buy milk")
    await run.task

    assert seen["model"] == "sonnet" and "buy milk" in seen["prompt"]
    assert "notes_create_note" in seen["tools"] and "tools_load_category" not in seen["system"] + " ".join(seen["tools"])
    assert not seen["result"]["isError"], seen["result"]
    rows = srv.db.messages(c["id"])
    assert [r["role"] for r in rows] == ["user", "assistant", "tool", "assistant"]
    assert rows[1]["content"] == "Saving it." and rows[-1]["content"] == "Saved."
    assert [e["kind"] for e in run.events if e["kind"].startswith("tool_")] == ["tool_start", "tool_end"]
    # The token is only good while its request runs.
    assert (await web.post("/mcp/claude", json={"id": 1, "method": "tools/list"}, headers=seen["auth"])).status_code == 403


async def test_waiting_for_a_tool_is_not_model_time(srv, monkeypatch):
    claude = ClaudeCode(srv)

    class Slow:
        async def call(self, run, name, args):
            await asyncio.sleep(0.4)
            return ToolResult(True, "ok", "read")

    async def fake(model, system, prompt, args=(), env=None, check=None):
        s = claude.sessions[env["ATOMIC_MCP_TOKEN"]]
        await asyncio.gather(call_tool(s, "a_b", {}), call_tool(s, "a_c", {}))   # side by side, so counted once
        yield {"type": "result", "is_error": False, "usage": {"output_tokens": 5}}
        await asyncio.sleep(0.1)

    monkeypatch.setattr(cli, "events", fake)
    await claude.ask(make_run(srv), {"model": "sonnet"}, [{"role": "user", "content": "hi"}], Slow(), srv.db)
    ms = srv.db.q("SELECT duration_ms FROM telemetry_events WHERE kind='model'")[0]["duration_ms"]
    assert 90 <= ms < 390


def _fake_cli(tmp_path, monkeypatch, body):
    script = tmp_path / "claude"
    script.write_text(f"#!{sys.executable}\nimport json, os, sys\n{body}\n")
    script.chmod(0o755)
    monkeypatch.setenv("ATOMIC_HOME", str(tmp_path))
    monkeypatch.setattr(cli, "binary", lambda: str(script))


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in is a script")
async def test_text_reply_leaves_the_api_key_and_claudes_tools_behind(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-be-used")
    _fake_cli(tmp_path, monkeypatch, """
said = f"{'ANTHROPIC_API_KEY' in os.environ} {sys.argv[sys.argv.index('--tools') + 1]!r} {sys.stdin.read()}"
print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": said}}}))
print(json.dumps({"type": "result", "is_error": False}))""")
    p = make_provider({"provider": "claude-code", "model": "haiku"})
    text = "".join([c.get("content", "") async for c in p.stream([{"role": "user", "content": "hi"}])])
    assert text == "False '' hi"


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in is a script")
async def test_not_logged_in_says_what_to_do(tmp_path, monkeypatch):
    _fake_cli(tmp_path, monkeypatch, """print(json.dumps({"type": "result", "is_error": True, "result": "Please run /login"}))""")
    with pytest.raises(ProviderError, match="not logged in"):
        async for _ in make_provider({"provider": "claude-code", "model": ""}).stream([{"role": "user", "content": "x"}]):
            pass
