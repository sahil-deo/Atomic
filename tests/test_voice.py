"""Live voice: a stand-in for Gemini's Live API, and a stand-in for the browser's socket. No network or audio device."""
from __future__ import annotations

import asyncio
import base64
import json

import httpx
import pytest
from conftest import approve_next, make_run
from starlette.testclient import TestClient
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from atomic.agent import voice
from atomic.server import create_app


class Gemini:
    """Each connection runs the next script: async (gemini, socket). `got` keeps every message it was sent."""

    def __init__(self):
        self.failed = None
        self.scripts, self.setups, self.got, self.keys = [], [], [], []

    async def handle(self, ws):
        self.ws = ws
        self.keys.append(ws.request.headers.get("x-goog-api-key"))
        self.setups.append(json.loads(await ws.recv())["setup"])
        if not self.scripts:
            return
        try:
            await self.scripts.pop(0)(self, ws)
        except ConnectionClosed:
            raise
        except BaseException as e:       # a check in a script failed: here it would only close the connection
            self.failed = self.failed or e
            raise

    async def ready(self):
        await self.say(setupComplete={})

    async def say(self, **msg):
        await self.ws.send(json.dumps(msg).encode())     # Gemini sends JSON in binary frames

    async def call(self, name, **args):
        """Call a tool and return what Atomic answers."""
        self.calls = getattr(self, "calls", 0) + 1
        await self.say(toolCall={"functionCalls": [{"id": f"f{self.calls}", "name": name, "args": args}]})
        while True:
            for r in (await self.until("toolResponse"))["functionResponses"]:
                if r["id"] == f"f{self.calls}":
                    return r["response"]

    async def until(self, kind):
        while True:
            msg = json.loads(await self.ws.recv())
            self.got.append(msg)
            if kind in msg:
                return msg[kind]


class Browser:
    """The page's end of /api/voice/ws, as the object Starlette would pass. `page` answers what it is asked to do."""

    def __init__(self, page=None):
        self.inbox, self.audio, self.events, self.page = asyncio.Queue(), b"", [], page

    async def receive(self):
        return await self.inbox.get()

    async def send_bytes(self, data):
        self.audio += data

    async def send_text(self, text):
        msg = json.loads(text)
        self.events.append(msg)
        if msg["type"] == "do" and self.page:
            did = {"type": "did", "id": msg["id"], "ok": True, **self.page(msg["action"], msg["args"])}
            self.inbox.put_nowait({"type": "websocket.receive", "text": json.dumps(did)})

    def speak(self, pcm=b"\x01\x00"):
        self.inbox.put_nowait({"type": "websocket.receive", "bytes": pcm})

    def end(self):
        self.inbox.put_nowait({"type": "websocket.receive", "text": '{"type": "end"}'})


@pytest.fixture
async def gemini(srv):
    g = Gemini()
    srv.settings.set({"default": "g", "saved": {"g": {"provider": "gemini", "model": "gemini-x", "profile": "large"}}}, "models")
    srv.core.secrets.set("model:g", "test-key")
    async with serve(g.handle, "127.0.0.1", 0) as server:
        srv.voice.url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        srv.voice.retry = 0.01
        yield g
    if g.failed:
        raise g.failed


async def talk(srv, gemini, *scripts, page=None, start=None):
    """One session: it ends when the last script returns."""
    browser = gemini.browser = Browser(page)
    last = scripts[-1]

    async def ending(g, ws):
        await last(g, ws)
        browser.end()
        await ws.wait_closed()

    gemini.scripts = [*scripts[:-1], ending]
    browser.speak()
    await asyncio.wait_for(srv.voice.serve(browser, start or {}), 10)
    return browser


async def card(srv):
    for _ in range(200):
        if cards := srv.core.approvals.pending():
            return cards[0]
        await asyncio.sleep(0.01)
    raise AssertionError("no approval card appeared")


