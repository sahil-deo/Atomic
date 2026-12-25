"""The line: the one place to type. It asks the assistant, runs commands, and turns into every question Atomic asks
(a picker, a time, a key, the fields of a form), so there are no pop-up windows.

    text          ask the assistant             /mail words   open an app, searching it for the words
    /name         a command or a skill          !command      run a shell command yourself
"""
from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import Input, Static, TextArea

from ..core.errors import ToolError
from ..core.timeparse import human, parse_when
from .rows import Row, RowList, clean

Options = list[Row] | list[str] | Callable[[str], list[Row]]


@dataclass
class Ask:
    """A question the line is asking."""
    label: str
    done: asyncio.Future
    options: Options | None = None
    free: bool = True          # any text is an answer, not only an option
    secret: bool = False
    empty_ok: bool = False
    hint: str = ""


_TIME_WORD = re.compile(
    r"(in|at|on|by|every|each|next|this|other|and|today|tomorrow|tonight|noon|midday|midnight|morning|afternoon|evening|night|daily|weekly|hourly|"
    r"weekdays?|weekends?|(mon|tues?|wed(nes)?|thu(rs?)?|fri|sat(ur)?|sun)(days?)?|"
    r"jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sept?(ember)?|oct(ober)?|nov(ember)?|dec(ember)?|"
    r"an?|half|(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?)|\d{1,2}([:.]\d{2})?(am|pm|m|h|d|w)?|am|pm)[.,]?", re.I)
_TIME_START = re.compile(r"(in|at|on|by|every|each|next|this|today|tomorrow|tonight|daily|weekly|hourly|(mon|tues?|wed|thu|fri|sat|sun)\w*)$", re.I)


def split_todo(text: str, now: datetime) -> tuple[str, str, str]:
    """"call mum tomorrow 9am" -> ("call mum", "tomorrow 9am", "tomorrow 09:00"). Only words about time are taken off
    the end, so "look at 3 designs" keeps all of them."""
    words = text.split()
    start = len(words)
    while start > 1 and _TIME_WORD.fullmatch(words[start - 1]):
        start -= 1
    for i in range(start, len(words)):
        if not _TIME_START.match(words[i]):
            continue
        when = " ".join(words[i:])
        try:
            spec = parse_when(re.sub(r"^by ", "", when, flags=re.I), now)
        except (ToolError, ValueError):
            continue
        shown = human(datetime.fromisoformat(spec["at"]), now) if "at" in spec else when
        return " ".join(words[:i]), re.sub(r"^by ", "", when, flags=re.I), shown
    return text.strip(), "", ""


class Editor(TextArea):
    """The text box. Keys that belong to the line go to it first."""
    BINDINGS = [
        Binding("up", "cursor_up", show=False),
        Binding("ctrl+j,shift+enter,alt+enter", "newline", show=False),
    ]

    def action_newline(self) -> None:
        self.insert("\n")

    async def _on_key(self, event: events.Key) -> None:
        if self.line.key(event.key):
            event.stop()
            event.prevent_default()
            return
        await super()._on_key(event)

    @property
    def line(self) -> "Line":
        return self.query_ancestor(Line)


class Secret(Input):
    async def _on_key(self, event: events.Key) -> None:
        if event.key in ("enter", "escape") and self.query_ancestor(Line).key(event.key):
            event.stop()
            event.prevent_default()
            return
        await super()._on_key(event)


