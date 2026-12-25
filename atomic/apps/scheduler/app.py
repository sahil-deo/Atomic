"""Scheduler: shell commands and scripts that run on a schedule. Prompts on a schedule are agents.

Reminders tell the owner something; an agent or a script does something.
"""
from __future__ import annotations

from datetime import datetime

from atomic.core.api import App, Tool, human, parse_when, ToolError

WHEN = {"type": "string", "description": "the owner's words, like 'every weekday at 8', 'daily at 7am', 'every 2 hours' or 'tomorrow 9am'"}


def _view(j: dict, now: datetime) -> dict:
    out = {"id": j["id"], "name": j["name"], "when": j["when"], "paused": j["paused"], "does": j["command"]}
    if j.get("next_run") and not j["paused"]:
        out["next"] = human(datetime.fromtimestamp(j["next_run"], now.tzinfo), now)
    return out


async def schedule_script(h, command: str, when: str, name: str = "") -> dict:
    spec = parse_when(when, h.now())
    return await h.call("schedule.script", name=name or command[:40], command=command, schedule=spec)


async def list_jobs(h) -> list[dict]:
    now = h.now()
    return [_view(j, now) for j in await h.call("schedule.jobs")]


def render_jobs(result: list[dict], args: dict) -> str:
    if not result:
        return "No scheduled jobs."
    return "Scheduled jobs:\n" + "\n".join(
        f"- **{j['name']}** ({j['when']}){' paused' if j['paused'] else ''}" + (f", next {j['next']}" if j.get("next") else "")
        for j in result)


async def open_job(h, job: str) -> dict:
    items = await h.call("schedule.jobs")
    q = job.strip().lower()
    hits = [x for x in items if q in (x["id"], x["name"].lower())] or [x for x in items if q and q in x["name"].lower()]
    if not hits:
        raise ToolError(f"No job matches {job!r}. Jobs: {', '.join(x['name'] for x in items) or 'none'}.")
    params = {"agent": None, "automation": None, "job": None, "job": hits[0]["id"]}
    await h.call("ui.open", panel="automations", params=params)
    return {"opened": hits[0]["name"], "id": hits[0]["id"]}


def render_opened(result: dict, args: dict) -> str:
    return f"Opened the job “{result['opened']}”."


async def pause_job(h, job: str, resume: bool = False) -> dict:
    return await h.call("schedule.job_pause", job=job, paused=not resume)


async def delete_job(h, job: str) -> dict:
    return await h.call("schedule.job_delete", job=job)


async def job_runs(h, job: str) -> dict:
    return await h.call("schedule.job_runs", job=job)


async def run_job_now(h, job: str) -> dict:
    return await h.call("schedule.job_run_now", job=job)


async def update_job(h, job: str, name: str = "", does: str = "", when: str = "") -> dict:
    when_s = (when or "").strip()
    spec = None
    if when_s:
        current = next((x for x in await h.call("schedule.jobs") if x["id"] == job), None)
        if not current or when_s != current.get("when"):
            spec = parse_when(when_s, h.now())
    return await h.call("schedule.job_update", job=job, name=name or None, does=does or None, schedule=spec)


async def reschedule_job(h, job: str, when: str) -> dict:
    # Only the time: what a job runs is changed in the panel, where the owner sees the command.
    return await h.call("schedule.job_update", job=job, schedule=parse_when(when, h.now()))


APP = App(
    id="scheduler",
    name="Scheduler",
    category="Assistant",
    icon="clock",
    description="Shell commands and scripts that run on a schedule.",
    keywords=("scheduled job", "scheduled jobs", "scheduled script", "job", "jobs", "script", "scripts", "cron", "backup"),
    uses={"ui.open": {"panel": ["automations"]}, "schedule.script": {}, "schedule.jobs": {}, "schedule.job_pause": {}, "schedule.job_delete": {},
          "schedule.job_runs": {}, "schedule.job_run_now": {}, "schedule.job_update": {}},
    tools=[
        Tool("schedule_script", "Schedule a shell command or script to run on a schedule.", schedule_script,
             {"command": {"type": "string"}, "when": WHEN, "name": {"type": "string"}}, ("command", "when"), model=False),
        Tool("list_jobs", "List scheduled jobs.", list_jobs, render=render_jobs),
        Tool("open_job", "Open one scheduled job on screen in the Automations panel.", open_job,
             {"job": {"type": "string", "description": "words from its name"}}, ("job",), render=render_opened),
        Tool("pause_job", "Pause or resume a scheduled job.", pause_job,
             {"job": {"type": "string", "description": "words from the job's name"}, "resume": {"type": "boolean"}}, ("job",)),
        Tool("delete_job", "Delete a scheduled job.", delete_job, {"job": {"type": "string", "description": "words from the job's name"}}, ("job",)),
        Tool("job_runs", "A job's past runs.", job_runs, {"job": {"type": "string"}}, ("job",), model=False),
        Tool("run_job_now", "Run a scheduled job now.", run_job_now, {"job": {"type": "string", "description": "words from the job's name"}}, ("job",)),
        Tool("reschedule_job", "Change when a scheduled job runs.", reschedule_job,
             {"job": {"type": "string", "description": "words from the job's name"}, "when": WHEN}, ("job", "when")),
        Tool("update_job", "Update a scheduled job.", update_job,
             {"job": {"type": "string"}, "name": {"type": "string"}, "does": {"type": "string"}, "when": WHEN}, ("job",), model=False),
    ],
)
