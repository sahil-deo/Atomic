"""Google connector, Gmail and Calendar against a stubbed Google API."""
from __future__ import annotations

import asyncio
import base64
import json

import httpx
import pytest

from atomic.connectors.google import SCOPES
from conftest import approve_next, make_run

B64 = lambda s: base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


class FakeGoogle:
    def __init__(self):
        self.requests: list[tuple[str, str, dict | None]] = []
        self.events = [
            {"id": "e1", "summary": "Stand-up", "start": {"dateTime": "2026-12-01T09:30:00+01:00"}, "end": {"dateTime": "2026-12-01T10:00:00+01:00"}},
            {"id": "e2", "summary": "Lunch with Sam", "start": {"dateTime": "2026-12-01T12:30:00+01:00"}, "end": {"dateTime": "2026-12-01T13:30:00+01:00"}},
        ]

    def __call__(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content and req.headers.get("content-type", "").startswith("application/json") else None
        url = str(req.url)
        self.requests.append((req.method, url, body))
        if url.startswith("https://oauth2.googleapis.com/token"):
            return httpx.Response(200, json={"access_token": "AT", "expires_in": 3600})
        if "gmail" in url:
            if req.method == "GET" and url.split("?")[0].endswith("/messages"):
                return httpx.Response(200, json={"messages": [{"id": "m1"}]})
            if req.method == "GET" and "/messages/m1" in url:
                return httpx.Response(200, json={"id": "m1", "threadId": "t1", "snippet": "Are we still on?", "labelIds": ["INBOX", "UNREAD"],
                                                 "payload": {"mimeType": "text/plain", "body": {"data": B64("Are we still on for Friday?")},
                                                             "headers": [{"name": "From", "value": "Sam <sam@example.com>"}, {"name": "Subject", "value": "Friday"},
                                                                         {"name": "Date", "value": "Tue, 1 Dec 2026 08:00"}, {"name": "Message-ID", "value": "<abc@x>"}]}})
            if url.endswith("/messages/send"):
                return httpx.Response(200, json={"id": "sent1", "threadId": "t1"})
            if "/modify" in url:
                return httpx.Response(200, json={"id": "m1"})
        if "calendar" in url:
            if req.method == "GET":
                return httpx.Response(200, json={"items": self.events})
            if req.method == "POST":
                return httpx.Response(200, json={"id": "new", **body})
            if req.method == "DELETE":
                return httpx.Response(204)
        return httpx.Response(404, json={"error": {"message": "not stubbed"}})


@pytest.fixture
def google(srv):
    fake = FakeGoogle()
    srv.google.http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    srv.settings.set("cid", "google", "client_id")
    srv.core.secrets.set("google:me@example.com", "refresh")
    srv.db.kv_set("google_accounts", [{"email": "me@example.com", "scopes": [SCOPES["google.gmail.modify"], SCOPES["google.gmail.send"],
                                                                             SCOPES["google.gmail.draft"], SCOPES["google.calendar.write"]]}])
    return fake


async def test_search_and_read_mail_mark_the_run_untrusted(srv, google):
    run = make_run(srv)
    found, _ = await srv.core.call_app_tool("gmail", "search_mail", {"query": "from:sam"}, run=run)
    assert found[0]["subject"] == "Friday" and found[0]["unread"]
    msg, _ = await srv.core.call_app_tool("gmail", "read_mail", {"id": "m1"}, run=run)
    assert msg["body"] == "Are we still on for Friday?"
    assert run.untrusted and run.untrusted[0]["source"] == "google.gmail.read"
    assert all("Bearer" not in json.dumps(v) for v in msg.values())   # apps never see tokens


async def test_a_reply_shows_its_real_fields_on_the_card_before_sending(srv, google):
    task = asyncio.ensure_future(srv.core.call_app_tool("gmail", "send_mail", {"reply_to": "m1", "body": "Yes, see you then."}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["text"] == "Send an email to Sam <sam@example.com>: Re: Friday"
    assert card["detail"]["body"] == "Yes, see you then."
    r, _ = await task
    assert r["sent"]
    sent = next(b for m, u, b in google.requests if u.endswith("/messages/send"))
    raw = base64.urlsafe_b64decode(sent["raw"] + "==").decode()
    assert "In-Reply-To: <abc@x>" in raw and sent["threadId"] == "t1"


async def test_archiving_asks_and_changes_only_labels(srv, google):
    task = asyncio.ensure_future(srv.core.call_app_tool("gmail", "archive_mail", {"id": "m1"}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["text"] == "Archive a message"
    await task
    assert any(u.endswith("/messages/m1/modify") and b == {"removeLabelIds": ["INBOX"]} for _, u, b in google.requests)


async def test_a_missing_permission_says_how_to_grant_it(srv, google):
    srv.db.kv_set("google_accounts", [{"email": "me@example.com", "scopes": [SCOPES["google.calendar.read"]]}])
    from atomic.core.errors import ToolError
    with pytest.raises(ToolError, match="has not given Atomic this permission"):
        await srv.core.call_app_tool("gmail", "search_mail", {}, run=make_run(srv))


async def test_calendar_lists_finds_free_time_and_creates_with_a_card(srv, google):
    from atomic.apps.gcal.app import render_events
    r, _ = await srv.core.call_app_tool("gcal", "list_events", {"day": "today"}, run=make_run(srv))
    assert [e["title"] for e in r["events"]] == ["Stand-up", "Lunch with Sam"]
    assert "**today 09:30–10:00** Stand-up" in render_events(r, {})
    free, _ = await srv.core.call_app_tool("gcal", "find_free_time", {"day": "today", "minutes": 60}, run=make_run(srv))
    assert free["free"] == ["today 10:30–12:30", "today 13:30–18:00"]   # from now (10:30) to 18:00, around lunch
    task = asyncio.ensure_future(srv.core.call_app_tool("gcal", "create_event", {"title": "Dentist", "when": "tomorrow 3pm", "minutes": 30}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["detail"]["fields"]["Title"] == "Dentist" and card["detail"]["fields"]["Starts"] == "2026-12-02T15:00:00+01:00"
    ev, _ = await task
    assert ev["title"] == "Dentist"


async def test_calendar_delete_finds_the_event_by_words(srv, google):
    task = asyncio.ensure_future(srv.core.call_app_tool("gcal", "delete_event", {"event": "lunch"}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["effect"] == "delete" and "Lunch with Sam" in card["text"]
    assert (await task)[0] == {"deleted": "Lunch with Sam"}


def test_the_sign_in_link_uses_pkce_and_a_loopback_redirect(srv):
    srv.settings.set("cid", "google", "client_id")
    url = srv.google.start("http://127.0.0.1:5080/", [SCOPES["google.gmail.read"]])
    assert "code_challenge_method=S256" in url and "redirect_uri=http%3A%2F%2F127.0.0.1%3A5080%2F" in url and "access_type=offline" in url
