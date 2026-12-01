"""Scheduler: jobs that do something on a schedule. A task is a prompt the agent runs; a script is a command.

Reminders tell the owner something; the scheduler does something.
"""
from __future__ import annotations

from datetime import datetime

from atomic.core.api import App, Tool, human, parse_when

WHEN = {"type": "string", "description": "the owner's words, like 'every weekday at 8', 'daily at 7am', 'every 2 hours' or 'tomorrow 9am'"}


def _view(j: dict, now: datetime) -> dict:
    out = {"id": j["id"], "name": j["name"], "kind": "task" if j["kind"] == "agent" else "script", "when": j["when"], "paused": j["paused"]}
    out["does"] = j.get("prompt") or j.get("command")
    if j.get("next_run") and not j["paused"]:
        out["next"] = human(datetime.fromtimestamp(j["next_run"], now.tzinfo), now)
    return out


async def schedule_task(h, prompt: str, when: str, name: str = "") -> dict:
    spec = parse_when(when, h.now())
    return await h.call("schedule.task", name=name or prompt[:40], prompt=prompt, schedule=spec)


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
        f"- **{j['name']}** ({j['kind']}, {j['when']}){' paused' if j['paused'] else ''}" + (f", next {j['next']}" if j.get("next") else "")
        for j in result)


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


APP = App(
    id="scheduler",
    name="Scheduler",
    icon="clock",
    description="Jobs on a schedule: prompts the agent runs, or scripts.",
    keywords=("scheduled job", "scheduled jobs", "job", "jobs", "every", "script", "every day", "every morning", "every weekday", "daily", "weekly", "cron", "automate",
              "recurring", "routine"),
    uses={"schedule.task": {}, "schedule.script": {}, "schedule.jobs": {}, "schedule.job_pause": {}, "schedule.job_delete": {},
          "schedule.job_runs": {}, "schedule.job_run_now": {}, "schedule.job_update": {}},
    tools=[
        Tool("schedule_task", "Schedule a prompt for the agent to do on a schedule, like summarising mail every morning.", schedule_task,
             {"prompt": {"type": "string", "description": "what the agent should do each time"}, "when": WHEN, "name": {"type": "string"}},
             ("prompt", "when")),
        Tool("schedule_script", "Schedule a shell command or script to run on a schedule.", schedule_script,
             {"command": {"type": "string"}, "when": WHEN, "name": {"type": "string"}}, ("command", "when")),
        Tool("list_jobs", "List scheduled jobs.", list_jobs, render=render_jobs),
        Tool("pause_job", "Pause or resume a scheduled job.", pause_job,
             {"job": {"type": "string", "description": "words from the job's name"}, "resume": {"type": "boolean"}}, ("job",)),
        Tool("delete_job", "Delete a scheduled job.", delete_job, {"job": {"type": "string", "description": "words from the job's name"}}, ("job",)),
        Tool("job_runs", "A job's past runs.", job_runs, {"job": {"type": "string"}}, ("job",), model=False),
        Tool("run_job_now", "Run a job now.", run_job_now, {"job": {"type": "string"}}, ("job",), model=False),
        Tool("update_job", "Update a scheduled job.", update_job,
             {"job": {"type": "string"}, "name": {"type": "string"}, "does": {"type": "string"}, "when": WHEN}, ("job",), model=False),
    ],
)
