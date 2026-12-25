"""The terminal interface: the chat on the left, always, and one app on the right when a command or the assistant opens it."""
from __future__ import annotations

import asyncio
import os
import re
import shlex
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path

from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult, SuspendNotSupported
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.css.query import NoMatches
from textual.widgets import Static

from .api import Api, ApiError
from .lenses import Lens, lenses_for
from .line import Line, split_todo
from .rows import Row, RowList, clean, clip, search, spin
from .side import Side
from .stream import Answer, AppView, Asked, Dock, Help, Note, Stream, ToolCall, ViewList, choices_from, may_always
from .theme import Ink

HELP = [
    ("Type", [
        ("anything", "ask the assistant"),
        ("/mail", "open an app beside the chat; /mail invoices searches it"),
        ("/", "every app, command and skill"),
        ("!git status", "run a command yourself; the assistant sees it")]),
    ("Keys", [
        ("tab", "between the chat and the app"),
        ("esc", "stop the answer, go back, or close the app"),
        ("ctrl+y  ctrl+n", "yes or no, to an action that needs you"),
        ("ctrl+l", "always yes, for that kind of action"),
        ("pgup  pgdn", "scroll the chat; shift+tab steps through it"),
        ("ctrl+j", "new line; ctrl+g writes in your editor"),
        ("ctrl+t", "new chat"),
        ("ctrl+c", "copy, stop, or twice to quit")]),
    ("In the app", [
        ("↑ ↓ enter", "move and open; esc goes back"),
        ("[ ]", "its sections, like inbox and unread"),
        ("/", "find"),
        ("space", "select several"),
        ("o  y  u", "open the link, copy, undo"),
        ("other letters", "what is shown under the app")]),
]

SERVICES = (     # as in web/js/model-form.js
    ("ollama", "Ollama", "on this computer", {"provider": "ollama", "profile": "small"}, False),
    ("claude-code", "Claude Code", "your login on this computer", {"provider": "claude-code", "profile": "large"}, False),
    ("anthropic", "Anthropic", "", {"provider": "anthropic", "profile": "medium"}, True),
    ("openai", "OpenAI", "", {"provider": "openai", "profile": "medium"}, True),
    ("gemini", "Google Gemini", "", {"provider": "gemini", "profile": "medium"}, True),
    ("groq", "Groq", "", {"provider": "openai", "endpoint": "https://api.groq.com/openai/v1", "profile": "medium"}, True),
    ("compatible", "Other", "any OpenAI-compatible server", {"provider": "openai", "profile": "medium"}, None),
)

WIDE = 100      # room for the chat and an app side by side; below it the app is above the chat


def slug(name: str) -> str:
    """An app's name as a command: "To-dos" is /todos."""
    return name.lower().replace("-", "").replace(" ", "-")


