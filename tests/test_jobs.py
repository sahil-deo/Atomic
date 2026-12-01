"""Scheduled jobs: agentic tasks post a conversation, scripts ask on creation and keep output per run."""
from __future__ import annotations

import asyncio
import sys
from datetime import timedelta

import pytest

from conftest import NOW, FakeProvider, approve_next, make_run


async def test_creating_a_script_job_shows_the_exact_command(srv):
    task = asyncio.ensure_future(srv.core.call_app_tool("scheduler", "schedule_script", {"command": "echo backup done", "when": "daily at 2am"}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["detail"]["command"] == "echo backup done" and card["detail"]["fields"]["Runs"] == "daily at 02:00"
    job, _ = await task
    assert job["when"] == "daily at 02:00"


async def test_a_task_job_runs_the_agent_and_posts_a_conversation(srv, monkeypatch):
    from atomic.apps.scheduler.app import render_jobs
    prov = FakeProvider(["You have 2 unread emails."])
    monkeypatch.setattr(srv.runs, "provider", lambda mid: prov)
    job, _ = await srv.core.call_app_tool("scheduler", "schedule_task", {"prompt": "summarise my unread mail", "when": "every weekday at 8"},
                                          run=make_run(srv))
    jobs, _ = await srv.core.call_app_tool("scheduler", "list_jobs", {}, run=make_run(srv))
    assert "summarise my unread mail" in jobs[0]["does"] and "next tomorrow 08:00" in render_jobs(jobs, {})
    srv.clock["now"] = NOW + timedelta(days=1, hours=-2, minutes=1)   # Wednesday 08:31
    assert await srv.core.timers.tick() == 1
    for _ in range(100):
        await asyncio.sleep(0.01)
        runs = srv.jobs.runs(job["id"])
        if runs and runs[0]["status"] != "running":
            break
    assert runs[0]["status"] == "done" and runs[0]["output"] == "You have 2 unread emails."
    conv = srv.db.conversation(runs[0]["conversation"])
    assert conv["title"].startswith(job["name"])
    assert [m["role"] for m in srv.db.messages(conv["id"])] == ["user", "assistant"]


@pytest.mark.skipif(sys.platform == "win32", reason="posix shell")
async def test_a_script_job_keeps_output_and_exit_code(srv):
    job, _ = await srv.core.call_app_tool("scheduler", "schedule_script", {"command": "echo hi; exit 3", "when": "every 2 hours"}, origin="owner")
    await srv.core.call_app_tool("scheduler", "run_job_now", {"job": job["id"]}, origin="owner")
    for _ in range(200):
        await asyncio.sleep(0.01)
        runs = srv.jobs.runs(job["id"])
        if runs and runs[0]["status"] != "running":
            break
    assert runs[0]["status"] == "failed" and runs[0]["exit_code"] == 3 and runs[0]["output"].strip() == "hi"


async def test_pause_and_delete_can_be_undone(srv):
    job, _ = await srv.core.call_app_tool("scheduler", "schedule_task", {"prompt": "check the weather", "when": "daily at 7"}, origin="owner")
    _, ctx = await srv.core.call_app_tool("scheduler", "delete_job", {"job": "weather"}, run=make_run(srv))
    assert srv.jobs.all() == []
    await srv.core.undo.undo(ctx.undo[0])
    assert [j["name"] for j in srv.jobs.all()] == ["check the weather"]


async def test_update_job_updates_fields_and_preserves_schedule_when_unchanged(srv):
    job, _ = await srv.core.call_app_tool("scheduler", "schedule_task", {"name": "Morning", "prompt": "check mail", "when": "every weekday at 8"}, origin="owner")
    updated, ctx = await srv.core.call_app_tool("scheduler", "update_job", {"job": job["id"], "name": "Mail digest", "does": "summarize mail", "when": job["when"]}, origin="owner")
    assert updated["name"] == "Mail digest" and updated["when"] == job["when"]
    assert srv.jobs.all()[0]["prompt"] == "summarize mail"
    await srv.core.undo.undo(ctx.undo[0])
    assert srv.jobs.all()[0]["name"] == "Morning" and srv.jobs.all()[0]["prompt"] == "check mail"


async def test_reading_a_credentials_folder_asks_even_inside_a_shared_folder(srv, tmp_path):
    ssh = tmp_path / "shared" / ".ssh"
    ssh.mkdir()
    (ssh / "id_rsa").write_text("KEY")
    task = asyncio.ensure_future(srv.core.call_app_tool("files", "read_file", {"path": str(ssh / "id_rsa")}, run=make_run(srv)))
    card = await approve_next(srv, False)
    assert "reads keys or credentials" in card["detail"]["warnings"]
    from atomic.core.errors import Denied
    with pytest.raises(Denied):
        await task
