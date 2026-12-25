"""One list widget for everything that is a list: an app's items, the pickers above the line, views in the chat.

It draws itself line by line, so a folder of thousands costs the same as ten rows. Rows can be marked, filtered and
grouped; the cursor stays on the same item when the list is loaded again.
"""
from __future__ import annotations

import time
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from rich.cells import cell_len, set_cell_size
from rich.segment import Segment
from rich.style import Style
from textual import events
from textual.binding import Binding
from textual.fuzzy import FuzzySearch
from textual.geometry import Region, Size
from textual.message import Message
from textual.scroll_view import ScrollView
from textual.strip import Strip


SPIN = ("⠁⠀", "⠈⠀", "⠀⠁", "⠀⠈", "⠀⠐", "⠀⠠", "⠀⢀", "⠀⡀", "⢀⠀", "⡀⠀", "⠄⠀", "⠂⠀")   # an electron going round two cells


def spin() -> str:
    return SPIN[int(time.monotonic() * 16) % len(SPIN)]


@dataclass
class Row:
    key: str
    title: str
    meta: str = ""                 # on the right
    sub: str = ""                  # after the title, dimmer
    glyph: str = ""
    tone: str = ""                 # "", strong, muted, alert, ok, accent
    head: bool = False             # a heading: drawn, never selected
    into: str | None = None        # opening the row goes into this place instead of showing it
    link: str = ""                 # a web address `o` opens
    ref: str = ""                  # what "this" is, in words, for the model
    data: dict = field(default_factory=dict)
    run: Any = None                # what choosing it does, in a picker
    hits: tuple[int, ...] = ()     # letters of the title the filter matched


