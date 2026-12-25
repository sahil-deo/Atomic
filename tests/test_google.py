"""Google connector, Gmail and Calendar against a stubbed Google API."""
from __future__ import annotations

import asyncio
import base64
import json

from email import message_from_bytes, policy
from email.message import EmailMessage

import httpx
import pytest

from atomic.connectors.google import SCOPES
from atomic.core.errors import ToolError
from conftest import approve_next, make_run

B64 = lambda s: base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


class FakeGoogle:
    def __init__(self):
        self.requests: list[tuple[str, str, dict | None]] = []
        self.events = [
            {"id": "e1", "summary": "Stand-up", "start": {"dateTime": "2026-12-01T09:30:00+01:00"}, "end": {"dateTime": "2026-12-01T10:00:00+01:00"},
             "recurringEventId": "series_1"},
            {"id": "e2", "summary": "Lunch with Sam", "start": {"dateTime": "2026-12-01T12:30:00+01:00"}, "end": {"dateTime": "2026-12-01T13:30:00+01:00"}},
            {"id": "e3", "summary": "Company Holiday", "start": {"date": "2026-12-02"}, "end": {"date": "2026-12-03"}},
        ]

    def __call__(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content and req.headers.get("content-type", "").startswith("application/json") else None
        url = str(req.url)
        self.requests.append((req.method, url, body))
        if url.startswith("https://oauth2.googleapis.com/token"):
            return httpx.Response(200, json={"access_token": "AT", "expires_in": 3600})
        if "gmail" in url:
            path = url.split("?")[0]
            if req.method == "GET" and path.endswith("/drafts"):
                return httpx.Response(200, json={"drafts": [{"id": "d6", "message": {"id": "m6"}}, {"id": "d7", "message": {"id": "m7"}}]})
            if req.method == "GET" and path.endswith("/drafts/d7") and "format=raw" in url:
                return httpx.Response(200, json={"id": "d7", "message": {"id": "m7", "threadId": "t7", "raw": self.draft_raw}})
            if req.method == "DELETE" and path.endswith("/drafts/d7"):
                return httpx.Response(204)
            if req.method == "PUT" and path.endswith("/drafts/d7"):
                return httpx.Response(200, json={"id": "d7", "message": {"id": "m8", "threadId": "t7"}})
            if req.method == "GET" and path.endswith("/drafts/d6"):
                return httpx.Response(200, json={"id": "d6", "message": {"payload": {"headers": [{"name": "Subject", "value": "Unfinished"}]}}})
            if req.method == "GET" and path.endswith("/drafts/d7"):
                return httpx.Response(200, json={"id": "d7", "message": {"snippet": "See you at 5", "payload": {"headers": [
                    {"name": "To", "value": "Sam <sam@example.com>"}, {"name": "Subject", "value": "Plans"}]}}})
            if req.method == "POST" and path.endswith("/drafts/send"):
                return httpx.Response(200, json={"id": "sent2", "threadId": "t9"})
            if path.endswith("/trash"):
                return httpx.Response(200, json={"id": "m1"})
            if req.method == "GET" and url.split("?")[0].endswith("/messages"):
                return httpx.Response(200, json={"messages": [{"id": "m1"}, {"id": "m2"}]})
            if req.method == "GET" and "/messages/m1/attachments/att1" in url:
                return httpx.Response(200, json={"size": 11, "data": B64("PDF-CONTENT")})
            if req.method == "GET" and "/messages/m2" in url:
                return httpx.Response(200, json={
                    "id": "m2", "threadId": "t2", "snippet": "Second", "labelIds": ["INBOX"],
                    "payload": {"mimeType": "text/plain", "body": {"data": B64("Second body")},
                                "headers": [{"name": "From", "value": "Alex <alex@example.com>"}, {"name": "Subject", "value": "Second"},
                                            {"name": "Date", "value": "Tue, 1 Dec 2026 09:00"}]},
                })
            if req.method == "GET" and "/messages/m1" in url:
                return httpx.Response(200, json={
                    "id": "m1", "threadId": "t1", "snippet": "Are we still on?", "labelIds": ["INBOX", "UNREAD"],
                    "payload": {
                        "mimeType": "multipart/mixed",
                        "headers": [{"name": "From", "value": "Sam <sam@example.com>"}, {"name": "To", "value": "Me <me@example.com>"},
                                    {"name": "Subject", "value": "Friday"},
                                    {"name": "Date", "value": "Tue, 1 Dec 2026 08:00"}, {"name": "Message-ID", "value": "<abc@x>"}],
                        "parts": [
                            {"mimeType": "text/plain", "body": {"data": B64("Are we still on for Friday?")}},
                            {"mimeType": "text/html", "body": {"data": B64("<p>Are we still on for <b>Friday</b>?</p>")}},
                            {"mimeType": "application/pdf", "filename": "agenda.pdf", "body": {"attachmentId": "att1", "size": 11}},
                        ],
                    },
                })
            if req.method == "POST" and url.endswith("/drafts"):
                return httpx.Response(200, json={"id": "d1", "message": {"threadId": "t9"}})
            if url.endswith("/messages/send"):
                return httpx.Response(200, json={"id": "sent1", "threadId": "t1"})
            if "/modify" in url:
                return httpx.Response(200, json={"id": "m1"})
        if "calendar" in url:
            path = url.split("?")[0]
            if req.method == "GET":
                if not path.endswith("/events"):
                    eid = path.rsplit("/", 1)[-1]
                    ev = next((x for x in self.events if x["id"] == eid), {"id": eid, "summary": "Series", "start": {"dateTime": "2026-12-01T09:30:00+01:00"}, "end": {"dateTime": "2026-12-01T10:00:00+01:00"}, "recurrence": ["RRULE:FREQ=WEEKLY;BYDAY=MO"]})
                    return httpx.Response(200, json=ev)
                return httpx.Response(200, json={"items": self.events})
            if req.method == "POST":
                return httpx.Response(200, json={"id": "new", **body})
            if req.method == "PATCH":
                return httpx.Response(200, json={"id": path.rsplit("/", 1)[-1], **body})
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
    from atomic.apps.gmail.app import render_search
    run = make_run(srv)
    found, _ = await srv.core.call_app_tool("gmail", "search_mail", {"query": "from:sam"}, run=run)
    assert found[0]["subject"] == "Friday" and found[0]["unread"]
    assert render_search([], {}) is None
    await srv.core.call_app_tool("gmail", "search_mail", {"when": "today", "unread": True}, run=run)
    await srv.core.call_app_tool("gmail", "search_mail", {"sender": "sam", "query": "invoice"}, run=run)
    queries = [dict(httpx.URL(u).params).get("q") for m, u, _ in google.requests if m == "GET" and u.split("?")[0].endswith("/messages")]
    assert queries == ["from:sam", "in:inbox newer_than:1d is:unread", "invoice from:sam"]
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
    assert [e["title"] for e in r["events"]] == ["Stand-up", "Lunch with Sam", "Company Holiday"]
    assert r["events"][0]["recurring"] is True and r["events"][0]["series_id"] == "series_1"
    assert "**today 09:30–10:00** Stand-up" in render_events(r, {}).markdown()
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


async def test_calendar_recurring_events_and_all_day_moves(srv, google):
    task = asyncio.ensure_future(srv.core.call_app_tool(
        "gcal", "create_event", {"title": "Sync", "when": "every Monday at 9", "minutes": 30}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["detail"]["fields"]["Repeats"] == "RRULE:FREQ=WEEKLY;BYDAY=MO"
    ev, _ = await task
    assert ev["recurring"] is True and ev["recurrence"] == ["RRULE:FREQ=WEEKLY;BYDAY=MO"]

    # Create an all-day event and move it to a specific time.
    task = asyncio.ensure_future(srv.core.call_app_tool(
        "gcal", "create_event", {"title": "Offsite", "when": "2026-12-10", "all_day": True}, run=make_run(srv)))
    await approve_next(srv, True)
    all_day_ev, _ = await task
    assert "(all day)" in all_day_ev["when"]

    task = asyncio.ensure_future(srv.core.call_app_tool(
        "gcal", "move_event", {"event": "Holiday", "when": "tomorrow 2pm", "minutes": 90}, run=make_run(srv)))
    await approve_next(srv, True)
    moved, _ = await task
    assert "14:00–15:30" in moved["when"]
    patch = next(b for m, u, b in google.requests if m == "PATCH" and "/e3" in u)
    assert patch["start"]["date"] is None and patch["start"]["dateTime"] == "2026-12-02T14:00:00+01:00"

    # Moving a recurring event series updates its recurringEventId; deleting series targets recurringEventId.
    task = asyncio.ensure_future(srv.core.call_app_tool(
        "gcal", "move_event", {"event": "Stand-up", "when": "tomorrow 10am", "all_repeats": True}, run=make_run(srv)))
    await approve_next(srv, True)
    await task
    assert any(m == "PATCH" and u.endswith("/series_1?sendUpdates=none") for m, u, _ in google.requests)

    task = asyncio.ensure_future(srv.core.call_app_tool(
        "gcal", "delete_event", {"event": "Stand-up", "all_repeats": True}, run=make_run(srv)))
    await approve_next(srv, True)
    res, _ = await task
    assert res == {"deleted": "Stand-up", "series": True}
    assert any(m == "DELETE" and u.endswith("/series_1") for m, u, _ in google.requests)


async def test_gmail_attachments_and_html_compose(srv, google, tmp_path):
    run = make_run(srv)
    msg, _ = await srv.core.call_app_tool("gmail", "read_mail", {"id": "m1"}, run=run)
    assert msg["has_html"] is True and msg["attachments"][0]["filename"] == "agenda.pdf"

    # Save attachment to shared folder (asks for card because read_mail marked the run untrusted).
    save_task = asyncio.ensure_future(srv.core.call_app_tool(
        "gmail", "save_attachment", {"message_id": "m1", "attachment": "agenda.pdf"}, run=run))
    card = await approve_next(srv, True)
    assert card["untrusted"]
    saved, _ = await save_task
    assert (tmp_path / "shared" / "agenda.pdf").read_bytes() == b"PDF-CONTENT"
    assert saved["filename"] == "agenda.pdf"

    # Send HTML email with a file attachment from shared folder.
    (tmp_path / "shared" / "note.txt").write_text("hello attachment")
    send_task = asyncio.ensure_future(srv.core.call_app_tool(
        "gmail", "send_mail",
        {"to": "sam@example.com", "subject": "With HTML", "html": "<p>Hello <b>Sam</b></p>", "attachments": ["note.txt"]},
        run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["detail"]["fields"]["Format"] == "HTML" and card["detail"]["fields"]["Attachments"] == "note.txt"
    r, _ = await send_task
    assert r["sent"]
    sent = next(b for _, u, b in google.requests if u.endswith("/messages/send"))
    raw = base64.urlsafe_b64decode(sent["raw"] + "==").decode()
    assert "text/html" in raw and "<b>Sam</b>" in raw and 'filename="note.txt"' in raw


def test_new_calendar_and_gmail_tools_route_cleanly(srv):
    from atomic.agent.router import route
    groups = srv.groups(None, True)
    assert "gmail_save_attachment" in [t.name for t in route("save the pdf attachment from this email", groups, on_screen=["gmail"])]
    assert "gcal_create_event" in [t.name for t in route("put a repeating meeting on my calendar every monday at 9am", groups)]
    assert "gcal_move_event" in [t.name for t in route("move the company holiday event to tomorrow 2pm", groups)]
    assert "gcal_edit_event" in [t.name for t in route("rename the lunch with Sam event to Team lunch", groups)]


async def test_calendar_edit_changes_title_place_guests_and_meet_with_a_card(srv, google):
    google.events[1]["attendees"] = [{"email": "sam@example.com"}]
    task = asyncio.ensure_future(srv.core.call_app_tool("gcal", "edit_event", {
        "event": "lunch", "title": "Team lunch", "where": "Cafe", "add_guests": ["priya@example.com"],
        "remove_guests": ["sam"], "meet": True}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert "Edit Lunch with Sam" in card["text"] and "invite priya@example.com" in card["text"] and "remove sam@example.com" in card["text"]
    await task
    method, url, body = google.requests[-1]
    assert method == "PATCH" and "/e2?" in url and "sendUpdates=all" in url and "conferenceDataVersion=1" in url
    assert body["summary"] == "Team lunch" and body["location"] == "Cafe"
    assert body["attendees"] == [{"email": "priya@example.com"}] and "createRequest" in body["conferenceData"]


async def test_calendar_edit_refuses_a_time_change_and_bad_guests(srv, google):
    with pytest.raises(ToolError, match="move_event"):
        await srv.core.call_app_tool("gcal", "edit_event", {"event": "lunch"}, run=make_run(srv))
    with pytest.raises(ToolError, match="no contact called .Sam."):
        await srv.core.call_app_tool("gcal", "edit_event", {"event": "lunch", "add_guests": ["Sam"]}, run=make_run(srv))
    assert not any(m == "PATCH" for m, _, _ in google.requests)


async def test_gmail_list_fetches_metadata_concurrently_with_single_token_refresh(srv, google):
    res, _ = await srv.core.call_app_tool("gmail", "inbox", {"query": "in:inbox"}, origin="owner")
    assert [m["id"] for m in res["messages"]] == ["m1", "m2"]
    token_posts = [u for m, u, _ in google.requests if m == "POST" and "oauth2.googleapis.com/token" in u]
    assert len(token_posts) == 1


async def test_calendar_panel_week_save_get_update_and_delete(srv, google):
    w, _ = await srv.core.call_app_tool("gcal", "week", {"start": "2026-12-01", "days": 30}, origin="owner")
    assert w["events"][0]["all_day"] is False and w["events"][2]["all_day"] is True

    created, _ = await srv.core.call_app_tool(
        "gcal", "save_event",
        {"title": "Sprint Planning", "start": "2026-12-03T10:00", "end": "2026-12-03T11:30",
         "where": "Room 4", "description": "Plan Q1", "guests": ["a@example.com"], "repeat": "weekly"},
        origin="owner",
    )
    assert created["title"] == "Sprint Planning" and created["where"] == "Room 4" and created["description"] == "Plan Q1"
    assert created["recurrence"] == ["RRULE:FREQ=WEEKLY;BYDAY=TH"]

    got, _ = await srv.core.call_app_tool("gcal", "get_event", {"id": "series_1"}, origin="owner")
    assert got["recurrence"] == ["RRULE:FREQ=WEEKLY;BYDAY=MO"]

    updated, _ = await srv.core.call_app_tool(
        "gcal", "update_event",
        {"id": "e1", "title": "Updated Stand-up", "start": "2026-12-01T10:00", "end": "2026-12-01T10:30",
         "where": "Zoom", "description": "Daily sync"},
        origin="owner",
    )
    assert updated["title"] == "Updated Stand-up" and updated["where"] == "Zoom" and updated["description"] == "Daily sync"

    deleted, _ = await srv.core.call_app_tool("gcal", "delete_panel_event", {"id": "e1", "title": "Updated Stand-up"}, origin="owner")
    assert deleted == {"deleted": "e1"}


async def test_combined_gmail_inbox_and_combined_calendar_week_across_accounts(srv):
    scopes = [SCOPES["google.gmail.read"], SCOPES["google.calendar.read"]]
    srv.core.secrets.set("google:me@example.com", "r-me")
    srv.core.secrets.set("google:work@example.com", "r-work")
    srv.db.kv_set("google_accounts", [{"email": "me@example.com", "scopes": scopes}, {"email": "work@example.com", "scopes": scopes}])

    tokens = {"r-me": "TOK_ME", "r-work": "TOK_WORK"}

    def handler(req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        if u.startswith("https://oauth2.googleapis.com/token"):
            rt = dict(urllib.parse.parse_qsl(req.content.decode()))["refresh_token"]
            return httpx.Response(200, json={"access_token": tokens[rt], "expires_in": 3600})
        auth = req.headers.get("authorization", "")
        who = "me@example.com" if auth == "Bearer TOK_ME" else "work@example.com"
        if "gmail" in u:
            if req.method == "GET" and u.split("?")[0].endswith("/messages"):
                pt = dict(httpx.URL(u).params).get("pageToken")
                if who == "me@example.com":
                    return httpx.Response(200, json={"messages": [{"id": "me1"}] if not pt else [], "nextPageToken": None if pt else "p-me-2"})
                return httpx.Response(200, json={"messages": [{"id": "wk1"}], "nextPageToken": None})
            if "/messages/me1" in u:
                return httpx.Response(200, json={"id": "me1", "threadId": "tme1", "internalDate": "1796100000000", "labelIds": ["INBOX"],
                                                 "payload": {"headers": [{"name": "From", "value": "Mom <mom@example.com>"}, {"name": "Subject", "value": "Dinner"}, {"name": "Date", "value": "Tue, 1 Dec 2026 07:00"}]}})
            if "/messages/wk1" in u:
                return httpx.Response(200, json={"id": "wk1", "threadId": "twk1", "internalDate": "1796110000000", "labelIds": ["INBOX", "UNREAD"],
                                                 "payload": {"headers": [{"name": "From", "value": "Boss <boss@work.com>"}, {"name": "Subject", "value": "Q4 Review"}, {"name": "Date", "value": "Tue, 1 Dec 2026 09:46"}]}})
        if "calendar" in u:
            if who == "me@example.com":
                return httpx.Response(200, json={"items": [{"id": "cme1", "summary": "Gym", "start": {"dateTime": "2026-12-01T18:00:00+01:00"}, "end": {"dateTime": "2026-12-01T19:00:00+01:00"}}]})
            return httpx.Response(200, json={"items": [{"id": "cwk1", "summary": "Team Sync", "start": {"dateTime": "2026-12-01T09:00:00+01:00"}, "end": {"dateTime": "2026-12-01T09:30:00+01:00"}}]})
        return httpx.Response(404)

    import urllib.parse
    srv.google.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    srv.settings.set("cid", "google", "client_id")

    comb_mail, _ = await srv.core.call_app_tool("gmail", "inbox", {"query": "in:inbox", "accounts": ["me@example.com", "work@example.com"]}, origin="owner")
    assert [(m["id"], m["account"]) for m in comb_mail["messages"]] == [("wk1", "work@example.com"), ("me1", "me@example.com")]
    assert comb_mail["next_page"] == {"me@example.com": "p-me-2"}

    comb_cal, _ = await srv.core.call_app_tool("gcal", "week", {"start": "2026-12-01", "days": 7, "accounts": ["me@example.com", "work@example.com"]}, origin="owner")
    assert [(e["title"], e["account"]) for e in comb_cal["events"]] == [("Team Sync", "work@example.com"), ("Gym", "me@example.com")]


def test_the_client_file_is_read_and_other_files_are_refused():
    from atomic.connectors.google import client_from_json
    from atomic.core.errors import ToolError
    assert client_from_json('{"installed": {"client_id": "i", "client_secret": "s"}}') == ("i", "s")
    with pytest.raises(ToolError, match="Web application"):
        client_from_json('{"web": {"client_id": "i", "client_secret": "s"}}')
    for bad in ("nonsense", "[]", "{}", '{"installed": {"client_id": "i"}}', '{"installed": {"client_id": 1, "client_secret": "s"}}'):
        with pytest.raises(ToolError):
            client_from_json(bad)


async def test_a_meet_with_guests_gets_a_google_meet_link(srv, google):
    task = asyncio.ensure_future(srv.core.call_app_tool(
        "gcal", "create_event", {"when": "tomorrow 3pm", "guests": ["sam@example.com"]}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["detail"]["fields"]["Google Meet"] == "add a link"
    await task
    _, url, body = next(r for r in google.requests if r[0] == "POST" and "calendar" in r[1])
    assert body["conferenceData"]["createRequest"]["conferenceSolutionKey"] == {"type": "hangoutsMeet"}
    assert "conferenceDataVersion=1" in url and "sendUpdates=all" in url

    google.requests.clear()
    await srv.core.call_app_tool("gcal", "save_event", {"title": "Focus", "start": "2026-12-03T10:00"}, origin="owner")
    assert "conferenceData" not in next(b for m, u, b in google.requests if m == "POST")


def test_scheduling_a_meet_with_an_address_routes_to_the_calendar(srv):
    from atomic.agent.router import route
    names = [t.name for t in route("schedule a meet tomorrow at 4pm with someone@gmail.com", srv.groups(None, True))]
    assert "gcal_create_event" in names
    assert not [n for n in names if n.startswith("gmail_")]


async def test_a_new_draft_is_saved_without_sending(srv, google):
    res, _ = await srv.core.call_app_tool("gmail", "draft_mail", {"to": "sam@example.com", "subject": "Lunch", "body": "Friday?"},
                                          run=make_run(srv))
    assert res["drafted"] and res["to"] == "sam@example.com" and res["draft_id"]


def _raw(google) -> str:
    sent = [b for m, u, b in google.requests if u.endswith("/messages/send")][-1]
    return base64.urlsafe_b64decode(sent["raw"] + "==").decode()


async def test_forwarding_sends_the_mail_and_its_attachments(srv, google):
    task = asyncio.ensure_future(srv.core.call_app_tool("gmail", "forward_mail", {"id": "m1", "to": "priya@example.com", "note": "FYI"},
                                                        run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["text"] == "Send an email to priya@example.com: Fwd: Friday"
    r, _ = await task
    assert r["attachments"] == 1 and r["new_contacts"] == ["Priya <priya@example.com>"]
    raw = _raw(google)
    assert "FYI" in raw and "Forwarded message" in raw and "From: Sam <sam@example.com>" in raw and "agenda.pdf" in raw


async def test_a_saved_draft_is_sent_after_a_card_showing_it(srv, google):
    task = asyncio.ensure_future(srv.core.call_app_tool("gmail", "send_draft", {"draft": "plans"}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["effect"] == "send" and card["detail"]["fields"]["To"] == "Sam <sam@example.com>"
    assert card["detail"]["body"] == "See you at 5"
    r, _ = await task
    assert r["sent"] and any(u.endswith("/drafts/send") and b == {"id": "d7"} for m, u, b in google.requests)


async def test_the_panel_sends_a_draft_by_its_message_id(srv, google):
    r, _ = await srv.core.call_app_tool("gmail", "send_draft", {"draft": "m7"}, origin="owner")
    assert r["sent"] and any(u.endswith("/drafts/send") and b == {"id": "d7"} for m, u, b in google.requests)


def _saved_draft(google):
    puts = [b["message"] for m, u, b in google.requests if m == "PUT" and u.endswith("/drafts/d7")]
    return puts, message_from_bytes(base64.urlsafe_b64decode(puts[-1]["raw"] + "=="), policy=policy.default)


async def test_editing_a_draft_changes_only_what_was_edited(srv, google):
    m = EmailMessage()
    m["To"], m["Bcc"], m["Subject"], m["In-Reply-To"] = "sam@example.com", "boss@example.com", "Plans", "<abc@x>"
    m.set_content("See you at 5")
    m.add_alternative("<p>See <b>you</b> at 5</p>", subtype="html")
    m.add_attachment(b"one", maintype="application", subtype="pdf", filename="map.pdf")
    m.add_attachment(b"other", maintype="application", subtype="pdf", filename="map.pdf")
    google.draft_raw = base64.urlsafe_b64encode(m.as_bytes()).decode()

    async def save(**args):
        r, ctx = await srv.core.call_app_tool("gmail", "save_draft", {"id": "m7", "to": "priya@example.com", "subject": "Plané", **args}, origin="owner")
        return r, ctx, *_saved_draft(google)

    r, ctx, puts, d = await save(remove=[{"filename": "map.pdf", "size": 5}], attachments=[{"filename": "new.txt", "mime_type": "text/plain", "data_b64": "aGk="}])
    assert r["id"] == "m8" and puts[-1]["threadId"] == "t7"
    assert (d["To"], d["Bcc"], d["Subject"], d["In-Reply-To"]) == ("priya@example.com", "boss@example.com", "Plané", "<abc@x>")
    assert "<b>you</b>" in d.get_body(("html",)).get_content() and "See you at 5" in d.get_body(("plain",)).get_content()
    assert [(a.get_filename(), a.get_payload(decode=True)) for a in d.iter_attachments()] == [("map.pdf", b"one"), ("new.txt", b"hi")]

    await srv.core.undo.undo(ctx.undo[-1])
    assert _saved_draft(google)[0][-1]["raw"] == google.draft_raw

    _, _, _, d = await save(html="<p>See <i>all</i> at 6</p>")
    assert "<i>all</i>" in d.get_body(("html",)).get_content() and "See all at 6" in d.get_body(("plain",)).get_content()
    assert len(list(d.iter_attachments())) == 2

    plain = EmailMessage()
    plain["To"] = "sam@example.com"
    plain.set_content("Hi")
    google.draft_raw = base64.urlsafe_b64encode(plain.as_bytes()).decode()
    _, _, _, d = await save(body="Hello")
    assert d.get_content_type() == "text/plain" and d.get_content().strip() == "Hello"
    _, _, _, d = await save(html="<b>Hello</b>")
    assert d.get_body(("html",)).get_content().strip() == "<b>Hello</b>"

    with pytest.raises(ToolError, match="somewhere else"):
        await srv.core.call_app_tool("gmail", "save_draft", {"id": "old", "to": "", "subject": ""}, origin="owner")


async def test_an_unfinished_message_or_reply_is_saved_as_a_draft(srv, google):
    def made():
        b = [b["message"] for m, u, b in google.requests if m == "POST" and u.endswith("/drafts")][-1]
        return b, message_from_bytes(base64.urlsafe_b64decode(b["raw"] + "=="), policy=policy.default)

    await srv.core.call_app_tool("gmail", "save_draft", {"body": "Half a thought"}, origin="owner")
    msg, d = made()
    assert d["To"] is None and d.get_content().strip() == "Half a thought" and "threadId" not in msg
    await srv.core.call_app_tool("gmail", "save_draft", {"subject": "Only a subject"}, origin="owner")
    assert made()[1]["Subject"] == "Only a subject"
    await srv.core.call_app_tool("gmail", "save_draft", {"reply_to": "m1", "to": "sam@example.com", "subject": "Re: Friday", "body": "Yes"}, origin="owner")
    msg, d = made()
    assert msg["threadId"] == "t1" and d["In-Reply-To"] == "<abc@x>"
    with pytest.raises(ToolError, match="who to send"):   # sending still needs a recipient
        await srv.core.call_app_tool("gmail", "send_mail", {"body": "x"}, origin="owner")


async def test_deleting_a_draft_can_be_undone(srv, google):
    google.draft_raw = B64("Subject: Plans\n\nHi")
    _, ctx = await srv.core.call_app_tool("gmail", "delete_draft", {"id": "m7", "subject": "Plans"}, origin="owner")
    assert google.requests[-1][0] == "DELETE" and google.requests[-1][1].endswith("/drafts/d7")
    await srv.core.undo.undo(ctx.undo[-1])
    assert google.requests[-1][0] == "POST" and google.requests[-1][2] == {"message": {"raw": google.draft_raw, "threadId": "t7"}}


async def test_listed_mail_says_who_it_is_to(srv, google):
    """The Drafts view lists drafts by recipient."""
    r, _ = await srv.core.call_app_tool("gmail", "inbox", {"query": "in:drafts"}, origin="owner")
    assert r["messages"][0]["to"] == "Me <me@example.com>"
    assert any("in%3Adrafts" in u for _, u, _ in google.requests)


async def test_trash_and_mark_read(srv, google):
    task = asyncio.ensure_future(srv.core.call_app_tool("gmail", "trash_mail", {"id": "m1"}, run=make_run(srv)))
    await approve_next(srv, True)
    await task
    assert any(u.endswith("/messages/m1/trash") for _, u, _ in google.requests)
    task = asyncio.ensure_future(srv.core.call_app_tool("gmail", "mark_read", {"id": "m1"}, run=make_run(srv)))
    await approve_next(srv, True)
    await task
    assert any(u.endswith("/messages/m1/modify") and b == {"removeLabelIds": ["UNREAD"]} for _, u, b in google.requests)


async def test_calendar_search_and_answering_an_invite(srv, google):
    r, _ = await srv.core.call_app_tool("gcal", "search_events", {"query": "lunch"}, run=make_run(srv))
    assert any("q=lunch" in u for m, u, _ in google.requests if m == "GET")
    assert r["range"] == "matching “lunch”"
    google.events[1]["attendees"] = [{"email": "me@example.com", "self": True, "responseStatus": "needsAction"}, {"email": "sam@example.com"}]
    task = asyncio.ensure_future(srv.core.call_app_tool("gcal", "respond_to_event", {"event": "lunch", "response": "decline"}, run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["text"] == "Decline Lunch with Sam"
    assert (await task)[0]["response"] == "declined"
    body = google.requests[-1][2]
    assert body["attendees"][0]["responseStatus"] == "declined" and "responseStatus" not in body["attendees"][1]
    with pytest.raises(ToolError, match="not a guest"):
        await srv.core.call_app_tool("gcal", "respond_to_event", {"event": "holiday", "response": "accept"}, run=make_run(srv))


async def _contact(srv, name, email):
    await srv.core.call_app_tool("contacts", "add_contact", {"name": name, "email": email}, origin="owner")


async def test_a_partial_name_asks_before_using_the_contact(srv, google):
    await _contact(srv, "Samual", "samual@gmail.com")
    task = asyncio.ensure_future(srv.core.call_app_tool("gmail", "send_mail", {"to": "sam", "subject": "Hi", "body": "Hello"},
                                                        run=make_run(srv)))
    ask = await approve_next(srv, True)
    assert ask["effect"] == "contact" and ask["text"] == "Is “sam” Samual <samual@gmail.com>?" and ask["detail"]["once"]
    send = await approve_next(srv, True)
    assert send["text"] == "Send an email to samual@gmail.com: Hi"
    await task

    task = asyncio.ensure_future(srv.core.call_app_tool("gmail", "send_mail", {"to": "sam", "subject": "Hi", "body": "Hello"},
                                                        run=make_run(srv)))
    await approve_next(srv, False)
    with pytest.raises(ToolError, match="not the right sam"):
        await task


async def test_a_full_name_needs_no_question_and_two_matches_are_asked_back(srv, google):
    await _contact(srv, "Samual", "samual@gmail.com")
    task = asyncio.ensure_future(srv.core.call_app_tool("gcal", "create_event", {"when": "tomorrow 3pm", "guests": ["samual"]},
                                                        run=make_run(srv)))
    card = await approve_next(srv, True)
    assert card["detail"]["fields"]["Guests"] == "samual@gmail.com"
    await task
    await _contact(srv, "Sam Lee", "sam.lee@example.com")
    with pytest.raises(ToolError, match="More than one contact matches 'sam'") as e:
        await srv.core.call_app_tool("gmail", "draft_mail", {"to": "sam", "body": "x"}, run=make_run(srv))
    assert "- Samual <samual@gmail.com>" in str(e.value) and "- Sam Lee <sam.lee@example.com>" in str(e.value)
    with pytest.raises(ToolError, match="no contact called 'zed'"):
        await srv.core.call_app_tool("gmail", "draft_mail", {"to": "zed", "body": "x"}, run=make_run(srv))


async def test_new_addresses_are_saved_as_contacts_once(srv, google):
    r, ctx = await srv.core.call_app_tool("gmail", "draft_mail", {"to": "Priya Shah <priya@example.com>, raj.k@example.com", "body": "x"},
                                          run=make_run(srv))
    assert r["new_contacts"] == ["Priya Shah <priya@example.com>", "Raj K <raj.k@example.com>"]
    r, _ = await srv.core.call_app_tool("gmail", "draft_mail", {"to": "priya@example.com", "body": "y"}, run=make_run(srv))
    assert "new_contacts" not in r
    people, _ = await srv.core.call_app_tool("contacts", "list_contacts", {}, run=make_run(srv))
    assert [c["name"] for c in people] == ["Priya Shah", "Raj K"]
