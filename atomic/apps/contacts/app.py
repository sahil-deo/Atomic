"""Contacts: names, email addresses and phone numbers. Mail and Calendar look names up here (through the core
contacts.* tools), and save new addresses here when the owner writes to someone or invites them."""
from __future__ import annotations

from atomic.core.api import Action, App, Item, Tool, ToolError, View


async def _one(h, contact: str) -> dict:
    """A contact by id, or by words from its name or address. More than one match is the caller's question to ask."""
    ref = contact.strip()
    if not ref:
        raise ToolError("Say which contact.")
    rows = await h.call("contacts.find")
    for c in rows:
        if c["id"] == ref:
            return c
    hits = await h.call("contacts.find", query=ref)
    if not hits:
        raise ToolError(f"No contact matches {ref!r}.")
    if len(hits) > 1:
        names = "\n".join(f"- {c['name']}" + (f" <{c['email']}>" if c.get("email") else "") for c in hits[:8])
        raise ToolError(f"More than one contact matches {ref!r}. Ask the owner which one:\n{names}")
    return hits[0]


def _public(c: dict) -> dict:
    return {k: c.get(k, "") for k in ("id", "name", "email", "phone", "note")}


async def add_contact(h, name: str, email: str = "", phone: str = "", note: str = "") -> dict:
    return _public(await h.call("contacts.save", name=name, email=email, phone=phone, note=note))


async def find_contact(h, name: str) -> list[dict]:
    return [_public(c) for c in await h.call("contacts.find", query=name)]


async def list_contacts(h) -> list[dict]:
    return [_public(c) for c in await h.call("contacts.find")]


async def update_contact(h, contact: str, name: str = "", email: str | None = None, phone: str | None = None,
                         note: str | None = None) -> dict:
    c = await _one(h, contact)
    if not name.strip() and email is None and phone is None and note is None:
        raise ToolError("Say what to change: name, email, phone or note.")
    return _public(await h.call("contacts.save", id=c["id"], name=name, email=email, phone=phone, note=note))


async def delete_contact(h, contact: str) -> dict:
    c = await _one(h, contact)
    return await h.call("contacts.delete", id=c["id"])


async def details(h) -> list[dict]:
    """Panel only: every contact, with where it came from."""
    return [{**_public(c), "source": c.get("source", "owner")} for c in await h.call("contacts.find")]


async def save_contact(h, fields: dict, id: str = "") -> dict:
    f = fields or {}
    return _public(await h.call("contacts.save", id=id or None, name=str(f.get("name", "")), email=f.get("email"),
                                phone=f.get("phone"), note=f.get("note")))


def _view(result: list[dict], title: str, empty: str) -> View:
    lines = [f"- {c['name']}" + (f" <{c['email']}>" if c["email"] else "") + (f", {c['phone']}" if c["phone"] else "") for c in result]
    items = [Item(c["name"], meta=c["email"], detail=c["phone"],
                  actions=[Action("Delete", "delete_contact", confirm=True, contact=c["id"])]) for c in result]
    return View(title, items, empty=empty, text=f"{title}:\n" + "\n".join(lines) if result else empty)


def render_found(result: list[dict], args: dict) -> View:
    return _view(result, f"Contacts matching “{args.get('name', '')}”", f"No contact matches “{args.get('name', '')}”.")


def render_list(result: list[dict], args: dict) -> View:
    return _view(result, "Contacts", "No contacts yet.")


WHICH = {"type": "string", "description": "words from the contact's name or email"}

APP = App(
    id="contacts",
    name="Contacts",
    category="Communication",
    icon="at",
    description="Your contacts: names, email addresses and phone numbers.",
    keywords=("contact", "contacts", "address book", "email address", "email id", "mail id", "phone number", "phone"),
    private=True,
    uses={"contacts.find": {}, "contacts.save": {}, "contacts.delete": {}},
    tools=[
        Tool("add_contact", "Save a new contact.", add_contact,
             {"name": {"type": "string"}, "email": {"type": "string"}, "phone": {"type": "string"}, "note": {"type": "string"}}, ("name",)),
        Tool("find_contact", "Look up a contact's email or phone by name.", find_contact,
             {"name": {"type": "string", "description": "words from the name or email"}}, ("name",), render=render_found),
        Tool("list_contacts", "List all contacts.", list_contacts, render=render_list),
        Tool("update_contact", "Change a contact's name, email, phone or note.", update_contact,
             {"contact": WHICH, "name": {"type": "string", "description": "the new name"},
              "email": {"type": "string", "description": "the new email address"}, "phone": {"type": "string", "description": "the new phone"},
              "note": {"type": "string"}}, ("contact",)),
        Tool("delete_contact", "Delete a contact.", delete_contact, {"contact": WHICH}, ("contact",)),
        Tool("details", "Every contact, for the panel.", details, model=False),
        Tool("save_contact", "Save a contact from the panel.", save_contact,
             {"fields": {"type": "object"}, "id": {"type": "string"}}, ("fields",), model=False),
    ],
)
