"""Terminal: a real interactive terminal in the first shared folder, and commands the agent runs through the command classes.

Each command is classified: read-only commands run at once, anything that writes, installs, deletes or reaches the
network shows a card with the exact command, and a short list of destructive commands is refused.
"""
from __future__ import annotations

from atomic.core.api import App, Tool


async def run_command(h, command: str, folder: str = "") -> dict:
    r = await h.call("shell.run", command=command, cwd=folder or None)
    out = r["output"]
    # The model sees the end of long output, where errors and results usually are; the panel shows all of it.
    if len(out) > 3500:
        out = f"[{len(out) - 3500} earlier characters are in the terminal panel]\n" + out[-3500:]
    res = {"exit_code": r["exit_code"], "output": out}
    if r.get("note"):
        res["note"] = r["note"]
    return res


APP = App(
    id="terminal",
    name="Terminal",
    category="Developer",
    icon="terminal",
    description="Run shell commands on this computer.",
    keywords=("terminal", "shell", "command", "commands", "run", "git", "npm", "pip", "python", "zsh", "bash", "powershell", "ls"),
    private=True,
    uses={"shell.run": {}, "shell.pty": {}},
    tools=[
        Tool("run_command", "Run a shell command and return its output.", run_command,
             {"command": {"type": "string"}, "folder": {"type": "string", "description": "where to run it; empty for the first shared folder"}},
             ("command",)),
    ],
)
