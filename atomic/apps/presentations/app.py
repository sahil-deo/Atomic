"""Presentations: slide decks that are plain markdown files.

A line of --- starts a new slide. A file without one is split at its # and ## headings, so any markdown file can be shown.
<!-- comments --> are speaker notes. "theme: paper" in the settings block at the top picks the look. Decks live in the Presentations folder; pictures are found relative to the file.
"""
from __future__ import annotations

import re
from pathlib import PurePath
from urllib.parse import unquote

from atomic.core.api import Action, App, Denied, Item, Setting, Tool, ToolError, View, markdown_html, markdown_tokens

EXTS = (".md", ".markdown")
BREAK = "\n\n---\n\n"
MAX_LISTED = 100
THEMES = ("auto", "light", "dark", "paper", "terminal", "bold")   # auto follows the app; the rest are .deck-slide[data-deck] in app.css


# markdown to slides

def _front(lines: list[str]) -> int:
    """How many lines the settings block at the top takes (title: ... between two --- lines), or 0."""
    if len(lines) < 3 or lines[0].strip() != "---" or not re.match(r"[\w-]+\s*:", lines[1]):
        return 0
    for n, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return n + 1
        if line.strip() and not re.match(r"(\s*#|\s+\S|\s*-\s|[\w-]+\s*:)", line):
            return 0
    return 0


def _plain(inline) -> str:
    return "".join(t.content if t.type in ("text", "code_inline") else " " if t.type == "softbreak" else "" for t in inline.children or []).strip()


def parse(text: str) -> dict:
    """{title, theme, front, split, slides: [{title, html, notes, line, source}]}. line is where the slide starts, from 0;
    split says the file has --- lines."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    top = _front(lines)
    tokens, env = markdown_tokens("\n".join([""] * top + lines[top:]))
    rules = [i for i, t in enumerate(tokens) if t.type == "hr" and t.level == 0 and t.markup.startswith("-")]
    heads = [] if rules else [i for i, t in enumerate(tokens) if t.type == "heading_open" and t.level == 0 and t.tag in ("h1", "h2")]
    # (first token, first line) of each slide, and where the one before it ends
    starts = [(0, top)] + [(i + 1, tokens[i].map[1]) for i in rules] + [(i, tokens[i].map[0]) for i in heads]
    ends = [(i, tokens[i].map[0]) for i in rules + heads] + [(len(tokens), len(lines))]
    slides, unseen = [], ""
    for (a, first), (b, last) in zip(starts, ends):
        source = "\n".join(lines[first:last]).strip("\n")
        if not source.strip():
            continue
        html, notes = markdown_html(tokens[a:b], env)
        if not html.strip() and not notes:   # only link addresses: no slide, but kept with one so an edit does not lose them
            if slides:
                slides[-1]["source"] += "\n\n" + source
            else:
                unseen += source + "\n\n"
            continue
        title = next((_plain(tokens[i + 1]) for i in range(a, b) if tokens[i].type == "heading_open"), "")
        slides.append({"title": title, "html": html, "notes": "\n\n".join(notes), "line": first, "source": unseen + source})
        unseen = ""
    def said(key: str) -> str:
        return next((m[1].strip().strip("\"'") for x in lines[:top] if (m := re.match(rf"{key}\s*:\s*(.+)", x, re.I))), "")

    theme = said("theme").lower()   # other slide tools use this line too, with names of their own
    return {"title": said("title") or next((s["title"] for s in slides if s["title"]), ""), "theme": theme if theme in THEMES else "auto", "front": "\n".join(lines[:top]),
            "split": bool(rules), "slides": slides}


def _themed(text: str, theme: str) -> str:
    """The deck's text with its theme line set, adding the settings block if there is none."""
    lines = text.split("\n")
    top = _front(lines)
    if not top:
        return text if theme == "auto" else f"---\ntheme: {theme}\n---\n\n{text}"
    at = next((n for n in range(1, top - 1) if re.match(r"theme\s*:", lines[n], re.I)), None)
    if at is None:
        lines.insert(top - 1, f"theme: {theme}")
    else:
        lines[at] = f"theme: {theme}"
    return "\n".join(lines)


def _spaced(text: str) -> str:
    """Models often write --- right under a paragraph, where markdown reads it as a heading's underline. Give it room."""
    out, fence = [], ""
    lines = text.strip("\n").split("\n")
    top = _front(lines)
    for n, line in enumerate(lines):
        if m := re.match(r" {0,3}(`{3,}|~{3,})(.*)", line):
            if not fence:
                fence = m[1]
            elif m[1].startswith(fence) and not m[2].strip():
                fence = ""
        if n >= top and not fence and re.fullmatch(r"-{3,}\s*", line) and out and out[-1].strip():
            out.append("")
        out.append(line)
    return "\n".join(out)