async def test_audio_goes_both_ways_and_nothing_said_is_kept(srv, gemini):
    async def script(g, ws):
        await g.ready()
        while {"type": "ready"} not in g.browser.events:
            await asyncio.sleep(0.01)
        g.browser.speak(b"mic!")
        g.audio = await g.until("realtimeInput")
        await g.say(serverContent={"modelTurn": {"parts": [{"inlineData": {"data": base64.b64encode(b"voice").decode()}}]}})
        await g.say(serverContent={"turnComplete": True})
        while not g.browser.audio:
            await asyncio.sleep(0.01)

    b = await talk(srv, gemini, script)
    setup = gemini.setups[0]
    names = [t["name"] for t in setup["tools"][0]["functionDeclarations"]]
    assert setup["model"] == "models/gemini-4-live" and setup["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert gemini.keys == ["test-key"] and {"notes_create_note", "ui_close_panel", "screen_read", "screen_type"} <= set(names)
    assert not [k for k in setup if "ranscription" in k]
    assert base64.b64decode(gemini.audio["audio"]["data"]) == b"mic!" and b.audio == b"voice"
    assert b.events[-1] == {"type": "ended", "notice": None, "finish": False} and srv.voice.session is None
    assert not srv.db.conversations() and not srv.db.q("SELECT * FROM messages")
    assert [r["kind"] for r in srv.db.q("SELECT kind FROM telemetry_events WHERE target='gemini-live'")] == ["voice"]


async def test_it_hangs_up_when_asked_after_saying_goodbye(srv, gemini):
    async def script(g, ws):
        await g.ready()
        await g.say(toolCall={"functionCalls": [{"id": "n", "name": "notes_create_note", "args": {"title": "last thing"}},
                                                {"id": "h", "name": "voice_hang_up", "args": {}}]})
        await g.say(serverContent={"modelTurn": {"parts": [{"inlineData": {"data": base64.b64encode(b"bye").decode()}}]}})
        await g.say(serverContent={"turnComplete": True})
        async for raw in ws:
            g.got.append(json.loads(raw))

    gemini.scripts = [script]
    b = Browser()
    await asyncio.wait_for(srv.voice.serve(b, {}), 5)
    assert b.audio == b"bye" and b.events[-1] == {"type": "ended", "notice": None, "finish": True}
    assert not [m for m in gemini.got for r in m.get("toolResponse", {}).get("functionResponses", []) if r["id"] == "h"]
    assert "last thing" in json.dumps(srv.db.q("SELECT value FROM app_data")) and srv.voice.session is None


async def test_gemini_is_told_of_every_app(srv, gemini):
    async def script(g, ws):
        await g.ready()

    await talk(srv, gemini, script)
    system = gemini.setups[0]["systemInstruction"]["parts"][0]["text"]
    for pid, name in srv.ui.names().items():
        assert f"- {name} ({pid}): " in system


async def test_it_works_the_screen(srv, gemini):
    asked = []

    def page(action, args):
        asked.append((action, args))
        return {"text": "two notes", "apps": ["notes"]}

    srv.settings.set(["gmail"], "local_only_apps")

    async def script(g, ws):
        await g.ready()
        assert await g.call("screen_read", panel="notes") == {"result": "two notes"}
        assert not srv.voice.run.untrusted
        await g.call("screen_click", target="New note")

    await talk(srv, gemini, script, page=page)
    assert asked == [("read", {"panel": "notes", "hide": ["gmail"]}), ("click", {"target": "New note"})]


async def test_reading_outside_content_makes_the_next_change_ask(srv, gemini):
    async def script(g, ws):
        await g.ready()
        await g.call("screen_read")
        assert srv.voice.run.untrusted
        making = asyncio.ensure_future(g.call("notes_create_note", title="from a mail"))
        assert (await card(srv))["untrusted"]
        await approve_next(srv, approved=False)
        assert "denied" in (await making)["error"]
        await g.say(serverContent={"turnComplete": True})       # Gemini ends the turn it called a tool in, then answers in a new one
        # The answer ends that request, so the next one starts clean, as a new typed message does.
        await g.say(serverContent={"modelTurn": {"parts": [{"text": ""}]}})
        await g.say(serverContent={"turnComplete": True})
        assert "result" in await g.call("notes_create_note", title="my own idea")

    await talk(srv, gemini, script, page=lambda a, b: {"text": "mail", "apps": ["notes", "gmail"]})


async def test_talking_while_it_reads_does_not_end_the_caution_early(srv, gemini):
    said = {"modelTurn": {"parts": [{"text": ""}]}}

    async def script(g, ws):
        await g.ready()
        await g.say(serverContent=said)
        await g.call("screen_read")                         # the result reaches Gemini in the middle of its turn
        await g.say(serverContent=said)                     # "let me check..."
        await g.say(serverContent={"turnComplete": True})
        await g.say(serverContent=said)                     # only now is it answering what it read
        making = asyncio.ensure_future(g.call("notes_create_note", title="from a mail"))
        assert (await card(srv))["untrusted"]
        await approve_next(srv, approved=False)
        await making

    await talk(srv, gemini, script, page=lambda a, b: {"text": "mail", "apps": ["gmail"]})


async def test_typing_in_the_terminal_asks_every_time(srv, gemini):
    asked = []

    def page(action, args):
        asked.append(args)
        return {"text": "Typed."} if args.get("confirmed") else {"confirm": "terminal"}

    async def script(g, ws):
        await g.ready()
        for approved in (False, True):
            typing = asyncio.ensure_future(g.call("screen_type", text="rm -rf x", enter=True))
            c = await card(srv)
            assert (c["effect"], c["detail"]["command"]) == ("exec", "rm -rf x\n")
            await approve_next(srv, approved=approved)
            assert ("result" in await typing) == approved

    await talk(srv, gemini, script, page=page)
    assert [bool(a.get("confirmed")) for a in asked] == [False, False, True]


async def test_the_same_call_is_not_started_twice(srv, gemini):
    target = srv.root / "shared" / "a.txt"
    call = {"name": "files_write_file", "args": {"path": str(target), "text": "hi"}}

    async def script(g, ws):
        await g.ready()
        await g.say(toolCall={"functionCalls": [{"id": "a", **call}]})
        await card(srv)
        await g.say(toolCall={"functionCalls": [{"id": "b", **call}]})
        again = (await g.until("toolResponse"))["functionResponses"][0]
        assert again["id"] == "b" and "waiting" in again["response"]["error"]
        assert len(srv.core.approvals.pending()) == 1 and not target.exists()
        await approve_next(srv)
        assert "result" in (await g.until("toolResponse"))["functionResponses"][0]["response"]

    await talk(srv, gemini, script)
    assert target.read_text() == "hi"


async def test_ending_withdraws_a_waiting_card(srv, gemini):
    target = srv.root / "shared" / "a.txt"

    async def script(g, ws):
        await g.ready()
        await g.say(toolCall={"functionCalls": [{"id": "f1", "name": "files_write_file", "args": {"path": str(target), "text": "hi"}}]})
        await card(srv)

    await talk(srv, gemini, script)
    assert not srv.core.approvals.pending() and not target.exists()


async def test_a_result_the_owner_spoke_over_is_told_as_context(srv, gemini):
    async def script(g, ws):
        await g.ready()
        await g.say(toolCall={"functionCalls": [{"id": "f1", "name": "files_write_file",
                                                 "args": {"path": str(srv.root / "shared" / "a.txt"), "text": "hi"}}]})
        await card(srv)
        await g.say(serverContent={"interrupted": True}, toolCallCancellation={"ids": ["f1"]})
        while srv.voice.session.waiting:
            await asyncio.sleep(0.01)
        await approve_next(srv)
        g.told = await g.until("clientContent")

    b = await talk(srv, gemini, script)
    assert {"type": "interrupted"} in b.events
    assert "files_write_file, called earlier, has finished" in gemini.told["turns"][0]["parts"][0]["text"]
    assert not [m for m in gemini.got if "toolResponse" in m]


async def test_a_dropped_connection_resumes_the_session(srv, gemini):
    async def first(g, ws):
        await g.ready()
        await g.say(sessionResumptionUpdate={"newHandle": "h1", "resumable": True})
        await ws.close(1011, "Session exceeded maximum duration")

    async def second(g, ws):
        await g.ready()

    b = await talk(srv, gemini, first, second)
    assert gemini.setups[0]["sessionResumption"] == {} and gemini.setups[1]["sessionResumption"] == {"handle": "h1"}
    assert [e["type"] for e in b.events if e["type"] != "ready"] == ["reconnecting", "ended"]


async def test_a_refusal_is_explained(srv, gemini):
    async def refuse(g, ws):
        await ws.close(1007, "Model not found.")

    gemini.scripts = [refuse, refuse]                       # tried again without the optional session features
    b = Browser()
    await asyncio.wait_for(srv.voice.serve(b, {}), 10)
    assert "sessionResumption" in gemini.setups[0] and "sessionResumption" not in gemini.setups[1]
    assert b.events[-1]["notice"] == "Gemini ended the voice session: Model not found."


async def test_missing_details_are_asked_for_aloud(srv):
    tools = voice.VoiceTools([t for g in srv.groups(None, False) for t in g.tools], 200)
    res = await tools.call(make_run(srv), "reminders_add_todo", {})
    assert not res.ok and res.form is None and "Ask the owner" in res.content


async def test_show_pops_up_what_an_app_found(srv, gemini):
    shown = []

    def page(action, args):
        shown.append((action, args))
        return {"text": "ok"}

    async def script(g, ws):
        await g.ready()
        assert "No app tool" in (await g.call("screen_show", title="x", last_result=True))["error"]
        for title in ("one", "two", "three"):
            await g.call("notes_create_note", title=title)
        g.listed = [n["title"] for n in json.loads((await g.call("notes_list_notes"))["result"])]
        await g.call("screen_show", title="Two notes", last_result=True, pick=[3, 1])
        await g.call("screen_show", title="Apps", apps=True)
        await g.call("screen_show", title="Wifi", text="`hunter2`")
        await g.call("screen_hide")

    await talk(srv, gemini, script, page=page)
    first, apps, second, third = shown
    assert set(apps[1]["apps"]) == set(srv.ui.names()) and "mail" in apps[1]["apps"]["gmail"].lower()
    assert first[0] == "show" and first[1]["title"] == "Two notes"
    items = first[1]["view"]["items"] if "view" in first[1] else [x for x in first[1]["text"].splitlines() if x.startswith("- ")]
    # By position in the result Gemini was given, in the order it asked for.
    assert len(items) == 2 and gemini.listed[2] in str(items[0]) and gemini.listed[0] in str(items[1])
    assert second[1] == {"title": "Wifi", "text": "`hunter2`"} and third[0] == "hide"


# what voice does through the page

@pytest.fixture
async def web(srv):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(srv)), base_url="http://127.0.0.1",
                                 headers={"X-Atomic-Voice": "1"}) as client:
        yield client


