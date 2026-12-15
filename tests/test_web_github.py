"""GitHub with outside services stubbed."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from conftest import approve_next, make_run


@pytest.fixture
def gh(srv):
    calls = []

    def handler(req):
        body = json.loads(req.content) if req.content else None
        calls.append((req.method, req.url.path, body))
        p = req.url.path
        if p.endswith("/issues") and req.method == "GET":
            return httpx.Response(200, json=[{"number": 7, "title": "Crash on start", "state": "open", "user": {"login": "sam"}, "labels": [{"name": "bug"}]},
                                             {"number": 8, "title": "A PR", "state": "open", "pull_request": {}, "user": {"login": "x"}}])
        if p.endswith("/pulls/3") and req.method == "GET":
            return httpx.Response(200, json={"number": 3, "title": "Fix crash", "state": "open", "user": {"login": "sam"}})
        if p.endswith("/merge"):
            return httpx.Response(200, json={"merged": True, "message": "Pull Request successfully merged"})
        if p.endswith("/issues/7") and req.method == "PATCH":
            return httpx.Response(200, json={"number": 7, "title": "Crash on start", "state": body["state"]})
        if p.endswith("/issues") and req.method == "POST":
            return httpx.Response(201, json={"number": 9, "html_url": "https://github.com/o/r/issues/9"})
        if p == "/user/starred" and req.method == "GET":
            return httpx.Response(200, json=[{"full_name": "cool/lib", "private": False, "stargazers_count": 42, "language": "Python", "description": "Helpful library", "html_url": "https://github.com/cool/lib"}])
        if p == "/repos/cool/lib" and req.method == "GET":
            return httpx.Response(200, json={"full_name": "cool/lib", "private": False, "stargazers_count": 42, "forks_count": 5, "language": "Python", "default_branch": "main", "description": "Helpful library", "html_url": "https://github.com/cool/lib"})
        if p == "/repos/cool/lib/readme" and req.method == "GET":
            import base64
            encoded = base64.b64encode(b"# Cool Lib\n\nHello README!").decode()
            return httpx.Response(200, json={"path": "README.md", "encoding": "base64", "content": encoded, "html_url": "https://github.com/cool/lib/blob/main/README.md"})
        return httpx.Response(404, json={"message": "Not Found"})

    srv.github.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    srv.core.secrets.set("github:token", "t")
    srv.settings.set({"default_repo": "o/r"}, "apps", "github")
    return calls


async def test_github_lists_issues_without_prs_and_creates_with_a_card(srv, gh):
    from atomic.apps.github.app import render_issues
    r, _ = await srv.core.call_app_tool("github", "list_issues", {}, run=make_run(srv))
    assert render_issues(r, {}) == "Issues in o/r:\n- #7 Crash on start [bug]"
    task = asyncio.ensure_future(srv.core.call_app_tool("github", "create_issue", {"title": "Docs typo", "body": "fix it"}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["text"] == "Open an issue in o/r: Docs typo" and card["detail"]["body"] == "fix it"
    assert (await task)[0]["created"] == 9


async def test_merging_asks_with_the_pr_title_and_cannot_be_always_allowed_after_untrusted_reads(srv, gh):
    run = make_run(srv)
    task = asyncio.ensure_future(srv.core.call_app_tool("github", "merge_pr", {"number": 3}, run=run))
    card = await approve_next(srv, True)
    assert card["effect"] == "send" and card["detail"]["fields"]["Pull request"] == "#3 Fix crash"
    assert card["untrusted"]                     # it read the PR first
    assert (await task)[0]["merged"] is True


async def test_github_starred_readme_and_saved_repos(srv, gh):
    from atomic.apps.github.app import render_readme, render_repos
    starred, _ = await srv.core.call_app_tool("github", "starred_repos", {}, run=make_run(srv))
    assert starred[0]["name"] == "cool/lib" and starred[0]["stars"] == 42
    assert "**cool/lib**" in render_repos(starred, {})

    rm, _ = await srv.core.call_app_tool("github", "read_readme", {"repo": "cool/lib"}, run=make_run(srv))
    assert "# Cool Lib" in rm["content"] and "Hello README!" in render_readme(rm, {})

    saved, _ = await srv.core.call_app_tool("github", "save_repo", {"repo": "https://github.com/cool/lib"}, origin="owner")
    assert saved["name"] == "cool/lib" and saved["stars"] == 42
    listed, _ = await srv.core.call_app_tool("github", "saved_repos", {}, run=make_run(srv))
    assert [r["name"] for r in listed] == ["cool/lib"]

    await srv.core.call_app_tool("github", "unsave_repo", {"repo": "cool/lib"}, origin="owner")
    assert (await srv.core.call_app_tool("github", "saved_repos", {}, run=make_run(srv)))[0] == []