# files

async def _decks(h) -> list[dict]:
    """The markdown files in the Presentations folder, newest first."""
    try:
        r = await h.call("fs.list", path=h.setting("folder") or "Presentations", pattern="*.m*", recursive=True)
    except Denied:
        raise
    except ToolError:
        return []   # the folder is made with the first presentation
    files = [i for i in r["items"] if not i["dir"] and PurePath(i["name"]).suffix.lower() in EXTS]
    return sorted(files, key=lambda i: -i["modified"])[:MAX_LISTED]


async def _read(h, path: str) -> dict:
    r = await h.call("fs.read", path=path)
    if r["binary"] or PurePath(r["path"]).suffix.lower() not in EXTS:
        raise ToolError(f"{PurePath(r['path']).name} is not a markdown file.")
    return r


def _name(path: str) -> str:
    return PurePath(path).stem


def _file_name(title: str) -> str:
    """The title without what a file name cannot hold."""
    return " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title).split()).strip(" .")[:100]


async def _find(h, presentation: str) -> dict:
    """The file for a path, a file name or words from the title."""
    want = presentation.strip().strip("`'\"")
    if not want:
        raise ToolError("Say which presentation.")
    if PurePath(want).suffix.lower() in EXTS:
        try:
            return await _read(h, want)
        except Denied:
            raise
        except ToolError:
            pass
    q = _name(want).lower() if PurePath(want).suffix.lower() in EXTS else want.lower()
    found = [(d["path"], {_name(d["path"]).lower(), (await _title(h, d["path"])).lower()}) for d in await _decks(h)]
    hits = [p for p, names in found if q in names] or [p for p, names in found if any(q in n for n in names)]
    if not hits and PurePath(want).suffix.lower() in EXTS:   # a markdown file kept somewhere else
        hits = [x["path"] for x in (await h.call("fs.search", query=PurePath(want).name))["hits"] if PurePath(x["path"]).name.lower() == PurePath(want).name.lower()]
    if len(hits) > 1:
        raise ToolError("Several presentations match. Use one of these: " + ", ".join(hits[:8]))
    if not hits:
        raise ToolError(f"No presentation matches {presentation!r}. Use list_presentations to see them.")
    return await _read(h, hits[0])


async def _title(h, path: str) -> str:
    return parse((await h.call("fs.read", path=path))["text"])["title"] or _name(path)


async def _create(h, title: str, text: str) -> dict:
    title = title.strip()
    name = _file_name(title)
    if not name:
        raise ToolError("Give the presentation a title.")
    body = _spaced(text) if text.strip() else f"# {title}\n\n---\n\n## First slide\n\n- "
    path = str(PurePath(h.setting("folder") or "Presentations") / f"{name}.md")
    w = await h.call("fs.write", path=path, text=body.rstrip("\n") + "\n", expect_modified=0)
    return {"title": title, "path": w["path"], "slides": len(parse(body)["slides"])}


async def _change(h, presentation: str, change) -> dict:
    """Read a deck, let `change` edit its list of slides, and write it back."""
    r = await _find(h, presentation)
    if not r["exact"]:
        raise ToolError("This file is too large, or not plain UTF-8 text, so it cannot be changed safely here.")
    deck = parse(r["text"])
    sources = [s["source"] for s in deck["slides"]]
    at = change(sources)
    text = (deck["front"] + "\n\n" if deck["front"] else "") + BREAK.join(sources) + "\n"
    if len(sources) == 1 and not parse(text)["split"]:
        text += "\n---\n"   # or its headings would each start a slide
    if len(parse(text)["slides"]) != len(sources):
        raise ToolError("That would run into the slides around it. Close every ``` code block, and give each slide some text.")
    if "\r\n" in r["text"]:
        text = text.replace("\n", "\r\n")
    w = await h.call("fs.write", path=r["path"], text=text, expect_modified=r["modified"])
    return {"path": w["path"], "title": deck["title"] or _name(w["path"]), "slide": at, "slides": len(sources)}


def _parts(text: str) -> list[str]:
    """The slides in some new text: usually one, more if it has --- lines. Headings alone do not split it."""
    text = _spaced(text)
    if not text.strip():
        raise ToolError("Say what goes on the slide.")
    deck = parse(text)
    return [s["source"] for s in deck["slides"]] if deck["split"] else [text]


def _check(slide: int, sources: list[str]) -> None:
    if not 1 <= slide <= len(sources):
        raise ToolError(f"There is no slide {slide}. The presentation has {len(sources)}.")


# tools for the model