async def test_a_panel_button_voice_pressed_follows_the_assistants_rules(srv, web):
    async def use(tool, **args):
        return await web.post(f"/api/apps/files/call/{tool}", json={"args": args})

    target = srv.root / "shared" / "a.txt"
    writing = asyncio.ensure_future(use("write_file", path=str(target), text="hi"))
    assert (await card(srv))["effect"] == "write" and not target.exists()
    await approve_next(srv, approved=False)
    assert (await writing).status_code == 403 and not target.exists()
    # What can be undone needs no card, and a panel's own tools still work.
    note = await web.post("/api/apps/notes/call/create_note", json={"args": {"title": "x"}})
    assert note.status_code == 200
    assert (await use("folders")).status_code == 200
    # The owner's own click is not asked about.
    del web.headers["X-Atomic-Voice"]
    assert (await use("write_file", path=str(target), text="hi")).status_code == 200 and target.read_text() == "hi"


async def test_voice_cannot_approve_or_change_settings_alone(srv, web):
    waiting = asyncio.ensure_future(srv.core.approvals.ask(None, tool="t", app=None, text="Send it", effect="send"))
    c = await card(srv)
    assert (await web.post(f"/api/approvals/{c['id']}", json={"approved": True})).status_code == 403
    srv.core.approvals.resolve(c["id"], True)
    await waiting
    conv = srv.db.create_conversation("t")
    assert (await web.patch(f"/api/conversations/{conv['id']}", json={"auto_approve": True})).status_code == 403
    assert (await web.patch(f"/api/conversations/{conv['id']}", json={"title": "new"})).status_code == 200

    saving = asyncio.ensure_future(web.post("/api/secrets", json={"name": "model:x", "value": "hunter2"}))
    c = await card(srv)
    assert "hunter2" not in json.dumps(c)
    await approve_next(srv)
    assert (await saving).status_code == 200 and srv.core.secrets.get("model:x") == "hunter2"


def test_who_may_start(srv):
    with TestClient(create_app(srv), base_url="http://127.0.0.1") as web:
        with web.websocket_connect("ws://127.0.0.1/api/voice/ws") as ws:
            ws.send_text("{}")
            assert "Gemini API key" in ws.receive_json()["notice"]
