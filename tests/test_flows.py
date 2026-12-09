"""Flows: a trigger, then steps that can wait for a file. No network or model; the script is a real shell command."""
from __future__ import annotations

import os

import pytest

from atomic.core.api import App, Tool

from test_app_agents import fake_slack


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    async def nothing(*args):
        return False

    monkeypatch.setattr("atomic.core.notify.send_notification", nothing)
    monkeypatch.setattr("atomic.flows.SETTLE", 0)


def fake_github(srv, pulls):
    async def list_prs(h, repo: str = ""):
        return {"repo": repo, "pulls": pulls}

    srv.core.apps["github"] = App(id="github", name="GitHub", description="", keywords=("github",), uses={}, tools=[
        Tool("list_prs", "l", list_prs, {"repo": {"type": "string"}})])


async def call(srv, name, origin="owner", **args):
    value, _ = await srv.core.call_app_tool("agents", name, args, origin=origin)
    return value


def pr(number, title):
    return {"number": number, "title": title, "author": "sam", "draft": False, "branch": "feature"}


def definition(folder, steps, allow=()):
    return {"name": "PR review", "allow": list(allow), "flow": {"when": {"type": "github_pr", "repo": "me/app"}, "steps": steps}}


async def start(srv, steps, pulls, allow=()):
    """A flow turned on, which has noted the pull requests already there."""
    a = await call(srv, "save_agent", definition=definition(None, steps, allow))
    await call(srv, "enable_agent", agent=a["id"])
    await srv.flows.idle()
    return srv.agents.get(a["id"])


async def test_a_new_pull_request_runs_the_script_waits_for_its_report_and_posts_it(srv, tmp_path):
    state = fake_slack(srv)
    reports = tmp_path / "reports"
    reports.mkdir()
    pulls = [pr(1, "Old one")]
    fake_github(srv, pulls)
    a = await start(srv, [
        {"type": "notify", "text": "New pull request #{number}: {title}"},
        {"type": "script", "command": f"printf 'Looks fine for %s' \"$ATOMIC_TITLE\" > \"{reports}/pr-$ATOMIC_NUMBER.md\""},
        {"type": "wait_file", "folder": str(reports), "match": "pr-{number}.md"},
        {"type": "slack", "channel": "dev", "text": "PR Title:\n{title}\n\nPR Report:\n{report}"}], pulls, allow=["slack_send_message"])
    [view] = await call(srv, "details")
    assert a["apps"] == ["github", "slack"] and view["when"] == "when a new pull request arrives in me/app"
    assert srv.agents.runs(a["id"]) == []                  # what was there before is not news

    pulls.append(pr(2, "Fix $(echo pwned) & `id`"))
    assert await srv.flows.tick(a, force=True) == 1
    await srv.flows.idle()
    title = "Fix $(echo pwned) & `id`"                      # reached the script as text, never as code
    assert state["sent"] == [f"PR Title:\n{title}\n\nPR Report:\nLooks fine for {title}"]
    assert srv.bus.notifications()[0]["text"] == f"New pull request #2: {title}"
    [run] = srv.agents.runs(a["id"])
    assert run["status"] == "done" and run["cause"].startswith("New pull request: #2")

    assert await srv.flows.tick(a, force=True) == 0        # seen once
    await srv.flows.idle()
    assert len(state["sent"]) == 1


async def test_it_waits_for_a_report_written_after_the_pull_request_arrived(srv, tmp_path):
    fake_slack(srv)
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "pr-2.md").write_text("an old report")
    os.utime(reports / "pr-2.md", (1, 1))
    pulls = []
    fake_github(srv, pulls)
    a = await start(srv, [{"type": "wait_file", "folder": str(reports), "match": "pr-{number}.md", "as": "result"},
                          {"type": "notify", "text": "Report for #{number}: {result}"}], pulls)
    pulls.append(pr(2, "Add caching"))
    await srv.flows.tick(a, force=True)
    await srv.flows.idle()
    [run] = srv.agents.runs(a["id"])
    assert run["status"] == "waiting for a file" and run["finished"] is None
    assert srv.flows.state(a["id"])["open"] == 1

    (reports / "pr-3.md").write_text("another pull request's report")
    await srv.flows.tick(a)
    await srv.flows.idle()
    assert srv.agents.runs(a["id"])[0]["status"] == "waiting for a file"

    (reports / "pr-2.md").write_text("all good")             # written now, so it counts
    await srv.flows.tick(a)
    await srv.flows.idle()
    assert srv.agents.runs(a["id"])[0]["status"] == "done"
    assert srv.bus.notifications()[0]["text"] == "Report for #2: all good"


async def test_a_new_file_in_a_folder_starts_a_run_and_sending_asks_unless_allowed(srv, tmp_path):
    from conftest import approve_next

    state = fake_slack(srv)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "before.txt").write_text("x")
    a = await call(srv, "save_agent", definition={"flow": {"when": {"type": "file", "folder": str(inbox), "match": "*.txt"},
                                                           "steps": [{"type": "slack", "channel": "dev", "text": "{name}: {content}"}]}})
    await call(srv, "enable_agent", agent=a["id"])
    await srv.flows.idle()
    (inbox / "report.txt").write_text("hello")
    await srv.flows.tick(srv.agents.get(a["id"]))
    await approve_next(srv, False)
    await srv.flows.idle()
    assert state["sent"] == [] and srv.agents.runs(a["id"])[0]["status"] == "denied"


async def test_what_cannot_work_is_refused_and_off_ends_the_runs(srv, tmp_path):
    fake_slack(srv)
    pulls = []
    fake_github(srv, pulls)
    when = {"type": "github_pr", "repo": "me/app"}
    with pytest.raises(Exception, match=r"\{report\} is not available here"):
        await call(srv, "save_agent", definition={"flow": {"when": when, "steps": [{"type": "notify", "text": "{report}"}]}})
    with pytest.raises(Exception, match="would start itself"):
        await call(srv, "save_agent", definition={"flow": {"when": {"type": "slack_message", "channel": "Dev"},
                                                           "steps": [{"type": "slack", "channel": "dev", "text": "hi"}]}})
    with pytest.raises(Exception, match="owner/name"):
        await call(srv, "save_agent", definition={"flow": {"when": {"type": "github_pr", "repo": "app"}, "steps": [{"type": "notify", "text": "hi"}]}})

    with pytest.raises(Exception, match=r"Write \$ATOMIC_NUMBER instead"):
        await call(srv, "save_agent", definition={"flow": {"when": when, "steps": [{"type": "script", "command": "./review.sh --pr {number}"}]}})
    await call(srv, "save_agent", definition={"flow": {"when": when, "steps": [{"type": "script", "command": "echo ${HOME} \"$ATOMIC_NUMBER\""}]}})

    a = await start(srv, [{"type": "wait_file", "folder": str(tmp_path / "none"), "match": "*.md"}], pulls)
    pulls.append(pr(5, "x"))
    await srv.flows.tick(a, force=True)
    await srv.flows.idle()
    assert srv.flows.state(a["id"])["open"] == 1
    await call(srv, "enable_agent", agent=a["id"], enabled=False)
    assert srv.flows.state(a["id"])["open"] == 0 and srv.agents.runs(a["id"])[0]["status"] == "stopped"
    assert srv.core.timers.get("agent", f"{a['id']}:flow") is None