async def create_presentation(h, title: str, text: str = "") -> dict:
    made = await _create(h, title, text)
    await h.call("ui.open", panel="presentations", params={"file": made["path"], "slide": 1})
    return made


async def list_presentations(h) -> list[dict]:
    out = []
    for d in await _decks(h):
        deck = parse((await h.call("fs.read", path=d["path"]))["text"])
        out.append({"title": deck["title"] or _name(d["path"]), "path": d["path"], "slides": len(deck["slides"])})
    return out


def _count(n: int) -> str:
    return f"{n} slide{'' if n == 1 else 's'}"


def render_list(result: list[dict], args: dict) -> View:
    return View("Presentations", [Item(d["title"], meta=_count(d["slides"]), actions=[Action("Open", "open_presentation", presentation=d["path"])]) for d in result],
                empty="You have no presentations yet.")


async def open_presentation(h, presentation: str, slide: int = 1) -> dict:
    r = await _find(h, presentation)
    deck = parse(r["text"])
    slide = max(1, min(slide, len(deck["slides"]) or 1))
    await h.call("ui.open", panel="presentations", params={"file": r["path"], "slide": slide})
    return {"opened": deck["title"] or _name(r["path"]), "slide": slide, "slides": len(deck["slides"])}


async def read_presentation(h, presentation: str) -> dict:
    r = await _find(h, presentation)
    deck = parse(r["text"])
    return {"path": r["path"], "title": deck["title"] or _name(r["path"]),
            "slides": [{"slide": n, "text": s["source"]} for n, s in enumerate(deck["slides"], 1)]}


async def add_slide(h, presentation: str, text: str, position: int = 0) -> dict:
    new = _parts(text)

    def change(sources):
        at = min(position, len(sources) + 1) if position > 0 else len(sources) + 1
        sources[at - 1:at - 1] = new
        return at
    return await _change(h, presentation, change)


async def edit_slide(h, presentation: str, slide: int, text: str) -> dict:
    new = _parts(text)

    def change(sources):
        _check(slide, sources)
        sources[slide - 1:slide] = new
        return slide
    return await _change(h, presentation, change)


async def remove_slide(h, presentation: str, slide: int) -> dict:
    def change(sources):
        _check(slide, sources)
        if len(sources) == 1:
            raise ToolError("That is the only slide. Change it, or delete the file instead.")
        del sources[slide - 1]
        return slide
    return await _change(h, presentation, change)


async def set_slide_theme(h, presentation: str, theme: str) -> dict:
    r = await _find(h, presentation)
    if not r["exact"]:
        raise ToolError("This file is too large, or not plain UTF-8 text, so it cannot be changed safely here.")
    text = _themed(r["text"].replace("\r\n", "\n"), theme)
    if "\r\n" in r["text"]:
        text = text.replace("\n", "\r\n")
    if text != r["text"]:
        await h.call("fs.write", path=r["path"], text=text, expect_modified=r["modified"])
    return {"path": r["path"], "title": parse(text)["title"] or _name(r["path"]), "theme": theme}


# panel only

def _shown(text: str) -> dict:
    deck = parse(text)
    return {"title": deck["title"], "theme": deck["theme"], "slides": [{k: s[k] for k in ("title", "html", "notes", "line")} for s in deck["slides"]]}


async def load(h, path: str) -> dict:
    r = await _read(h, path)
    return {**{k: r[k] for k in ("path", "text", "modified", "exact")}, **_shown(r["text"])}


async def preview(h, text: str) -> dict:
    return _shown(text)


async def save(h, path: str, text: str, modified: float | None = None) -> dict:
    await _read(h, path)   # only ever over a markdown file that is there
    w = await h.call("fs.write", path=path, text=text, expect_modified=modified)
    return {"path": w["path"], "modified": w["modified"]}


async def new_presentation(h, title: str) -> dict:
    return await _create(h, title, "")


async def picture(h, path: str, src: str) -> dict:
    """A picture in a deck. src is as written there: relative to the deck's own folder."""
    src = unquote(src.split("?")[0].split("#")[0])
    r = await h.call("fs.read", path=str(PurePath(path).parent / src), encoding="base64")
    if not r["mime_type"].startswith("image/"):
        raise ToolError(f"{src} is not a picture.")
    return {"base64": r["base64"], "mime_type": r["mime_type"]}


