"""What the right side shows for each app: its sections, its rows, one item in full, and the keys that act on it.

An app without a lens here still works: Plain shows whatever its list tool renders (core/view.py), with its buttons.
Letters mean the same everywhere: x finish (done, archive, run), n new, e edit, d delete, c write to, s later.
"""
from __future__ import annotations

import base64
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any

from .api import Api, ApiError
from .rows import Row, clean

if TYPE_CHECKING:
    from .app import Atomic


@dataclass
class Act:
    key: str
    label: str
    run: Callable[["Atomic", list[Row]], Awaitable[Any]]
    confirm: bool = False                          # press twice
    when: Callable[[Row], bool] = lambda r: True   # which rows it is for
    free: bool = False                             # works with no row, like "new"


@dataclass
class Shown:
    """One item in full."""
    text: str = ""
    kind: str = "md"           # md | code | plain | picture
    path: str = ""
    data: bytes = b""          # a picture; with md, it goes under the text
    notes: str = ""            # speaker notes, under it but not while presenting


def tool(app: str, name: str, said: str = "", /, **args) -> Callable:
    """An action that runs one app tool for each row. An argument may be a function of the row."""
    async def run(ui: "Atomic", rows: list[Row]) -> None:
        await ui.run_tool(app, name, [{k: v(r) if callable(v) else v for k, v in args.items()} for r in rows], said)
    return run


def key(r: Row) -> str:
    return r.key


def field_(name: str) -> Callable[[Row], Any]:
    return lambda r: r.data.get(name)


def person(sender: str) -> str:
    name = sender.split("<")[0].strip().strip('"')
    return name or sender.strip("<> ")


def ago(ts: float) -> str:
    d = max(0, time.time() - ts)
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if d >= n:
            return f"{int(d // n)}{unit}" if unit != "d" or d < 30 * 86400 else time.strftime("%d %b", time.localtime(ts))
    return "now"


class Lens:
    app = ""
    name = ""
    glyph = "·"
    sections: tuple[str, ...] = ("",)
    empty = "Nothing here."
    searches = False             # rows() can search the source itself, not only what is loaded
    watch: tuple[str, ...] = ()  # events that mean this list may have changed
    opens = ""                   # the action enter runs, instead of showing the item
    turns = False                # left and right go to the item before and after while one is shown

    def __init__(self, app: str = "", name: str = ""):
        self.app, self.name = app or self.app, name or self.name

    async def rows(self, api: Api, section: str, path: list[str], query: str = "") -> list[Row]:
        return []

    async def show(self, api: Api, row: Row) -> Shown:
        return Shown(f"### {row.title}\n\n{row.sub}")

    def acts(self) -> list[Act]:
        return []

    def acts_for(self, row: Row | None) -> list[Act]:
        """What can be done now: for this row, and what needs none."""
        return [a for a in self.acts() if (a.when(row) if row else a.free)]

    def locate(self, params: dict) -> tuple[str | None, list[str], str | None]:
        """Where the web interface's panel params point: (section, path, row key)."""
        return None, [], None


class Todos(Lens):
    app, name, glyph, sections, empty = "reminders", "To-dos", "✓", ("open", "done"), "Nothing to do. Press n to add one."
    watch = ("timers",)

    async def rows(self, api, section, path, query=""):
        return [Row(t["id"], t["text"], " ".join(x for x in (t.get("when", ""), "↻" if t.get("repeats") else "") if x), tone="muted" if t["status"] == "done" else "",
                    ref=f'the to-do "{t["text"]}"' + (f" (reminder {t['when']})" if t.get("when") else ""),
                    data={**t, "late": t.get("overdue"), "struck": t["status"] == "done"})
                for t in await api.call("reminders", "list_todos", show=section or "open")]

    async def show(self, api, row):
        t = row.data
        lines = [f"### {t['text']}", f"**Reminder** {t.get('when') or 'none'}" + (" · overdue" if t.get("overdue") else "")]
        if t.get("repeats"):
            lines.append(f"**Repeats** {t['repeats']}")
        return Shown("\n\n".join(lines))

    def acts(self):
        async def new(ui, rows):
            if text := await ui.ask("new to-do", hint="what, and when if you want a reminder: call mum tomorrow 9am"):
                await ui.add_todo(text)

        async def edit(ui, rows):
            if text := await ui.ask("to-do", value=rows[0].title):
                await ui.run_tool("reminders", "edit_todo", [{"todo": rows[0].key, "text": text}], "Changed")

        async def when(ui, rows):
            if text := await ui.ask("remind me", ["in 1 hour", "today 18:00", "tomorrow 9am", "monday 9am", "every weekday at 9", "none"], free=True,
                                    hint="any time, like friday 17:00"):
                await ui.run_tool("reminders", "change_reminder", [{"todo": r.key, "when": text} for r in rows], "Reminder changed")

        is_open = lambda r: r.data["status"] == "open"
        return [Act("x", "done", tool("reminders", "complete_todo", "Done", todo=key), when=is_open),
                Act("x", "reopen", tool("reminders", "reopen_todo", "Open again", todo=key), when=lambda r: not is_open(r)),
                Act("s", "in 1 hour", tool("reminders", "snooze_reminder", "Snoozed", todo=key, minutes=60), when=is_open),
                Act("w", "when", when, when=is_open), Act("e", "edit", edit), Act("n", "new", new, free=True),
                Act("d", "delete", tool("reminders", "delete_todo", "Deleted", todo=key))]

    def locate(self, p):
        return ("done" if p.get("show") == "done" else "open"), [], p.get("todo")


