"""Contacts: one address book that every app reads through core tools, so "mail Sam" means the same everywhere.

Core tools:
  contacts.find      contacts whose name or address matches some words                read
  contacts.resolve   names to email addresses; a partial match asks the owner first   read  (card when unsure)
  contacts.remember  save addresses not yet known, after mail or an invite             write (undoable)
  contacts.save      add or change one contact                                        write (undoable)
  contacts.delete    delete one contact                                               write (undoable)

Records live with the Contacts app's own data (app "contacts", table "contacts"), so its panel sees them as they change.
"""
from __future__ import annotations

import re
import time
import uuid
from email.utils import formataddr, getaddresses

from .errors import Denied, ToolError
from .registry import CoreTool

APP, TABLE = "contacts", "contacts"
EMAIL = re.compile(r"^[^@\s<>,]+@[^@\s<>,]+\.[^@\s<>,]+$")


def _all(ctx) -> list[dict]:
    return [v for _, v in ctx.core.db.app_query(APP, TABLE)]


def _put(ctx, c: dict, before: dict | None, label: str) -> None:
    db = ctx.core.db
    db.app_put(APP, TABLE, c["id"], c)

    async def undo():
        if before is None:
            db.app_delete(APP, TABLE, c["id"])
        else:
            db.app_put(APP, TABLE, c["id"], before)
        ctx.core.bus.publish("app_data", app=APP, table=TABLE)

    ctx.add_undo(label, undo)
    ctx.core.bus.publish("app_data", app=APP, table=TABLE)


def _tokens(c: dict) -> list[str]:
    email = (c.get("email") or "").lower()
    return [*c["name"].lower().split(), email.split("@")[0], email]


def matches(rows: list[dict], query: str) -> tuple[list[dict], bool]:
    """(contacts, exact). Exact: the whole name or address. Otherwise every word starts a word of the name or the address."""
    q = query.strip().lower()
    if not q:
        return [], False
    exact = [c for c in rows if c["name"].lower() == q or (c.get("email") or "").lower() == q]
    if exact:
        return exact, True
    words = q.split()
    return [c for c in rows if all(any(t.startswith(w) for t in _tokens(c)) for w in words)], False


def _label(c: dict) -> str:
    return formataddr((c["name"], c["email"])) if c.get("email") else c["name"]


def _clean_email(email: str) -> str:
    e = (email or "").strip()
    if e and not EMAIL.match(e):
        raise ToolError(f"{e!r} is not an email address.")
    return e


async def find(ctx, query: str = "") -> list[dict]:
    rows = sorted(_all(ctx), key=lambda c: c["name"].lower())
    return matches(rows, query)[0] if query.strip() else rows


async def resolve(ctx, names: list[str], purpose: str = "") -> list[str]:
    """Each entry stays as it is if it has an address; a name becomes its contact's address."""
    rows = _all(ctx)
    out = []
    for raw in names:
        n = str(raw).strip()
        if not n:
            continue
        if "@" in n:
            out.append(n)
            continue
        hits, exact = matches(rows, n)
        hits = [c for c in hits if c.get("email")]
        if not hits:
            raise ToolError(f"There is no contact called {n!r} with an email address. Ask the owner for {n}'s address.")
        if len(hits) > 1:
            names_ = "\n".join(f"- {_label(c)}" for c in hits[:8])
            raise ToolError(f"More than one contact matches {n!r}. Ask the owner which one:\n{names_}")
        c = hits[0]
        if not exact:
            if ctx.run is None:
                raise ToolError(f"“{n}” could be {_label(c)}. Write the full name or the address.")
            try:
                await ctx.core.approvals.ask(ctx.run, tool=ctx.model_tool or "contacts.resolve", app=APP, effect="contact",
                                             text=f"Is “{n}” {_label(c)}?",
                                             detail={"once": True, "fields": {"You said": n, "Contact": _label(c),
                                                                              **({"For": purpose} if purpose else {})}})
            except Denied:
                raise ToolError(f"The owner said {c['email']} is not the right {n}. Ask the owner for the address.")
        out.append(c["email"])
    return out


async def remember(ctx, addresses: list[str]) -> dict:
    """Save addresses that are in no contact yet. 'Name <a@b.c>' keeps the name; a bare address gets one from its start."""
    rows = _all(ctx)
    known = {(c.get("email") or "").lower() for c in rows}
    added = []
    now = time.time()
    for name, email in getaddresses([str(a) for a in addresses]):
        email = email.strip()
        if not EMAIL.match(email) or email.lower() in known:
            continue
        local = email.split("@")[0]
        c = {"id": "c" + uuid.uuid4().hex[:8], "name": name.strip() or re.sub(r"[._-]+", " ", local).title(),
             "email": email, "phone": "", "note": "", "source": "auto", "created": now, "updated": now}
        _put(ctx, c, None, f"Saved contact {c['name']}")
        known.add(email.lower())
        added.append(_label(c))
    return {"added": added}


async def save(ctx, name: str = "", email: str | None = None, phone: str | None = None, note: str | None = None,
               id: str | None = None) -> dict:
    db = ctx.core.db
    before = db.app_get(APP, TABLE, id) if id else None
    if id and before is None:
        raise ToolError("That contact no longer exists.")
    c = dict(before or {"id": "c" + uuid.uuid4().hex[:8], "name": "", "email": "", "phone": "", "note": "",
                        "source": "owner", "created": time.time()})
    if name.strip():
        c["name"] = name.strip()
    if email is not None:
        c["email"] = _clean_email(email)
    if phone is not None:
        c["phone"] = phone.strip()
    if note is not None:
        c["note"] = note.strip()
    if not c["name"]:
        raise ToolError("Give the contact a name.")
    if c["email"]:
        other = next((x for x in _all(ctx) if x["id"] != c["id"] and (x.get("email") or "").lower() == c["email"].lower()), None)
        if other:
            raise ToolError(f"{c['email']} is already saved for {other['name']}.")
    c["updated"] = time.time()
    _put(ctx, c, before, f"{'Changed' if before else 'Added'} contact {c['name']}")
    return c


async def delete(ctx, id: str) -> dict:
    db = ctx.core.db
    before = db.app_get(APP, TABLE, id)
    if before is None:
        raise ToolError("That contact no longer exists.")
    db.app_delete(APP, TABLE, id)

    async def undo():
        db.app_put(APP, TABLE, id, before)
        ctx.core.bus.publish("app_data", app=APP, table=TABLE)

    ctx.add_undo(f"Deleted contact {before['name']}", undo)
    ctx.core.bus.publish("app_data", app=APP, table=TABLE)
    return {"deleted": before["name"]}


def register(reg) -> None:
    reg.add(CoreTool("contacts.find", "read", find))
    reg.add(CoreTool("contacts.resolve", "read", resolve))
    # Only addresses the owner just sent to or invited, after that card; so no second card, even after reading mail.
    reg.add(CoreTool("contacts.remember", "write", remember, reversible=True, describe="Save new contacts",
                     classify=lambda args, ctx: {"class": "read"}))
    reg.add(CoreTool("contacts.save", "write", save, reversible=True, describe="Save the contact {name}"))
    reg.add(CoreTool("contacts.delete", "write", delete, reversible=True, describe="Delete a contact"))
