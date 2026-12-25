"""Notes: Google Keep-style cards. A note is a title plus text or a checklist, with a color, pin and archive."""
from __future__ import annotations

import uuid

from atomic.core.api import Action, App, Item, Tool, ToolError, View

TABLE = "notes"
OLD_TABLE = "pages"   # the previous Notion-style pages; converted into notes the first time they are seen
COLORS = ("default", "red", "orange", "yellow", "green", "teal", "blue", "purple", "pink", "gray")


def _new_id() -> str:
    return "n" + uuid.uuid4().hex[:8]


def _items(raw) -> list[dict]:
    out = []
    for x in raw if isinstance(raw, list) else []:
        if isinstance(x, dict):
            out.append({"text": str(x.get("text", "")), "done": bool(x.get("done", False))})
        else:
            out.append({"text": str(x), "done": False})
    return out


def _clean(raw: dict, base: dict | None = None) -> dict:
    """A well-formed note from untrusted input; `base` supplies what the input leaves out."""
    b = base or {}
    checklist = bool(raw.get("checklist", b.get("checklist", False)))
    color = raw.get("color", b.get("color", "default"))
    return {
        "id": b.get("id") or str(raw.get("id") or _new_id()),
        "title": str(raw.get("title", b.get("title", ""))).strip(),
        "text": str(raw.get("text", b.get("text", ""))),
        "checklist": checklist,
        "items": _items(raw.get("items", b.get("items", []))),
        "color": color if color in COLORS else "default",
        "pinned": bool(raw.get("pinned", b.get("pinned", False))),
        "archived": bool(raw.get("archived", b.get("archived", False))),
        "pos": b.get("pos"),   # the owner's drag order, lowest first; None until the note has been placed
        "created": b.get("created", ""),
        "updated": b.get("updated", ""),
    }


def _convert_page(p: dict) -> dict:
    """Old page (title + blocks) to a note: all text becomes the body, a lone list becomes a checklist."""
    blocks = p.get("blocks", [])
    lists = [b for b in blocks if b.get("type") == "list"]
    if len(blocks) == 1 and lists:
        return {"id": p["id"], "title": p.get("title", ""), "checklist": True, "items": _items(lists[0].get("items")),
                "created": p.get("created", ""), "updated": p.get("updated", "")}
    parts = []
    for b in blocks:
        kind = b.get("type")
        if kind == "text" and b.get("text"):
            parts.append(b["text"])
        elif kind == "list":
            it = _items(b.get("items"))
            parts.append("\n".join(f"{i}. {x['text']}" if b.get("style") == "numbered" else f"- {x['text']}"
                                   for i, x in enumerate(it, 1)))
        elif kind == "table":
            parts.append("\n".join(" | ".join(r) for r in b.get("rows", [])))
    return {"id": p["id"], "title": p.get("title", ""), "text": "\n\n".join(parts),
            "created": p.get("created", ""), "updated": p.get("updated", "")}


async def _migrate(h) -> None:
    for r in await h.call("db.query", table=OLD_TABLE):
        note = _clean(_convert_page(r["value"]))
        await h.call("db.put", table=TABLE, key=note["id"], value=note)
        await h.call("db.delete", table=OLD_TABLE, key=note["id"])


async def _all_notes(h) -> list[dict]:
    await _migrate(h)
    notes = [r["value"] for r in await h.call("db.query", table=TABLE)]
    notes.sort(key=lambda n: n.get("updated") or n.get("created") or "", reverse=True)
    return notes


def _label(n: dict) -> str:
    return n["title"] or (n["text"].strip().splitlines() or [x["text"] for x in n["items"]] or ["Untitled"])[0][:40] or "Untitled"


async def _find(h, ref: str) -> dict:
    ref_s = str(ref).strip()
    if not ref_s:
        raise ToolError("Say which note you mean.")
    notes = await _all_notes(h)
    for n in notes:
        if n["id"] == ref_s:
            return n
    ref_l = ref_s.lower()
    for test in (lambda n: _label(n).lower() == ref_l,
                 lambda n: ref_l in _label(n).lower(),
                 lambda n: ref_l in (n["text"] + " ".join(x["text"] for x in n["items"])).lower()):
        hit = [n for n in notes if test(n)]
        if hit:
            return hit[0]
    raise ToolError(f"No note matches {ref!r}. Notes: {', '.join(_label(n) for n in notes[:10]) or 'none'}.")