class Notes(Lens):
    app, name, glyph, sections, empty = "notes", "Notes", "▤", ("notes", "archive"), "No notes. Press n to write one."

    @staticmethod
    def label(n: dict) -> str:
        return n["title"] or next((x for x in [*n["text"].strip().splitlines(), *(i["text"] for i in n["items"])] if x.strip()), "Untitled")

    async def rows(self, api, section, path, query=""):
        out = []
        for n in await api.call("notes", "list_notes", archived=section == "archive"):
            words = ", ".join(i["text"] for i in n["items"]) if n["checklist"] else " ".join(n["text"].split())
            done = sum(i["done"] for i in n["items"])
            out.append(Row(n["id"], self.label(n), f"{done}/{len(n['items'])}" if n["checklist"] else "", words if words != self.label(n) else "",
                           glyph="▴" if n["pinned"] else "", ref=f'the note "{self.label(n)}"', data={**n, "find": words}))
        return out

    async def show(self, api, row):
        n = row.data
        items = "\n".join(f"- {'☑' if i['done'] else '☐'} {i['text']}" for i in n["items"])
        return Shown("\n\n".join(x for x in (f"### {n['title']}" if n["title"] else "", n["text"], items) if x))

    def acts(self):
        async def new(ui, rows):
            text = await ui.edit_text("", "note.md", "# Title\n\nThe first line starting with # is the title. Lines like - [ ] milk make a checklist.")
            if text:
                title, body, items = from_markdown(text)
                await ui.run_tool("notes", "create_note", [{"title": title, "text": body, "items": [i["text"] for i in items] or None}], "Saved")

        async def edit(ui, rows):
            n = rows[0].data
            text = await ui.edit_text(to_markdown(n), "note.md")
            if text is not None:
                title, body, items = from_markdown(text)
                await ui.run_tool("notes", "save_note", [{"note_id": n["id"], "fields": {"title": title, "text": body, "items": items, "checklist": bool(items)}}], "Saved")

        async def tick(ui, rows):
            n = rows[0].data
            got = await ui.ask("tick", [Row(str(i), x["text"], glyph="☑" if x["done"] else "☐") for i, x in enumerate(n["items"])], free=False)
            if got:
                items = [{**x, "done": not x["done"]} if str(i) == got.key else x for i, x in enumerate(n["items"])]
                await ui.run_tool("notes", "save_note", [{"note_id": n["id"], "fields": {"items": items}}])

        kept = lambda r: not r.data["archived"]
        return [Act("e", "edit", edit), Act("t", "tick", tick, when=lambda r: bool(r.data["items"])),
                Act("p", "pin", tool("notes", "pin_note", note=key, unpin=field_("pinned")), when=kept),
                Act("x", "archive", tool("notes", "archive_note", "Archived", note=key), when=kept),
                Act("x", "restore", tool("notes", "archive_note", "Restored", note=key, restore=True), when=lambda r: not kept(r)),
                Act("n", "new", new, free=True), Act("d", "delete", tool("notes", "delete_note", "Deleted", note=key))]

    def locate(self, p):
        return "notes", [], p.get("note")


def to_markdown(n: dict) -> str:
    items = "\n".join(f"- [{'x' if i['done'] else ' '}] {i['text']}" for i in n["items"])
    return "\n\n".join(x for x in (f"# {n['title']}" if n["title"] else "", n["text"], items) if x) + "\n"


def from_markdown(text: str) -> tuple[str, str, list[dict]]:
    """A note as it was edited: its title, its text and its checklist."""
    title, body, items = "", [], []
    for i, line in enumerate(text.strip().split("\n")):
        s = line.strip()
        if i == 0 and s.startswith("# "):
            title = s[2:].strip()
        elif s[:6].lower() in ("- [ ] ", "- [x] ") or s in ("- [ ]", "- [x]"):
            items.append({"text": s[6:].strip(), "done": s[3].lower() == "x"})
        else:
            body.append(line)
    return title, "\n".join(body).strip(), [i for i in items if i["text"]]


class Mail(Lens):
    app, name, glyph, searches = "gmail", "Mail", "✉", True
    sections, empty = ("inbox", "unread", "starred", "sent", "drafts"), "No mail here."
    queries = {"inbox": "in:inbox", "unread": "in:inbox is:unread", "starred": "is:starred", "sent": "in:sent", "drafts": "in:drafts"}

    async def rows(self, api, section, path, query=""):
        accounts = await api.accounts("gmail")
        if not accounts:
            raise ApiError("No Google account is signed in. Type /web and add one under Settings, Accounts.")
        got = await api.call("gmail", "inbox", query=query or self.queries.get(section, "in:inbox"), accounts=accounts)
        out, seen = [], set()
        for m in got["messages"]:
            if m["thread_id"] in seen:
                continue
            seen.add(m["thread_id"])
            who = person(m["to"] if section in ("sent", "drafts") else m["from"])
            out.append(Row(m["id"], m["subject"], ago(m["ts"] / 1000) if m.get("ts") else "", who, glyph="●" if m["unread"] else "",
                           tone="strong" if m["unread"] else "", data={**m, "find": m.get("snippet", "")},
                           ref=f'the email "{m["subject"]}" from {m["from"]} (message id {m["id"]}, account {m.get("account", "")})'))
        return out

    async def show(self, api, row):
        t = await api.call("gmail", "thread", id=row.data["thread_id"], account=row.data.get("account"))
        parts = []
        for m in reversed(t["messages"]):
            files = "\n\n" + "\n".join(f"- 📎 {a['filename']}" for a in m["attachments"]) if m.get("attachments") else ""
            body = "  \n".join(ln.rstrip() for ln in m["body"].strip().split("\n"))
            parts.append(f"**{person(m['from'])}** · {m['date'][:22]}\n\n{body}{files}")
        return Shown("\n\n---\n\n".join(parts))

    def acts(self):
        async def reply(ui, rows):
            m = rows[0].data
            body = await ui.ask(f"reply to {person(m['from'])}", hint="ctrl+g writes it in your editor")
            if body:
                await self.send(ui, {"reply_to": m["id"], "body": body, "account": m.get("account")}, f"to {person(m['from'])}",
                                ("draft_reply", {"id": m["id"], "body": body, "account": m.get("account")}))

        async def new(ui, rows):
            to = await ui.ask("to", ui.people, free=True, hint="a name from Contacts, or an address")
            subject = to and await ui.ask("subject")
            body = subject and await ui.ask("message", hint="ctrl+g writes it in your editor")
            if body:
                mail = {"to": to.data["email"] if isinstance(to, Row) else to, "subject": subject, "body": body}
                await self.send(ui, mail, f"to {mail['to']}", ("draft_mail", mail), "send_mail")

        async def forward(ui, rows):
            m = rows[0].data
            to = await ui.ask("forward to", ui.people, free=True)
            if to:
                await ui.run_tool("gmail", "forward_mail", [{"id": m["id"], "account": m.get("account"), "to": to.data["email"] if isinstance(to, Row) else to}], "Forwarded")

        acc = field_("account")
        return [Act("c", "reply", reply), Act("x", "archive", tool("gmail", "archive_mail", "Archived", id=key, account=acc)),
                Act("m", "mark read", tool("gmail", "mark_read", "Marked read", id=key, account=acc), when=lambda r: r.data["unread"]),
                Act("f", "forward", forward), Act("n", "new", new, free=True),
                Act("d", "trash", tool("gmail", "trash_mail", "In the trash", id=key, account=acc), confirm=True)]

    async def send(self, ui, mail: dict, whom: str, draft: tuple[str, dict], send: str = "send_panel_mail") -> None:
        got = await ui.ask(f"{whom}:", ["Send now", "Keep as a draft", "Throw away"], free=False)
        if got and got.key == "Send now":
            await ui.run_tool("gmail", send, [mail], "Sent")
        elif not got or got.key == "Keep as a draft":       # escape must not lose what was written
            await ui.run_tool("gmail", draft[0], [draft[1]], "Kept as a draft")

    def locate(self, p):
        return "inbox", [], f"thread:{p['thread']}" if p.get("thread") else None


