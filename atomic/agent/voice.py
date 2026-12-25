"""Live voice: Gemini hears the owner, speaks back, and works Atomic for them. It is not a chat and keeps no transcript.

The browser's microphone and speaker are joined to Gemini's Live API through this server, so the API key stays here.
Gemini gets every app tool, the ui_ tools, and the screen_ tools below, which the page carries out: they read, click,
type, press keys and scroll, anywhere in Atomic. One voice session is one Run, so permissions, approval cards and undo
apply. What it does through a panel follows the same rules (voice_guard.py).

The browser's socket (/api/voice/ws): first {"type": "start", "project", "screen"}, then microphone audio as binary
16-bit 16 kHz PCM, {"type": "did", "id", ...} for each thing it was asked to do, {"type": "project", "id"}
when another project is opened, and {"type": "end"}. It gets Gemini's
voice as binary 16-bit 24 kHz PCM, {"type": "do", "id", "action", "args"}, and
{"type": "ready" | "reconnecting" | "interrupted" | "ended"}.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import time

from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

from ..core.errors import Denied, ToolError
from ..core.ui import is_settings
from . import prompt as P
from .claude_code import ToolSession, call_tool
from .loop import ToolResult
from .providers import ProviderError
from .providers.cloud import _gemini_schema
from .run import Run
from .tools import ModelTool, ToolSet

log = logging.getLogger("atomic.agent")

URL = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
BUDGETS = {"wall_seconds": 4 * 3600, "tool_calls": 1000}   # for a whole session, not one request
QUIET_SECONDS = 600        # an open microphone costs money, so a forgotten session ends itself
READY_SECONDS = 20
PAGE_SECONDS = 10
RETRIES = 4                # connections in a row that fail or drop early

VOICE = "voice"            # stands where a conversation id does: on approval cards, undo steps and events

# Panels that show only what the owner wrote. Text read from any other panel may have come from outside.
OWN_PANELS = {"settings", "notes", "reminders", "contacts", "scheduler", "telemetry"}

ABOUT = {"chat": "Conversations with Atomic."}   # not an app

SPOKEN = """You are in a live voice session with the owner: they hear you, they do not read you. This replaces the rules above on form.
- Speak naturally and briefly, in the owner's language. No markdown, lists, links or ids read aloud.
- You control all of Atomic, the app on the owner's screen. Prefer an app's own tool when one does the job. Use ui_ tools to open, close and arrange panels (the owner may call them windows). Use screen_ tools for everything else.
- To reach a part of an app, such as a settings section, a mail folder or a calendar view, call screen_go. Opening the app alone does not go there.
- Speak, pop up, or open? Their verb decides, whatever the subject:
  - "Show", "pop up", "pull up", "display", "let me see", "put it on the screen": call screen_show. This wins over every other word in the sentence: "show me a list of apps" and "show me what you can do" are pop-ups. Talking instead is a mistake. It works for anything: what an app's tool found (last_result), Atomic's apps (apps), or anything you know or were told (text). Then say one short sentence, and do not read out what it shows.
  - "Open", "go to", "take me to", or "show me" with only an app's name ("show me my calendar", "show my inbox"): open the app.
  - "What", "which", "how many", "tell me", "list", "read me", with no "show": say it. For more than about five things, say how many and the ones that matter.
  - Also pop up without being asked when the answer is no use by ear: a link, code, a long number, a table, or a draft to check.
  - If they used none of these words, say it. Do not ask which they want, and do not offer a pop-up every time. "Show me that" means what you just said or found. "Close that" with a pop-up open means screen_hide.