class Atomic(App):
    CSS = """
    Screen { background: $background; color: $foreground; }
    #body { height: 1fr; }
    #chat { width: 1fr; }
    #head { height: 1; margin-bottom: 1; padding: 0 1; text-wrap: nowrap; text-overflow: ellipsis; }
    #hello { height: 1fr; display: none; padding: 0 2; }
    .empty #hello { display: block; }
    .empty #stream { display: none; }
    #side { width: 1.2fr; display: none; border-left: vkey $line; }
    .app #side { display: block; }
    .narrow #side { dock: top; width: 100%; height: 50%; border-left: none; border-bottom: hkey $line; }
    .narrow.asking #side { display: none; }
    #status { height: 1; padding: 0 1; }
    .presenting #chat, .presenting #status, .presenting #acts { display: none; }
    .presenting #side { width: 100%; height: 100%; border: none; }
    .presenting #detail { align: center middle; padding: 1 4; scrollbar-size-vertical: 0; }
    .presenting #md { width: 100%; max-width: 90; }
    .presenting #md MarkdownH1, .presenting #md MarkdownH2 { color: $accent; content-align: center middle; margin: 0 0 2 0; }
    .presenting #detail #plain { width: 100%; max-width: 90; min-width: 0; text-align: center; }
    Toast { background: $lift2; }
    """
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("ctrl+t", "new", priority=True, show=False), Binding("ctrl+g", "editor", priority=True, show=False),
        Binding("ctrl+y", "approve(True)", priority=True, show=False), Binding("ctrl+n", "approve(False)", priority=True, show=False),
        Binding("ctrl+l", "approve_always", priority=True, show=False), Binding("ctrl+c", "interrupt", priority=True, show=False),
        Binding("ctrl+q", "quit", priority=True, show=False), Binding("f1", "help", show=False),
    ]

    def __init__(self, url: str, *, terminal: tuple[str, str] | None = None, joined: bool = False, folder: str | None = None):
        super().__init__()
        self.terminal, self.joined_ = terminal, joined
        self.folder = folder or os.getcwd()
        self.ink = Ink.make(None, terminal)
        self.api = Api(url)
        self.state: dict = {"apps": [], "models": {"default": "", "saved": {}}, "approvals": [], "running": {}, "projects": [], "skills": [], "prefs": {}}
        self.conv: dict | None = None
        self.next = {"model": None, "auto_approve": False}      # for a chat that has not started
        self.contacts: list[dict] = []
        self.told: tuple[str, str, float] | None = None         # a passing message: text, tone, until when
        self.last_c = 0.0
        self.online = True
        self.mine: str | None = None            # the run this terminal started
        self.come_back = None                   # what had the keyboard before a question
        self.undoable = True                    # false after an action that cannot be taken back
        self.titled = ""
        self.dress()

    def compose(self) -> ComposeResult:
        with Horizontal(id="body"):
            with Vertical(id="chat"):
                yield Static(id="head")
                yield Static(id="hello")
                yield Stream(id="stream")
                yield Dock(id="dock")
                yield Line(id="line")
            yield Side(id="side")
        yield Static(id="status")

    def on_mount(self) -> None:
        self.side, self.line, self.stream_, self.dock_ = self.query_one(Side), self.query_one(Line), self.query_one(Stream), self.query_one(Dock)
        self.line.complete = self.complete
        self.screen.add_class("empty")
        self.line.focus_box()
        self.set_interval(1 / 12, self.beat)
        self.run_worker(self.listen(), name="events")

    async def on_unmount(self) -> None:
        await self.api.close()

    @property
    def up(self) -> bool:
        """False once the screen is being taken down, while the last timers and answers still arrive."""
        return self.is_running and not self._exit and bool(self.query("#status")) and bool(self.query("#acts"))

    # looks

    @property
    def motion(self) -> bool:
        return self.animation_level != "none" and not os.environ.get("NO_MOTION")

    def dress(self) -> None:
        self.ink = Ink.make(self.state.get("prefs"), self.terminal)
        theme = self.ink.theme()
        self.register_theme(theme)
        self.theme = theme.name

    def now(self) -> datetime:
        return datetime.now()

    def on_resize(self, event: events.Resize) -> None:
        self.screen.set_class(event.size.width < WIDE, "narrow")
        for dock in self.query(Dock):
            if dock.card:
                dock.draw()

    def beat(self) -> None:
        """The small things that move: the mark while something works, and a message that has been read."""
        if not self.up:
            return
        ink, busy = self.ink, bool(self.state["running"])
        t = Text(no_wrap=True, overflow="ellipsis")
        t.append(f"{spin()} " if busy and self.motion else "⠶⠂ " if busy else "⠐⠂ ", ink.accent if self.online else ink.err)
        t.append(clean((self.conv or {}).get("title") or "") or ("New chat" if self.conv else "atomic"), f"bold {ink.fg}")
        self.put("#head", t)
        if self.told and time.monotonic() > self.told[2]:
            self.told = None
        self.hints()
        title = "atomic" + (" · needs you" if any(map(self.for_here, self.state["approvals"])) else " · working" if busy else "")
        if title != self.titled and self._driver:
            self.titled = title
            self._driver.write(f"\x1b]2;{title}\x07")

    def put(self, where: str, text: Text) -> None:
        """Update a line of text only if it changed."""
        box = self.query_one(where, Static)
        if getattr(box, "last_put", None) != text or getattr(box, "last_spans", None) != text.spans:
            box.last_put, box.last_spans = text, list(text.spans)
            box.update(text)

    def say(self, text: str, tone: str = "ok", seconds: float = 5) -> None:
        """A passing message at the bottom."""
        self.told = (clean(text), tone, time.monotonic() + seconds)
        self.hints()

    def hints(self) -> None:
        ink = self.ink
        left = Text(no_wrap=True, overflow="ellipsis")
        if self.told and not (self.line.question and self.told[1] == "ok"):
            left.append(self.told[0], getattr(ink, self.told[1]))
        elif not self.online:
            left.append("Lost the server. Trying again…", ink.err)
        else:
            for k, what in self.hint_keys():
                left.append(k, ink.muted).append(f" {what}   ", ink.faint)
        right = Text(no_wrap=True)
        others = len([c for c in self.state["running"] if not self.conv or c != self.conv["id"]])
        if others:
            right.append(f"{others} more working  ", ink.info)
        if self.api.project:
            right.append(f"{clean(self.api.project)}  ", ink.muted)
        if self.auto:
            right.append("auto-approve  ", f"bold {ink.warn}")
        model = self.model_name()
        right.append(clip(clean(model), 34) if model else "no model", ink.muted if model else ink.warn)
        width = self.size.width - 2
        left.truncate(max(0, width - right.cell_len - 2), overflow="ellipsis", pad=False)
        left.append(" " * max(1, width - left.cell_len - right.cell_len))
        self.put("#status", left.append_text(right))

    def hint_keys(self) -> list[tuple[str, str]]:
        q, lens = self.line.question, self.side.lens
        if q:
            return [("enter", "ok"), ("esc", "cancel")] + ([("tab", "pick"), ("↑↓", "choose")] if q.options and not callable(q.options) else [])
        if self.side.focused_here:
            moves = [*([("←→", "turn")] if self.side.turning else []), ("↑↓", "scroll")] if self.side.has_class("reading") else [("↑↓", "move"), ("enter", "open"), ("/", "find"), ("space", "select")]
            return [*moves, ("tab", "chat"), ("esc", "back" if self.side.can_go_back else "close")]
        if self.running:
            return [("esc", "stop")]
        if self.focused is not None and self.stream_ in self.focused.ancestors:
            return [("↑↓", "step"), ("enter", "open"), ("y", "copy"), ("tab", "back")]
        return ([("tab", f"go to {lens.name}"), ("esc", "close it")] if lens else []) + [("/", "apps and commands"), ("f1", "help")]

    def placeholder(self) -> str:
        if not self.state["models"]["saved"]:
            return "Type /connect to set up a model"
        return "Ask about it" if self.side.about() else "Reply" if self.conv else "Ask anything"

    def line_about(self) -> None:
        self.line.about(self.side.about())

    def draw_hello(self) -> None:
        """An empty chat: what can be typed."""
        ink, t = self.ink, Text()
        if not self.state["models"]["saved"]:
            t.append("/connect", ink.accent).append("  set up a model to talk to\n\n", ink.muted)
        names = [slug(x.name) for x in self.side.lenses if x.app not in ("chats", "memory")]
        if names:
            t.append("Ask anything, or open an app beside the chat.\n\n", ink.muted)
            wide = max(map(len, names)) + 4
            for i, n in enumerate(names):
                t.append(f"/{n:<{wide}}", ink.accent).append("\n" if i % 3 == 2 else "")
            t.append("\n\n" if len(names) % 3 else "\n").append("/chats", ink.accent).append("  go on with an earlier one", ink.muted)
        self.put("#hello", t)

    # the server

    async def listen(self) -> None:
        async for ev in self.api.events():
            if not self.up:
                return
            try:
                await self.heard(ev)
            except ApiError as e:
                self.say(str(e), "err")
            except NoMatches:
                if self.up:
                    raise

    async def heard(self, ev: dict) -> None:
        kind = ev["kind"]
        if kind == "connected":
            first = not self.state["apps"]
            self.online = True
            await self.load_state()
            if first:
                self.find_project()
                self.load_people()
            elif self.conv:
                await self.open_chat(self.conv["id"], focus=False)
        elif kind == "disconnected":
            self.online = False
        elif kind == "run":
            await self.run_event(ev)
        elif kind == "run_started":
            cid = ev["conversation"]
            self.state["running"][cid] = {"run": ev["run"], "waiting": False}
            if self.conv and self.conv["id"] == cid and ev["run"] != self.mine:
                if self.mine is None:      # it was started somewhere else
                    await self.open_chat(cid, focus=False)
                self.mine = None
        elif kind == "run_done":
            self.state["running"].pop(ev["conversation"], None)
        elif kind == "approval":
            self.state["approvals"].append(ev["card"])
            self.cards()
            if self.for_here(ev["card"]):
                self.ring()
        elif kind == "approval_done":
            self.state["approvals"] = [c for c in self.state["approvals"] if c["id"] != ev["id"]]
            self.stream_.settle(ev["id"], ev["status"])
            self.cards()
        elif kind == "undo_added":
            self.undoable = True
        elif kind == "notification":
            self.notify(clip(clean(ev.get("text")), 200), title=clean(ev.get("title")), markup=False, timeout=8)
            self.ring()
        elif kind == "show" and ev["conversation"] in (None, self.conv and self.conv["id"]):
            self.led_to(ev["app"], ev["params"])
        elif kind == "show_project" and ev["conversation"] in (None, self.conv and self.conv["id"]):
            self.api.project = ev["id"]
            self.redraw()
        elif kind == "prefs":
            await self.load_state()
            self.dress()
            self.redraw()
        elif kind in ("settings", "projects", "accounts", "mcp"):
            await self.load_state()
        elif kind == "conversations" and self.conv:
            self.run_worker(self.sync_conv, group="sync", exclusive=True)
        if ev.get("app") == "contacts":
            self.load_people()
        self.side.refresh_for(kind, ev.get("app"))

    async def load_state(self) -> None:
        self.state = await self.api.get("/api/state")
        self.state["approvals"] = [c for c in self.state["approvals"] if c["status"] == "waiting"]
        self.dress()
        self.side.set_lenses(lenses_for(self.state["apps"], {a["id"]: a["listing"] for a in self.state["apps"] if a.get("listing")}))
        self.cards()
        self.redraw()

    def redraw(self) -> None:
        self.line.draw()
        self.draw_hello()
        self.side.draw_where()
        self.side.draw_acts()
        for w in self.query(RowList):
            w.refresh()

    async def sync_conv(self) -> None:
        """The title, model or approval mode of this chat may have been changed elsewhere."""
        if self.conv:
            try:
                c = await self.api.get(f"/api/conversations/{self.conv['id']}")
            except ApiError:
                return
            if self.conv and self.conv["id"] == c["id"]:
                self.conv = c

    def find_project(self) -> None:
        """The project of the folder Atomic was started in, if it is one."""
        here = Path(self.folder).resolve()
        for p in self.state["projects"]:
            root = Path(p["path"]).expanduser().resolve()
            if not p["missing"] and (here == root or root in here.parents):
                self.api.project = p["id"]

    def ring(self) -> None:
        if not self.app_focus:
            self.bell()

    def load_people(self) -> None:
        """For completing an address."""
        async def go():
            if any(a["id"] == "contacts" for a in self.state["apps"]):
                try:
                    self.contacts = await self.api.call("contacts", "details")
                except ApiError:
                    pass
        self.run_worker(go(), group="people", exclusive=True)

    # the conversation

    @property
    def running(self) -> bool:
        return bool(self.conv) and self.conv["id"] in self.state["running"]

    @property
    def auto(self) -> bool:
        return bool((self.conv or self.next).get("auto_approve"))

    def model_name(self) -> str:
        return (self.conv or self.next).get("model") or self.state["models"]["default"] or ""

    async def ensure_chat(self) -> dict:
        if not self.conv:
            self.conv = await self.api.post("/api/conversations", {**self.next, "project": self.api.project})
            self.stream_.conv = self.conv
        self.screen.remove_class("empty")
        return self.conv

    async def open_chat(self, cid: str, focus: bool = True) -> None:
        self.conv = await self.api.get(f"/api/conversations/{cid}")
        self.screen.remove_class("empty")
        run = self.conv.get("run")
        self.mine = run["id"] if run and run["status"] == "running" else None
        self.line.choices = []
        await self.stream_.show(self.conv)
        self.offer()
        self.cards()
        self.line.draw()
        if focus:
            self.line.focus_box()

    async def chat_gone(self, cid: str) -> None:
        if self.conv and self.conv["id"] == cid:
            await self.new_chat(focus=False)

    async def new_chat(self, focus: bool = True) -> None:
        self.end_present()
        self.conv, self.mine, self.line.choices = None, None, []
        self.next = {"model": None, "auto_approve": False}
        await self.stream_.show(None)
        self.screen.add_class("empty")
        if focus:
            self.line.focus_box()
        self.line.suggest()
        self.line.draw()
        self.cards()

    def action_new(self) -> None:
        self.run_worker(self.new_chat())

    @on(Line.Sent)
    def sent(self, event: Line.Sent) -> None:
        self.run_worker(self.do(event.text), group="do")

    async def do(self, text: str) -> None:
        """What the line says, by its first character."""
        try:
            if text.startswith("!"):
                await self.shell(text[1:].strip())
            elif text.startswith("/") and await self.command(text[1:]):
                pass
            else:
                await self.send(text)
        except ApiError as e:
            self.say(str(e), "err", 10)
            if not self.line.text:
                self.line.text = text          # nothing typed is lost

    async def send(self, text: str) -> None:
        if not self.state["models"]["saved"]:
            await self.connect()
            if not self.state["models"]["saved"]:
                self.line.text = text
                return
        if self.running:
            raise ApiError("Still answering. Press esc to stop it, or wait.")
        body = {"text": text, "project": self.api.project, "screen": {}}
        if self.side.lens:
            body["screen"] = self.side.screen_words()
            self.side.items.clear_marks()
        body["screen"]["opens"] = [x.app for x in self.side.lenses]
        conv = await self.ensure_chat()
        self.line.choices = []
        self.line.suggest()
        self.mine = "asking"
        self.stream_.seen = 0
        await self.stream_.add(Asked(text))
        self.stream_.anchor()
        try:
            r = await self.api.post(f"/api/conversations/{conv['id']}/send", body)
        except ApiError:
            self.mine = None
            await self.stream_.children[-1].remove()
            raise
        self.mine = r["run"]
        self.line.draw()

    async def run_event(self, msg: dict) -> None:
        ev, cid = msg["event"], msg["conversation"]
        if cid in self.state["running"]:
            self.state["running"][cid]["waiting"] = ev["kind"] == "approval" and not ev["card"].get("auto")
        if not self.conv or cid != self.conv["id"] or msg["n"] <= self.stream_.seen:
            return
        self.stream_.seen = msg["n"]
        await self.stream_.apply(ev)
        if ev["kind"] == "done":
            self.state["running"].pop(cid, None)
            self.mine = None
            self.stream_.seen = 0
            self.ring()
            self.offer()
            self.run_worker(self.sync_conv, group="sync", exclusive=True)      # it has a title now
            self.line.draw()
            if ev.get("form"):
                self.run_worker(self.fill_form(ev["form"], ev["message"]), group="form", exclusive=True)

    def offer(self) -> None:
        """Replies to a question that ends in a short list, under the empty line."""
        last = next((b for b in reversed(self.stream_.children) if not isinstance(b, Note)), None)
        items = choices_from(last.said) if isinstance(last, Answer) and not self.running else []
        self.line.choices = [Row(t, t, run=lambda t=t: self.run_worker(self.do(t), group="do")) for t in items]
        if not self.line.text:
            self.line.suggest()

    async def fill_form(self, form: dict, message: int | None) -> None:
        """Ask on the line for what a tool call was missing, then run it."""
        args = {f["name"]: f["value"] for f in form["fields"] if "value" in f}
        for f in form["fields"]:
            if f["name"] in args or not f["required"]:
                continue
            options = [Row(str(x), str(x)) for x in f["enum"]] if f.get("enum") else [Row("yes", "yes"), Row("no", "no")] if f["type"] == "boolean" else None
            while True:
                got = await self.ask(f["label"].lower(), options, hint=f["help"])
                if got is None:
                    return self.say("Not done: it needs that detail.", "warn")
                value = got.key if isinstance(got, Row) else got
                try:
                    args[f["name"]] = {"integer": int, "number": float, "boolean": lambda v: v == "yes",
                                       "array": lambda v: [x.strip() for x in v.split(",") if x.strip()]}.get(f["type"], str)(value)
                    break
                except ValueError:
                    self.say("That should be a number.", "warn")
        try:
            await self.owner_call(form["tool"], args, message)
        except ApiError as e:
            self.say(str(e), "err", 10)

    async def owner_call(self, name: str, args: dict, message: int | None = None) -> None:
        """Run an app's tool from the chat, as the owner. The assistant sees it in the history."""
        conv = await self.ensure_chat()
        block = await self.stream_.add(ToolCall(name, args, by_owner=True))
        self.stream_.anchor()
        try:
            r = await self.api.post(f"/api/conversations/{conv['id']}/call", {"tool": name, "args": args, "form_message": message})
        except ApiError as e:
            block.finish(False, str(e))
            block.add_class("open")
            return
        block.finish(True, r["content"], r["undo"])
        if r["view"]:
            await self.stream_.add(AppView(r["view"], r["text"] or ""))
        elif r["text"]:
            await self.stream_.add(Answer(r["text"]))

    @on(ViewList.Act)
    def view_act(self, event: ViewList.Act) -> None:
        async def go():
            try:
                await self.owner_call(event.action["tool"], event.action["args"])
                view.ran(event.row)
            except ApiError as e:
                self.say(str(e), "err")
        view = event.control or event._sender
        self.run_worker(go(), group="do")

    async def shell(self, command: str) -> None:
        if not command:
            return self.outside([os.environ.get("SHELL") or "sh"])
        if self.running:
            raise ApiError("Still answering. Press esc to stop it, or wait.")
        folder = self.folder if self.api.project else None
        await self.owner_call("terminal_run_command", {"command": command, **({"folder": folder} if folder else {})})

    def tool_label(self, name: str) -> tuple[str, str]:
        app, _, what = name.partition("_")
        found = next((a["name"] for a in self.state["apps"] if a["id"] == app), None)
        return (found, what.replace("_", " ")) if found else ("", name.removeprefix("ui_").replace("_", " "))

    # approvals

    def for_here(self, card: dict) -> bool:
        """Asked for in this chat, by background work, or in the terminal. What was asked in the browser is answered there."""
        return card.get("surface") != "gui" or bool(self.conv) and card.get("conversation") == self.conv["id"]

    def cards(self) -> None:
        mine = self.conv["id"] if self.conv else None
        self.dock_.set_cards(sorted(filter(self.for_here, self.state["approvals"]), key=lambda c: c.get("conversation") != mine))
        if self.dock_.card:
            self.end_present()          # it needs an answer, and the answer is typed in the chat
        self.refresh_bindings()

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        if action in ("approve", "approve_always"):
            card = self.dock_.card if self.is_mounted else None
            return bool(card) and (action == "approve" or may_always(card))
        return True

    def action_approve(self, yes: bool, always: bool = False) -> None:
        card = self.dock_.card
        if not card:
            return
        if yes and not self.dock_.ready:
            return self.say("That only just appeared. Press again once you have read it.", "warn")

        async def go():
            try:
                await self.api.post(f"/api/approvals/{card['id']}", {"approved": yes, "always": always})
            except ApiError as e:
                self.say(str(e), "err")
        self.run_worker(go())

    def action_approve_always(self) -> None:
        if self.dock_.card and may_always(self.dock_.card):
            self.action_approve(True, True)

    # acting on apps

    async def run_tool(self, app: str, name: str, calls: list[dict], said: str = "") -> None:
        """Run a tool once for each row, and say so, with undo if there is one."""
        undo = None
        for args in calls:
            _, undo = await self.api.call_undo(app, name, args)
        self.undoable = undo is not None
        if said:
            many = f" {len(calls)}" if len(calls) > 1 else ""
            self.say(f"{said}{many}" + ((" · /undo takes it back" if self.line.focused_here else " · u to undo") if undo else ""))

    def undo(self, uid: str | None = None) -> None:
        if not uid and not self.undoable:
            self.undoable = True
            return self.say("The last action cannot be undone. Once more undoes the one before it.", "warn")

        async def go():
            try:
                await self.api.post("/api/undo", {"id": uid})
            except ApiError as e:
                return self.say(str(e), "warn")
            self.say("Undone")
            for b in self.stream_.query(ToolCall):
                if uid and b.undo_id == uid:
                    b.undone = True
                    b.draw()
        self.run_worker(go())

    def action_undo(self) -> None:
        self.undo()

    async def add_todo(self, text: str) -> None:
        what, when, shown = split_todo(text, self.now().astimezone())
        await self.run_tool("reminders", "add_todo", [{"text": what, "when": when}], f"To-do added{f' for {shown}' if shown else ''}")

    def people(self, text: str) -> list[Row]:
        rows = [Row(c["id"], c["name"], "", c["email"], data=c) for c in self.contacts if c.get("email")]
        return search(rows, text)[:8]

    async def top_folder(self) -> str:
        return (await self.api.call("files", "list_files"))["folder"]

    def open_link(self, url: str) -> None:
        if url.startswith(("https://", "http://", "mailto:")):
            self.open_url(url)
            self.say(f"Opened {clip(url, 80)}")

    def copy(self, text: str) -> None:
        self.copy_to_clipboard(text)
        self.say("Copied")

    # other programs

    def outside(self, command: list[str]) -> bool:
        """Give the terminal to another program until it ends."""
        try:
            with self.suspend():
                subprocess.run(command, cwd=self.folder)
        except SuspendNotSupported:
            self.say("This terminal cannot be handed to another program.", "err")
            return False
        except OSError as e:
            self.say(f"Could not start {command[0]}: {e.strerror}", "err")
            return False
        self.refresh(layout=True)
        return True

    async def edit_file(self, path: str, line: int | None = None) -> None:
        editor = shlex.split(os.environ.get("VISUAL") or os.environ.get("EDITOR") or ("notepad" if os.name == "nt" else "vi"))
        name = Path(editor[0]).name
        at = [f"+{line}"] if line and name in ("vi", "vim", "nvim", "nano", "emacs", "hx", "micro") else []
        self.outside([*editor, *at, path])

    async def edit_text(self, text: str, name: str = "text.md", help: str = "") -> str | None:
        """Write text in the owner's editor. None if it was left as it was."""
        with tempfile.TemporaryDirectory(prefix="atomic-") as folder:
            p = Path(folder) / name
            p.write_text(text + (f"\n\n<!-- {help} -->\n" if help else ""), "utf-8")
            await self.edit_file(str(p))
            got = re.sub(r"\s*<!--.*?-->\s*\Z", "", p.read_text("utf-8"), flags=re.S) if help else p.read_text("utf-8")
        return None if got.strip() == text.strip() else got.strip("\n")

    async def _write_line(self) -> None:
        got = await self.edit_text(self.line.text)
        if got is not None:
            self.line.text = got
        self.line.focus_box()

    def action_editor(self) -> None:
        if not (self.line.question and self.line.question.secret):
            self.run_worker(self._write_line(), group="editor")

    # the line

    async def ask(self, label: str, options=None, **kw):
        self.end_present()
        if not self.line.question:
            self.come_back = self.focused
        return await self.line.ask(label, options, **kw)

    def asked(self) -> None:
        back, self.come_back = self.come_back, None
        if back is not None and back.is_attached and back.display:
            back.focus()
        self.line_about()

    def fill_line(self, text: str) -> None:
        self.line.text = text
        self.line.focus_box()

    def commands(self) -> list[tuple[str, str]]:
        return [("new", "start a new chat"), ("close", "close the app"), ("model", "choose the model"), ("connect", "add a model"),
                ("auto", "approve actions in this chat without asking" if not self.auto else "ask before actions again"),
                ("stop", "stop the answer"), ("undo", "take back the last change"), ("copy", "copy the last answer"),
                ("retry", "ask the last question again"), ("project", "work in a folder"), ("web", "open the web interface"),
                ("help", "what you can type, and the keys"), ("quit", "leave")]

    def complete(self, text: str) -> list[Row]:
        """The menu for what is typed so far."""
        if "\n" in text:
            return []
        if text.startswith("/") and " " not in text:
            do = lambda what: (lambda: self.run_worker(self.do(what), group="do"))
            rows = [Row(f"a:{x.app}", f"/{slug(x.name)}", "app", run=do(f"/{slug(x.name)}"), data={"fill": f"/{slug(x.name)} "}) for x in self.side.lenses]
            rows += [Row(n, f"/{n}", "", about, run=do(f"/{n}")) for n, about in self.commands() if n != "close" or self.side.lens]
            rows += [Row(f"skill:{s['name']}", f"/{s['name']}", "skill", s["description"], data={"fill": f"/{s['name']} "}) for s in self.state["skills"]]
            return search(rows, text[1:])
        return []

    # the app on the right

    def app_named(self, name: str) -> Lens | None:
        """The app a command names: /mail, /gmail, or the start of it."""
        name = name.lower()
        return next((x for x in self.side.lenses if name in (slug(x.name), x.app)), None) or (
            next((x for x in self.side.lenses if slug(x.name).startswith(name)), None) if len(name) > 2 and name not in [s["name"] for s in self.state["skills"]] else None)

    def show_side(self) -> None:
        self.screen.add_class("app")
        self.line_about()
        self.line.draw()
        self.hints()

    def go_app(self, app: str, **where) -> None:
        """Open an app. The keyboard stays in the chat, except for a list there is nothing to ask about."""
        self.side.open(app, **where)
        self.show_side()
        if app == "chats":
            self.side.focus_items()

    def led_to(self, app: str | None, params: dict) -> None:
        """The assistant opened something, or closed what was open. It never takes the keyboard."""
        if app is None:
            return self.close_app()
        if lens := self.side.lens_for(app):
            if app != "presentations":
                self.end_present()
            section, path, key = lens.locate(params)
            self.side.open(lens.app, section=section, path=path, key=key, read=bool(key))
            self.show_side()

    @property
    def presenting(self) -> bool:
        return self.screen.has_class("presenting")

    def present(self, deck: str, slide: str) -> None:
        """One slide on the whole screen."""
        self.side.open("presentations", path=[deck], key=slide, read=True)
        self.side.focus_items()             # the keys turn the slides, wherever the cursor was
        self.screen.add_class("presenting")
        self.show_side()

    def end_present(self) -> None:
        if self.presenting:
            self.screen.remove_class("presenting")
            self.side.shown_key = None          # drawn again, with its notes
            self.side.show_row()
            self.side.draw_where()

    def close_app(self) -> None:
        self.end_present()
        had = self.side.focused_here
        self.side.close()
        self.screen.remove_class("app")
        self.line_about()
        self.line.draw()
        if had:
            self.line.focus_box()

    async def command(self, text: str) -> bool:
        name, _, rest = text.partition(" ")
        rest = rest.strip()
        if name == "new":
            await self.new_chat()
        elif name == "close":
            self.close_app()
        elif name == "model":
            await self.pick_model(rest)
        elif name == "connect":
            await self.connect()
        elif name == "auto":
            await self.set_chat(auto_approve=not self.auto)
            self.say("Actions in this chat run without asking. /auto turns it off." if self.auto else "Atomic asks before actions again.", "warn" if self.auto else "ok")
        elif name == "stop":
            await self.stop()
        elif name == "undo":
            self.undo()
        elif name == "copy":
            text = self.stream_.last_answer()
            self.copy(text) if text else self.say("There is no answer to copy.", "warn")
        elif name == "retry":
            if q := self.stream_.last_question():
                await self.send(q)
        elif name == "project":
            await self.pick_project(rest)
        elif name == "web":
            self.open_link(self.api.url)
        elif name == "help":
            self.action_help()
        elif name in ("quit", "exit", "q"):
            self.exit()
        elif lens := self.app_named(name):
            self.go_app(lens.app, words=rest or None)
        else:
            return False           # a skill, or words that happen to start with a slash
        return True

    async def set_chat(self, **fields) -> None:
        if self.conv:
            self.conv = {**self.conv, **await self.api.request("PATCH", f"/api/conversations/{self.conv['id']}", fields)}
        else:
            self.next.update(fields)
        self.hints()

    async def pick_model(self, words: str = "") -> None:
        saved = self.state["models"]["saved"]
        if not saved:
            return await self.connect()
        rows = [Row(m, m, "in use" if m == self.model_name() else "", "on this computer" if c.get("local") else c.get("provider", "")) for m, c in saved.items()]
        got = await self.ask("model", [*rows, Row("+", "Add a model…", glyph="+")], value=words, free=False)
        if got and got.key == "+":
            await self.connect()
        elif got:
            await self.set_chat(model=got.key)
            self.say(f"This chat uses {got.key}.")

    async def connect(self) -> None:
        """Add a model, one question at a time."""
        got = await self.ask("connect a model from", [Row(k, name, "", about, data={"cfg": cfg, "key": key}) for k, name, about, cfg, key in SERVICES], free=False)
        if not got:
            return
        cfg, wants = dict(got.data["cfg"]), got.data["key"]
        if got.key == "compatible":
            url = await self.ask("server address", hint="http://localhost:1234/v1")
            if not url:
                return
            cfg["endpoint"] = url
        secret = ""
        if wants is not False:
            secret = await self.ask(f"{got.title} key", secret=True, empty_ok=wants is None, hint="paste it")
            if secret is None:
                return
        self.say("Looking for models…", "muted", 30)
        found = await self.api.post("/api/models/discover", {"provider": cfg["provider"], "endpoint": cfg.get("endpoint"), "key": secret})
        self.told = None
        if found.get("error") and not found["models"]:
            raise ApiError(found["error"])
        if not found["models"] and got.key == "ollama":
            raise ApiError("Ollama has no models yet. Run: ollama pull qwen3:4b-instruct")
        rows = [Row(m, m) for m in found["models"]]
        model = await self.ask("model", rows, free=False) if rows else await self.ask("model id")
        if not model:
            return
        mid = model.key if isinstance(model, Row) else model
        settings = await self.api.get("/api/settings")
        saved, name, n = settings["models"]["saved"], mid, 2
        while name in saved:
            name, n = f"{mid}-{n}", n + 1
        if secret:
            await self.api.post("/api/secrets", {"name": f"model:{name}", "value": secret})
        await self.api.request("PUT", "/api/settings", {"models": {**settings["models"], "saved": {**saved, name: {**cfg, "model": mid}}}})
        await self.load_state()
        if self.state["models"]["default"] != name:
            await self.set_chat(model=name)
        self.say(f"Using {name}.")

    async def pick_project(self, words: str = "") -> None:
        if words:
            p = await self.api.post("/api/projects", {"path": str((Path(self.folder) / Path(words).expanduser()).resolve())})
        else:
            rows = [Row(p["id"], p["name"], "open" if p["id"] == self.api.project else "", p["path"]) for p in self.state["projects"] if not p["missing"]]
            here = Path(self.folder).resolve()
            if not any(Path(p["path"]).expanduser().resolve() == here for p in self.state["projects"]):
                rows.append(Row("+", f"This folder: {here.name}", "", str(here), glyph="+"))
            got = await self.ask("project", [*rows, Row("", "None")], free=False)
            if not got:
                return
            if not got.key:
                self.api.project = None
                return self.say("No project is open.")
            p = await self.api.post("/api/projects", {"path": self.folder}) if got.key == "+" else next(p for p in self.state["projects"] if p["id"] == got.key)
        self.api.project = p["id"]
        await self.load_state()
        self.side.seen.clear()
        self.say(f"Working in {p['name']}. The assistant can read and change its files.")

    # moving around

    @on(Line.Back)
    def back(self) -> None:
        if self.running:
            self.run_worker(self.stop())
        elif self.side.lens:
            self.close_app()

    async def stop(self) -> None:
        if self.running:
            await self.api.post(f"/api/conversations/{self.conv['id']}/stop")

    def action_body(self) -> None:
        """From the line to the app, or to the conversation if none is open."""
        if self.side.lens:
            (self.side.detail if self.side.has_class("reading") else self.side.items).focus()
        else:
            self.stream_.action_last()

    def action_stream(self) -> None:
        self.stream_.action_last()

    def action_line(self) -> None:
        self.end_present()
        self.line.focus_box()

    def action_help(self) -> None:
        self.end_present()
        async def go():
            self.screen.remove_class("empty")
            await self.stream_.query(Help).remove()
            block = await self.stream_.add(Help(HELP))
            self.stream_.release_anchor()
            block.focus(scroll_visible=False)
            self.call_after_refresh(self.stream_.scroll_to_widget, block, top=True, animate=False)
        self.run_worker(go())

    def action_interrupt(self) -> None:
        picked = self.screen.get_selected_text() or getattr(self.focused, "selected_text", "")
        if picked:
            self.copy(picked)
            self.screen.clear_selection()
        elif self.line.question:
            self.line.answer(None)
        elif self.running:
            self.run_worker(self.stop())
        elif time.monotonic() - self.last_c < 2:
            self.exit()
        elif self.line.text:
            self.line.text = ""
        else:
            self.last_c = time.monotonic()
            self.say("Press ctrl+c again to leave.", "muted", 2)

    def on_descendant_focus(self, event) -> None:
        self.line.draw()
        self.hints()

    def on_descendant_blur(self, event) -> None:
        self.call_after_refresh(self.line.draw)