class Calendar(Lens):
    app, name, glyph, sections, empty = "gcal", "Calendar", "▦", ("ahead", "past"), "No events."
    searches = True

    async def rows(self, api, section, path, query=""):
        accounts = await api.accounts("gcal")
        if not accounts:
            raise ApiError("No Google account is signed in. Type /web and add one under Settings, Accounts.")
        if query:
            evs = [{**e, "account": a} for a in accounts for e in (await api.call("gcal", "search_events", query=query, account=a))["events"]]
        else:
            days = 14
            start = datetime.now().date() - timedelta(days=days if section == "past" else 0)
            evs = (await api.call("gcal", "week", start=start.isoformat(), days=days, accounts=accounts))["events"]
        if section == "past":
            evs = [e for e in evs if (e.get("end") or e["start"])[:16] < datetime.now().isoformat()[:16]][::-1]
        out, day = [], ""
        for e in evs:
            if e["start"][:10] != day:
                day = e["start"][:10]
                out.append(Row(f"day:{day}", f"{datetime.fromisoformat(day):%A %d %B}", head=True))
            at = "all day" if e.get("all_day") or "T" not in e["start"] else f"{e['start'][11:16]}" + (f"–{e['end'][11:16]}" if e.get("end") else "")
            out.append(Row(e["id"], e["title"], at, e.get("where", ""), glyph="↻" if e.get("recurring") else "", link=e.get("meet_link") or e.get("html_link", ""),
                           tone="muted" if e.get("end") and "T" in e["end"] and e["end"][:16] < datetime.now().isoformat()[:16] else "",
                           ref=f'the event "{e["title"]}" ({e["when"]})', data=e))
        return out

    async def show(self, api, row):
        e = row.data
        lines = [f"### {e['title']}", f"**When** {e['when']}"]
        lines += [f"**Where** {e['where']}"] if e.get("where") else []
        lines += [f"**Meet** {e['meet_link']}"] if e.get("meet_link") else []
        if e.get("attendees"):
            mark = {"accepted": "✓", "declined": "✗", "tentative": "?"}
            lines.append("\n".join(f"- {mark.get(a['status'], '·')} {a['email']}" for a in e["attendees"]))
        return Shown("\n\n".join([*lines, e.get("description", "")]))

    def acts(self):
        async def new(ui, rows):
            title = await ui.ask("new event")
            when = title and await ui.ask("when", ["today 15:00", "tomorrow 10am", "friday 14:00"], free=True, hint="like tuesday 3pm")
            mins = when and await ui.ask("how long", ["30", "60", "90", "120"], free=True, hint="minutes")
            if mins:
                await ui.run_tool("gcal", "create_event", [{"title": title, "when": when, "minutes": int("".join(c for c in mins if c.isdigit()) or 60)}], "Added")

        async def move(ui, rows):
            if when := await ui.ask(f"move “{clean(rows[0].title)}” to", ["tomorrow 10am"], free=True, hint="like friday 3pm"):
                await ui.run_tool("gcal", "move_event", [{"event": rows[0].key, "when": when, "account": rows[0].data.get("account")}], "Moved")

        async def answer(ui, rows):
            got = await ui.ask("going?", [Row("accepted", "Yes"), Row("tentative", "Maybe"), Row("declined", "No")], free=False)
            if got:
                await ui.run_tool("gcal", "respond_to_event", [{"event": r.key, "response": got.key, "account": r.data.get("account")} for r in rows], "Answered")

        return [Act("w", "move", move), Act("a", "answer", answer, when=lambda r: bool(r.data.get("attendees"))), Act("n", "new", new, free=True),
                Act("d", "delete", tool("gcal", "delete_panel_event", "Deleted", id=key, title=lambda r: r.title, account=field_("account")), confirm=True)]

    def locate(self, p):
        past = bool(p.get("day")) and str(p["day"])[:10] < datetime.now().date().isoformat()
        return "past" if past else "ahead", [], p.get("event")


_KINDS = {".md": "¶", ".markdown": "¶", ".pdf": "▤", ".png": "▨", ".jpg": "▨", ".jpeg": "▨", ".gif": "▨", ".webp": "▨"}