def clean(text: Any) -> str:
    """One printable line: outside text must not carry control codes to the terminal."""
    s = " ".join(str(text or "").split())
    return "".join(c for c in s if unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co") or c in "\u200d\ufe0f")


def clean_block(text: Any) -> str:
    """The same for text with several lines."""
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n").expandtabs(4)
    return "".join(c for c in s if c == "\n" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co") or c in "\u200d\ufe0f")


def clip(text: str, width: int) -> str:
    if width <= 0:
        return ""
    return text if cell_len(text) <= width else set_cell_size(text, width - 1).rstrip() + "…"


_fuzzy = FuzzySearch(case_sensitive=False)


def search(rows: list[Row], query: str) -> list[Row]:
    """Rows whose title, or else sub or meta, matches; best first. Headings go, as the order is no longer theirs."""
    q = query.strip()
    if not q:
        return rows
    out = []
    for i, r in enumerate(rows):
        if r.head:
            continue
        score, hits = _fuzzy.match(q, r.title)
        if not score:
            hits = ()
            score = 0.5 if q.lower() in f"{r.sub} {r.meta} {r.data.get('find', '')}".lower() else 0
        elif q.lower() in r.title.lower():
            score *= 2 if r.title.lower().startswith(q.lower()) else 1.5
        if score:
            out.append((-score, i, Row(**{**r.__dict__, "hits": tuple(hits)})))
    return [r for *_, r in sorted(out, key=lambda x: x[:2])]


class RowList(ScrollView, can_focus=True):
    DEFAULT_CSS = """
    RowList { height: 1fr; background: transparent; scrollbar-size-vertical: 1; overflow-x: hidden; }
    """
    BINDINGS = [
        Binding("down,j", "move(1)", show=False), Binding("up,k", "move(-1)", show=False),
        Binding("home,g", "edge(-1)", show=False), Binding("end,G", "edge(1)", show=False),
        Binding("pagedown,ctrl+d", "page(1)", show=False), Binding("pageup,ctrl+u", "page(-1)", show=False),
        Binding("enter", "choose", show=False), Binding("space", "mark", show=False),
    ]

    class Moved(Message):
        def __init__(self, rows: "RowList", row: Row | None):
            super().__init__()
            self.rows, self.row = rows, row

        @property
        def control(self):
            return self.rows

    class Chosen(Moved):
        pass

    class Marked(Moved):
        pass

    class Edge(Moved):
        """An arrow at the first or last row: there is nowhere to go in this list."""
        way = 0

    def __init__(self, *, marking: bool = False, empty: str = "", **kw):
        super().__init__(**kw)
        self.all: list[Row] = []
        self.rows: list[Row] = []
        self.at = -1
        self.marks: dict[str, Row] = {}
        self.marking = marking
        self.empty = empty
        self.words = ""

    # content

    @property
    def row(self) -> Row | None:
        return self.rows[self.at] if 0 <= self.at < len(self.rows) else None

    def chosen(self) -> list[Row]:
        """The marked rows, or the one under the cursor."""
        return list(self.marks.values()) or ([self.row] if self.row else [])

    def set_rows(self, rows: list[Row], *, key: str | None = None, empty: str | None = None) -> None:
        """Show these. The cursor goes to `key`, else stays on its item, else near where it was."""
        if empty is not None:
            self.empty = empty
        want = key if key is not None else (self.row.key if self.row else None)
        self.all = rows
        there = {r.key: r for r in rows}
        self.marks = {k: there[k] for k in self.marks if k in there}
        self._show(want)

    def filter(self, query: str) -> None:
        if query != self.words:
            self.words = query
            self._show(None if query else (self.row.key if self.row else None), top=bool(query))

    def _show(self, want: str | None, top: bool = False) -> None:
        old = self.at
        self.rows = search(self.all, self.words)
        at = next((i for i, r in enumerate(self.rows) if want is not None and r.key == want and not r.head), None)
        if at is None:
            at = self._free(0 if top or old < 0 else min(old, len(self.rows) - 1), 1)
        self.at = at
        self.virtual_size = Size(0, max(len(self.rows), 1))
        self.refresh(layout=self.styles.height is not None and self.styles.height.is_auto)
        self._reveal()
        self.post_message(self.Moved(self, self.row))

    def _free(self, i: int, step: int) -> int:
        """The nearest row from i that can be selected, first in the given direction."""
        for way in (step, -step):
            j = i
            while 0 <= j < len(self.rows):
                if not self.rows[j].head:
                    return j
                j += way
        return -1

    def get_content_height(self, container: Size, viewport: Size, width: int) -> int:
        return max(len(self.rows), 1)

    # moving

    def go(self, i: int, step: int = 1) -> None:
        if not self.rows:
            return
        at = self._free(max(0, min(i, len(self.rows) - 1)), step)
        if at >= 0 and at != self.at:
            self.at = at
            self.refresh()
            self._reveal()
            self.post_message(self.Moved(self, self.row))

    def go_to(self, key: str) -> bool:
        i = next((i for i, r in enumerate(self.rows) if r.key == key and not r.head), None)
        if i is not None:
            self.go(i)
        return i is not None

    def _reveal(self) -> None:
        if self.at >= 0:
            above = 1 if self.at and self.rows[self.at - 1].head else 0
            self.scroll_to_region(Region(0, self.at - above, 1, 1 + above), animate=False, force=True, x_axis=False)

    def action_move(self, by: int) -> None:
        old = self.at
        if 0 <= old + by < len(self.rows):
            self.go(old + by, by)
        if self.at == old and self.has_focus:
            edge = self.Edge(self, self.row)
            edge.way = by
            self.post_message(edge)

    def action_edge(self, way: int) -> None:
        self.go(0 if way < 0 else len(self.rows) - 1, -way)

    def action_page(self, way: int) -> None:
        self.go(self.at + way * max(1, self.size.height - 2), way)

    def action_choose(self) -> None:
        if self.row:
            self.post_message(self.Chosen(self, self.row))

    def action_mark(self) -> None:
        if self.marking and self.row:
            if self.marks.pop(self.row.key, None) is None:
                self.marks[self.row.key] = self.row
            self.post_message(self.Marked(self, self.row))
            self.refresh()
            self.action_move(1)

    def clear_marks(self) -> None:
        if self.marks:
            self.marks = {}
            self.refresh()
            self.post_message(self.Marked(self, self.row))

    def on_click(self, event: events.Click) -> None:
        i = event.y + self.scroll_offset.y
        if 0 <= i < len(self.rows) and not self.rows[i].head:
            again = i == self.at
            self.go(i)
            if again or event.chain > 1 or not self.can_focus:
                self.action_choose()

    def on_focus(self) -> None:
        self.refresh()

    def on_blur(self) -> None:
        self.refresh()

    # drawing

    def render_line(self, y: int) -> Strip:
        ink, width = self.app.ink, self.scrollable_content_region.width
        i = y + self.scroll_offset.y
        if not self.rows:
            text = "" if y else f"  {self.empty}"
            return Strip([Segment(set_cell_size(clip(text, width), width), Style(color=ink.faint, bgcolor=ink.bg))], width)
        if i >= len(self.rows):
            return Strip.blank(width, Style(bgcolor=ink.bg))
        r = self.rows[i]
        if r.head:
            return Strip([Segment(set_cell_size(clip(f"  {r.title}", width), width), Style(color=ink.faint, bgcolor=ink.bg, bold=True))], width)
        here = i == self.at
        live = here and (self.has_focus or not self.can_focus)
        bg = (ink.lift2 if live else ink.lift) if here else ink.bg
        colour = {"muted": ink.faint, "alert": ink.err, "ok": ink.ok, "accent": ink.accent}.get(r.tone, ink.fg)
        base = Style(bgcolor=bg)
        marked = r.key in self.marks
        lead = Segment("●" if marked else "▌" if live else " ", base + Style(color=ink.accent))
        glyph = f"{r.glyph} " if r.glyph else " " if not self.marking else ""
        out = [lead, Segment(glyph, base + Style(color=colour if r.tone in ("alert", "ok", "accent") else ink.muted))]
        left = width - 1 - cell_len(glyph) - 1
        meta = clip(clean(r.meta), max(0, min(left // 2, 34))) if r.meta else ""
        room = left - (cell_len(meta) + 1 if meta else 0)
        title = clip(clean(r.title), room)
        style = base + Style(color=colour, bold=(r.tone == "strong" or live) or None, strike=r.data.get("struck") or None)
        if r.hits:
            for n, c in enumerate(title):
                out.append(Segment(c, style + Style(color=ink.accent, bold=True) if n in r.hits else style))
        else:
            out.append(Segment(title, style))
        room -= cell_len(title)
        if r.sub and room > 6:
            sub = "  " + clip(clean(r.sub), room - 2)
            out.append(Segment(sub, base + Style(color=ink.faint if not live else ink.muted)))
            room -= cell_len(sub)
        out.append(Segment(" " * max(0, room), base))
        if meta:
            out.append(Segment(f" {meta}", base + Style(color=ink.err if r.data.get("late") else ink.muted if live else ink.faint)))
        out.append(Segment(" ", base))
        return Strip(out).adjust_cell_length(width, base)
