"""__NAME__: a one-line description of what the app is for.

This file is the commented reference app that `scripts/new_app.py <id>` copies. Delete the comments you no longer need.

The rules (from the design):
- Import only from atomic.core.api. Every effect (files, network, shell, secrets, other services) goes through
  `await h.call("<core tool>", ...)`, and only core tools listed in `uses` are allowed. If the API lacks something,
  extend the core API; never reach into the core.
- Few tools, each doing one clear thing. Names are verb_noun; the model sees "<app>_<tool>". Descriptions are one
  short sentence; argument names are plain words. No two tools across apps should sound alike.
- Raise ToolError("what is wrong and what to do") for anything the caller can fix.
"""
from __future__ import annotations

import uuid

from atomic.core.api import App, Setting, Tool, ToolError

TABLE = "items"   # the app's own table, through db.* core tools


async def add_item(h, text: str) -> dict:
    """A write. db.put is a local write that is easy to undo, so it runs at once and the chat offers Undo."""
    text = text.strip()
    if not text:
        raise ToolError("Say what to add.")
    item = {"id": uuid.uuid4().hex[:8], "text": text, "created": h.now().isoformat()}
    await h.call("db.put", table=TABLE, key=item["id"], value=item)
    return item


async def list_items(h) -> list[dict]:
    """A read: runs at once. Keep results small; the model sees them clipped."""
    return [r["value"] for r in await h.call("db.query", table=TABLE)]


def render_items(result: list[dict], args: dict) -> str:
    """For a plain lookup ("list my items") this markdown is the whole answer, with no second model call."""
    if not result:
        return "No items yet."
    return "\n".join(f"- {i['text']}" for i in result)


async def delete_item(h, item: str) -> dict:
    """Find by words from the item, so the model can call this directly without listing first."""
    for i in await list_items(h):
        if item.lower() in i["text"].lower() or item == i["id"]:
            await h.call("db.delete", table=TABLE, key=i["id"])
            return {"deleted": i["text"]}
    raise ToolError(f"No item matches {item!r}.")


async def rename_item(h, item_id: str, text: str) -> dict:
    """A panel-only tool (model=False): the panel calls it; the model never sees it."""
    cur = await h.call("db.get", table=TABLE, key=item_id)
    if not cur:
        raise ToolError("That item no longer exists.")
    cur["text"] = text
    await h.call("db.put", table=TABLE, key=item_id, value=cur)
    return cur


APP = App(
    id="__ID__",
    name="__NAME__",
    category="Other",                 # its heading in the app picker: Productivity, Communication, Developer or Assistant
    icon="box",                       # one of the icons in web/js/dom.js
    description="One line: what this app is for.",
    keywords=("__ID__",),             # words that mean a request is about this app (routing)
    private=False,                    # True if its data should be kept from cloud models when the owner asks
    uses={                            # the app's grant: core tools it may call, with limits on arguments
        "db.get": {}, "db.query": {}, "db.put": {}, "db.delete": {},
        # "net.fetch": {"url": ["https://api.example.com/"]},   # a limit: only URLs starting with this
    },
    tools=[
        Tool("add_item", "Add an item.", add_item, {"text": {"type": "string"}}, ("text",)),
        Tool("list_items", "List the items.", list_items, render=render_items),
        Tool("delete_item", "Delete an item, named by words from it.", delete_item, {"item": {"type": "string"}}, ("item",)),
        Tool("rename_item", "Rename an item.", rename_item, {"item_id": {"type": "string"}, "text": {"type": "string"}},
             ("item_id", "text"), model=False),
    ],
    settings=[
        Setting("sort", "Sort items by", "choice", "newest", ("newest", "oldest")),
        # Setting("api_key", "API key", "secret"),   # secret settings go to the credential store; apps never see them
    ],
    # on_timer=async (h, payload) -> None   for timers set with schedule.set
    # on_start=async (h) -> None            once the server is up
)
