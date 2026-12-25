"""The stream: one conversation as blocks that stay live. A tool call opens to its result, a list from an app keeps its
buttons, and what ran can be undone from where it is shown."""
from __future__ import annotations

import asyncio
import json
import re
import time

from rich.style import Style
from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import Markdown, Static

from .rows import Row, RowList, clean, clean_block, clip, spin

SHOW_LAST = 80      # messages drawn when a long chat is opened
ANSI = re.compile(r"\x1b(\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)|[@-_])")


def short_args(args: dict | None) -> str:
    def value(v) -> str:
        if not isinstance(v, str):
            return json.dumps(v, ensure_ascii=False)
        return "…/" + "/".join(v.split("/")[-2:]) if v.startswith("/") and len(v) > 40 else v
    return clean(", ".join(f"{k}: {value(v)}" for k, v in (args or {}).items()))


class Block(Vertical, can_focus=True):
    DEFAULT_CSS = """
    Block { height: auto; padding: 0 1 0 0; border-left: blank; margin: 0 0 1 0; }
    Block:focus, Block:focus-within { border-left: outer $accent; }
    Block.tight { margin: 0; }
    """

    def copy_text(self) -> str:
        return ""

    def open(self) -> None:
        """Enter on the block."""


class Asked(Block):
    """What the owner said."""
    DEFAULT_CSS = "Asked { margin: 1 0 1 0; }"

    def __init__(self, text: str):
        super().__init__()
        self.said = text

    def compose(self) -> ComposeResult:
        ink = self.app.ink
        yield Static(Text.assemble(("❯ ", f"bold {ink.accent}"), (clean_block(self.said), "bold")))

    def copy_text(self) -> str:
        return self.said

    def open(self) -> None:
        self.app.fill_line(self.said)


class Answer(Block):
    """A reply, drawn as it arrives."""
    DEFAULT_CSS = """
    Answer { margin: 1 0; }
    Answer Markdown { padding: 0 0 0 1; background: transparent; }
    Answer MarkdownBlock { margin: 0 0 1 0; }
    Answer MarkdownBlock:last-child { margin: 0; }
    Answer MarkdownH1, Answer MarkdownH2, Answer MarkdownH3 { content-align: left middle; text-style: bold; color: $accent; background: transparent; border: none; padding: 0; }
    Answer MarkdownFence { background: $lift; max-height: 40; }
    """

    def __init__(self, text: str = ""):
        super().__init__()
        self.said = text
        self.body = Markdown(clean_block(text))
        self.stream = None

    def compose(self) -> ComposeResult:
        yield self.body

    async def add(self, more: str) -> None:
        self.said += more
        if self.stream is None:
            self.stream = Markdown.get_stream(self.body)
        await self.stream.write(clean_block(more))

    async def end(self) -> None:
        if self.stream is not None:
            stream, self.stream = self.stream, None
            await stream.stop()

    def copy_text(self) -> str:
        return self.said


