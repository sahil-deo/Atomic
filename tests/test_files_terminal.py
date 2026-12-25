"""Files and Terminal: main paths, approvals with diffs and commands, command classes, folder limits."""
from __future__ import annotations

import asyncio
import sys

import pytest

from atomic.core.errors import Denied
from atomic.core.shell import classify
from conftest import approve_next, make_run


async def test_list_read_and_search_files_run_at_once(srv, tmp_path):
    shared = tmp_path / "shared"
    (shared / "notes.txt").write_text("buy milk\ncall Sam")
    (shared / "sub").mkdir()
    (shared / "sub" / "plan.md").write_text("the plan: milk first")
    core = srv.core
    r, _ = await core.call_app_tool("files", "list_files", {}, run=make_run(srv))
    assert [i["name"] for i in r["items"]] == ["sub/", "notes.txt"]
    r, _ = await core.call_app_tool("files", "read_file", {"path": "notes.txt"}, run=make_run(srv))
    assert r["text"].startswith("buy milk")
    r, _ = await core.call_app_tool("files", "search_files", {"query": "milk", "in_content": True}, run=make_run(srv))
    assert sorted(h["path"].split("/")[-1] for h in r["hits"]) == ["notes.txt", "plan.md"]


async def test_writing_a_file_shows_a_diff_and_waits(srv, tmp_path):
    f = tmp_path / "shared" / "a.txt"
    f.write_text("one\n")
    task = asyncio.ensure_future(srv.core.call_app_tool("files", "write_file", {"path": str(f), "text": "two\n"}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert "-one" in card["detail"]["diff"] and "+two" in card["detail"]["diff"]
    await task
    assert f.read_text() == "two\n"


async def test_deleting_goes_to_the_trash_after_a_card(srv, tmp_path, monkeypatch):
    trashed = []
    import send2trash
    monkeypatch.setattr(send2trash, "send2trash", lambda p: trashed.append(p))
    f = tmp_path / "shared" / "old.txt"
    f.write_text("x")
    task = asyncio.ensure_future(srv.core.call_app_tool("files", "delete_file", {"path": str(f)}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["effect"] == "delete"
    await task
    assert trashed == [str(f.resolve())]


async def test_files_outside_the_shared_folders_are_refused(srv, tmp_path):
    (tmp_path / "private.txt").write_text("secret")
    with pytest.raises(Denied, match="outside"):
        await srv.core.call_app_tool("files", "read_file", {"path": str(tmp_path / "private.txt")}, run=make_run(srv))


@pytest.mark.parametrize("cmd,cls", [
    ("ls -la", "read"), ("git status", "read"), ("cat a.txt | grep x", "read"), ("cd src && ls", "read"),
    ("git log --oneline | head -5", "read"), ("grep security notes.txt", "read"),
    ("rm -rf build", "approve"), ("npm install", "approve"), ("echo hi > f.txt", "approve"), ("curl https://example.com", "approve"),
    ("find . -delete", "approve"), ("python3 script.py", "approve"), ("git push", "approve"), ("ls $(pwd)", "approve"),
    ("rm -rf ~", "refuse"), ("sudo ls", "refuse"), ("dd if=/dev/zero of=/dev/disk0", "refuse"),
])
def test_posix_command_classes(cmd, cls):
    assert classify(cmd, "posix")["class"] == cls


@pytest.mark.parametrize("cmd,cls", [
    ("Get-ChildItem", "read"), ("Get-Content a.txt | Select-String foo", "read"), ("git status", "read"),
    ("Remove-Item -Recurse build", "approve"), ("Set-Content f.txt hi", "approve"), ("iwr https://example.com", "approve"),
    ("Format-Volume -DriveLetter D", "refuse"), ("Remove-Item -Recurse $HOME", "refuse"),
])
def test_powershell_command_classes(cmd, cls):
    assert classify(cmd, "powershell")["class"] == cls


@pytest.mark.skipif(sys.platform == "win32", reason="posix shell commands")
async def test_read_only_commands_run_at_once_and_others_ask(srv, tmp_path):
    (tmp_path / "shared" / "hello.txt").write_text("hi")
    r, _ = await srv.core.call_app_tool("terminal", "run_command", {"command": "ls"}, run=make_run(srv))
    assert "hello.txt" in r["output"] and r["exit_code"] == 0
    task = asyncio.ensure_future(srv.core.call_app_tool("terminal", "run_command", {"command": "touch made.txt"}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["detail"]["command"] == "touch made.txt" and card["effect"] == "exec"
    await task
    assert (tmp_path / "shared" / "made.txt").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="posix shell commands")
async def test_a_read_only_command_reaching_outside_the_folders_asks(srv, tmp_path):
    (tmp_path / "outside.txt").write_text("x")
    task = asyncio.ensure_future(srv.core.call_app_tool("terminal", "run_command", {"command": f"cat {tmp_path / 'outside.txt'}"}, run=make_run(srv)))
    card = await approve_next(srv, False)
    assert "outside the allowed folders" in " ".join(card["detail"]["warnings"])
    with pytest.raises(Denied):
        await task


async def test_refused_commands_never_run(srv):
    with pytest.raises(Denied, match="admin rights"):
        await srv.core.call_app_tool("terminal", "run_command", {"command": "sudo rm -rf /tmp/x"}, run=make_run(srv))


@pytest.mark.skipif(sys.platform == "win32", reason="posix shell commands")
async def test_the_open_project_does_not_move_the_terminal(srv, tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    pid = srv.core.projects.add(str(proj))["id"]
    r, _ = await srv.core.call_app_tool("terminal", "run_command", {"command": "pwd"}, run=make_run(srv, project=pid))
    assert r["output"].strip() == str((tmp_path / "shared").resolve())
    r, _ = await srv.core.call_app_tool("terminal", "run_command", {"command": "pwd", "folder": str(proj)}, run=make_run(srv, project=pid))
    assert r["output"].strip() == str(proj.resolve())


async def test_list_files_says_when_the_folder_is_the_top(srv, tmp_path):
    (tmp_path / "shared" / "sub").mkdir()
    async def top(folder):
        r, _ = await srv.core.call_app_tool("files", "list_files", {"folder": folder}, run=make_run(srv))
        return r["top"]
    assert await top("") is True
    assert await top("sub") is False
