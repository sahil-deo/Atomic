"""Generic OAuth2 connector, binary fs.read/fs.write, and concurrent conversation runs."""
from __future__ import annotations

import asyncio
import base64
import json
import time
import urllib.parse

import httpx
import pytest

from atomic.core.errors import Denied, ToolError
from atomic.server import create_app
from conftest import FakeProvider, approve_next, make_run


async def test_generic_oauth2_connector_flow_refresh_and_requests(srv):
    seen_api: list[tuple[str, str, str]] = []
    token_calls: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url == "https://svc.example/oauth/token":
            form = dict(urllib.parse.parse_qsl(req.content.decode()))
            token_calls.append(form)
            if form.get("grant_type") == "refresh_token":
                return httpx.Response(200, json={"access_token": "tok-refreshed", "expires_in": 3600})
            return httpx.Response(200, json={"access_token": "tok-1", "refresh_token": "ref-1", "expires_in": 3600})
        if url.startswith("https://svc.example/api/"):
            seen_api.append((req.method, url, req.headers.get("Authorization", "")))
            return httpx.Response(200, json={"items": [1, 2]})
        return httpx.Response(404)

    srv.generic.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    srv.generic.register("notesvc", {
        "name": "NoteService",
        "auth": "oauth2",
        "base": "https://svc.example/api/",
        "auth_url": "https://svc.example/oauth/authorize",
        "token_url": "https://svc.example/oauth/token",
        "scopes": ["read", "write"],
    })

    app = create_app(srv)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:5080") as client:
        r = await client.post("/api/accounts/generic/notesvc", json={"client_id": "cid-1", "client_secret": "sec-1"})
        assert r.status_code == 200
        r = await client.post("/api/accounts/generic/notesvc/start", json={})
        auth_url = r.json()["url"]
        qs = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(auth_url).query))
        assert qs["code_challenge_method"] == "S256" and qs["client_id"] == "cid-1"

        cb = await client.get("/", params={"code": "code-abc", "state": qs["state"]})
        assert cb.status_code in (200, 307)

        accts = (await client.get("/api/accounts")).json()["generic"]
        assert accts[0]["connected"] is True and accts[0]["auth"] == "oauth2"

    # Read runs immediately and marks run untrusted.
    run = make_run(srv)
    ctx = srv.core.ctx(None, run=run)
    res = await srv.core.call(ctx, "notesvc.read", {"path": "notes"})
    assert res == {"items": [1, 2]} and run.untrusted
    assert seen_api[-1] == ("GET", "https://svc.example/api/notes", "Bearer tok-1")

    # Write asks for an approval card.
    task = asyncio.ensure_future(srv.core.call(ctx, "notesvc.write", {"path": "notes", "body": {"x": 1}, "what": "Post a note"}))
    card = await approve_next(srv, True)
    assert card["text"] == "Post a note"
    await task
    assert seen_api[-1] == ("POST", "https://svc.example/api/notes", "Bearer tok-1")

    # Expired token refreshes transparently.
    saved = json.loads(srv.core.secrets.get("service:notesvc:oauth"))
    saved["expires_at"] = time.time() - 10
    srv.core.secrets.set("service:notesvc:oauth", json.dumps(saved))
    await srv.core.call(ctx, "notesvc.read", {"path": "notes"})
    assert seen_api[-1][2] == "Bearer tok-refreshed"

    # Sign out removes token and blocks calls.
    srv.generic.sign_out("notesvc")
    with pytest.raises(ToolError, match="not signed in"):
        await srv.core.call(ctx, "notesvc.read", {"path": "notes"})


async def test_binary_fs_read_and_write_enforce_project_limits(srv, tmp_path):
    payload = b"\x89PNG\r\n\x1a\n\x00\x01\x02hello"
    b64 = base64.b64encode(payload).decode("ascii")
    ctx = srv.core.ctx(None, origin="owner")
    await srv.core.call(ctx, "fs.write", {"path": "pic.png", "encoding": "base64", "base64_data": b64})
    assert (tmp_path / "shared" / "pic.png").read_bytes() == payload

    got = await srv.core.call(ctx, "fs.read", {"path": "pic.png", "encoding": "base64"})
    assert got["binary"] is True and got["base64"] == b64 and got["mime_type"] == "image/png"

    with pytest.raises(Denied, match="outside"):
        await srv.core.call(ctx, "fs.write", {"path": str(tmp_path / "escape.png"), "encoding": "base64", "base64_data": b64})


async def test_concurrent_runs_isolate_events_and_approvals(srv, tmp_path):
    p1 = FakeProvider([[("files_write_file", {"path": "a.txt", "text": "hello"})], "Wrote a.txt."])
    p2 = FakeProvider(["Quick reply on two."])
    srv.settings.set({
        "default": "m1",
        "saved": {
            "m1": {"provider": "ollama", "model": "m1", "profile": "small"},
            "m2": {"provider": "ollama", "model": "m2", "profile": "small"},
        },
    }, "models")
    srv.runs.providers = {}
    srv.runs.provider = lambda mid: p1 if mid == "m1" else p2

    c1 = srv.db.create_conversation("One", model="m1")
    c2 = srv.db.create_conversation("Two", model="m2")

    r1 = srv.runs.start(c1, "write a.txt")
    # Wait until r1 is paused on an approval card.
    for _ in range(100):
        if r1.waiting and srv.core.approvals.pending(c1["id"]):
            break
        await asyncio.sleep(0.01)
    assert r1.waiting and r1.status == "running"

    # Run c2 concurrently while c1 is still waiting for approval.
    r2 = srv.runs.start(c2, "say hi")
    await r2.task
    assert r2.status == "done" and r1.status == "running"
    assert [m["content"] for m in srv.db.messages(c2["id"]) if m["role"] == "assistant"][-1] == "Quick reply on two."

    # Approve c1's card; verify summary events include approval + done, and file was written.
    card = srv.core.approvals.pending(c1["id"])[0]
    srv.core.approvals.resolve(card["id"], True)
    await r1.task
    assert r1.status == "done"
    assert (tmp_path / "shared" / "a.txt").read_text() == "hello"
    kinds = [ev["kind"] for ev in r1.summary()["events"]]
    assert "tool_start" in kinds and "approval" in kinds and "tool_end" in kinds and "done" in kinds