- To answer what is on the screen, call screen_look, then screen_read for what a panel says (use code_read_code for a whole code file). Never guess what is there.
- screen_click, screen_type and the others find things by the label the owner sees, or by a number from screen_read.
- When the owner dictates, call screen_type with their exact words, with normal punctuation, and say nothing. If they keep dictating, type each part as it comes until they say to stop. Commands such as "new line" or "delete that" are not text to type.
- Act, then confirm in a few words. Never say something is done before its result says so, and never guess a result.
- Some actions put an approval card on the screen. Only the owner's click on it approves; a spoken yes does not, and you cannot click it. Ask them to check the card, and do not repeat the call while it waits.
- If a detail a tool needs is missing, ask for it.
- When the owner says to hang up, stop now, turn off, or goodbye, call voice_hang_up at once, with at most one word of goodbye. If they only want you to stop talking, typing or what you are doing, stop that and stay."""


def picked(res: ToolResult, pick: list) -> dict:
    """A tool's result for the pop-up, or only the items asked for, by position from 1."""
    want = [n - 1 for n in pick if isinstance(n, int) and n > 0]
    if res.view:
        items = res.view.get("items")
        if want and items:
            return {"view": {**res.view, "items": [items[n] for n in want if n < len(items)] or items}}
        return {"view": res.view}
    lines = res.render.splitlines()
    rows = [x for x in lines if x.startswith("- ")]
    if want and rows:
        return {"text": "\n".join([rows[n] for n in want if n < len(rows)] or rows)}
    return {"text": res.render}


class VoiceTools(ToolSet):
    """Nobody fills in forms while talking, and a spoken "go on" must not start the same action twice."""

    def __init__(self, tools, desc_chars):
        super().__init__(tools, desc_chars)
        self.in_flight: set[str] = set()
        self.last: ToolResult | None = None      # what an app tool last found, for screen_show

    async def call(self, run, name: str, args: dict) -> ToolResult:
        key = name + json.dumps(args, sort_keys=True)
        if key in self.in_flight:
            return ToolResult(False, "This exact call is already running or waiting for the owner's approval. Do not repeat it.")
        self.in_flight.add(key)
        try:
            res = await super().call(run, name, args)
        finally:
            self.in_flight.discard(key)
        if res.form:
            needed = self.by_name[name].parameters.get("required", [])
            missing = ", ".join(k for k in needed if args.get(k) in (None, ""))
            return ToolResult(False, f"Missing {missing}. Ask the owner, then call this again with every detail.")
        if res.ok and res.effect == "read" and (res.view or res.render) and self.by_name[name].group not in ("screen", "ui", "voice", "tools"):
            self.last = res
        return res