class ToolCall(Block):
    """One tool call on one line, until it is opened."""
    DEFAULT_CSS = """
    ToolCall { margin: 0; }
    ToolCall #head { text-wrap: nowrap; text-overflow: ellipsis; }
    ToolCall #more { display: none; padding: 0 0 0 3; color: $muted; max-height: 24; overflow-y: auto; }
    ToolCall.open #more { display: block; }
    ToolCall ViewList { margin-left: 2; }
    """

    def __init__(self, name: str, args: dict | None, by_owner: bool = False):
        super().__init__()
        self.name_, self.args, self.by_owner = name, args or {}, by_owner
        self.state, self.began, self.took = "running", time.monotonic(), 0.0
        self.content, self.undo_id, self.undone = "", None, False
        self.view: dict | None = None
        self.card, self.verdict = None, ""       # the approval it waited for, and how that ended
        self.shell = name == "terminal_run_command"

    def compose(self) -> ComposeResult:
        yield Static(id="head")
        yield Static(id="more")

    def on_mount(self) -> None:
        self.timer = self.set_interval(1 / 12, self.draw, pause=self.state != "running")
        self.draw() if self.state == "running" else self.settled()

    def finish(self, ok: bool, content: str = "", undo: str | None = None, view: dict | None = None, took: bool = True) -> None:
        self.state, self.content, self.undo_id = "ok" if ok else "failed", content or "", undo
        self.took, self.view = time.monotonic() - self.began if took else 0, view
        if self.is_mounted:
            self.settled()

    def settled(self) -> None:
        self.timer.pause()
        if self.view:
            self.mount(ViewList(self.view))
        elif self.shell and self.by_owner:
            self.add_class("open")
        self.draw()

    def draw(self) -> None:
        if not self.is_attached:
            return
        ink = self.app.ink
        mark, colour = {"running": (spin(), ink.accent), "ok": ("✓ ", ink.ok), "failed": ("✗ ", ink.err)}[self.state]
        t = Text()
        t.append(f" {mark} ", colour)
        if self.shell:
            t.append("$ ", ink.faint).append(clean(self.args.get("command", "")), ink.fg if self.by_owner else ink.muted)
        else:
            app, what = self.app.tool_label(self.name_)
            t.append(f"{app} ", ink.muted).append(what, ink.fg)
            if self.args:
                t.append(f"  {clip(short_args(self.args), 90)}", ink.faint)
        if self.card:
            t.append("  needs your yes", ink.warn)
        elif self.verdict:
            t.append(f"  {self.verdict}", ink.err if self.verdict == "denied" else ink.ok)
        if self.took >= 0.1:
            t.append(f"  {self.took:.1f}s", ink.faint)
        if self.undone:
            t.append("  undone", ink.warn)
        elif self.undo_id:
            t.append("  u undo", ink.faint)
        self.query_one("#head", Static).update(t)
        if self.content and self.state != "running":
            self.query_one("#more", Static).update(self.result())

    def settle(self, status: str) -> None:
        self.card, self.verdict = None, status
        self.draw()

    def result(self) -> Text:
        text = self.content
        try:
            value = json.loads(text)
        except ValueError:
            value = None
        ink = self.app.ink
        if self.shell and isinstance(value, dict) and "output" in value:
            out = Text.from_ansi(str(value["output"]).rstrip() or "(no output)")
            if value.get("exit_code"):
                out.append(f"\nexit code {value['exit_code']}", ink.err)
            if value.get("note"):
                out.append(f"\n{value['note']}", ink.warn)
            return out
        if value is not None:
            text = json.dumps(value, indent=1, ensure_ascii=False)
            text = re.sub(r'(?m)^(\s*)[\]}{\[]+,?$\n?', "", text)
            text = re.sub(r'(?m)"([^"\n]+)": ', r"\1: ", text)
        return Text(clean_block(ANSI.sub("", text))[:6000].rstrip())

    def open(self) -> None:
        if self.content:
            self.toggle_class("open")

    def on_click(self, event: events.Click) -> None:
        if event.y == 0:
            self.open()

    def copy_text(self) -> str:
        return self.result().plain