class Files(Lens):
    app, name, glyph, empty = "files", "Files", "▸", "This folder is empty."
    searches = True
    watch = ("files_changed",)
    pictures = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")

    async def rows(self, api, section, path, query=""):
        if query:
            r = await api.call("files", "search_files", query=query, folder=path[-1] if path else "")
            return [Row(x["path"], PurePath(x["path"]).name, "" if x["match"] == "name" else clean(x["match"])[:30], str(PurePath(x["path"]).parent),
                        ref=f"the file {x['path']}", data={"path": x["path"], "dir": False}) for x in r["hits"]]
        r = await api.call("files", "list_files", folder=path[-1] if path else "")
        out = []
        for i in sorted(r["items"], key=lambda i: (not i["name"].endswith("/"), i["name"].startswith("."), i["name"].lower())):
            name, folder = i["name"].rstrip("/"), i["name"].endswith("/")
            full = str(PurePath(r["folder"]) / name)
            out.append(Row(full, name, i["size"] or "", glyph="▸" if folder else _KINDS.get(PurePath(name).suffix.lower(), " "),
                           tone="muted" if name.startswith(".") else "", into=full if folder else None,
                           ref=f"the {'folder' if folder else 'file'} {full}", data={"path": full, "dir": folder, "modified": i["modified"]}))
        return out

    async def show(self, api, row):
        path = row.data["path"]
        if row.data["dir"]:
            r = await api.call("files", "list_files", folder=path)
            return Shown("\n".join(i["name"] for i in r["items"]) or "Empty folder.", "plain")
        ext = PurePath(path).suffix.lower()
        if ext in self.pictures:
            p = await api.call("files", "preview", path=path)
            return Shown(kind="picture", path=path, data=base64.b64decode(p["base64"]))
        r = await api.call("files", "read_file", path=path)
        if r.get("binary"):
            return Shown(f"{r['size']}, not text.", "plain")
        kind = "md" if ext in (".md", ".markdown") else "plain" if "pages" in r or ext in (".docx", ".pptx", ".xlsx", ".pdf") else "code"
        return Shown(r["text"], kind, path)

    def acts(self):
        async def edit(ui, rows):
            await ui.edit_file(rows[0].data["path"])

        async def rename(ui, rows):
            p = PurePath(rows[0].data["path"])
            name = await ui.ask("rename to", value=p.name)
            if name and name != p.name:
                await ui.run_tool("files", "move_file", [{"path": str(p), "to": str(p.parent / name)}], "Renamed")

        async def new(ui, rows):
            folder = ui.side.path[-1] if ui.side.path else await ui.top_folder()
            name = await ui.ask("new file", hint="a name; end it with / for a folder")
            if name and name.endswith("/"):
                await ui.run_tool("files", "create_folder", [{"path": str(PurePath(folder) / name)}], "Created")
            elif name:
                full = str(PurePath(folder) / name)
                if not Path(full).exists():
                    await ui.run_tool("files", "write_file", [{"path": full, "text": ""}])
                await ui.edit_file(full)

        return [Act("e", "edit", edit, when=lambda r: not r.data["dir"]), Act("r", "rename", rename), Act("n", "new", new, free=True),
                Act("d", "trash", tool("files", "delete_file", "In the trash", path=field_("path")), confirm=True)]

    def locate(self, p):
        return None, [p["folder"]] if p.get("folder") else [], p.get("file")


class Code(Files):
    app, name, glyph, empty = "code", "Code", "λ", "No project yet. /project opens the folder you are in."
    searches = True

    async def rows(self, api, section, path, query=""):
        if query:
            r = await api.call("code", "find_text", query=query, folder=path[-1] if path else "")
            out = []
            for m in r["hits"]:
                at = f"{m['path']}:{m['line']}"
                out.append(Row(at, clean(m["text"]), f"{PurePath(m['path']).name}:{m['line']}", ref=f"line {m['line']} of the code file {m['path']}",
                               data={"path": m["path"], "dir": False, "line": m["line"]}))
            return out
        if not path and not api.project:
            found = [p for p in await api.get("/api/projects") if not p["missing"]]
            return [Row(p["path"], p["name"], "", p["path"], glyph="▸", into=p["path"], ref=f"the code project {p['name']}",
                        data={"path": p["path"], "dir": True}) for p in found]
        r = await api.call("code", "tree", folder=path[-1] if path else "")
        hide = (".git", "node_modules", "__pycache__", ".venv", ".DS_Store", ".pytest_cache")
        return [Row(i["path"], i["name"], glyph="▸" if i["dir"] else " ", tone="muted" if i["name"].startswith(".") else "",
                    into=i["path"] if i["dir"] else None, ref=f"the code {'folder' if i['dir'] else 'file'} {i['path']}", data={"path": i["path"], "dir": i["dir"]})
                for i in sorted(r["items"], key=lambda i: (not i["dir"], i["name"].lower())) if i["name"] not in hide]

    async def show(self, api, row):
        if row.data["dir"]:
            r = await api.call("code", "tree", folder=row.data["path"])
            return Shown("\n".join(i["name"] + ("/" if i["dir"] else "") for i in r["items"]) or "Empty folder.", "plain")
        r = await api.call("code", "load", path=row.data["path"])
        return Shown(r["text"], "code", r["path"])

    def acts(self):
        async def edit(ui, rows):
            await ui.edit_file(rows[0].data["path"], rows[0].data.get("line"))

        async def check(ui, rows):
            v = await ui.api.view("code", "check_code", {"path": rows[0].data["path"]})
            ui.side.show_text(v["text"] or "No problems.")

        return [Act("e", "edit", edit, when=lambda r: not r.data["dir"]), Act("p", "problems", check, when=lambda r: not r.data["dir"])]

    def locate(self, p):
        return None, [str(PurePath(p["file"]).parent)] if p.get("file") else [], p.get("file")


