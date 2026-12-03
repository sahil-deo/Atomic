"""Scheduled scripts, run by Atomic's own scheduler (core.timers): they survive restarts and missed runs run once on start.

Creating or changing one shows the exact command for approval. Output and exit code are kept per run. Prompts on a
schedule are agents (atomic/agents.py).
"""
from __future__ import annotations

import asyncio
import time

from .core.errors import ToolError
from .core.notify import notify_owner
from .core.registry import CoreTool
from .core.shell import argv, classify, default_shell
from .core.timers import describe, validate
from .db import new_id

SCHEMA = """
CREATE TABLE IF NOT EXISTS job_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT NOT NULL, started REAL NOT NULL, finished REAL, status TEXT NOT NULL,
  exit_code INTEGER, output TEXT, conversation TEXT, missed INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS job_runs_job ON job_runs(job, id);
"""
OWNER = "job"


class Jobs:
    def __init__(self, srv):
        self.srv = srv
        self.db = srv.db
        self.db.conn.executescript(SCHEMA)
        self.timers = srv.core.timers

    def all(self, project: str | None = None, everything: bool = True) -> list[dict]:
        rows = self.timers.list(OWNER)
        out = []
        for r in rows:
            if r["payload"].get("kind") != "script":
                continue   # a scheduled prompt that could not be converted to an agent
            j = {"id": r["key"], **r["payload"], "schedule": r["schedule"], "when": r["describe"], "paused": r["paused"],
                 "next_run": r["next_run"], "last_run": r["last_run"], "project": r["project"]}
            if everything or (j["project"] or None) == (project or None):
                out.append(j)
        return out

    def find(self, ref: str) -> dict:
        jobs = self.all()
        ref_l = (ref or "").lower().strip()
        for j in jobs:
            if j["id"] == ref_l:
                return j
        hits = [j for j in jobs if ref_l and ref_l in j["name"].lower()] or [j for j in jobs if ref_l and ref_l in j["command"].lower()]
        if not hits:
            raise ToolError(f"No job matches {ref!r}. Jobs: {', '.join(j['name'] for j in jobs) or 'none'}.")
        return hits[0]

    def runs(self, job: str, limit: int = 20) -> list[dict]:
        return self.db.q("SELECT * FROM job_runs WHERE job=? ORDER BY id DESC LIMIT ?", (job, limit))

    # firing

    async def fire(self, row: dict, missed: bool) -> None:
        j = {"id": row["key"], **row["payload"], "project": row["project"]}
        rid = self.db.x("INSERT INTO job_runs (job, started, status, missed) VALUES (?,?,?,?)", (j["id"], time.time(), "running", int(missed)))
        self.srv.bus.publish("jobs")
        await self._script(j, rid)

    async def _script(self, j: dict, rid: int) -> None:
        kind, path = default_shell()
        folders = self.srv.core.projects.folders(j["project"])
        cwd = str(folders[0]) if folders else None
        try:
            proc = await asyncio.create_subprocess_exec(*argv(j["command"], kind, path), cwd=cwd, stdin=asyncio.subprocess.DEVNULL,
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            out, _ = await asyncio.wait_for(proc.communicate(), j.get("timeout", 600))
            code, status = proc.returncode, ("done" if proc.returncode == 0 else "failed")
        except asyncio.TimeoutError:
            proc.kill()
            out, code, status = b"Stopped: it ran longer than allowed.", None, "failed"
        except OSError as e:
            out, code, status = str(e).encode(), None, "failed"
        self.db.x("UPDATE job_runs SET finished=?, status=?, exit_code=?, output=? WHERE id=?",
                  (time.time(), status, code, (out or b"").decode("utf-8", "replace")[-50000:], rid))
        if status == "failed":
            await notify_owner(self.srv.bus, f"Atomic: {j['name']} failed", f"exit code {code}", app="automations")
            self.srv.bus.publish("notification", title=f"{j['name']} failed", text=f"exit code {code}")
        self.srv.bus.publish("jobs")


def setup(srv) -> None:
    jobs = Jobs(srv)
    srv.jobs = jobs
    srv.jobs_fire = jobs.fire
    reg = srv.core.registry

    def _new(ctx, kind: str, name: str, schedule: dict, payload: dict) -> dict:
        validate(schedule)
        jid = "j" + new_id()[:8]
        row = srv.core.timers.set(OWNER, jid, schedule, {"kind": kind, "name": name.strip() or kind, **payload}, ctx.project)

        async def undo():
            srv.core.timers.cancel(OWNER, jid)
            srv.bus.publish("jobs")

        ctx.add_undo(f"Scheduled {name} {row['describe']}", undo)
        srv.bus.publish("jobs")
        return {"id": jid, "name": name, "when": row["describe"]}

    async def script(ctx, name: str, command: str, schedule: dict):
        c = classify(command)
        if c["class"] == "refuse":
            raise ToolError(c["reason"])
        return _new(ctx, "script", name, schedule, {"command": command})

    async def script_detail(args: dict) -> dict:
        return {"command": args.get("command", ""), "fields": {"Runs": describe(args.get("schedule") or {}) if args.get("schedule") else "?"},
                "warnings": classify(args.get("command", ""))["warnings"]}

    async def listing(ctx):
        return jobs.all(ctx.project, everything=ctx.project is None)

    async def pause(ctx, job: str, paused: bool = True):
        j = jobs.find(job)
        srv.core.timers.pause(OWNER, j["id"], paused)

        async def undo():
            srv.core.timers.pause(OWNER, j["id"], not paused)
            srv.bus.publish("jobs")

        ctx.add_undo(f"{'Paused' if paused else 'Resumed'} {j['name']}", undo)
        srv.bus.publish("jobs")
        return {"job": j["name"], "paused": paused}

    async def delete(ctx, job: str):
        j = jobs.find(job)
        before = srv.core.timers.get(OWNER, j["id"])
        srv.core.timers.cancel(OWNER, j["id"])

        async def undo():
            srv.core.timers.restore(before)
            srv.bus.publish("jobs")

        ctx.add_undo(f"Deleted {j['name']}", undo)
        srv.bus.publish("jobs")
        return {"deleted": j["name"]}

    async def runs(ctx, job: str):
        j = jobs.find(job)
        return {"job": j["name"], "runs": jobs.runs(j["id"])}

    async def run_now(ctx, job: str):
        j = jobs.find(job)
        row = srv.core.timers.get(OWNER, j["id"])
        asyncio.ensure_future(jobs.fire(row, False))
        return {"started": j["name"]}

    async def update(ctx, job: str, name: str | None = None, does: str | None = None, schedule: dict | None = None):
        j = jobs.find(job)
        before = srv.core.timers.get(OWNER, j["id"])
        spec = validate(schedule) if schedule is not None else before["schedule"]
        new_does = (does.strip() if does is not None else "") or before["payload"]["command"]
        if does is not None:
            c = classify(new_does)
            if c["class"] == "refuse":
                raise ToolError(c["reason"])
        new_name = (name.strip() if name is not None else "") or j["name"]
        payload = {**before["payload"], "name": new_name, "command": new_does}
        row = srv.core.timers.set(OWNER, j["id"], spec, payload, before["project"])
        if before["paused"]:
            srv.core.timers.pause(OWNER, j["id"], True)

        async def undo():
            srv.core.timers.restore(before)
            srv.bus.publish("jobs")

        ctx.add_undo(f"Updated {new_name}", undo)
        srv.bus.publish("jobs")
        return {"id": j["id"], "name": new_name, "when": row["describe"]}

    reg.add(CoreTool("schedule.script", "exec", script, describe="Schedule a script: {name}", detail=script_detail))
    reg.add(CoreTool("schedule.jobs", "read", listing))
    reg.add(CoreTool("schedule.job_pause", "write", pause, reversible=True, describe="Pause {job}"))
    reg.add(CoreTool("schedule.job_delete", "write", delete, reversible=True, describe="Delete the job {job}"))
    reg.add(CoreTool("schedule.job_runs", "read", runs))
    reg.add(CoreTool("schedule.job_run_now", "exec", run_now, describe="Run {job} now"))
    reg.add(CoreTool("schedule.job_update", "write", update, reversible=True, describe="Update {job}"))