class ViewList(Vertical):
    """A list or details with buttons, built by an app (core/view.py). Each button gets a letter."""
    DEFAULT_CSS = """
    ViewList { height: auto; }
    ViewList RowList { height: auto; max-height: 18; }
    ViewList .title { color: $muted; text-style: bold; padding: 0 0 0 1; }
    ViewList .keys { color: $faint; padding: 0 0 0 1; height: auto; }
    ViewList .fields { padding: 0 0 0 1; }
    """

    class Act(Message):
        def __init__(self, action: dict, row: Row | None):
            super().__init__()
            self.action, self.row = action, row

    def __init__(self, view: dict):
        super().__init__()
        self.view = view
        self.armed: tuple | None = None
        self.done: set[str] = set()

    def compose(self) -> ComposeResult:
        v = self.view
        if v.get("title"):
            yield Static(Text(clean(v["title"])), classes="title")
        if v.get("items") is not None:
            yield RowList(empty=clean(v.get("empty") or "Nothing to show."))
        if v.get("fields"):
            t = Text()
            width = min(20, max(len(k) for k, _ in v["fields"]) + 2)
            for k, value in v["fields"]:
                t.append(f"{clean(k):<{width}}", self.app.ink.faint).append(f"{clean_block(value)}\n")
            t.rstrip()
            yield Static(t, classes="fields")
        yield Static(classes="keys")

    def on_mount(self) -> None:
        if self.view.get("items") is not None:
            self.query_one(RowList).set_rows([
                Row(str(i), it["title"], it.get("meta", ""), it.get("detail", ""), tone="muted" if it.get("muted") else "", link=it.get("link", ""),
                    data={"actions": it.get("actions") or []}) for i, it in enumerate(self.view["items"])])
        self.draw_keys()

    def current(self) -> tuple[Row | None, list[tuple[str, dict]]]:
        """The row under the cursor, and its buttons with a letter for each: one from its label, not used for moving."""
        lists = self.query(RowList)
        row = lists.first().row if lists else None
        out, used = [], set("jkhlgGqiuy")
        for a in (row.data["actions"] if row else []) + (self.view.get("actions") or []):
            letter = next((c for c in a["label"].lower() if c.isalpha() and c not in used), None)
            if letter:
                used.add(letter)
                out.append((letter, a))
        return row, out

    @on(RowList.Moved)
    def draw_keys(self, event=None) -> None:
        if event:
            event.stop()
        ink, t = self.app.ink, Text()
        row, actions = self.current()
        if row and row.key in self.done:
            t.append("done", ink.ok)
        else:
            for letter, a in actions:
                armed = self.armed == (row.key if row else None, letter)
                t.append(letter, f"bold {ink.err if armed else ink.accent}").append(f" {a['label']}{'? press again' if armed else ''}   ", ink.err if armed else ink.muted)
        box = self.query_one(".keys", Static)
        box.display = bool(t)
        box.update(t)

    def press(self, letter: str) -> bool:
        row, actions = self.current()
        a = next((a for k, a in actions if k == letter), None)
        if not a or (row and row.key in self.done):
            return False
        mine = (row.key if row else None, letter)
        if a.get("confirm") and self.armed != mine:
            self.armed = mine
        else:
            self.armed = None
            self.post_message(self.Act(a, row))
        self.draw_keys()
        return True

    @on(RowList.Chosen)
    def first(self, event: RowList.Chosen) -> None:
        event.stop()
        _, actions = self.current()
        safe = next((k for k, a in actions if not a.get("confirm")), None)
        if safe:
            self.press(safe)

    def on_key(self, event: events.Key) -> None:
        if event.character and self.press(event.character):
            event.stop()

    def ran(self, row: Row | None) -> None:
        if row:
            row.tone = "muted"
            self.done.add(row.key)
            self.query_one(RowList).refresh()
        self.draw_keys()


class AppView(Block):
    """An app's own rendering as the whole answer."""

    def __init__(self, view: dict, text: str = ""):
        super().__init__()
        self.view, self.said = view, text
        self.can_focus = not view.get("items")

    def compose(self) -> ComposeResult:
        yield ViewList(self.view)

    def copy_text(self) -> str:
        return self.said


class Note(Block):
    """A line from Atomic itself: a notice, or how an approval ended."""
    DEFAULT_CSS = "Note { margin: 0; }"

    def __init__(self, text: str, mark: str = "·", tone: str = "muted"):
        super().__init__()
        self.said, self.mark, self.tone, self.card = text, mark, tone, None

    def compose(self) -> ComposeResult:
        yield Static(id="note")

    def on_mount(self) -> None:
        self.draw()

    def draw(self) -> None:
        colour = getattr(self.app.ink, self.tone)
        self.query_one(Static).update(Text.assemble((f" {self.mark}  ", colour), (clean_block(self.said), self.app.ink.muted)))

    def settle(self, status: str) -> None:
        self.card = None
        self.mark, self.tone = {"approved": ("✓", "ok"), "denied": ("✗", "err")}.get(status, ("·", "muted"))
        self.said = f"{status.capitalize()}: {self.said}"
        self.draw()

    def copy_text(self) -> str:
        return self.said