async def create_note(h, title: str = "", text: str = "", items: list[str] | None = None, color: str = "default") -> dict:
    if not (title.strip() or text.strip() or items):
        raise ToolError("Give the note a title, some text, or checklist items.")
    now = h.now().isoformat()
    note = _clean({"title": title, "text": text, "items": items or [], "checklist": bool(items), "color": color})
    note["created"] = note["updated"] = now
    placed = [n["pos"] for n in await _all_notes(h) if n.get("pos") is not None]
    note["pos"] = min(placed) - 1 if placed else None   # a new note goes first
    await h.call("db.put", table=TABLE, key=note["id"], value=note)
    return note


async def list_notes(h, archived: bool = False) -> list[dict]:
    notes = [n for n in await _all_notes(h) if n["archived"] == archived]
    # Stable: pinned first, then the dragged order, then newest first for notes never placed.
    notes.sort(key=lambda n: (not n["pinned"], n.get("pos") is None, n.get("pos") or 0))
    return notes


def _notes_text(result: list[dict], args: dict) -> str:
    if not result:
        return "No notes."
    rows = []
    for n in result:
        kind = f"{len(n['items'])} items" if n["checklist"] else "note"
        rows.append(f"- {'📌 ' if n['pinned'] else ''}**{_label(n)}** ({kind})")
    return "\n".join(rows)


def render_notes(result: list[dict], args: dict) -> View | str:
    text = _notes_text(result, args)
    if not result:
        return text
    def about(n: dict) -> str:
        words = ", ".join(x["text"] for x in n["items"]) if n["checklist"] else " ".join(n["text"].split())
        return words[:140] + ("…" if len(words) > 140 else "") if words != _label(n) else ""
    return View("Notes", [Item(_label(n), detail=about(n), actions=[Action("Open", "open_note", note=n["id"])]) for n in result], text=text)


async def read_note(h, note: str) -> dict:
    return await _find(h, note)


def render_note(result: dict, args: dict) -> str:
    out = [f"# {_label(result)}"]
    if result["text"].strip():
        out.append(result["text"].strip())
    if result["items"]:
        out.append("\n".join(f"- [{'x' if i['done'] else ' '}] {i['text']}" for i in result["items"]))
    return "\n\n".join(out)


async def open_note(h, note: str) -> dict:
    n = await _find(h, note)
    await h.call("ui.open", panel="notes", params={"note": n["id"]})
    return {"opened": _label(n), "id": n["id"]}


def render_opened(result: dict, args: dict) -> str:
    return f"Opened the note “{result['opened']}”."


async def add_to_note(h, note: str, text: str = "", items: list[str] | None = None) -> dict:
    """Append text to a note, or checklist items if it is a checklist."""
    n = await _find(h, note)
    if not (text.strip() or items):
        raise ToolError("Say what to add.")
    new = {**n}
    if items or n["checklist"]:
        add = items or [line.strip() for line in text.splitlines() if line.strip()]
        new["items"] = [*n["items"], *_items(add)]
        new["checklist"] = True
    else:
        new["text"] = (n["text"].rstrip() + "\n" + text).strip("\n") if n["text"].strip() else text
    new["updated"] = h.now().isoformat()
    await h.call("db.put", table=TABLE, key=n["id"], value=new)
    return new


async def _save(h, n: dict, new: dict, touched: bool = True) -> dict:
    if touched:
        new["updated"] = h.now().isoformat()
    await h.call("db.put", table=TABLE, key=n["id"], value=new)
    return new


async def check_item(h, note: str, item: str, done: bool = True) -> dict:
    n = await _find(h, note)
    if not n["items"]:
        raise ToolError(f"“{_label(n)}” is not a checklist.")
    q = item.strip().lower()
    i = next((i for i, x in enumerate(n["items"]) if x["text"].lower() == q), None)
    if i is None:
        i = next((i for i, x in enumerate(n["items"]) if q and q in x["text"].lower()), None)
    if i is None:
        raise ToolError(f"No item matches {item!r} in “{_label(n)}”. Items: {', '.join(x['text'] for x in n['items'][:15])}.")
    items = [{**x, "done": done} if j == i else x for j, x in enumerate(n["items"])]
    await _save(h, n, {**n, "items": items})
    return {"note": _label(n), "item": n["items"][i]["text"], "done": done}


async def edit_note(h, note: str, title: str | None = None, text: str | None = None) -> dict:
    n = await _find(h, note)
    if title is None and text is None:
        raise ToolError("Give a new title or new text. To add to the end instead, use add_to_note.")
    new = {**n}
    if title is not None:
        new["title"] = title.strip()
    if text is not None:
        new["text"] = text
    return await _save(h, n, new)