class Presentations(Lens):
    """The decks, then the slides of one."""
    app, name, glyph, empty = "presentations", "Presentations", "▭", "No presentations yet. Press n, or ask the assistant for one."
    watch = ("files_changed",)
    turns = True

    async def rows(self, api, section, path, query=""):
        if not path:
            return [Row(d["path"], d["title"], f"{d['slides']} slide{'' if d['slides'] == 1 else 's'}", into=d["path"], ref=f"the presentation {d['path']}", data=d)
                    for d in await api.call("presentations", "list_presentations")]
        deck, read = await api.call("presentations", "load", path=path[-1]), await api.call("presentations", "read_presentation", presentation=path[-1])
        out, n = [], len(read["slides"])
        for s, more in zip(read["slides"], deck["slides"]):
            text = re.sub(r"<!--.*?-->", "", s["text"], flags=re.S).strip() if more["notes"] else s["text"]
            words = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
            lines = [re.sub(r"^[\s#>*+|-]+|[*_`]|[\s|]+$", "", x).replace("|", " ") for x in words.split("\n") if re.search(r"\w", x)]
            title = more["title"] or next(iter(lines), "") or "Untitled"
            out.append(Row(str(s["slide"]), title, f"{s['slide']}/{n}", " · ".join(x for x in lines if x and x != title), ref=f"the presentation {deck['path']}, slide {s['slide']} of {n}",
                           data={"deck": deck["path"], "source": s["text"], "text": text, "notes": more["notes"]}))
        return out

    async def show(self, api, row):
        s, text, picture = row.data, row.data.get("text", ""), b""
        if "deck" not in s:
            return Shown(f"### {row.title}\n\n{row.meta}")
        if m := re.search(r"!\[[^\]]*\]\(\s*<?([^)>\s]+)[^)]*\)", text):
            if not re.match(r"[a-z]+:|//", m[1], re.I):          # a file beside the deck; nothing is fetched from the web
                try:
                    picture = base64.b64decode((await api.call("presentations", "picture", path=s["deck"], src=m[1]))["base64"])
                    text = text.replace(m[0], "", 1)
                except (ApiError, KeyError):
                    pass
        return Shown(text, path=s["deck"], data=picture, notes=s["notes"])

    def acts(self):
        slide = lambda r: "deck" in r.data
        deck = lambda r: not slide(r)

        async def present(ui, rows):
            r = rows[0]
            ui.present(*((r.data["deck"], r.key) if slide(r) else (r.key, "1")))

        async def new(ui, rows):
            if title := await ui.ask("new presentation", hint="its title"):
                made, _ = await ui.api.call_undo("presentations", "new_presentation", {"title": title})
                ui.go_app("presentations", path=[made["path"]])

        async def edit_deck(ui, rows):
            await ui.edit_file(rows[0].key)

        async def rename(ui, rows):
            old = PurePath(rows[0].key).stem
            name = await ui.ask("rename to", value=old)
            if name and name != old:
                await ui.run_tool("presentations", "rename", [{"path": rows[0].key, "name": name}], "Renamed")

        async def edit(ui, rows):
            r = rows[0]
            text = await ui.edit_text(r.data["source"], "slide.md")
            if text is None:
                return
            now = (await ui.api.call("presentations", "read_presentation", presentation=r.data["deck"]))["slides"]
            if len(now) < int(r.key) or now[int(r.key) - 1]["text"] != r.data["source"]:
                ui.copy(text)
                raise ApiError("This slide was changed while you were editing it. Your text is copied, not saved.")
            await ui.run_tool("presentations", "edit_slide", [{"presentation": r.data["deck"], "slide": int(r.key), "text": text}], "Saved")

        async def add(ui, rows):
            if text := await ui.edit_text("## Title\n\n- ", "slide.md"):
                await ui.run_tool("presentations", "add_slide", [{"presentation": rows[0].data["deck"], "text": text, "position": int(rows[0].key) + 1}], "Added")

        async def remove(ui, rows):
            last_first = sorted(rows, key=lambda r: -int(r.key))       # so the numbers of the others stay right
            await ui.run_tool("presentations", "remove_slide", [{"presentation": r.data["deck"], "slide": int(r.key)} for r in last_first], "Removed")

        return [Act("p", "present", present), Act("e", "edit", edit, when=slide), Act("a", "add after", add, when=slide),
                Act("d", "remove", remove, confirm=True, when=slide),
                Act("e", "edit", edit_deck, when=deck), Act("r", "rename", rename, when=deck), Act("n", "new", new, free=True, when=deck),
                Act("d", "trash", tool("presentations", "delete", "In the trash", path=key), confirm=True, when=deck)]

    def locate(self, p):
        return None, [p["file"]] if p.get("file") else [], str(p.get("slide") or 1) if p.get("file") else None


class Contacts(Lens):
    app, name, glyph, empty = "contacts", "Contacts", "@", "No contacts yet. Press n to add one."
    watch = ("app_data",)
    parts = ("name", "email", "phone", "note")

    async def rows(self, api, section, path, query=""):
        return [Row(c["id"], c["name"], c["phone"], c["email"], ref=f"the contact {c['name']} <{c['email']}>", data=c) for c in await api.call("contacts", "details")]

    async def show(self, api, row):
        c = row.data
        return Shown("\n\n".join([f"### {c['name']}", *(f"**{k.capitalize()}** {c[k]}" for k in self.parts[1:] if c.get(k))]))

    def acts(self):
        async def fill(ui, rows, old=None):
            got = {}
            for k in self.parts:
                v = await ui.ask(k, value=(old or {}).get(k, ""), empty_ok=k != "name")
                if v is None:
                    return
                got[k] = v
            await ui.run_tool("contacts", "save_contact", [{"id": (old or {}).get("id", ""), "fields": got}], "Saved")

        async def write(ui, rows):
            subject = await ui.ask(f"to {rows[0].title}, subject")
            body = subject and await ui.ask("message", hint="ctrl+g writes it in your editor")
            if body:
                mail = {"to": rows[0].data["email"], "subject": subject, "body": body}
                await Mail().send(ui, mail, f"to {rows[0].title}", ("draft_mail", mail), "send_mail")

        return [Act("c", "write", write, when=lambda r: bool(r.data["email"])), Act("e", "edit", lambda ui, rows: fill(ui, rows, rows[0].data)),
                Act("n", "new", fill, free=True), Act("d", "delete", tool("contacts", "delete_contact", "Deleted", contact=key), confirm=True)]