async def add_picture(h, path: str, name: str, base64: str) -> dict:
    """Keep a copy of a picture beside the deck, in images/, and say how to refer to it."""
    p = PurePath(name)
    stem = re.sub(r"[^\w-]+", "-", p.stem).strip("-") or "picture"
    ext = p.suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif", ".bmp"):
        raise ToolError("Choose a picture: PNG, JPEG, GIF, WebP, AVIF, BMP or SVG.")
    folder = PurePath(path).parent / "images"
    try:
        taken = {i["name"].lower() for i in (await h.call("fs.list", path=str(folder), limit=10_000))["items"]}
    except Denied:
        raise
    except ToolError:
        taken = set()
    file, n = f"{stem}{ext}", 2
    while file.lower() in taken:
        file, n = f"{stem}-{n}{ext}", n + 1
    await h.call("fs.write", path=str(folder / file), base64_data=base64, expect_modified=0)
    return {"src": f"images/{file}"}


async def rename(h, path: str, name: str) -> dict:
    name = _file_name(name)
    if not name:
        raise ToolError("Give it a name.")
    p = PurePath((await _read(h, path))["path"])
    r = await h.call("fs.move", path=str(p), to=str(p.with_name(name if PurePath(name).suffix.lower() in EXTS else name + p.suffix)))
    return {"path": r["to"]}


async def delete(h, path: str) -> dict:
    return await h.call("fs.delete", path=(await _read(h, path))["path"])


S = {"type": "string"}
DECK = {"type": "string", "description": "the presentation's name as in the request, for example: team budget"}
SLIDE = {"type": "integer", "description": "the slide's number, from 1"}
TEXT = {"type": "string", "description": "the slide in markdown: a ## heading, then lists, tables, ![pictures](path) or links"}

APP = App(
    id="presentations",
    name="Presentations",
    category="Productivity",
    icon="slides",
    description="Slide decks written in markdown: make, edit, show and present them.",
    keywords=("presentation", "presentations", "slide", "slides", "deck", "decks", "slideshow", "keynote"),
    private=True,
    uses={"ui.open": {"panel": ["presentations"]}, "fs.list": {}, "fs.read": {}, "fs.write": {}, "fs.search": {}, "fs.move": {}, "fs.delete": {}},
    tools=[
        # Small models reach for what comes first, so the tools that act on a named presentation come before listing.
        Tool("open_presentation", "Open or show the named presentation, at a slide if given. Finds it by name itself.", open_presentation,
             {"presentation": DECK, "slide": SLIDE}, ("presentation",),
             render=lambda r, a: f"Opened {r['opened']}, slide {r['slide']} of {r['slides']}."),
        Tool("add_slide", "Add a new slide with the given text to the named presentation, without reading it first.", add_slide,
             {"presentation": DECK, "text": TEXT, "position": {"type": "integer", "description": "the number it should have; left out, it goes last"}},
             ("presentation", "text")),
        Tool("create_presentation", "Make a new slide presentation from markdown.", create_presentation,
             {"title": S, "text": {"type": "string", "description": "all the slides in markdown, with a line of --- between slides"}}, ("title", "text")),
        Tool("edit_slide", "Replace the text of an existing slide in the named presentation. Read the presentation first.", edit_slide,
             {"presentation": DECK, "slide": SLIDE, "text": TEXT}, ("presentation", "slide", "text")),
        Tool("remove_slide", "Remove one slide from the named presentation.", remove_slide, {"presentation": DECK, "slide": SLIDE}, ("presentation", "slide")),
        Tool("set_slide_theme", "Change the look of the slides in the named presentation: its colours and font.", set_slide_theme,
             {"presentation": DECK, "theme": {"type": "string", "enum": list(THEMES), "description": "auto matches the app"}}, ("presentation", "theme")),
        Tool("read_presentation", "Get the text of the named presentation, to answer a question about what it says.", read_presentation, {"presentation": DECK}, ("presentation",), result_chars=12_000),
        Tool("list_presentations", "Show which presentations exist, when the owner asks for all of them.", list_presentations, render=render_list),
        Tool("load", "A presentation for the panel.", load, {"path": S}, ("path",), model=False),
        Tool("preview", "The slides in the editor's text.", preview, {"text": S}, ("text",), model=False),
        Tool("save", "Save the editor's text.", save, {"path": S, "text": S, "modified": {"type": "number"}}, ("path", "text"), model=False),
        Tool("new_presentation", "Start a presentation.", new_presentation, {"title": S}, ("title",), model=False),
        Tool("picture", "A picture on a slide.", picture, {"path": S, "src": S}, ("path", "src"), model=False),
        Tool("add_picture", "Keep a picture beside the presentation.", add_picture, {"path": S, "name": S, "base64": S}, ("path", "name", "base64"), model=False),
        Tool("rename", "Rename the file.", rename, {"path": S, "name": S}, ("path", "name"), model=False),
        Tool("delete", "Move to the trash.", delete, {"path": S}, ("path",), model=False),
    ],
    settings=[Setting("folder", "Folder for presentations", "text", "Presentations")],
)