async def pin_note(h, note: str, unpin: bool = False) -> dict:
    n = await _find(h, note)
    await _save(h, n, {**n, "pinned": not unpin}, touched=False)
    return {"note": _label(n), "pinned": not unpin}


async def archive_note(h, note: str, restore: bool = False) -> dict:
    n = await _find(h, note)
    await _save(h, n, {**n, "archived": not restore, **({} if restore else {"pinned": False})}, touched=False)
    return {"note": _label(n), "archived": not restore}


async def delete_note(h, note: str) -> dict:
    n = await _find(h, note)
    await h.call("db.delete", table=TABLE, key=n["id"])
    return {"deleted": _label(n)}


async def save_note(h, note_id: str, fields: dict) -> dict:
    cur = await h.call("db.get", table=TABLE, key=note_id)
    if not cur:
        raise ToolError("That note no longer exists.")
    new = _clean(fields or {}, cur)
    new["updated"] = h.now().isoformat() if any(new[k] != cur.get(k) for k in ("title", "text", "items", "checklist")) \
        else cur.get("updated", "")
    await h.call("db.put", table=TABLE, key=note_id, value=new)
    return new


async def reorder_notes(h, ids: list[str]) -> dict:
    for i, note_id in enumerate(ids):
        cur = await h.call("db.get", table=TABLE, key=note_id)
        if cur and cur.get("pos") != i:
            await h.call("db.put", table=TABLE, key=note_id, value={**cur, "pos": i})
    return {"ok": True}


NOTE = {"type": "string", "description": "words from the note's title or text"}

APP = App(
    id="notes",
    name="Notes",
    category="Productivity",
    icon="edit",
    description="Quick notes and checklists as colored cards, with pinning and archive, like Google Keep.",
    keywords=("note", "notes", "memo", "jot", "checklist", "tick", "pin"),
    uses={"ui.open": {"panel": ["notes"]}, "db.get": {}, "db.query": {}, "db.put": {}, "db.delete": {}},
    tools=[
        Tool(
            "create_note",
            "Create a note with a title and text, or a checklist when items are given.",
            create_note,
            {
                "title": {"type": "string"},
                "text": {"type": "string"},
                "items": {"type": "array", "items": {"type": "string"}, "description": "checklist items"},
                "color": {"type": "string", "enum": list(COLORS)},
            },
        ),
        Tool("open_note", "Open one note on screen in the Notes panel.", open_note,
             {"note": {"type": "string", "description": "words from the note's title or text"}}, ("note",), render=render_opened),
        Tool("list_notes", "List notes (only when no specific note is named).", list_notes,
             {"archived": {"type": "boolean"}}, render=render_notes),
        Tool("read_note", "Read a note by words from its title or text (no need to list first).", read_note,
             {"note": {"type": "string"}}, ("note",), render=render_note),
        Tool("add_to_note", "Add text, or checklist items, to the end of an existing note.", add_to_note,
             {"note": {"type": "string"}, "text": {"type": "string"},
              "items": {"type": "array", "items": {"type": "string"}}}, ("note",)),
        Tool("check_item", "Tick off (or untick) an item on a checklist note.", check_item,
             {"note": NOTE, "item": {"type": "string", "description": "words from the item"},
              "done": {"type": "boolean", "description": "false to untick it"}}, ("note", "item")),
        Tool("edit_note", "Rename a note or replace its text.", edit_note,
             {"note": NOTE, "title": {"type": "string", "description": "the new title"},
              "text": {"type": "string", "description": "the new text, replacing the old"}}, ("note",)),
        Tool("pin_note", "Pin a note to the top, or unpin it.", pin_note,
             {"note": NOTE, "unpin": {"type": "boolean", "description": "true to unpin"}}, ("note",)),
        Tool("archive_note", "Archive a note, or bring it back from the archive.", archive_note,
             {"note": NOTE, "restore": {"type": "boolean", "description": "true to bring it back"}}, ("note",)),
        Tool("delete_note", "Delete a note by words from its title or text.", delete_note,
             {"note": {"type": "string"}}, ("note",)),
        Tool("reorder_notes", "Set the order of notes.", reorder_notes,
             {"ids": {"type": "array", "items": {"type": "string"}}}, ("ids",), model=False),
        Tool("save_note", "Save edits to a note.", save_note,
             {"note_id": {"type": "string"}, "fields": {"type": "object"}}, ("note_id", "fields"), model=False),
    ],
)
