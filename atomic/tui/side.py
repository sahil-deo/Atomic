"""The right side: one app at a time. Its items, or one of them in full.

What an app shows and which keys act on it is in lenses.py; this file is the same for all of them.
"""
from __future__ import annotations

import asyncio
import io
from functools import partial

from rich.style import Style
from rich.syntax import Syntax
from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.widgets import Markdown, Static

from .api import ApiError
from .lenses import Act, Lens, Shown
from .rows import Row, RowList, clean, clean_block, clip, spin

LONGEST = 60_000      # characters of one item that are drawn


class Detail(VerticalScroll, can_focus=True):
    """One item in full."""
    DEFAULT_CSS = """
    Detail { padding: 0 1 0 2; scrollbar-size-vertical: 1; display: none; }
    Detail Markdown { padding: 0; background: transparent; }
    Detail MarkdownBlock { margin: 0 0 1 0; }
    Detail MarkdownH1, Detail MarkdownH2, Detail MarkdownH3, Detail MarkdownH4 { content-align: left middle; text-style: bold; color: $foreground; background: transparent; border: none; padding: 0; margin: 0 0 1 0; }
    Detail MarkdownFence { background: $lift; }
    Detail MarkdownHorizontalRule { border-bottom: solid $line; }
    Detail #plain { width: auto; min-width: 100%; height: auto; }
    """
    BINDINGS = [Binding("j,down", "scroll_down", show=False), Binding("k,up", "scroll_up", show=False), Binding("g,home", "scroll_home", show=False),
                Binding("G,end", "scroll_end", show=False), Binding("ctrl+d,pagedown,space", "page_down", show=False), Binding("ctrl+u,pageup", "page_up", show=False)]

    def compose(self) -> ComposeResult:
        yield Markdown("", id="md", open_links=False)
        yield Static(id="plain")

    def action_page_down(self) -> None:
        self.app.side.turn(1) if self.app.presenting else self.scroll_page_down()

    def action_page_up(self) -> None:
        self.app.side.turn(-1) if self.app.presenting else self.scroll_page_up()

    async def put(self, shown: Shown, line: int | None = None) -> None:
        md, plain, ink = self.query_one("#md", Markdown), self.query_one("#plain", Static), self.app.ink
        text = clean_block(shown.text)
        if len(text) > LONGEST:
            text = text[:LONGEST] + "\n\n… the rest is not shown here. Press e to open all of it."
        md.display, plain.display = shown.kind == "md", shown.kind != "md" or bool(shown.data)
        if shown.kind == "md":
            presenting = self.app.presenting
            await md.update(text + (f"\n\n---\n\n**Notes** {clean_block(shown.notes)}" if shown.notes and not presenting else ""))
            if shown.data:
                size = self.app.size if presenting else self.size
                plain.update(await asyncio.to_thread(picture, shown.data, max(10, size.width - 12), max(6, size.height // 2), presenting))
        elif shown.kind == "code":
            plain.update(Syntax(text, Syntax.guess_lexer(shown.path, text[:2000]), theme="github-dark" if ink.dark else "friendly", line_numbers=True,
                                background_color=ink.bg, highlight_lines={line} if line else None))
        elif shown.kind == "picture":
            plain.update(await asyncio.to_thread(picture, shown.data, max(10, self.size.width - 4), max(6, self.size.height - 2)))
        else:
            plain.update(Text(text))
        if line:
            self.call_after_refresh(self.scroll_to, 0, max(0, line - self.size.height // 3), animate=False)
        else:
            self.scroll_home(animate=False)

    @on(Markdown.LinkClicked)
    def link(self, event: Markdown.LinkClicked) -> None:
        event.stop()
        self.app.open_link(event.href)


def picture(data: bytes, width: int, height: int, bare: bool = False) -> Text:
    """A picture in half blocks: two pixels to a cell."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        size = f"{im.width} × {im.height}"
        im = im.convert("RGBA")
    except ImportError:
        return Text("A picture. Press e to open it.")
    except Exception:       # a broken or hostile file
        return Text("This picture cannot be read.")
    im.thumbnail((width, (height - 2) * 2))
    px, t = im.load(), Text(no_wrap=True)
    for y in range(0, im.height, 2):
        for x in range(im.width):
            top, low = px[x, y], px[x, y + 1] if y + 1 < im.height else (0, 0, 0, 0)
            up, down = top[3] > 60, low[3] > 60
            hue = lambda p: f"#{p[0]:02x}{p[1]:02x}{p[2]:02x}"
            if up and down:
                t.append("▀", Style(color=hue(top), bgcolor=hue(low)))
            else:
                t.append("▀" if up else "▄" if down else " ", Style(color=hue(top if up else low)))
        t.append("\n")
    return t if bare else t.append(f"\n{size}")


class Side(Vertical):
    DEFAULT_CSS = """
    Side #where, Side #acts { height: 1; margin-bottom: 1; text-wrap: nowrap; text-overflow: ellipsis; }
    Side #acts { margin: 1 0 0 0; }
    Side.reading #items { display: none; }
    Side.reading #detail { display: block; height: 1fr; }
    """
    BINDINGS = [
        Binding("h,left", "back", show=False), Binding("l,right", "into", show=False),
        Binding("left_square_bracket", "section(-1)", show=False), Binding("right_square_bracket", "section(1)", show=False),
        Binding("slash", "find", show=False), Binding("tab,i", "app.line", show=False), Binding("o", "link", show=False),
        Binding("y", "copy", show=False), Binding("u", "app.undo", show=False), Binding("ctrl+r", "refresh", show=False),
        Binding("escape,q", "leave", show=False), Binding("question_mark", "app.help", show=False),
    ]

    def __init__(self, **kw):
        super().__init__(**kw)
        self.lenses: list[Lens] = []
        self.lens: Lens | None = None
        self.section = ""
        self.path: list[str] = []
        self.words = ""                       # what was searched for
        self.kept: dict[str, tuple] = {}      # app -> where it was left: (section, path, words, row key)
        self.seen: dict[tuple, list[Row]] = {}   # the last rows of a place, shown at once while new ones load
        self.armed: tuple | None = None       # an action waiting for its second press: (letter, row keys)
        self.fetching = False
        self.shown = Shown()
        self.shown_key = None
        self.wanted: str | None = None        # an item to show in full once it is loaded

    def compose(self) -> ComposeResult:
        yield Static(id="where")
        yield RowList(id="items", marking=True)
        yield Detail(id="detail")
        yield Static(id="acts")

    def on_mount(self) -> None:
        self.items = self.query_one("#items", RowList)
        self.detail = self.query_one(Detail)
        self.spinner = self.set_interval(1 / 12, self.draw_where, pause=True)

    # what is there

    def set_lenses(self, lenses: list[Lens]) -> None:
        old = {(x.app, x.name): x for x in self.lenses}
        self.lenses = [old.get((x.app, x.name), x) for x in lenses]
        if self.lens is not None and self.lens not in self.lenses:
            self.app.close_app()

    def lens_for(self, app: str) -> Lens | None:
        app = {"agents": "automations", "scheduler": "automations"}.get(app, app)
        return next((x for x in self.lenses if x.app == app), None)

    @property
    def row(self) -> Row | None:
        return self.items.row

    # going places

    def open(self, app: str, *, section: str | None = None, path: list[str] | None = None, key: str | None = None, words: str | None = None,
             read: bool = False) -> bool:
        """`read` shows the item `key` in full, as when the assistant opens it."""
        lens = self.lens_for(app)
        if not lens:
            return False
        self.leave_mark()
        was = self.kept.get(app, (lens.sections[0], [], "", None))
        moved = any(x is not None for x in (section, path, key, words))
        self.lens = lens
        self.section = section or (was[0] if was[0] in lens.sections else lens.sections[0])
        self.path = list(path if path is not None else [] if moved else was[1])
        self.words = words if words is not None else "" if moved else was[2]
        self.reading(False)
        self.wanted = key if read and not lens.opens else None
        self.load(key or (None if moved else was[3]), fresh=True)
        return True

    def close(self) -> None:
        self.leave_mark()
        self.lens = None

    def leave_mark(self) -> None:
        if self.lens:
            self.kept[self.lens.app] = (self.section, list(self.path), self.words, self.row.key if self.row else None)

    def load(self, key: str | None = None, fresh: bool = False) -> None:
        """Fetch the rows of this place. `fresh` is a new place: its last known rows stand in until they come."""
        if not self.lens:
            return
        if fresh:
            self.items.clear_marks()
            self.items.filter("")
            self.armed = None
            self.items.at = -1
            self.items.set_rows(self.seen.get(self.place(), []), key=key, empty="")
        self.fetching = True
        self.spinner.resume()
        self.draw_where()
        self.run_worker(partial(self._load, key), group="items", exclusive=True)

    def place(self) -> tuple:
        return self.lens.app, self.section, *self.path, self.words if self.lens.searches else ""

    async def _load(self, key: str | None) -> None:
        lens, place = self.lens, self.place()
        key = key or self.wanted            # a change on the server may have started this load over the first
        empty = f"Nothing matches “{self.words}”." if self.words else lens.empty
        try:
            rows = await lens.rows(self.app.api, self.section, self.path, self.words if lens.searches else "")
        except ApiError as e:
            rows, empty = [], str(e)
        self.fetching = False
        self.spinner.pause()
        self.seen[place] = rows
        if not lens.searches:
            self.items.filter(self.words)
        if key and key.startswith("thread:"):
            key = next((r.key for r in rows if r.data.get("thread_id") == key[7:]), None)
        self.shown_key = None          # the item itself may have changed too
        self.items.set_rows(rows, key=key, empty=empty)
        self.draw_where()
        if self.wanted and key and self.row and self.row.key == key:
            self.read()
        elif self.has_class("reading"):
            self.show_row() if self.row else self.focus_items()
        self.wanted = None

    def refresh_for(self, kind: str, app: str | None) -> None:
        """Something changed on the server."""
        if self.lens and (app == self.lens.app or kind in self.lens.watch or kind == "undone"):
            self.load()

    def action_refresh(self) -> None:
        self.load()

    # drawing

    def draw_where(self) -> None:
        if not self.lens:
            return
        ink, t = self.app.ink, Text(no_wrap=True, overflow="ellipsis")
        t.append(f"  {self.lens.name}", f"bold {ink.accent if self.focused_here else ink.fg}")
        if self.has_class("reading") and self.row:
            t.append(f" › {clean(self.row.title)}", ink.muted)
            if self.turning:
                t.append(f"  {self.row.meta}", ink.accent)
            if self.app.presenting:
                t.append("  ← → turn, esc ends", ink.faint)
        elif self.path:
            t.append(f" › {clean(self.path[-1].rstrip('/').split('/')[-1])}", ink.muted)
        elif len(self.lens.sections) > 1:
            for s in self.lens.sections:
                t.append("  ").append(s, Style(color=ink.fg if s == self.section else ink.faint, underline=s == self.section or None, meta={"section": s}))
        if self.words:
            t.append(f"  ⌕ {clean(self.words)}", ink.warn)
        if self.fetching:
            t.append(f"  {spin()}", ink.accent)
        self.query_one("#where", Static).update(t)

    @property
    def focused_here(self) -> bool:
        return self.has_focus_within

    def draw_acts(self) -> None:
        ink, t = self.app.ink, Text("  ", no_wrap=True, overflow="ellipsis")
        n = len(self.items.marks)
        if n:
            t.append(f"● {n} marked   ", ink.accent)
        for a in self.acts():
            hot = self.armed is not None and self.armed[0] == a.key
            act = {"press": a.key}
            t.append(a.key, Style(color=ink.err if hot else ink.accent, bold=True, meta=act))
            t.append(f" {'press again to ' if hot else ''}{a.label}   ", Style(color=ink.err if hot else ink.muted, meta=act))
        if self.row and self.row.link:
            t.append("o", f"bold {ink.accent}").append(" link   ", ink.muted)
        self.query_one("#acts", Static).update(t)

    @on(RowList.Moved, "#items")
    def moved(self, event: RowList.Moved) -> None:
        event.stop()
        if self.armed and event.row and event.row.key not in self.armed[1]:
            self.armed = None
        self.draw_acts()
        self.app.line_about()

    @on(RowList.Marked, "#items")
    def marked(self, event: RowList.Marked) -> None:
        event.stop()
        self.armed = None
        self.draw_acts()
        self.app.line_about()

    def show_row(self) -> None:
        if self.has_class("reading"):
            self.run_worker(partial(self._show, self.lens, self.row), group="detail", exclusive=True)

    async def _show(self, lens: Lens | None, row: Row | None) -> None:
        if not lens or (row and (lens.app, row.key) == self.shown_key):
            return
        self.shown_key = (lens.app, row.key) if row else None
        try:
            self.shown = await lens.show(self.app.api, row) if row else Shown()
        except ApiError as e:
            self.shown = Shown(str(e), "plain")
        await self.detail.put(self.shown, row.data.get("line") if row else None)

    def show_text(self, text: str) -> None:
        """Show something else in place of the item, like the answer to a request."""
        self.shown = Shown(text)
        self.reading(True)
        self.shown_key = (self.lens.app, self.row.key) if self.row else None
        self.detail.focus()
        self.run_worker(partial(self.detail.put, self.shown), group="detail", exclusive=True)

    @property
    def turning(self) -> bool:
        return self.has_class("reading") and self.lens is not None and self.lens.turns and self.row is not None and not self.row.into

    def turn(self, by: int) -> None:
        """The item before or after, while one is shown."""
        self.items.go(self.items.at + by, by)
        self.show_row()
        self.draw_where()

    def reading(self, on: bool) -> None:
        """One item in full, or the list."""
        self.set_class(on, "reading")
        self.draw_where()

    def read(self) -> None:
        had = self.items.has_focus
        self.reading(True)
        self.call_after_refresh(self.show_row)       # it needs its size first
        if had:
            self.detail.focus()

    def focus_items(self) -> None:
        self.reading(False)
        self.items.focus()

    # keys

    def acts(self) -> list[Act]:
        return self.lens.acts_for(self.row) if self.lens else []

    def on_key(self, event: events.Key) -> None:
        if event.character and self.screen.focused in (self.items, self.detail) and self.press(event.character):
            event.stop()
            event.prevent_default()

    def on_click(self, event: events.Click) -> None:
        if section := event.style.meta.get("section"):
            self.go_section(section)
        elif letter := event.style.meta.get("press"):
            self.press(letter)

    def press(self, letter: str) -> bool:
        act = next((a for a in self.acts() if a.key == letter), None)
        if not act:
            self.disarm()
            return False
        rows = [r for r in self.items.chosen() if act.when(r)]
        if not rows and not act.free:
            return False
        keys = {r.key for r in rows}
        if act.confirm and self.armed != (letter, keys):
            self.armed = (letter, keys)
            self.draw_acts()
            return True
        self.disarm()
        self.run_worker(self._act(act, rows), group="act")
        return True

    def disarm(self) -> None:
        if self.armed:
            self.armed = None
            self.draw_acts()

    async def _act(self, act: Act, rows: list[Row]) -> None:
        lens = self.lens
        try:
            await act.run(self.app, rows)
        except ApiError as e:
            self.app.say(str(e), "err")
        else:
            self.items.clear_marks()
        if self.lens is lens:
            self.load()

    @on(RowList.Chosen, "#items")
    def chosen(self, event: RowList.Chosen) -> None:
        event.stop()
        self.enter(event.row)

    def enter(self, row: Row) -> None:
        if row.into:
            self.path = [*self.path, row.into]
            self.words = ""
            self.load(fresh=True)
        elif self.lens.opens:
            self.press(self.lens.opens)
        else:
            self.action_into()

    def action_into(self) -> None:
        if self.turning:
            return self.turn(1)
        if self.items.has_focus and self.row:
            self.enter(self.row) if self.row.into else self.read()

    def action_back(self) -> None:
        """Out of an item, then up a folder."""
        if self.turning:
            return self.turn(-1)
        self.step_back()

    def step_back(self) -> None:
        if self.has_class("reading"):
            self.focus_items()
        elif self.path:
            came = self.path.pop()
            self.words = ""
            self.load(came, fresh=True)

    @property
    def can_go_back(self) -> bool:
        return self.has_class("reading") or bool(self.path or self.items.marks or self.words)

    def action_leave(self) -> None:
        """Escape: one step back each time, and out of the app at the end."""
        if self.app.presenting:
            self.app.end_present()
        elif self.has_class("reading") or self.path:
            self.step_back()
        elif self.items.marks:
            self.items.clear_marks()
        elif self.words:
            self.words = ""
            self.load(fresh=True)
        else:
            self.app.close_app()

    def on_descendant_focus(self) -> None:
        self.draw_where()

    def on_descendant_blur(self) -> None:
        self.draw_where()

    def action_section(self, by: int) -> None:
        s = self.lens.sections if self.lens else ("",)
        self.go_section(s[(s.index(self.section) + by) % len(s)])

    def go_section(self, section: str) -> None:
        if len(self.lens.sections) > 1:
            self.section, self.path, self.words = section, [], ""
            self.load(fresh=True)

    def action_link(self) -> None:
        if self.row and self.row.link:
            self.app.open_link(self.row.link)

    def action_copy(self) -> None:
        rows = self.items.chosen()
        if self.detail.has_focus and self.shown.text:
            self.app.copy(self.shown.text)
        elif rows:
            self.app.copy("\n".join(r.data.get("path") or r.link or r.title for r in rows))

    def action_find(self) -> None:
        if self.lens:
            self.run_worker(self._find(), group="act")

    async def _find(self) -> None:
        """Filters what is loaded as you type; enter also asks the app itself, where it can search."""
        lens, self.words = self.lens, ""

        def live(text: str) -> list[Row]:
            self.items.filter(text)
            return []

        self.focus_items()
        got = await self.app.ask(f"find in {lens.name}", live, free=True, empty_ok=True, hint="enter searches everything" if lens.searches else "")
        self.words = got or ""
        if lens.searches:
            self.items.filter("")
            self.load(fresh=True)
        else:
            self.items.filter(self.words)
            self.draw_where()

    # for the model

    def about(self) -> Text | None:
        """What "this" will mean, for the line."""
        if not self.lens:
            return None
        ink, marks = self.app.ink, list(self.items.marks.values())
        if len(marks) > 1:
            names = ", ".join(clip(clean(r.title), 24) for r in marks[:3]) + (f" and {len(marks) - 3} more" if len(marks) > 3 else "")
            return Text.assemble((f"● these {len(marks)} ", f"bold {ink.accent}"), (names, ink.muted), no_wrap=True, overflow="ellipsis")
        row = marks[0] if marks else self.row
        if row and row.ref:
            return Text.assemble((f"{self.lens.glyph} this ", ink.accent), (clean(row.title), ink.muted), no_wrap=True, overflow="ellipsis")
        return None

    def screen_words(self) -> dict:
        """What is on screen, for the assistant."""
        lens = self.lens
        refs = [{"app": lens.app, "name": lens.name, "label": clean(r.title), "detail": clean(r.ref)} for r in self.items.marks.values()]
        say = f"the {lens.name} app"
        if self.row and self.row.ref:
            say += f'; "this" is {clean(self.row.ref)}'
        elif self.path:
            say += f"; open at {clean(self.path[-1])}"
        if refs:
            say += "; referenced: " + "; ".join(f'{r["name"]} "{r["label"]}" ({r["detail"]})' for r in refs)
        return {"apps": [lens.app], "focus": lens.app, "focus_id": None, "refs": refs, "describe": say}