class VoiceSession:
    def __init__(self, srv, ws: WebSocket, start: dict, key: str):
        self.srv, self.ws, self.key = srv, ws, key
        self.screen = start.get("screen") or {}
        self.run = Run(VOICE, srv.bus, {**srv.settings.get("budgets"), **BUDGETS}, start.get("project"))
        self.run.focus_panel = self.screen.get("focus_id") or self.screen.get("focus")
        groups = srv.groups(self.run.project, False)
        tools = [self._hang_up_tool(), *self._screen_tools(), *(t for g in groups for t in g.tools)]
        self.tools = ToolSession(self.run, VoiceTools(tools, 200), srv.core.db)
        self.google = None                   # the open connection to Gemini, once it is ready
        self.handle: str | None = None       # lets a new connection carry on the same session
        self.answered = False                # the last connection reached Gemini, which may still have refused it
        self.plain = False                   # leave out the optional session features, if Gemini refused them
        self.tasks: set[asyncio.Task] = set()
        self.waiting: set[str] = set()       # ids of tool calls Gemini still expects a response to
        self.owed = False                    # Gemini has a result it has not answered yet
        self.in_turn = False                 # Gemini is in the middle of a turn
        self.asked: dict[int, asyncio.Future] = {}   # what the page was asked to do, until it has
        self.active = time.monotonic()
        self.hanging_up = False              # the owner asked for the end: let Gemini finish its goodbye
        self.goodbye = asyncio.Event()       # it has
        self.tokens = 0

    # the whole session

    async def go(self) -> None:
        run, srv = self.run, self.srv
        started, notice = time.monotonic(), None
        talk = asyncio.ensure_future(self._talk())
        quiet = asyncio.ensure_future(self._quiet())
        parts = {talk, quiet, *(asyncio.ensure_future(c) for c in (self._listen(), self._hang_up(), run.cancelled.wait(), srv.stopping.wait()))}
        try:
            done, _ = await asyncio.wait(parts, return_when=asyncio.FIRST_COMPLETED)
            if talk in done and (e := talk.exception()):
                notice = str(e) if isinstance(e, ProviderError) else f"Voice stopped: {type(e).__name__}: {e}"[:300]
                if not isinstance(e, ProviderError):
                    log.error("voice session failed", exc_info=e)
            elif quiet in done:
                notice = f"Nothing happened for {QUIET_SECONDS // 60} minutes, so voice was turned off."
        finally:
            for p in parts:
                p.cancel()
            run.cancelled.set()          # withdraws cards that are still waiting
            for f in self.asked.values():
                if not f.done():
                    f.set_result({"ok": False, "text": "Voice was turned off."})
            if self.tasks:
                _, late = await asyncio.wait(self.tasks, timeout=10)
                for t in late:
                    t.cancel()
            run.status = "done"
            ms = (time.monotonic() - started) * 1000
            srv.core.db.record_telemetry("voice", srv.settings.get("voice", "model"), target="gemini-live", run_id=run.id,
                                         conversation=VOICE, ok=not notice, duration_ms=ms, tokens=self.tokens,
                                         tok_per_sec=0.0, detail=notice or "voice session")
            await self._tell("ended", notice=notice, finish=self.hanging_up)   # finish: play what is left first

    def _hang_up_tool(self) -> ModelTool:
        async def invoke(run, args):
            self.hanging_up = True
            return ToolResult(True, "Hanging up.", "read")
        return ModelTool("voice_hang_up", "End this voice session, when the owner says to hang up, stop now, turn off or goodbye.",
                         {"properties": {}, "required": []}, "voice", invoke)

    async def _hang_up(self) -> None:
        """Wait to be asked, then for the goodbye and for other work under way, but not for an unanswered card."""
        while not self.hanging_up:
            await asyncio.sleep(0.1)
        try:
            await asyncio.wait_for(self.goodbye.wait(), 3)
        except TimeoutError:
            pass
        until = time.monotonic() + 10
        while self.tasks and not self.run.waiting and time.monotonic() < until:
            await asyncio.sleep(0.1)

    # working the page

    async def _do(self, action: str, args: dict) -> dict:
        n = max(self.asked, default=0) + 1
        self.asked[n] = asyncio.get_running_loop().create_future()
        try:
            await self._tell("do", id=n, action=action, args=args)
            return await asyncio.wait_for(self.asked[n], PAGE_SECONDS)
        except TimeoutError:
            return {"ok": False, "text": "The page did not answer."}
        finally:
            del self.asked[n]

    def _screen_tools(self) -> list[ModelTool]:
        def tool(action, description, properties, required=(), effect="write"):
            async def invoke(run, args):
                if args.get("panel"):
                    if is_settings(args["panel"]):
                        args = {**args, "panel": "settings"}
                    try:                     # "mail", "calendar" or "to-dos" are the owner's words for an app
                        args = {**args, "panel": self.srv.ui.check_app(args["panel"])}
                    except ToolError:
                        pass
                if action == "read":         # what is kept from cloud models is kept from this one
                    args = {**args, "hide": list(self.srv.settings.get("local_only_apps") or [])}
                did = await self._do(action, args)
                if did.get("missing") and action in ("go", "click", "type") and (opener := self.tools.toolbox.by_name.get("ui_open_panel")):
                    opened = await opener.invoke(run, {"panel": args["panel"]})
                    if not opened.ok:
                        return opened
                    for _ in range(10):      # the page hears of the new layout on its own connection
                        await asyncio.sleep(0.2)
                        if not (did := await self._do(action, args)).get("missing"):
                            break
                if did.get("confirm"):
                    # Typing in a terminal is running a command: the owner sees it first, every time.
                    keys = args.get("text", "") + ("\n" if args.get("enter") else "") or args.get("key", "")
                    try:
                        await self.srv.core.approvals.ask(run, tool=f"screen_{action}", app=did["confirm"], effect="exec",
                                                          text="Type in the terminal", detail={"command": keys})
                    except Denied as e:
                        return ToolResult(False, str(e), effect)
                    did = await self._do(action, {**args, "confirmed": True})
                if outside := set(did.get("apps") or []) - OWN_PANELS:
                    run.mark_untrusted("screen_read", f"Read the screen ({', '.join(sorted(outside))})")
                return ToolResult(bool(did.get("ok")), str(did.get("text") or ""), effect)
            return ModelTool(f"screen_{action}", description, {"properties": properties, "required": list(required)}, "screen", invoke)

        async def show(run, args):
            """Pop something up. What an app found is drawn from its own result, so nothing is retyped or misremembered."""
            core, card = self.srv.core, {"title": str(args.get("title") or "Atomic")[:120]}
            if args.get("apps"):
                card["apps"] = {pid: core.apps[pid].description if pid in core.apps else ABOUT.get(pid, "") for pid in self.srv.ui.names()}
            elif args.get("last_result"):
                last = self.tools.toolbox.last
                if not last:
                    return ToolResult(False, "No app tool has found anything yet. Call one first, or give the text to show.")
                card |= picked(last, args.get("pick") or [])
            elif str(args.get("text") or "").strip():
                card["text"] = str(args["text"])[:20_000]
            else:
                return ToolResult(False, "Nothing to show. Set last_result or apps to true, or give text.")
            did = await self._do("show", card)
            return ToolResult(bool(did.get("ok")), str(did.get("text") or ""))

        text, panel = {"type": "string"}, {"type": "string", "description": "panel name; leave out for the whole screen"}
        target = {"type": "string", "description": "the label as shown, or a number from screen_read"}
        return [
            tool("look", "What is open on the screen: panels, the focused one, dialogs, and the field the cursor is in.", {}, effect="read"),
            tool("read", "Read the text on the screen, with a number for everything that can be clicked or typed in.", {"panel": panel}, effect="read"),
            tool("go", "Go to a section, tab, view or folder inside an app, like Models in settings, Sent in gmail or Month in gcal. Opens the app if needed.",
                 {"panel": {"type": "string", "description": "app or panel name"},
                  "section": {"type": "string", "description": "its name as shown; for one inside another, like 'Personalize > Memory'"}}, ("panel", "section")),
            tool("click", "Click a button, link, tab, list item or checkbox on the screen.", {"target": target, "panel": panel}, ("target",)),
            tool("type", "Type text where the cursor is, or in a named field. Use this for dictation.",
                 {"text": text, "field": {**target, "description": "label or number of the field; leave out to type where the cursor is"}, "panel": panel,
                  "replace": {"type": "boolean", "description": "true to replace what the field says instead of adding to it"},
                  "enter": {"type": "boolean", "description": "true to press Enter afterwards"}}, ("text",)),
            tool("key", "Press a key or shortcut where the cursor is, like Enter, Escape, Backspace, Tab or mod+b.",
                 {"key": text, "times": {"type": "integer"}}, ("key",)),
            ModelTool("screen_show", "Pop up a card on the screen. Call this whenever the owner says show, display, pop up, pull up or let me see, even 'show me a list of'.",
                      {"properties": {"title": {"type": "string", "description": "a few words, like Top 5 emails today"},
                                      "last_result": {"type": "boolean", "description": "true to show what the last app tool found, with its buttons"},
                                      "pick": {"type": "array", "items": {"type": "integer"}, "description": "with last_result: only these, by position from 1, in this order"},
                                      "apps": {"type": "boolean", "description": "true to show Atomic's apps, with buttons to open them"},
                                      "text": {"type": "string", "description": "anything else to show, written by you as short markdown"}},
                       "required": ["title"]}, "screen", show),
            tool("hide", "Close the pop-up that screen_show opened.", {}, effect="read"),
            tool("scroll", "Scroll a panel, or the pop-up if one is open.", {"direction": {"type": "string", "enum": ["up", "down", "top", "bottom"]}, "panel": panel}, ("direction",)),
        ]

    async def _quiet(self) -> None:
        while self.tasks or time.monotonic() - self.active < QUIET_SECONDS:
            await asyncio.sleep(5)

    # the browser's side

    async def _tell(self, kind: str, **data) -> None:
        try:
            await self.ws.send_text(json.dumps({"type": kind, **data}))
        except (WebSocketDisconnect, RuntimeError):
            pass                         # the page is gone; _listen ends the session

    async def _listen(self) -> None:
        while True:
            msg = await self.ws.receive()
            if msg["type"] == "websocket.disconnect":
                return
            if audio := msg.get("bytes"):
                await self._send({"realtimeInput": {"audio": {"data": base64.b64encode(audio).decode(),
                                                              "mimeType": "audio/pcm;rate=16000"}}})
            elif msg.get("text"):
                data = json.loads(msg["text"])
                if data.get("type") == "end":
                    return
                if data.get("type") == "project":
                    self.run.project = data.get("id")
                if data.get("type") == "did" and (f := self.asked.get(data.get("id"))) and not f.done():
                    f.set_result(data)

    # Gemini's side

    async def _send(self, msg: dict) -> bool:
        if not self.google:
            return False                 # between connections: audio is dropped
        try:
            await self.google.send(json.dumps(msg))
            return True
        except ConnectionClosed:
            return False                 # _talk sees it too and reconnects

    def _apps(self) -> str:
        """Every panel there is. Some, such as Today, have no tools, so nothing else would tell Gemini of them."""
        core = self.srv.core
        return "\n".join(f"- {name} ({pid}): {core.apps[pid].description if pid in core.apps else ABOUT.get(pid, '')}"
                         for pid, name in self.srv.ui.names().items())

    def _setup(self) -> dict:
        core, cfg = self.srv.core, self.srv.settings.get("voice")
        now = P.user_prefix(core.now(), self.screen.get("describe", "")).strip()
        system = P.system_prompt(core.projects.about(self.run.project), self.srv.memory.block(),
                                 f"{SPOKEN}\n\nThe apps in Atomic, all of which ui_open_panel opens, as it does Settings (models, accounts, appearance and every other setting):\n{self._apps()}\n\nWhen this session started:\n{now}", discovery=False)
        speech = {"speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": cfg["voice"]}}}} if cfg.get("voice") else {}
        tools = [{"name": t["name"], "description": t["description"],
                  **({"parameters": _gemini_schema(t["parameters"])} if t["parameters"].get("properties") else {})}
                 for t in self.tools.toolbox.schemas()]
        setup = {"model": f"models/{cfg['model'].removeprefix('models/')}",
                 "generationConfig": {"responseModalities": ["AUDIO"], **speech},
                 "systemInstruction": {"parts": [{"text": system}]}}
        if tools:
            setup["tools"] = [{"functionDeclarations": tools}]
        if not self.plain:
            setup["sessionResumption"] = {"handle": self.handle} if self.handle else {}
            setup["contextWindowCompression"] = {"slidingWindow": {}}
        return {"setup": setup}

    def _context(self, text: str) -> dict:
        """Text for Gemini to know without answering it."""
        return {"clientContent": {"turns": [{"role": "user", "parts": [{"text": text}]}], "turnComplete": False}}

    async def _talk(self) -> None:
        """Stay connected: Gemini closes long sessions, and a new connection carries on where the last one stopped."""
        failed, talked = 0, False
        while True:
            began, resumed = time.monotonic(), self.handle
            self.answered = False
            ready, why = await self._connection()
            self.google = None
            self.waiting.clear()         # results that come later are told as context instead
            talked = talked or ready
            if not ready and self.answered and resumed:
                self.handle = None       # the old session is gone: start a new one
            elif not ready and self.answered and not self.plain and "key" not in why.lower():
                self.plain = True
            elif not ready and (self.answered or not talked):
                raise ProviderError(why)
            failed = 0 if ready and time.monotonic() - began > 30 else failed + 1
            log.info("voice connection ended run=%s ready=%s: %s", self.run.id, ready, why)
            if failed > RETRIES:
                raise ProviderError(why)
            await self._tell("reconnecting")
            await asyncio.sleep(self.srv.voice.retry * 2 ** failed)

    async def _connection(self) -> tuple[bool, str]:
        """One connection, until it closes. Returns whether it got going, and why it ended."""
        ready = False
        try:
            async with connect(self.srv.voice.url, additional_headers={"x-goog-api-key": self.key}, max_size=None,
                               open_timeout=READY_SECONDS) as google:
                self.answered = True
                await google.send(json.dumps(self._setup()))
                first = json.loads(await asyncio.wait_for(google.recv(), READY_SECONDS))
                if "setupComplete" not in first:
                    return False, "Gemini did not start the voice session."
                ready = True
                self.google = google
                await self._tell("ready")
                async for raw in google:
                    msg = json.loads(raw)
                    await self._got(msg)
                    if "goAway" in msg and self.handle and not self.waiting:
                        return True, "Gemini asked for a new connection."
                return True, "Gemini closed the connection."
        except InvalidStatus as e:
            code = e.response.status_code
            return ready, ("Gemini refused the API key. Check it in Settings → Models." if code in (401, 403) else
                           f"Gemini answered {code}, so voice could not start.")
        except ConnectionClosed as e:
            reason = e.rcvd.reason if e.rcvd else ""
            return ready, f"Gemini ended the voice session: {reason[:200]}" if reason else "The connection to Gemini was lost."
        except (OSError, TimeoutError, WebSocketException):
            return ready, "Cannot reach Gemini."

    async def _got(self, msg: dict) -> None:
        c = msg.get("serverContent") or {}
        if (c.get("modelTurn") or msg.get("toolCall")) and not self.in_turn:
            # Only a new turn answers a result: one sent while Gemini was still saying "let me check" waits for the next.
            self.in_turn, self.owed = True, False
        if c:
            for part in (c.get("modelTurn") or {}).get("parts") or []:
                if data := (part.get("inlineData") or {}).get("data"):
                    self.active = time.monotonic()
                    try:
                        await self.ws.send_bytes(base64.b64decode(data))
                    except (WebSocketDisconnect, RuntimeError):
                        pass
            if c.get("interrupted"):
                self.in_turn = False
                await self._tell("interrupted")
            if self.hanging_up and (c.get("turnComplete") or c.get("interrupted")):
                self.goodbye.set()
            if c.get("turnComplete"):
                self.in_turn = False
            if c.get("turnComplete") and not self.tasks and not self.owed:
                # Like the end of a typed request: what was read for it no longer holds back the next one.
                self.run.untrusted.clear()
                self.tools.turn.messages.clear()
        for call in (msg.get("toolCall") or {}).get("functionCalls") or []:
            self.waiting.add(call["id"])
            task = asyncio.ensure_future(self._tool(call))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        # The owner spoke over a call. It is left to finish, since a card may be up or a write under way.
        self.waiting.difference_update((msg.get("toolCallCancellation") or {}).get("ids") or [])
        if update := msg.get("sessionResumptionUpdate"):
            if update.get("resumable") and update.get("newHandle"):
                self.handle = update["newHandle"]
        self.tokens += int((msg.get("usageMetadata") or {}).get("responseTokenCount") or 0)

    async def _tool(self, call: dict) -> None:
        name = call["name"]
        res = await call_tool(self.tools, name, call.get("args") or {})
        self.active = time.monotonic()
        if self.hanging_up:
            return                       # an answer would only make Gemini start talking again
        if call["id"] in self.waiting:
            self.waiting.discard(call["id"])
            self.owed = True
            if await self._send({"toolResponse": {"functionResponses": [{
                    "id": call["id"], "name": name, "response": {"result" if res.ok else "error": res.content},
                    "scheduling": "WHEN_IDLE"}]}}):
                return
        await self._send(self._context(f"[{name}, called earlier, has {'finished' if res.ok else 'failed'}. Result: {res.content}]"))


