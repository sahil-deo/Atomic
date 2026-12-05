"""Notes: simple Notion-like pages with text, lists, toggles, and tables."""
from __future__ import annotations

import uuid

from atomic.core.api import App, Tool, ToolError

TABLE = "pages"
BLOCK_TYPES = ("text", "list", "table")
TEXT_STYLES = ("text", "h1", "h2")
LIST_STYLES = ("bullet", "numbered", "toggle")


def _new_id(prefix: str = "b") -> str:
    return prefix + uuid.uuid4().hex[:8]


def _normalize_list_items(raw_items) -> list[dict]:
    items = []
    if isinstance(raw_items, list):
        for x in raw_items:
            if isinstance(x, dict):
                items.append({"text": str(x.get("text", "")), "done": bool(x.get("done", False))})
            else:
                items.append({"text": str(x), "done": False})
    return items or [{"text": "", "done": False}]


def _normalize_block(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ToolError("Each block must be an object.")
    kind = raw.get("type", "text")
    bid = str(raw.get("id") or _new_id())
    if kind == "heading":
        kind = "text"
        raw = {**raw, "style": "h2" if raw.get("level") == 2 else "h1"}
    elif kind == "toggle_list":
        kind = "list"
        raw = {**raw, "style": "toggle"}
    if kind not in BLOCK_TYPES:
        raise ToolError(f"Unsupported block type {kind!r}. Use one of: {', '.join(BLOCK_TYPES)}.")
    if kind == "text":
        style = raw.get("style", "text")
        if style not in TEXT_STYLES:
            style = "text"
        return {"id": bid, "type": "text", "style": style, "text": str(raw.get("text", ""))}
    if kind == "list":
        style = raw.get("style", "bullet")
        if style not in LIST_STYLES:
            style = "bullet"
        return {"id": bid, "type": "list", "style": style, "items": _normalize_list_items(raw.get("items"))}
    # table
    raw_rows = raw.get("rows")
    if not isinstance(raw_rows, list) or not raw_rows:
        rows = [["Column 1", "Column 2"], ["", ""]]
    else:
        width = max((len(r) for r in raw_rows if isinstance(r, list)), default=2)
        width = max(1, width)
        rows = [
            [str(r[i]) if i < len(r) else "" for i in range(width)]
            for r in raw_rows
            if isinstance(r, list)
        ]
        if not rows:
            rows = [["Column 1", "Column 2"], ["", ""]]
    return {"id": bid, "type": "table", "rows": rows}


async def _all_pages(h) -> list[dict]:
    pages = [r["value"] for r in await h.call("db.query", table=TABLE)]
    pages.sort(key=lambda p: p.get("updated") or p.get("created") or "", reverse=True)
    return pages


async def _find_page(h, ref: str) -> dict:
    ref_s = str(ref).strip()
    if not ref_s:
        raise ToolError("Say which page you mean.")
    pages = await _all_pages(h)
    for p in pages:
        if p["id"] == ref_s:
            return p
    ref_l = ref_s.lower()
    exact = [p for p in pages if p["title"].strip().lower() == ref_l]
    if exact:
        return exact[0]
    partial = [p for p in pages if ref_l in p["title"].lower()]
    if partial:
        return partial[0]
    titles = [p["title"] for p in pages[:10]]
    raise ToolError(f"No page matches {ref!r}. Pages: {', '.join(titles) or 'none'}.")


async def create_page(h, title: str, text: str = "") -> dict:
    title = title.strip()
    if not title:
        raise ToolError("Give the page a title.")
    now = h.now().isoformat()
    blocks = [_normalize_block({"type": "text", "text": text})] if text.strip() else []
    page = {
        "id": _new_id("p"),
        "title": title,
        "blocks": blocks,
        "created": now,
        "updated": now,
    }
    await h.call("db.put", table=TABLE, key=page["id"], value=page)
    return page


async def list_pages(h) -> list[dict]:
    pages = await _all_pages(h)
    return [
        {
            "id": p["id"],
            "title": p["title"],
            "updated": p.get("updated", ""),
            "block_count": len(p.get("blocks", [])),
        }
        for p in pages
    ]


def render_pages(result: list[dict], args: dict) -> str:
    if not result:
        return "No note pages yet."
    return "\n".join(f"- **{p['title']}** ({p['block_count']} blocks)" for p in result)


async def read_page(h, page: str) -> dict:
    return await _find_page(h, page)


async def open_page(h, page: str) -> dict:
    p = await _find_page(h, page)
    await h.call("ui.open", panel="notes", params={"page": p["id"]})
    return {"opened": p["title"], "id": p["id"]}


def render_opened_page(result: dict, args: dict) -> str:
    return f"Opened the note “{result['opened']}”."


def render_page(result: dict, args: dict) -> str:
    sections = [f"# {result['title']}"]
    for b in result.get("blocks", []):
        kind = b.get("type")
        if kind == "text":
            txt = b.get("text", "")
            if txt:
                style = b.get("style", "text")
                if style == "h1":
                    sections.append(f"# {txt}")
                elif style == "h2":
                    sections.append(f"## {txt}")
                else:
                    sections.append(txt)
        elif kind == "list":
            items = b.get("items", [])
            style = b.get("style", "bullet")
            if style == "numbered":
                rows = [
                    f"{idx}. {item['text'] if isinstance(item, dict) else item}"
                    for idx, item in enumerate(items, 1)
                ]
            elif style == "toggle":
                rows = [
                    f"- [{'x' if isinstance(item, dict) and item.get('done') else ' '}] {item['text'] if isinstance(item, dict) else item}"
                    for item in items
                ]
            else:
                rows = [
                    f"- {item['text'] if isinstance(item, dict) else item}"
                    for item in items
                ]
            if rows:
                sections.append("\n".join(rows))
        elif kind == "table":
            rows = b.get("rows", [])
            if rows:
                clean = lambda r: "| " + " | ".join(str(c).replace("\n", " ").replace("|", "\\|") for c in r) + " |"
                tbl_lines = [clean(rows[0]), "| " + " | ".join("---" for _ in rows[0]) + " |"]
                tbl_lines.extend(clean(row) for row in rows[1:])
                sections.append("\n".join(tbl_lines))
    return "\n\n".join(sections)


async def add_block(
    h,
    page: str,
    kind: str,
    text: str = "",
    items: list[str] | None = None,
    rows: list[list[str]] | None = None,
    style: str = "",
) -> dict:
    p = await _find_page(h, page)
    if kind not in BLOCK_TYPES:
        raise ToolError(f"Unsupported block type {kind!r}. Use text, list, or table.")
    if kind == "text":
        block = _normalize_block({"type": "text", "style": style or "text", "text": text})
    elif kind == "list":
        list_items = items if items else [line.strip() for line in text.splitlines() if line.strip()]
        block = _normalize_block({"type": "list", "style": style or "bullet", "items": list_items or [""]})
    else:
        block = _normalize_block({"type": "table", "rows": rows})

    updated_page = {
        **p,
        "blocks": [*p.get("blocks", []), block],
        "updated": h.now().isoformat(),
    }
    await h.call("db.put", table=TABLE, key=p["id"], value=updated_page)
    return updated_page


async def delete_page(h, page: str) -> dict:
    p = await _find_page(h, page)
    await h.call("db.delete", table=TABLE, key=p["id"])
    return {"deleted": p["title"]}


async def save_page(h, page_id: str, title: str, blocks: list[dict]) -> dict:
    cur = await h.call("db.get", table=TABLE, key=page_id)
    if not cur:
        raise ToolError("That page no longer exists.")
    clean_title = title.strip() or "Untitled"
    clean_blocks = [_normalize_block(b) for b in (blocks or [])]
    updated = {
        **cur,
        "title": clean_title,
        "blocks": clean_blocks,
        "updated": h.now().isoformat(),
    }
    await h.call("db.put", table=TABLE, key=page_id, value=updated)
    return updated


APP = App(
    id="notes",
    name="Notes",
    icon="edit",
    description="Simple Notion-like pages with text, lists, toggles, and tables.",
    keywords=("note", "notes", "page", "pages", "memo", "jot"),
    uses={"ui.open": {"panel": ["notes"]}, "db.get": {}, "db.query": {}, "db.put": {}, "db.delete": {}},
    tools=[
        Tool(
            "create_page",
            "Create a new note page with a title and optional text.",
            create_page,
            {"title": {"type": "string"}, "text": {"type": "string"}},
            ("title",),
        ),
        Tool("open_page", "Open one note page on screen in the Notes panel.", open_page,
             {"page": {"type": "string", "description": "words from the page title"}}, ("page",), render=render_opened_page),
        Tool("list_pages", "List all note pages (only when no specific note is named).", list_pages, render=render_pages),
        Tool(
            "read_page",
            "Read or open a note page directly by words from its title (no need to list first).",
            read_page,
            {"page": {"type": "string"}},
            ("page",),
            render=render_page,
        ),
        Tool(
            "add_block",
            "Append a text, list, or table block to a note page.",
            add_block,
            {
                "page": {"type": "string"},
                "kind": {"type": "string", "enum": ["text", "list", "table"]},
                "text": {"type": "string"},
                "items": {"type": "array", "items": {"type": "string"}},
                "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
                "style": {"type": "string", "enum": ["text", "h1", "h2", "bullet", "numbered", "toggle"]},
            },
            ("page", "kind"),
        ),
        Tool(
            "delete_page",
            "Delete a note page by its title or id.",
            delete_page,
            {"page": {"type": "string"}},
            ("page",),
        ),
        Tool(
            "save_page",
            "Save a note page title and blocks.",
            save_page,
            {
                "page_id": {"type": "string"},
                "title": {"type": "string"},
                "blocks": {"type": "array"},
            },
            ("page_id", "title", "blocks"),
            model=False,
        ),
    ],
)
