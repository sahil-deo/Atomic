"""Runs the Claude Code that is installed and logged in on this computer, headless. Atomic holds no key.

events() runs one `claude -p` and yields its streaming JSON. Claude's own tools, settings, hooks, skills and MCP
servers are all left out. ClaudeCodeProvider uses it for plain text; with tools it is agent/claude_code.py.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import AsyncIterator, Callable

from ... import config
from .base import Provider, ProviderError

MODELS = ["sonnet", "opus", "haiku", "fable"]
NOT_INSTALLED = "Claude Code is not installed. Install it, run `claude` once to log in, then try again."
NOT_LOGGED_IN = "Claude Code is not logged in. Run `claude` in a terminal and use /login."
TOOL_TIMEOUT_MS = 60 * 60 * 1000   # a tool call may be waiting on an approval card


def binary() -> str:
    found = shutil.which("claude")
    for p in (Path.home() / ".local/bin/claude", Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")):
        found = found or (str(p) if p.is_file() else None)
    if not found:
        raise ProviderError(NOT_INSTALLED)
    return found


def environment(extra: dict | None = None) -> dict:
    # An API key in the environment would be billed instead of the owner's login. The other two are left behind by a
    # Claude Code session that started Atomic, and SIMPLE stops the login from being read.
    drop = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE", "CLAUDE_CODE_SIMPLE")
    env = {k: v for k, v in os.environ.items() if k not in drop}
    env.update({"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "ENABLE_TOOL_SEARCH": "false",
                "MCP_TOOL_TIMEOUT": str(TOOL_TIMEOUT_MS), **(extra or {})})
    return env


def transcript(messages: list[dict]) -> tuple[str, str]:
    """Neutral messages -> (system prompt, one prompt that carries the conversation so far)."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    rest = [m for m in messages if m["role"] != "system"]
    if len(rest) <= 1:
        return system, rest[0]["content"] if rest else ""
    lines = []
    for m in rest[:-1]:
        if m["role"] == "tool":
            lines.append(f"<result tool=\"{m.get('name', '')}\">{m['content']}</result>")
            continue
        who = "owner" if m["role"] == "user" else "you"
        if m.get("content"):
            lines.append(f"<{who}>{m['content']}</{who}>")
        for c in m.get("tool_calls") or []:
            lines.append(f"<call tool=\"{c['name']}\">{json.dumps(c.get('arguments') or {})}</call>")
    return system, ("The conversation so far:\n" + "\n".join(lines)
                    + "\n\nThe owner's new message, which you answer now:\n" + rest[-1]["content"])


async def events(model: str, system: str, prompt: str, args: tuple | list = (), env: dict | None = None,
                 check: Callable[[], None] | None = None) -> AsyncIterator[dict]:
    """One headless run. check() is called while waiting and may raise to stop it."""
    cmd = [binary(), "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
           "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
           "--no-session-persistence", "--system-prompt", system, *args]
    if model:
        cmd += ["--model", model]
    cwd = config.home() / "claude-code"   # empty, so no project's CLAUDE.md or settings are picked up
    cwd.mkdir(exist_ok=True)
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=cwd, env=environment(env), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=32 * 1024 * 1024)
    except OSError as e:
        raise ProviderError(f"Claude Code could not start: {e}")
    errors = asyncio.ensure_future(proc.stderr.read())
    line = None
    try:
        proc.stdin.write(prompt.encode())
        proc.stdin.close()
        finished = False
        while True:
            line = asyncio.ensure_future(proc.stdout.readline())
            while not line.done():
                if check:
                    check()
                await asyncio.wait({line}, timeout=0.25)
            raw = line.result()
            if not raw:
                break
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if ev.get("type") == "result":
                finished = True
                if ev.get("is_error"):
                    why = str(ev.get("result") or ev.get("subtype") or "no reason given")
                    raise ProviderError(NOT_LOGGED_IN if "/login" in why else f"Claude Code: {why}"[:300])
            yield ev
        if not finished:
            said = (await errors).decode("utf-8", "replace").strip()
            raise ProviderError(f"Claude Code stopped without answering. {said[-300:]}".strip())
    finally:
        if line and not line.done():
            line.cancel()
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()
        errors.cancel()


def text_of(ev: dict) -> str:
    """The new reply text in a stream event, if any."""
    e = ev.get("event") or {}
    delta = e.get("delta") or {}
    return delta.get("text", "") if e.get("type") == "content_block_delta" and delta.get("type") == "text_delta" else ""


class ClaudeCodeProvider(Provider):
    """Text only: automation steps, script writing and the like."""

    async def stream(self, messages, tools=None, options=None):
        if tools:
            raise ProviderError("Claude Code cannot be used for this. Choose another model.")
        system, prompt = transcript(messages)
        async for ev in events(self.cfg.get("model", ""), system, prompt):
            if text := text_of(ev):
                yield {"content": text}
            elif ev.get("type") == "stream_event":
                yield {}                       # still thinking: keeps the idle limit from firing
            elif ev.get("type") == "result":
                u = ev.get("usage") or {}
                yield {"usage": {"prompt": u.get("input_tokens", 0), "completion": u.get("output_tokens", 0)}, "truncated": False}

    async def health(self) -> dict:
        try:
            proc = await asyncio.create_subprocess_exec(binary(), "auth", "status", env=environment(),
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            try:
                out, _ = await asyncio.wait_for(proc.communicate(), 10)
            except asyncio.TimeoutError:
                proc.kill()
                return {"ok": False, "error": "Claude Code did not answer."}
            return {"ok": True} if json.loads(out).get("loggedIn") else {"ok": False, "error": NOT_LOGGED_IN}
        except (ProviderError, OSError, ValueError) as e:
            return {"ok": False, "error": str(e)}

    async def list_models(self) -> list[str]:
        state = await self.health()
        if not state["ok"]:
            raise ProviderError(state["error"])
        return list(MODELS)
