"""Agents: give one a task and it stays on it. The engine is atomic/agents.py.

The model can add (turned off), list, run and turn off. Editing, turning on, answering and deleting belong to the owner.
"""
from __future__ import annotations

from atomic.core.api import App, Tool, ToolError

TEXT = {"type": "string"}
WHICH = {"type": "string", "description": "words from the agent's name"}
ID = {"agent": WHICH}


async def create_agent(h, task: str, name: str = "", schedule: str = "") -> dict:
    a = await h.call("agent.save", definition={"task": task, "name": name, "schedule": schedule})
    return {"name": a["name"], "runs": a["when"], "apps": a["apps"], "enabled": False,
            "next": "It is off. The owner checks it and turns it on in the Automations panel."}


async def list_agents(h) -> list[dict]:
    return [{"name": a["name"], "task": a["task"][:200], "runs": a["when"], "enabled": a["enabled"],
             "asking": a["question"] and a["question"]["text"]} for a in await h.call("agent.list")]


def render_list(result: list[dict], args: dict) -> str:
    if not result:
        return "No agents yet."
    return "Agents:\n" + "\n".join(
        f"- **{a['name']}**: {a['runs']}" + ("" if a["enabled"] else " (off)") + (f", asks: {a['asking']}" if a["asking"] else "")
        for a in result)


async def open_agent(h, agent: str) -> dict:
    items = await h.call("agent.list")
    q = agent.strip().lower()
    hits = [x for x in items if q in (x["id"], x["name"].lower())] or [x for x in items if q and q in x["name"].lower()]
    if not hits:
        raise ToolError(f"No agent matches {agent!r}. Agents: {', '.join(x['name'] for x in items) or 'none'}.")
    params = {"agent": None, "automation": None, "job": None, "agent": hits[0]["id"]}
    await h.call("ui.open", panel="automations", params=params)
    return {"opened": hits[0]["name"], "id": hits[0]["id"]}


def render_opened(result: dict, args: dict) -> str:
    return f"Opened the agent “{result['opened']}”."


async def message_agent(h, agent: str, message: str = "") -> dict:
    return await h.call("agent.tell", agent=agent, message=message)


async def disable_agent(h, agent: str) -> dict:
    return await h.call("agent.enable", agent=agent, enabled=False)


async def details(h) -> list[dict]:
    return await h.call("agent.list")


async def choices(h) -> list[dict]:
    return await h.call("agent.choices")


async def save_agent(h, definition: dict, id: str = "") -> dict:
    return await h.call("agent.save", definition=definition, id=id)


async def enable_agent(h, agent: str, enabled: bool = True) -> dict:
    return await h.call("agent.enable", agent=agent, enabled=enabled)


async def delete_agent(h, agent: str) -> dict:
    return await h.call("agent.delete", agent=agent)


async def answer_agent(h, agent: str, text: str) -> dict:
    return await h.call("agent.answer", agent=agent, text=text)


async def stop_agent(h, agent: str) -> dict:
    return await h.call("agent.stop", agent=agent)


async def agent_activity(h, agent: str) -> dict:
    return await h.call("agent.history", agent=agent)


APP = App(
    id="agents",
    name="Agents",
    category="Assistant",
    icon="bot",
    description="Dedicated agents that each stay on one task: ask, act, watch for replies and report.",
    keywords=("agent", "agents", "watcher", "assistant for", "every day", "every morning", "every weekday", "daily", "weekly", "recurring",
              "routine"),
    uses={"ui.open": {"panel": ["automations"]}, "agent.*": {}},
    tools=[
        Tool("create_agent", "Add an agent to do a task on a schedule, like summarising mail every morning, or a multi-step task.", create_agent, {
            "task": {"type": "string", "description": "everything it should do, in the owner's words"},
            "name": TEXT,
            "schedule": {"type": "string", "description": "when it starts, like 'every weekday at 10am'"}}, ("task",), model=False),
        Tool("list_agents", "List my agents.", list_agents, render=render_list),
        Tool("open_agent", "Open one agent on screen in the Automations panel.", open_agent,
             {"agent": {"type": "string", "description": "words from its name"}}, ("agent",), render=render_opened),
        Tool("message_agent", "Run an agent now, or pass it a message.", message_agent,
             {**ID, "message": TEXT}, ("agent",)),
        Tool("disable_agent", "Turn an agent off.", disable_agent, ID, ("agent",)),
        Tool("details", "Full agents.", details, model=False),
        Tool("choices", "Apps an agent can use.", choices, model=False),
        Tool("save_agent", "Save an agent.", save_agent, {"definition": {"type": "object"}, "id": TEXT}, ("definition",), model=False),
        Tool("enable_agent", "Turn an agent back on.", enable_agent, {**ID, "enabled": {"type": "boolean", "description": "false turns it off"}}, ("agent",)),
        Tool("delete_agent", "Delete an agent.", delete_agent, ID, ("agent",), model=False),
        Tool("answer_agent", "Answer a question an agent asked.", answer_agent, {**ID, "text": {"type": "string", "description": "the answer"}},
             ("agent", "text")),
        Tool("stop_agent", "Stop what an agent is doing right now.", stop_agent, ID, ("agent",)),
        Tool("agent_activity", "What an agent did.", agent_activity, ID, ("agent",), model=False),
    ],
)