class GitHub(Lens):
    app, name, glyph, sections = "github", "GitHub", "⎇", ("for you", "repos", "starred")
    empty = "Nothing is waiting for you."

    async def rows(self, api, section, path, query=""):
        if path:
            repo = path[-1]
            prs = (await api.call("github", "list_prs", repo=repo))["pulls"]
            issues = (await api.call("github", "list_issues", repo=repo))["issues"]
            return ([Row("h1", "Pull requests", head=True)] if prs else []) + [self.item({**p, "repo": repo, "kind": "pull request"}) for p in prs] \
                + ([Row("h2", "Issues", head=True)] if issues else []) + [self.item({**i, "repo": repo, "kind": "issue"}) for i in issues]
        if section in ("repos", "starred"):
            return [Row(r["name"], r["name"], f"★{r['stars']}" if r["stars"] else "", r["description"], glyph="▸", into=r["name"], link=r["url"],
                        ref=f"the repository {r['name']}", data=r) for r in await api.call("github", "my_repos" if section == "repos" else "starred_repos")]
        return [self.item(i, True) for i in (await api.call("github", "list_review_requests"))["items"]]

    @staticmethod
    def item(i: dict, repo: bool = False) -> Row:
        pr = i["kind"] == "pull request"
        return Row(f"{i['repo']}#{i['number']}", i["title"], i.get("author") or "", f"{i['repo'] if repo else ''}#{i['number']}", glyph="⎇" if pr else "○",
                   link=f"https://github.com/{i['repo']}/{'pull' if pr else 'issues'}/{i['number']}",
                   ref=f'{i["kind"]} #{i["number"]} "{i["title"]}" in {i["repo"]}', data=i)

    async def show(self, api, row):
        i = row.data
        if row.into:
            r = await api.call("github", "read_readme", repo=row.into)
            return Shown(r["content"] or "No README.")
        if i["kind"] == "pull request":
            p = await api.call("github", "read_pr", number=i["number"], repo=i["repo"])
            files = "\n".join(f"- `{f['file']}` {f['changes']}" for f in p["files"])
            return Shown(f"### {p['title']}\n\n{p['state']} · {p['author']} · `{p['branch']}` · +{p['additions']} −{p['deletions']}\n\n{p['body']}\n\n{files}")
        p = await api.call("github", "read_issue", number=i["number"], repo=i["repo"])
        talk = "".join(f"\n\n---\n\n**{c['author']}**\n\n{c['body']}" for c in p["thread"])
        return Shown(f"### {p['title']}\n\n{p['state']} · {p['author']} · {', '.join(p['labels'])}\n\n{p['body']}{talk}")

    def acts(self):
        at = {"number": field_("number"), "repo": field_("repo")}
        item = lambda r: not r.into

        async def comment(ui, rows):
            if body := await ui.ask(f"comment on #{rows[0].data['number']}", hint="ctrl+g writes it in your editor"):
                await ui.run_tool("github", "add_comment", [{"number": rows[0].data["number"], "repo": rows[0].data["repo"], "body": body}], "Commented")

        async def new(ui, rows):
            repo = ui.side.path[-1] if ui.side.path else (rows[0].into or rows[0].data["repo"]) if rows else await ui.ask("repository", hint="owner/name")
            title = repo and await ui.ask(f"new issue in {repo}")
            body = title and await ui.ask("details", empty_ok=True, hint="ctrl+g writes it in your editor; enter for none")
            if title and body is not None:
                await ui.run_tool("github", "create_issue", [{"title": title, "body": body, "repo": repo}], "Created")

        return [Act("c", "comment", comment, when=item), Act("x", "close", tool("github", "close_issue", "Closed", **at), confirm=True, when=item),
                Act("m", "merge", tool("github", "merge_pr", "Merged", **at), confirm=True, when=lambda r: item(r) and r.data["kind"] == "pull request"),
                Act("n", "new issue", new, free=True)]

    def locate(self, p):
        return None, [p["repo"]] if p.get("repo") else [], f"{p['repo']}#{p['number']}" if p.get("repo") and p.get("number") else None


def transcript(messages: list[dict]) -> str:
    out, day, who = [], "", ""
    for m in messages:
        d = m["when"][:10]
        if d != day:
            day, who = d, ""
            out.append(f"#### {d}")
        head = "" if m["from"] == who else f"**{m['from']}** {m['when'][-5:]}  \n"
        who = m["from"]
        body = (m.get("text") or f"[{m.get('media') or 'no text'}]").replace("\n", "  \n")
        out.append(head + body + (f" *({m['replies']} replies)*" if m.get("replies") else ""))
    return "\n\n".join(out) or "No messages."


class Slack(Lens):
    app, name, glyph, searches, empty = "slack", "Slack", "#", True, "You are not in any channel."

    async def rows(self, api, section, path, query=""):
        if query:
            return [Row(m["ts"], m["text"], m["channel"], m["from"], link=m["url"], ref=f'the Slack message "{m["text"][:80]}" in {m["channel"]}',
                        data={**m, "id": m["channel_id"], "name": m["channel"]}) for m in await api.call("slack", "search_messages", query=query)]
        return [Row(c["id"], c["name"], glyph="#" if c["kind"] == "channel" else "@", ref=f"the Slack conversation {c['name']}", data=c)
                for c in await api.call("slack", "list_channels")]

    async def show(self, api, row):
        return Shown(f"### {row.data['name']}\n\n" + transcript((await api.call("slack", "read_channel", channel=row.data["id"]))["messages"]))

    def acts(self):
        async def write(ui, rows):
            if text := await ui.ask(f"to {rows[0].data['name']}"):
                await ui.run_tool("slack", "send_message", [{"channel": rows[0].data["id"], "text": text}], "Sent")
        return [Act("c", "write", write)]

    def locate(self, p):
        return None, [], p.get("channel")


class Telegram(Lens):
    app, name, glyph, searches, empty = "telegram", "Telegram", "➤", True, "No chats."

    async def rows(self, api, section, path, query=""):
        if query:
            return [Row(f"{m['chat']}{m['ts']}", m["text"] or m["media"], m["chat"], m["from"], ref=f'the Telegram message "{m["text"][:80]}" in {m["chat"]}',
                        data={**m, "name": m["chat"], "id": m["chat"], "can_send": False}) for m in await api.call("telegram", "search_messages", query=query)]
        return [Row(c["id"], c["name"], str(c["unread"]) if c["unread"] else "", ((c.get("last") or {}).get("text") or ""), glyph="●" if c["unread"] else "",
                    tone="strong" if c["unread"] else "", ref=f"the Telegram chat {c['name']}", data=c) for c in await api.call("telegram", "list_chats")]

    async def show(self, api, row):
        return Shown(f"### {row.data['name']}\n\n" + transcript((await api.call("telegram", "read_chat", chat=row.data["id"]))["messages"]))

    def acts(self):
        async def write(ui, rows):
            if text := await ui.ask(f"to {rows[0].data['name']}"):
                await ui.run_tool("telegram", "send_message", [{"chat": rows[0].data["id"], "text": text}], "Sent")
        return [Act("c", "write", write, when=lambda r: r.data.get("can_send"))]

    def locate(self, p):
        return None, [], p.get("chat")