class Help(Block):
    DEFAULT_CSS = "Help { margin: 1 0; }"

    def __init__(self, parts: list[tuple[str, list[tuple[str, str]]]]):
        super().__init__()
        self.parts = parts

    def compose(self) -> ComposeResult:
        ink, t = self.app.ink, Text()
        wide = max(len(k) for _, rows in self.parts for k, _ in rows) + 3
        for title, rows in self.parts:
            t.append(f"{title}\n", f"bold {ink.fg}")
            for k, what in rows:
                t.append(f"  {k:<{wide}}", ink.accent).append(f"{what}\n", ink.muted)
            t.append("\n")
        t.rstrip()
        yield Static(t)


class Stream(VerticalScroll):
    """The conversation. Blocks are added at the end; it follows them until the owner scrolls up."""
    DEFAULT_CSS = "Stream { padding: 0 1 1 1; scrollbar-size-vertical: 1; }"
    can_focus = False
    BINDINGS = [
        Binding("j,down", "step(1)", show=False), Binding("k,up", "step(-1)", show=False),
        Binding("G,end", "last", show=False), Binding("g,home", "first", show=False),
        Binding("escape,q,tab", "app.line", show=False),
        Binding("enter", "open", show=False), Binding("y", "copy", show=False), Binding("u", "undo", show=False),
        Binding("pagedown,ctrl+d,space", "page(1)", show=False), Binding("pageup,ctrl+u", "page(-1)", show=False),
    ]

    def __init__(self, **kw):
        super().__init__(**kw)
        self.conv: dict | None = None
        self.answer: Answer | None = None        # being written
        self.tools: dict[str, ToolCall] = {}
        self.form: dict | None = None
        self.seen = 0                            # events of the run already drawn
        self.drawing = asyncio.Lock()            # events are drawn one after another

    async def add(self, block: Block) -> Block:
        await self.mount(block)
        return block

    async def show(self, conv: dict | None) -> None:
        """Draw a conversation from the start, or an empty one."""
        async with self.drawing:
            self.conv, self.answer, self.tools, self.form = conv, None, {}, None
            self.seen = len(((conv or {}).get("run") or {}).get("events") or [])
            await self.remove_children()
            if not conv:
                return
            blocks = self.from_messages(conv.get("messages") or [])
            if len(blocks) > SHOW_LAST:
                blocks = [Note(f"{len(blocks) - SHOW_LAST} earlier parts of this chat are not shown."), *blocks[-SHOW_LAST:]]
            await self.mount_all(blocks)
            self.anchor()
        run = conv.get("run")
        if run and run["status"] == "running":
            for ev in run["events"]:
                await self.apply(ev)

    def from_messages(self, messages: list[dict]) -> list[Block]:
        out: list[Block] = []
        calls: dict[str, ToolCall] = {}
        for m in messages:
            d = m.get("data") or {}
            if m["role"] == "user":
                out.append(Asked(m["content"]))
            elif m["role"] == "tool":
                if c := calls.get(d.get("tool_call_id")):
                    c.finish(d.get("ok") is not False, m["content"], view=d.get("view"), took=False)
            else:
                if m["content"] and not d.get("view"):
                    out.append(Answer(m["content"]))
                for c in d.get("tool_calls") or []:
                    # Ids repeat from turn to turn; a result always follows its call, so the newest is meant.
                    calls[c["id"]] = ToolCall(c["name"], c.get("arguments"), by_owner=d.get("by") == "owner")
                    out.append(calls[c["id"]])
                if d.get("view"):
                    out.append(AppView(d["view"], m["content"]))
                if d.get("notice"):
                    out.append(Note(d["notice"], "!", "warn"))
        return out

    async def apply(self, ev: dict) -> None:
        async with self.drawing:
            await self._apply(ev)

    async def _apply(self, ev: dict) -> None:
        kind = ev["kind"]
        if kind == "token":
            if self.answer is None:
                self.answer = Answer()
                await self.add(self.answer)
            await self.answer.add(ev["text"])
        elif kind in ("model_start", "discard"):
            if self.answer is not None:            # what was said before a retry does not count
                await self.answer.end()
                await self.answer.remove()
                self.answer = None
        elif kind == "tool_start":
            await self._close_answer()
            self.tools[ev["id"]] = await self.add(ToolCall(ev["name"], ev.get("args")))
        elif kind == "tool_end":
            if c := self.tools.get(ev["id"]):
                c.finish(ev["ok"], ev.get("content", ""), ev.get("undo"), ev.get("view"))
        elif kind == "view":
            for c in self.tools.values():          # it is the answer now, so not in the tool's line as well
                await c.query(ViewList).remove()
            text = self.answer.said if self.answer else ""
            if self.answer:
                await self.answer.end()
                await self.answer.remove()
            self.answer = None
            await self.add(AppView(ev["view"], text))
        elif kind == "form":
            self.form = ev["form"]
        elif kind == "approval":
            card = ev["card"]
            block = next((c for c in reversed(self.tools.values()) if c.state == "running"), None) or await self.add(Note(card["text"], "◆", "warn"))
            block.card = card["id"]
            if card.get("auto"):
                block.settle("approved")
            elif isinstance(block, ToolCall):
                block.draw()
        elif kind == "notice":
            await self.add(Note(ev["text"], "!", "warn"))
        elif kind == "done":
            if self.answer is None and ev.get("answer") and not ev.get("view"):
                self.answer = Answer(ev["answer"])
                await self.add(self.answer)
            await self._close_answer()
            for c in self.tools.values():
                if c.state == "running":
                    c.finish(False, "Stopped.")
            self.tools = {}

    async def _close_answer(self) -> None:
        if self.answer is not None:
            await self.answer.end()
            if not self.answer.said.strip():
                await self.answer.remove()
            self.answer = None

    def settle(self, card_id: str, status: str) -> None:
        for b in self.query("Note, ToolCall"):
            if b.card == card_id:
                b.settle(status)

    # moving between blocks

    def stops(self) -> list:
        return [w for w in self.query("*") if w.can_focus and w.display and (isinstance(w, Block) or isinstance(w, RowList))]

    def here(self) -> Block | None:
        f = self.screen.focused
        return f if isinstance(f, Block) else f.query_ancestor(Block) if f and self in f.ancestors else None

    def action_step(self, by: int) -> None:
        stops, f = self.stops(), self.screen.focused
        if not stops:
            return
        i = stops.index(f) + by if f in stops else len(stops) - 1
        if i >= len(stops):
            self.app.action_line()
        else:
            stops[max(0, i)].focus()

    def action_first(self) -> None:
        if s := self.stops():
            s[0].focus()

    def action_last(self) -> None:
        if s := self.stops():
            s[-1].focus()
            self.anchor()

    def action_page(self, way: int) -> None:
        self.scroll_page_down() if way > 0 else self.scroll_page_up()

    def action_open(self) -> None:
        if b := self.here():
            b.open()

    def action_copy(self) -> None:
        if (b := self.here()) and b.copy_text():
            self.app.copy(b.copy_text())

    def action_undo(self) -> None:
        b = self.here()
        if isinstance(b, ToolCall) and b.undo_id and not b.undone:
            self.app.undo(b.undo_id)
        else:
            self.app.undo()

    @on(RowList.Edge)
    def past_the_end(self, event: RowList.Edge) -> None:
        self.action_step(event.way)

    def last_question(self) -> str:
        return next((b.said for b in reversed(self.query(Asked))), "")

    def last_answer(self) -> str:
        return next((b.copy_text() for b in reversed(list(self.query("Answer, AppView")))), "")


