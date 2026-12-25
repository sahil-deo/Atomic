"""Other websites must not reach the server, through the browser of the person running it."""
from __future__ import annotations

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from atomic.server import create_app

EVIL = {"origin": "https://example.com", "content-type": "text/plain"}


@pytest.fixture
def web(srv):
    with TestClient(create_app(srv), base_url="http://127.0.0.1:5080") as client:
        yield client


@pytest.mark.parametrize("path", ["/api/terminal/ws?app=terminal", "/api/voice/ws"])
def test_another_site_cannot_open_a_socket(web, path):
    for origin in ("https://example.com", "null", "http://127.0.0.1:9999"):
        with pytest.raises(WebSocketDisconnect):
            with web.websocket_connect(f"ws://127.0.0.1:5080{path}", headers={"origin": origin}) as ws:
                ws.receive_text()


def test_another_site_cannot_send_requests(web, srv):
    assert web.post("/api/conversations", content='{"title": "x"}', headers=EVIL).status_code == 403
    assert not srv.db.conversations()


def test_atomics_page_and_programs_can(web):
    same = {"origin": "http://127.0.0.1:5080"}
    assert web.post("/api/conversations", json={}, headers=same).status_code == 200
    assert web.post("/api/conversations", json={}).status_code == 200          # no Origin: a program
    assert web.get("/", headers={"sec-fetch-site": "cross-site"}).status_code == 200   # a link, or a sign-in coming back
    with web.websocket_connect("ws://127.0.0.1:5080/api/terminal/ws?app=none", headers=same) as ws:
        assert "may not open a terminal" in ws.receive_text()


def test_only_known_addresses_are_answered(web, srv):
    def status(host):
        return web.get("/api/state", headers={"host": host}).status_code

    assert status("rebound.example.com:5080") == 403       # a site's own name pointed at this computer
    assert {status(h) for h in ("localhost:5080", "[::1]:5080", "192.168.1.20:5080", "atomic.localhost")} == {200}
    srv.settings.set(["atomic.example.com"], "server", "names")
    assert status("atomic.example.com") == 200