class Line(Vertical):
    DEFAULT_CSS = """
    Line { height: auto; background: $lift; border-top: blank $lift; border-bottom: blank $lift; }
    Line #menu { height: auto; max-height: 11; display: none; background: $background; margin-bottom: 1; }
    Line #about { height: 1; display: none; padding: 0 1; text-wrap: nowrap; text-overflow: ellipsis; }
    Line #row { height: auto; }
    Line #label { width: auto; padding: 0 1; }
    Line Editor { height: auto; max-height: 12; border: none; padding: 0 1 0 0; background: $lift; scrollbar-size-vertical: 1; }
    Line Editor:focus { border: none; }
    Line Editor .text-area--placeholder { color: $faint; }
    Line Editor .text-area--cursor-line { background: $lift; }
    Line Secret { display: none; border: none; height: 1; padding: 0; background: $lift; }
    Line Secret:focus { border: none; background-tint: $lift 0%; }
    """

    class Sent(Message):
        def __init__(self, text: str):
            super().__init__()
            self.text = text

    class Back(Message):
        """Escape on an empty line."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.question: Ask | None = None
        self.queue = asyncio.Lock()            # one question at a time
        self.draft = ""
        self.complete: Callable[[str], list[Row]] = lambda text: []
        self.choices: list[Row] = []           # replies offered under an empty line
        self.hidden = False                    # the menu was closed with escape, until the text changes
        self.history: list[str] = []
        self.back = 0                          # how far up the history we are

    def compose(self) -> ComposeResult:
        menu = RowList(id="menu")
        menu.can_focus = False
        yield menu
        yield Static(id="about")
        with Horizontal(id="row"):
            yield Static(id="label")
            yield Editor(id="editor", compact=True, highlight_cursor_line=False, soft_wrap=True, show_line_numbers=False)
            yield Secret(id="secret", password=True, compact=True)

    def on_mount(self) -> None:
        self.menu, self.editor, self.secret = self.query_one("#menu", RowList), self.query_one(Editor), self.query_one(Secret)
        self.draw()

    @property
    def text(self) -> str:
        return self.secret.value if self.question and self.question.secret else self.editor.text

    @text.setter
    def text(self, value: str) -> None:
        if self.question and self.question.secret:
            self.secret.value = value
        else:
            self.editor.text = value
            self.editor.move_cursor(self.editor.document.end)

    def focus_box(self) -> None:
        (self.secret if self.question and self.question.secret else self.editor).focus()

    @property
    def focused_here(self) -> bool:
        return self.editor.has_focus or self.secret.has_focus

    # drawing

    def draw(self) -> None:
        ink = self.app.ink
        q = self.question
        label = Text()
        if q:
            label.append(f"{clean(q.label)} ", ink.accent)
        label.append("❯" if self.focused_here or not self.app.is_mounted else "·", f"bold {ink.accent}" if self.focused_here else ink.faint)
        self.query_one("#label", Static).update(label)
        self.editor.placeholder = q.hint if q else self.app.placeholder()
        self.editor.display, self.secret.display = not (q and q.secret), bool(q and q.secret)

    def about(self, text: Text | None) -> None:
        box = self.query_one("#about", Static)
        box.display = bool(text) and not self.question
        if text:
            box.update(text)

    def suggest(self) -> None:
        """Fill the menu for what is typed."""
        q, text = self.question, self.editor.text
        rows: list[Row] = []
        if q:
            rows = q.options(text) if callable(q.options) else q.options or []
        elif not self.hidden and self.focused_here:
            rows = self.complete(text) if text else self.choices
        self.menu.words = text if q and not callable(q.options) else ""
        self.menu.at = -1
        self.menu.set_rows(rows, key="\0")          # no row: the best match is first
        if not self.menu.rows and not (q and q.options and not q.free):
            self.menu.display = False
            return
        if not q and not text or q and q.free and not text and not q.empty_ok:
            self.menu.at = -1              # an offer: nothing is picked until an arrow is pressed
        if q and q.free and not callable(q.options):
            self.menu.at = -1              # what was typed is the answer, not the nearest suggestion
        self.menu.empty = "Nothing matches."
        self.menu.styles.height = max(1, min(len(self.menu.rows), 11))
        self.menu.display = True

    @on(TextArea.Changed)
    def typed(self) -> None:
        self.hidden = False
        self.suggest()

    def on_descendant_focus(self) -> None:
        self.suggest()

    def on_descendant_blur(self) -> None:
        self.call_after_refresh(self.suggest)

    @on(RowList.Chosen, "#menu")
    def clicked(self, event: RowList.Chosen) -> None:
        event.stop()
        self.focus_box()
        self.pick(event.row)

    # keys

    def key(self, key: str) -> bool:
        """True if the line used this key."""
        menu, open_ = self.menu, self.menu.display and bool(self.menu.rows)
        if key in ("up", "down") and open_:
            if menu.at < 0:
                if key == "up" and not self.question:
                    return self.recall(1)
                menu.at = menu._free(0, 1)
                menu.refresh()
            elif menu.at == menu._free(0, 1) and key == "up" and not self.question and not self.editor.text:
                menu.at = -1
                menu.refresh()
            else:
                menu.action_move(1 if key == "down" else -1)
            return True
        if key in ("pageup", "pagedown") and open_:
            menu.action_page(1 if key == "pagedown" else -1)
            return True
        if key in ("pageup", "pagedown") and not self.question:
            self.app.stream_.action_page(1 if key == "pagedown" else -1)
            return True
        if key == "shift+tab" and not self.question:
            self.app.action_stream()
            return True
        if key == "tab":
            if open_ and (self.question or self.editor.text):
                self.fill(menu.row or menu.rows[0])
            elif not self.question:
                self.app.action_body()
            return True
        if key == "enter":
            self.enter()
            return True
        if key == "escape":
            if self.question:
                self.answer(None)
            elif open_ and self.editor.text:
                self.hidden = True
                menu.display = False
            else:
                self.post_message(self.Back())
            return True
        if key == "up" and not self.question and self.editor.cursor_location[0] == 0 and (not self.editor.text or self.back):
            return self.recall(1)
        if key == "down" and not self.question and self.editor.cursor_at_last_line:
            if self.back:
                return self.recall(-1)
            if not self.editor.text:
                self.app.action_body()
                return True
        return False

    def recall(self, by: int) -> bool:
        at = max(0, min(self.back + by, len(self.history)))
        if at != self.back:
            self.text = self.history[-at] if at else ""
        self.back = at
        return True

    def fill(self, row: Row) -> None:
        """Tab: finish the word without sending it."""
        if row.data.get("fill"):
            self.text = row.data["fill"]
        elif self.question:
            self.pick(row)

    def enter(self) -> None:
        q, row = self.question, self.menu.row if self.menu.display else None
        if row:
            return self.pick(row)
        text = self.text.strip()
        if q:
            if (text or q.empty_ok) and q.free:
                self.answer(text)
            return
        if text:
            self.history = [h for h in self.history if h != text][-99:] + [text]
            self.back = 0
            self.text = ""
            self.post_message(self.Sent(text))

    def pick(self, row: Row) -> None:
        if self.question:
            return self.answer(row)
        if row.run:
            if not row.data.get("keep"):
                self.text = ""
            row.run()
        elif row.data.get("fill"):
            self.text = row.data["fill"]

    # questions

    async def ask(self, label: str, options: Options | None = None, *, value: str = "", free: bool | None = None, secret: bool = False,
                  empty_ok: bool = False, hint: str = "") -> Row | str | None:
        """Ask on the line. The answer is the text, or the Row picked, or None if the owner pressed escape. An option
        given as a string is that text when any text would do."""
        words = isinstance(options, list) and bool(options) and isinstance(options[0], str)
        if words:
            options = [Row(o, o) for o in options]
        async with self.queue:
            done = asyncio.get_running_loop().create_future()
            self.draft = self.editor.text
            self.question = Ask(label, done, options, options is None if free is None else free, secret, empty_ok, hint)
            self.secret.value = ""
            self.draw()
            self.about(None)
            if not secret:
                self.text = value
            self.suggest()
            self.focus_box()
            self.app.hints()
            try:
                got = await done
                return got.key if words and free and isinstance(got, Row) else got
            finally:
                self.question = None
                self.secret.value = ""
                self.text = self.draft
                self.suggest()
                self.draw()
                self.app.asked()

    def answer(self, value: Row | str | None) -> None:
        if self.question and not self.question.done.done():
            self.question.done.set_result(value)
