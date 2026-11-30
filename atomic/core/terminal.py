"""shell.run (commands the agent runs, through the command classes) and shell.pty (an interactive terminal for a panel)."""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import threading
from pathlib import Path

from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from .errors import ToolError
from .registry import CoreTool
from .shell import argv, classify, default_shell

MAX_OUTPUT = 1_000_000


def _cwd(ctx, cwd: str | None) -> Path:
    if cwd:
        p = ctx.core.projects.check_path(ctx.project, cwd)
    else:
        folders = ctx.folders()
        p = folders[0] if folders else Path.home()
        p = ctx.core.projects.check_path(ctx.project, str(p))
    if not p.is_dir():
        raise ToolError(f"{p} is not a folder.")
    return p


async def shell_run(ctx, command: str, cwd: str | None = None, timeout: int = 60) -> dict:
    kind, path = default_shell()
    where = _cwd(ctx, cwd)
    try:
        proc = await asyncio.create_subprocess_exec(*argv(command, kind, path), cwd=str(where), stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                                    env={**os.environ, "TERM": "dumb", "NO_COLOR": "1", "PAGER": "cat", "GIT_PAGER": "cat"})
    except OSError as e:
        raise ToolError(f"Could not start {path}: {e}")
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), max(1, min(int(timeout), 600)))
        code = proc.returncode
        timed_out = False
    except asyncio.TimeoutError:
        proc.kill()
        out, _ = await proc.communicate()
        code, timed_out = None, True
    text = (out or b"")[:MAX_OUTPUT].decode("utf-8", errors="replace")
    ctx.core.bus.publish("terminal_run", command=command, cwd=str(where), output=text, exit_code=code, project=ctx.project)
    res = {"command": command, "cwd": str(where), "exit_code": code, "output": text}
    if timed_out:
        res["note"] = f"Stopped after {timeout} seconds."
    return res


_PATHISH = re.compile(r"""(?:^|[\s=:'"])((?:~|\.\.|/|[A-Za-z]:\\|\$HOME|\$env:)[^\s'"|;&<>]*)""")


def _classify(args: dict, ctx) -> dict:
    """The command's class; a read-only command that names a path outside the allowed folders asks instead."""
    c = classify(args.get("command", ""))
    if c["class"] != "read":
        return c
    try:
        base = _cwd(ctx, args.get("cwd"))
    except ToolError:
        return c
    roots = [r.resolve() for r in ctx.folders()]
    for m in _PATHISH.finditer(args.get("command", "")):
        raw = m.group(1).replace("$HOME", str(Path.home())).replace("$env:USERPROFILE", str(Path.home()))
        p = Path(raw).expanduser()
        p = (p if p.is_absolute() else base / p).resolve()
        if not any(p == r or r in p.parents for r in roots):
            return {"class": "approve", "reason": "It reaches outside the allowed folders.", "warnings": [f"reaches outside the allowed folders: {p}"]}
    return c


async def _detail(args: dict) -> dict:
    return {"command": args.get("command", ""), "fields": {"in": args.get("cwd") or "the project's first folder"}}


def register(reg) -> None:
    reg.add(CoreTool("shell.run", "exec", shell_run, describe="Run a command", limits=("cwd",), untrusted=True,
                     detail=_detail, classify=_classify))
    # shell.pty has no handler of its own: declaring it lets the app's panel open a terminal (see routes below).
    reg.add(CoreTool("shell.pty", "exec", _no_call, describe="Open a terminal"))


async def _no_call(ctx, **_):
    raise ToolError("shell.pty is used by a panel's terminal, not called as a tool.")


class _Pty:
    """One interactive shell. ptyprocess on macOS and Linux, pywinpty on Windows."""

    def __init__(self, cwd: Path, rows: int, cols: int):
        kind, path = default_shell()
        env = {**os.environ, "TERM": "xterm-256color", "COLORTERM": "truecolor"}
        if sys.platform == "win32":
            from winpty import PtyProcess
            self.p = PtyProcess.spawn([path], cwd=str(cwd), env=env, dimensions=(rows, cols))
        else:
            from ptyprocess import PtyProcess
            self.p = PtyProcess.spawn([path, "-l"] if kind == "posix" else [path], cwd=str(cwd), env=env, dimensions=(rows, cols))

    def read(self) -> str:
        data = self.p.read(65536)
        return data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data

    def write(self, s: str) -> None:
        self.p.write(s.encode() if sys.platform != "win32" else s)

    def resize(self, rows: int, cols: int) -> None:
        self.p.setwinsize(rows, cols)

    def close(self) -> None:
        try:
            self.p.terminate(force=True)
        except Exception:
            pass


def routes(srv) -> list:
    async def ws_terminal(ws: WebSocket):
        app_id = ws.query_params.get("app", "")
        project = ws.query_params.get("project") or None
        app = srv.core.apps.get(app_id)
        await ws.accept()
        if not app or "shell.pty" not in app.uses or not srv.core.projects.app_on(project, app_id):
            await ws.send_text("\r\nThis panel may not open a terminal.\r\n")
            await ws.close()
            return
        try:
            folders = srv.core.projects.folders(project)
            cwd = Path(ws.query_params.get("cwd") or (folders[0] if folders else Path.home())).expanduser()
            cwd = srv.core.projects.check_path(project, str(cwd))
            pty = _Pty(cwd, int(ws.query_params.get("rows", 24)), int(ws.query_params.get("cols", 80)))
        except Exception as e:
            await ws.send_text(f"\r\nCould not start a terminal: {e}\r\n")
            await ws.close()
            return
        loop = asyncio.get_running_loop()
        out: asyncio.Queue = asyncio.Queue()

        def read_loop():
            # A daemon thread: a blocked read must never keep the process alive when Atomic quits.
            while True:
                try:
                    data = pty.read()
                except (EOFError, OSError, ValueError):
                    break
                if data:
                    loop.call_soon_threadsafe(out.put_nowait, data)
            loop.call_soon_threadsafe(out.put_nowait, None)

        threading.Thread(target=read_loop, daemon=True, name="atomic-pty").start()

        async def pump():
            while (data := await out.get()) is not None:
                await ws.send_text(data)
            await ws.send_text("\r\n[the shell ended]\r\n")

        async def close_on_stop():
            await srv.stopping.wait()
            pty.close()
            await ws.close()

        srv.ptys.add(pty)
        reader = asyncio.ensure_future(pump())
        stopper = asyncio.ensure_future(close_on_stop())
        try:
            while True:
                msg = await ws.receive_text()
                if msg.startswith("\x00{"):          # control message: resize
                    try:
                        c = json.loads(msg[1:])
                        pty.resize(int(c["rows"]), int(c["cols"]))
                    except Exception:
                        pass
                else:
                    pty.write(msg)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            reader.cancel()
            stopper.cancel()
            srv.ptys.discard(pty)
            pty.close()

    return [WebSocketRoute("/api/terminal/ws", ws_terminal)]