_ITEM = re.compile(r"^([-*]|\d+[.)])\s+")


def choices_from(text: str) -> list[str]:
    """The options of a question at the end of an answer, to offer as replies (as in web/js/views.js)."""
    def plain(s: str) -> str:
        return re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", re.sub(r"\*\*|__|`", "", s)).strip()

    lines = [x.strip() for x in (text or "").split("\n") if x.strip()]
    if len(lines) < 2:
        return []
    is_q = lambda s: plain(s).endswith("?") and not _ITEM.match(s)
    i = len(lines) - 2 if is_q(lines[-1]) else len(lines) - 1
    items = []
    while i >= 0 and _ITEM.match(lines[i]):
        items.insert(0, plain(_ITEM.sub("", lines[i])))
        i -= 1
    if not is_q(lines[-1]) and (i < 0 or not is_q(lines[i])):
        return []
    return items if 2 <= len(items) <= 8 and all(t and len(t) <= 80 for t in items) else []


class Dock(Vertical):
    """An action waiting for the owner, above the line until it is answered. It never takes the keyboard: approving needs
    ctrl+y, so a word being typed cannot say yes."""
    DEFAULT_CSS = """
    Dock { height: auto; display: none; border-top: outer $warning; background: $lift; padding: 0 1; }
    Dock #what { height: auto; }
    Dock #details { height: auto; max-height: 16; scrollbar-size-vertical: 1; }
    Dock #keys { height: 1; margin-top: 1; }
    """
    SETTLE = 0.6      # a card that has only just appeared has not been read yet

    def __init__(self, **kw):
        super().__init__(**kw)
        self.cards: list[dict] = []
        self.shown: str | None = None
        self.since = 0.0

    def compose(self) -> ComposeResult:
        yield Static(id="what")
        with VerticalScroll(id="details", can_focus=False):
            yield Static(id="card")
        yield Static(id="keys")

    @property
    def card(self) -> dict | None:
        return self.cards[0] if self.cards else None

    @property
    def ready(self) -> bool:
        return self.card is not None and time.monotonic() - self.since > self.SETTLE

    def set_cards(self, cards: list[dict]) -> None:
        self.cards = [c for c in cards if c["status"] == "waiting"]
        c = self.card
        self.display = c is not None
        self.screen.set_class(c is not None, "asking")
        if c and c["id"] != self.shown:
            self.since = time.monotonic()
            self.query_one("#details").scroll_home(animate=False)
        self.shown = c["id"] if c else None
        if c:
            self.draw()

    def draw(self) -> None:
        c, ink = self.card, self.app.ink
        more = f"  1 of {len(self.cards)}" if len(self.cards) > 1 else ""
        self.query_one("#what", Static).update(Text.assemble(
            ("◆ Needs your yes  ", f"bold {ink.warn}"), (f"{c['effect']} ", ink.err if c["effect"] in ("delete", "send") else ink.warn),
            (clean(c["text"]), "bold"), (more, ink.faint)))
        body = card_text(c, ink)
        self.query_one("#card", Static).update(body)
        details = self.query_one("#details")
        details.display = bool(body)
        details.styles.max_height = max(3, min(16, self.app.size.height - 18))      # the keys must stay in sight
        keys = Text()
        for key, label, answer in (("ctrl+y", "yes", (True, False)), ("ctrl+n", "no", (False, False)),
                                   *([] if not may_always(c) else [("ctrl+l", "always allow this tool", (True, True))])):
            keys.append(f" {key} ", Style(bgcolor=ink.lift2, color=ink.fg, bold=True, meta={"answer": answer}))
            keys.append(f" {label}    ", Style(color=ink.muted, meta={"answer": answer}))
        self.query_one("#keys", Static).update(keys)

    def on_click(self, event: events.Click) -> None:
        if answer := event.style.meta.get("answer"):
            self.app.action_approve(*answer)


def may_always(card: dict) -> bool:
    return not card.get("untrusted") and not (card.get("detail") or {}).get("once")


def card_text(card: dict, ink) -> Text:
    """Everything the approval is about: what the web card shows (web/js/cards.js)."""
    d, t = card.get("detail") or {}, Text()
    for line in clean_block(d.get("diff")).split("\n") if d.get("diff") else []:
        if line.startswith(("--- ", "+++ ")):      # the file is named above
            continue
        t.append(line + "\n", ink.ok if line.startswith("+") else ink.err if line.startswith("-") else ink.faint)
    if d.get("command"):
        t.append("$ ", ink.faint).append(clean_block(d["command"]) + "\n")
    for w in d.get("warnings") or []:
        t.append(f"! {clean(w)}\n", ink.warn)
    for k, v in (d.get("fields") or {}).items():
        t.append(f"{clean(k)}: ", ink.faint).append(clean_block(v) + "\n")
    if d.get("body"):
        t.append(clean_block(d["body"]) + "\n", ink.fg)
    if card.get("untrusted"):
        t.append("This request read content from outside: " + "; ".join(clean(u["what"]) for u in card["untrusted"]) + "\n", ink.warn)
    t.rstrip()
    return t