class Voice:
    """The one voice session this server can have."""

    def __init__(self, srv):
        self.srv = srv
        self.url, self.retry = URL, 0.5
        self.session: VoiceSession | None = None

    @property
    def run(self) -> Run | None:
        return self.session.run if self.session else None

    def key(self) -> str:
        """The key of a saved Gemini model, the default one first. A key for another address is not sent to Google."""
        saved = self.srv.settings.get("models", "saved") or {}
        for mid in sorted(saved, key=lambda m: m != self.srv.settings.get("models", "default")):
            if saved[mid].get("provider") == "gemini" and not saved[mid].get("endpoint"):
                if key := self.srv.core.secrets.get(f"model:{mid}"):
                    return key
        raise ToolError("Voice needs a Gemini API key. Add a Google Gemini model in Settings → Models.")

    async def serve(self, ws: WebSocket, start: dict) -> None:
        if self.session:
            raise ToolError("Voice is already on in another window.")
        self.session = VoiceSession(self.srv, ws, start, self.key())
        try:
            await self.session.go()
        finally:
            self.session = None


def setup(srv) -> None:
    srv.voice = Voice(srv)

    async def ws_voice(ws: WebSocket):
        await ws.accept()
        try:
            await srv.voice.serve(ws, json.loads(await ws.receive_text()))
        except WebSocketDisconnect:
            return
        except ToolError as e:
            await ws.send_text(json.dumps({"type": "ended", "notice": str(e)}))
        try:
            await ws.close()
        except RuntimeError:
            pass                         # the page closed it first

    srv.routes_extra.append(WebSocketRoute("/api/voice/ws", ws_voice))
