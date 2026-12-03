"""Scheduled scripts ask on creation and keep output per run."""
from __future__ import annotations

import asyncio
import sys

import pytest

from conftest import approve_next, make_run


async def test_creating_a_script_job_shows_the_exact_command(srv):
    task = asyncio.ensure_future(srv.core.call_app_tool("automations", "create_automation", {"command": "echo backup done", "schedule": "daily at 2am"}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["detail"]["command"] == "echo backup done" and card["detail"]["fields"]["Runs"] == "daily at 02:00"
    job, _ = await task
    assert job["runs"] == "daily at 02:00"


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


async def test_pause_delete_and_update_can_be_undone(srv):
    async def call(tool, **args):
        return await srv.core.call_app_tool("scheduler", tool, args, origin="owner")

    job, _ = await call("schedule_script", name="Backup", command="echo a", when="daily at 7")
    updated, ctx = await call("update_job", job=job["id"], name="Copy", does="echo b", when=job["when"])
    assert updated["when"] == job["when"] and srv.jobs.all()[0]["command"] == "echo b"
    await srv.core.undo.undo(ctx.undo[0])
    assert srv.jobs.all()[0]["name"] == "Backup" and srv.jobs.all()[0]["command"] == "echo a"
    _, ctx = await call("delete_job", job="backup")
    assert srv.jobs.all() == []
    await srv.core.undo.undo(ctx.undo[0])
    assert [j["name"] for j in srv.jobs.all()] == ["Backup"]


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
