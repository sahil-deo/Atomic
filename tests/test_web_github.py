"""Web research and GitHub with outside services stubbed; the DuckDuckGo results page parser."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from atomic.connectors.search import parse_ddg
from conftest import approve_next, make_run

PAGE = """<html><head><title>Everest facts</title><script>var x=1</script></head><body><nav>Home | About</nav>
<p>At the summit of Mount Everest, water boils at about 70 degrees Celsius because the air pressure is so low.</p>
<p>Climbers melt snow for drinking water and cooking takes much longer at that altitude than at sea level.</p>
<footer>Copyright</footer></body></html>"""


@pytest.fixture
def web(srv, monkeypatch):
    from atomic.core import builtin
    fetched = []

    async def fake_search(q, n=8):
        return {"backend": "duckduckgo", "results": [{"title": "Everest", "url": "https://example.com/everest", "snippet": ""},
                                                     {"title": "Video", "url": "https://www.youtube.com/watch?v=1", "snippet": ""}]}

    def handler(req):
        fetched.append(str(req.url))
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})

    monkeypatch.setattr(srv.search, "search", fake_search)
    monkeypatch.setattr(builtin, "_http", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return fetched


async def test_research_returns_ranked_passages_with_url_and_date_and_caches_pages(srv, web):
    run = make_run(srv)
    r, ctx = await srv.core.call_app_tool("web", "research", {"question": "what temperature does water boil at on Everest?"}, run=run)
    assert r["passages"][0]["url"] == "https://example.com/everest" and "70 degrees" in r["passages"][0]["text"]
    assert r["passages"][0]["fetched"] == "2026-12-01"
    assert web == ["https://example.com/everest"]          # video sites skipped
    assert not ctx.undo                                     # caching is not a change to undo
    await srv.core.call_app_tool("web", "research", {"question": "boiling on Everest"}, run=make_run(srv))
    assert web == ["https://example.com/everest"]          # the second time comes from the cache
    assert {u["source"] for u in run.untrusted} == {"web.search", "net.fetch"}


async def test_read_page_extracts_the_main_text(srv, web):
    r, _ = await srv.core.call_app_tool("web", "read_page", {"url": "example.com/x"}, run=make_run(srv))
    assert r["title"] == "Everest facts" and "Copyright" not in r["text"] and "var x" not in r["text"]


def test_duckduckgo_results_page_is_parsed_and_ads_skipped():
    page = ('<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa&amp;rut=x">Example <b>A</b></a>'
            '<a class="result__snippet" href="x">About <b>a</b> thing</a>'
            '<a rel="nofollow" class="result__a" href="https://duckduckgo.com/y.js?ad=1">Ad</a>')
    assert parse_ddg(page) == [{"title": "Example A", "url": "https://example.com/a", "snippet": "About a thing"}]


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
        if p.endswith("/issues") and req.method == "POST":
            return httpx.Response(201, json={"number": 9, "html_url": "https://github.com/o/r/issues/9"})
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