class Automations(Lens):
    app, name, glyph, sections = "automations", "Automations", "∞", ("agents", "rules", "scripts")
    empty = "None yet. Ask for one: every weekday at 9, summarise my unread mail."
    watch = ("agents", "automations", "jobs", "timers")
    kinds = {"agents": ("agents", "details", "agent"), "rules": ("automations", "details", "automation"), "scripts": ("scheduler", "list_jobs", "job")}

    async def rows(self, api, section, path, query=""):
        app, listing, arg = self.kinds[section or "agents"]
        out = []
        for a in await api.call(app, listing):
            on = not a["paused"] if section == "scripts" else a["enabled"]
            state = "waiting" if a.get("waiting") else "running" if a.get("running") else "" if on else "off"
            about = a.get("when") if section != "rules" else a.get("summary")
            out.append(Row(a["id"], a["name"], state, about or "", glyph="●" if on else "○", tone="alert" if a.get("waiting") else "" if on else "muted",
                           ref=f'the {arg} "{a["name"]}"', data={**a, "on": on, "kind": arg, "app": app}))
        return out

    async def show(self, api, row):
        a, kind = row.data, row.data["kind"]
        if kind == "agent":
            got = (await api.call("agents", "agent_activity", agent=a["id"]))["entries"]
            log = "\n".join(f"- {ago(e['at'])} **{e['kind']}** {clean(e['text'])[:300]}" for e in got[:40])
            return Shown(f"### {a['name']}\n\n{a['when']}\n\n{a.get('task', '')}\n\n{log or 'It has not run yet.'}")
        if kind == "job":
            got = await api.call("scheduler", "job_runs", job=a["id"])
            runs = got["runs"]
            log = "\n\n".join(f"**{ago(r['started'])}** {r['status']}\n```\n{(r.get('output') or '').strip()[-1500:]}\n```" for r in runs[:8])
            return Shown(f"### {a['name']}\n\n{a['when']}" + (f" · next {a['next']}" if a.get("next") else "") + f"\n\n`{a['does']}`\n\n{log or 'It has not run yet.'}")
        got = await api.call("automations", "automation_runs", automation=a["id"])
        log = "\n".join(f"- {ago(r['started'])} **{r['status']}** {clean(r.get('output') or r.get('error') or '')[:300]}" for r in got)
        return Shown(f"### {a['name']}\n\n{a['summary']}\n\n{a.get('ask', '')}\n\n{log or 'It has not run yet.'}")

    def acts(self):
        run = {"agent": ("message_agent", {"message": ""}), "automation": ("run_automation", {}), "job": ("run_job_now", {})}

        async def go(ui, rows):
            for r in rows:
                name, more = run[r.data["kind"]]
                await ui.run_tool(r.data["app"], name, [{r.data["kind"]: r.key, **more}], "Started")

        async def toggle(ui, rows):
            for r in rows:
                k, on = r.data["kind"], r.data["on"]
                name, more = ("pause_job", {"resume": not on}) if k == "job" else (f"enable_{k}", {"enabled": not on})
                await ui.run_tool(r.data["app"], name, [{k: r.key, **more}], "Off" if on else "On")

        async def delete(ui, rows):
            for r in rows:
                await ui.run_tool(r.data["app"], f"delete_{r.data['kind']}", [{r.data["kind"]: r.key}], "Deleted")

        async def tell(ui, rows):
            waiting = rows[0].data.get("waiting")
            if text := await ui.ask(f"{'answer' if waiting else 'tell'} {rows[0].title}"):
                name, arg = ("answer_agent", "text") if waiting else ("message_agent", "message")
                await ui.run_tool("agents", name, [{"agent": rows[0].key, arg: text}], "Told it")

        return [Act("x", "run now", go), Act("t", "on or off", toggle), Act("c", "tell it", tell, when=lambda r: r.data["kind"] == "agent"),
                Act("d", "delete", delete, confirm=True)]

    def locate(self, p):
        for section, (_, _, arg) in self.kinds.items():
            if p.get(arg):
                return section, [], p[arg]
        return None, [], None


class Suggestions(Lens):
    app, name, glyph, sections, empty = "suggestions", "Suggestions", "✦", ("open", "all"), "Nothing needs you right now."
    watch = ("suggestions",)

    async def rows(self, api, section, path, query=""):
        return [Row(s["id"], s["title"], s.get("app") or "", s["detail"], tone="alert" if s["urgency"] == "urgent" else "",
                    ref=f'the suggestion "{s["title"]}"', data=s) for s in await api.call("suggestions", "all_suggestions", everything=section == "all")]

    async def show(self, api, row):
        s = row.data
        return Shown("\n\n".join(x for x in (f"### {s['title']}", s["detail"], f"**Atomic can** {s['ask']}" if s.get("ask") else "") if x))

    def acts(self):
        async def do(ui, rows):
            for r in rows:
                got = await ui.api.call("suggestions", "act", id=r.key)
            await ui.open_chat(got["conversation"])

        return [Act("x", "do it", do, when=lambda r: bool(r.data.get("ask"))),
                Act("s", "later", tool("suggestions", "set_status", "Later", id=key, status="snoozed", minutes=240)),
                Act("d", "not useful", tool("suggestions", "set_status", "Dismissed", id=key, status="dismissed"))]


