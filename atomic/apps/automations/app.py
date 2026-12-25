"""Automations: when something happens, ask the model about it, then do one thing. The engine is atomic/automations.py.

create_automation is the one chat tool for adding any kind: a rule, an agent (a task) or a script (a command).
The model can add rules and agents (turned off), add scripts (after approval), list, run and turn off. Editing, turning on and deleting belong to the owner.
"""
from __future__ import annotations

from atomic.core.api import App, Tool, ToolError, parse_when

WHICH = {"type": "string", "description": "words from the automation's name"}
ID = {"automation": WHICH}


async def create_automation(h, task: str = "", command: str = "", watch: str = "", schedule: str = "", name: str = "",
                            repo: str = "", sender: str = "", channel: str = "",
                            ask: str = "", only_if: str = "", then: str = "notify", post_to: str = "", note: str = "") -> dict:
    if sum(map(bool, (task, command, watch))) != 1:
        raise ToolError("Give exactly one of: task (an agent), command (a script) or watch (a rule).")
    if command:
        if not schedule:
            raise ToolError("A script needs a schedule, like 'daily at 2am'.")
        j = await h.call("schedule.script", name=name or command[:40], command=command, schedule=parse_when(schedule, h.now()))
        return {"kind": "script", "name": j["name"], "runs": j["when"], "enabled": True}
    if task:
        a = await h.call("agent.save", definition={"task": task, "name": name, "schedule": schedule})
        return {"kind": "agent", "name": a["name"], "runs": a["when"], "apps": a["apps"], "enabled": False,
                "next": "It is off. The owner checks it and turns it on in the Automations panel."}
    a = await h.call("automation.save", definition={
        "when": {"type": watch, "repo": repo, "from": sender, "channel": channel},
        "ask": ask, "only_if": only_if, "then": {"type": then, "channel": post_to, "page": note}})
    return {"kind": "rule", "name": a["name"], "does": a["summary"], "enabled": False,
            "next": "It is off. The owner turns it on in the Automations panel."}


async def list_automations(h) -> list[dict]:
    return [{"id": a["id"], "name": a["name"], "does": a["summary"], "enabled": a["enabled"], "last_run": a["last"]}
            for a in await h.call("automation.list")]


def render_list(result: list[dict], args: dict) -> str:
    if not result:
        return "No automations yet."
    return "Automations:\n" + "\n".join(
        f"- **{a['name']}**: {a['does']}" + ("" if a["enabled"] else " (off)") + (f", last run {a['last_run']}" if a["last_run"] else "")
        for a in result)


async def open_automation(h, automation: str) -> dict:
    items = await h.call("automation.list")
    q = automation.strip().lower()
    hits = [x for x in items if q in (x["id"], x["name"].lower())] or [x for x in items if q and q in x["name"].lower()]
    if not hits:
        raise ToolError(f"No automation matches {automation!r}. Automations: {', '.join(x['name'] for x in items) or 'none'}.")
    params = {"agent": None, "automation": None, "job": None, "automation": hits[0]["id"]}
    await h.call("ui.open", panel="automations", params=params)
    return {"opened": hits[0]["name"], "id": hits[0]["id"]}


def render_opened(result: dict, args: dict) -> str:
    return f"Opened the automation “{result['opened']}”."


async def run_automation(h, automation: str) -> dict:
    return await h.call("automation.run", automation=automation)


async def disable_automation(h, automation: str) -> dict:
    return await h.call("automation.enable", automation=automation, enabled=False)


async def details(h) -> list[dict]:
    return await h.call("automation.list")


async def save_automation(h, definition: dict, id: str = "") -> dict:
    return await h.call("automation.save", definition=definition, id=id)


async def enable_automation(h, automation: str, enabled: bool = True) -> dict:
    return await h.call("automation.enable", automation=automation, enabled=enabled)


async def delete_automation(h, automation: str) -> dict:
    return await h.call("automation.delete", automation=automation)


async def test_automation(h, automation: str) -> dict:
    return await h.call("automation.run", automation=automation, test=True)


async def automation_runs(h, automation: str) -> list[dict]:
    return await h.call("automation.history", automation=automation)


TEXT = {"type": "string"}

APP = App(
    id="automations",
    name="Automations",
    category="Assistant",
    icon="layers",
    description="When a new issue, email, Slack or Telegram message arrives, tell the owner or post it.",
    keywords=("automation", "automations", "automate", "workflow", "workflows", "whenever", "when i get", "each time", "every time",
              "agent", "every day", "every morning", "every weekday", "daily", "weekly", "recurring", "routine", "script", "cron"),
    uses={"ui.open": {"panel": ["automations"]}, "automation.*": {}, "agent.save": {}, "schedule.script": {}},
    tools=[
        Tool("create_automation", "Set up something to happen by itself. Give one of: task, command or watch.", create_automation, {
            "task": {"type": "string", "description": "a job in plain words, in the owner's words, like 'summarise my unread email'"},
            "command": {"type": "string", "description": "a shell command or script file to run"},
            "watch": {"type": "string", "enum": ["github_issue", "github_pr", "email", "slack_message", "telegram_message"],
                      "description": "act when one of these arrives"},
            "schedule": {"type": "string", "description": "for task or command, like 'every weekday at 10am'"},
            "name": TEXT,
            "repo": {"type": "string", "description": "owner/name, for github_issue"},
            "sender": {"type": "string", "description": "who the email is from"},
            "channel": {"type": "string", "description": "Slack channel or Telegram chat to watch"},
            "only_if": {"type": "string", "description": "condition to act, like 'it is assigned to me'"},
            "ask": {"type": "string", "description": "what to do with the item, like 'summarize it'"},
            "then": {"type": "string", "enum": ["notify", "slack", "telegram", "note"]},
            "post_to": {"type": "string", "description": "Slack channel or Telegram chat to post to"},
            "note": {"type": "string", "description": "note to add to"}}),
        Tool("list_automations", "List automations.", list_automations, render=render_list),
        Tool("open_automation", "Open one automation on screen in the Automations panel.", open_automation,
             {"automation": {"type": "string", "description": "words from its name"}}, ("automation",), render=render_opened),
        Tool("run_automation", "Run an existing automation now.", run_automation, ID, ("automation",)),
        Tool("disable_automation", "Turn an automation off.", disable_automation, ID, ("automation",)),
        Tool("details", "Full automations.", details, model=False),
        Tool("save_automation", "Save an automation.", save_automation, {"definition": {"type": "object"}, "id": TEXT},
             ("definition",), model=False),
        Tool("enable_automation", "Turn an automation back on.", enable_automation,
             {**ID, "enabled": {"type": "boolean", "description": "false turns it off"}}, ("automation",)),
        Tool("delete_automation", "Delete an automation.", delete_automation, ID, ("automation",), model=False),
        Tool("test_automation", "Try an automation without delivering anything.", test_automation, ID, ("automation",), model=False),
        Tool("automation_runs", "An automation's past runs.", automation_runs, ID, ("automation",), model=False),
    ],
)