class Requests(Lens):
    app, name, glyph, empty = "postman", "Postman", "⇄", "No saved requests. Press n to make one."

    async def rows(self, api, section, path, query=""):
        return [Row(r["id"], r["name"], r["method"], r["url"], ref=f"the API request {r['method']} {r['url']}", data=r) for r in await api.call("postman", "details")]

    async def show(self, api, row):
        r = row.data
        heads = "\n".join(f"- `{k}`" for k in r["headers"])
        return Shown(f"### {r['name']}\n\n`{r['method']} {r['url']}`\n\n{heads}" + (f"\n\n```json\n{r['body']}\n```" if r.get("body") else ""))

    def acts(self):
        async def send(ui, rows):
            r = rows[0].data
            ui.side.show_text("Sending…")
            got = await ui.api.call("postman", "send_request", url=r["url"], method=r["method"], headers=r["headers"], body=r["body"])
            ui.side.show_text(f"### {got['status']} {got['reason']}\n\n{got['ms']} ms · {got['size']} bytes · {got['type']}\n\n````json\n{got['body'][:20000]}\n````")

        async def new(ui, rows):
            url = await ui.ask("url")
            method = url and await ui.ask("method", ["GET", "POST", "PUT", "PATCH", "DELETE"], free=False)
            body = method and (await ui.ask("body", empty_ok=True, hint="ctrl+g for your editor") if method.key not in ("GET", "DELETE") else "")
            name = method and body is not None and await ui.ask("name")
            if name:
                await ui.run_tool("postman", "save_request", [{"name": name, "url": url, "method": method.key, "headers": {}, "body": body}], "Saved")

        return [Act("x", "send", send), Act("n", "new", new, free=True), Act("d", "delete", tool("postman", "delete_request", "Deleted", id=key), confirm=True)]


class Chats(Lens):
    app, name, glyph, empty = "chats", "Chats", "❯", "No chats yet."
    watch = ("conversations", "run_started", "run_done")
    opens = "x"

    async def rows(self, api, section, path, query=""):
        out, last = [], ""
        running = (await api.get("/api/state"))["running"]
        for c in await api.get("/api/conversations"):
            age = time.time() - c["updated"]
            group = "Today" if age < 86400 else "This week" if age < 7 * 86400 else "Earlier"
            if group != last:
                out.append(Row(f"h:{group}", group, head=True))
                last = group
            state = running.get(c["id"])
            out.append(Row(c["id"], c["title"] or "New chat", ago(c["updated"]), glyph="◆" if state and state["waiting"] else "◌" if state else "",
                           ref=f'the chat "{c["title"]}"', data=c))
        return out

    async def show(self, api, row):
        c = await api.get(f"/api/conversations/{row.key}")
        said = [m for m in c["messages"] if m["role"] in ("user", "assistant") and m["content"]]
        return Shown("\n\n".join(f"**❯ {m['content']}**" if m["role"] == "user" else m["content"] for m in said[-12:]) or "Empty.")

    def acts(self):
        async def open_(ui, rows):
            await ui.open_chat(rows[0].key)

        async def rename(ui, rows):
            if title := await ui.ask("rename", value=rows[0].title):
                await ui.api.request("PATCH", f"/api/conversations/{rows[0].key}", {"title": title})

        async def delete(ui, rows):
            for r in rows:
                await ui.api.request("DELETE", f"/api/conversations/{r.key}")
                await ui.chat_gone(r.key)

        return [Act("x", "continue", open_), Act("e", "rename", rename), Act("d", "delete", delete, confirm=True)]


class MemoryLens(Lens):
    app, name, glyph, empty = "memory", "Memory", "◇", "Nothing remembered yet. Press n, or tell the assistant to remember something."
    watch = ("run_done",)

    async def rows(self, api, section, path, query=""):
        return [Row(str(m["id"]), m["text"], m["source"], ref=f'the remembered fact "{m["text"]}"', data=m) for m in await api.get("/api/memory")]

    def acts(self):
        async def new(ui, rows):
            if text := await ui.ask("remember"):
                await ui.api.post("/api/memory", {"text": text})

        async def edit(ui, rows):
            if text := await ui.ask("remember", value=rows[0].title):
                await ui.api.request("PUT", f"/api/memory/{rows[0].key}", {"text": text})

        async def delete(ui, rows):
            for r in rows:
                await ui.api.request("DELETE", f"/api/memory/{r.key}")

        return [Act("e", "edit", edit), Act("n", "new", new, free=True), Act("d", "forget", delete, confirm=True)]


class Plain(Lens):
    """Any other app: what its own list tool renders."""
    glyph = "▫"

    def __init__(self, app: str, name: str, listing: str):
        super().__init__(app, name)
        self.listing = listing

    async def rows(self, api, section, path, query=""):
        got = await api.view(self.app, self.listing)
        items = (got["view"] or {}).get("items")
        if items is None:
            return [Row("all", self.name, data={"text": got["text"] or self.empty})]
        return [Row(str(i), it["title"], it["meta"], it["detail"], tone="muted" if it.get("muted") else "", link=it.get("link", ""),
                    ref=f'"{it["title"]}" in {self.name}', data={"actions": it["actions"]}) for i, it in enumerate(items)]

    async def show(self, api, row):
        return Shown(row.data.get("text") or "\n\n".join(x for x in (f"### {row.title}", row.meta, row.sub) if x))

    def acts_for(self, row: Row | None) -> list[Act]:
        """The buttons the app gave this row, with a letter each."""
        out, used = [], set("jkhlgGqiuyora")
        for a in (row.data.get("actions") if row else None) or []:
            letter = next((c for c in a["label"].lower() if c.isalpha() and c not in used), None)
            if letter:
                used.add(letter)

                async def run(ui, rows, a=a):
                    await ui.run_tool(self.app, a["tool"].removeprefix(f"{self.app}_"), [a["args"]], a["label"])
                out.append(Act(letter, a["label"].lower(), run, confirm=bool(a.get("confirm"))))
        return out


LENSES = (Suggestions, Todos, Calendar, Mail, Notes, Files, Presentations, Code, GitHub, Slack, Telegram, Contacts, Automations, Requests)
ELSEWHERE = {"agents", "scheduler", "today", "terminal", "tools"}    # in Automations, or `!`; today is only in the web interface


def lenses_for(apps: list[dict], views: dict[str, str] | None = None) -> list[Lens]:
    """One lens for each app that is installed. `views` names a list tool for each app without a lens."""
    have = {a["id"]: a for a in apps}
    out: list[Lens] = [Chats()] + [c() for c in LENSES if c.app in have]
    known = {x.app for x in out} | ELSEWHERE
    out += [Plain(i, a["name"], views[i]) for i, a in have.items() if i not in known and i in (views or {})]
    return [*out, MemoryLens()]
