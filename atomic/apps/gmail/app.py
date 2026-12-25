"""Gmail: search, read, draft, send (plain, HTML, attachments), forward, send drafts, save attachments, archive, label and trash mail.

Built only on the public core API (the completeness test): every request goes through core tools.
"""
from __future__ import annotations

import asyncio
import base64
from email.utils import parsedate_to_datetime
import re
from pathlib import Path

from atomic.core.api import Action, App, Denied, extract_text, Item, Tool, ToolError, View

HEADERS = ["From", "To", "Cc", "Subject", "Date", "Message-ID"]


def _hdr(msg: dict, name: str) -> str:
    for h in (msg.get("payload") or {}).get("headers") or []:
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def _decode_b64url(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _decode(data: str) -> str:
    return _decode_b64url(data).decode("utf-8", errors="replace")


def _bodies(payload: dict) -> tuple[str, str]:
    """Return (plain_text, raw_html) from a message payload."""
    plain, html = [], []

    def walk(p):
        mt = p.get("mimeType", "")
        disp = "".join(h.get("value", "") for h in p.get("headers") or [] if h.get("name", "").lower() == "content-disposition").lower()
        data = (p.get("body") or {}).get("data")
        if data and "attachment" not in disp:
            if mt == "text/plain":
                plain.append(_decode(data))
            elif mt == "text/html":
                html.append(_decode(data))
        for c in p.get("parts") or []:
            walk(c)

    walk(payload)
    raw_html = "\n".join(html)
    if plain:
        return "\n".join(plain), raw_html
    if raw_html:
        return extract_text(raw_html, short_lines=True)[1], raw_html
    return "", ""


def _attachments_raw(payload: dict) -> list[dict]:
    out = []

    def walk(p):
        body = p.get("body") or {}
        fn = p.get("filename") or ""
        att_id = body.get("attachmentId")
        if fn or att_id:
            out.append({
                "id": att_id or f"inline-{len(out) + 1}",
                "filename": fn or "attachment",
                "mime_type": p.get("mimeType") or "application/octet-stream",
                "size": body.get("size") or 0,
                "_inline": body.get("data"),
            })
        for c in p.get("parts") or []:
            walk(c)

    walk(payload)
    return out


def _public_attachments(payload: dict) -> list[dict]:
    return [{k: v for k, v in a.items() if k != "_inline"} for a in _attachments_raw(payload)]


def _msg_ts(m: dict) -> int:
    raw = m.get("internalDate")
    if raw is not None:
        try:
            return int(raw)
        except (TypeError, ValueError):
            pass
    hdr = _hdr(m, "Date")
    if hdr:
        try:
            return int(parsedate_to_datetime(hdr).timestamp() * 1000)
        except Exception:
            pass
    return 0


def _summary(m: dict, account: str | None = None) -> dict:
    out = {"id": m["id"], "thread_id": m.get("threadId"), "from": _hdr(m, "From"), "to": _hdr(m, "To"),
           "subject": _hdr(m, "Subject") or "(no subject)",
           "date": _hdr(m, "Date"), "ts": _msg_ts(m), "snippet": m.get("snippet", ""),
           "unread": "UNREAD" in (m.get("labelIds") or []), "labels": m.get("labelIds") or []}
    if account:
        out["account"] = account
    return out


async def _list(h, query: str, account: str | None, limit: int = 10, page: str | None = None) -> dict:
    params = {"q": query, "maxResults": max(1, min(limit, 25))}
    if any(tok in query.lower() for tok in ("in:spam", "in:trash", "in:anywhere")):
        params["includeSpamTrash"] = "true"
    if page:
        params["pageToken"] = page
    r = await h.call("google.gmail.read", path="messages", params=params, account=account)
    refs = r.get("messages") or []
    if not refs:
        return {"messages": [], "next_page": r.get("nextPageToken")}
    sem = asyncio.Semaphore(8)
    meta_params = {"format": "metadata", "metadataHeaders": ["From", "To", "Subject", "Date"],
                   "fields": "id,threadId,internalDate,snippet,labelIds,payload/headers"}

    async def fetch_one(ref: dict) -> dict:
        async with sem:
            m = await h.call("google.gmail.read", path=f"messages/{ref['id']}", params=meta_params, account=account)
            return _summary(m, account)

    out = list(await asyncio.gather(*(fetch_one(ref) for ref in refs)))
    return {"messages": out, "next_page": r.get("nextPageToken")}


_WHEN_QUERY = {
    "today": "newer_than:1d",
    "yesterday": "newer_than:2d",
    "week": "newer_than:7d",
    "this week": "newer_than:7d",
    "recent": "newer_than:3d",
    "month": "newer_than:30d",
}


def _gmail_query(query: str = "", when: str = "", unread: bool = False, sender: str = "") -> str:
    parts = []
    q = (query or "").strip()
    if q:
        parts.append(q)
    w = (when or "").strip().lower()
    if w:
        op = _WHEN_QUERY.get(w) or (f"newer_than:{w}" if re.fullmatch(r"\d+[dmy]", w) else "")
        if op and op not in q.lower():
            parts.append(op)
    if unread and "is:unread" not in q.lower():
        parts.append("is:unread")
    s = (sender or "").strip()
    if s:
        from_tok = s if s.lower().startswith("from:") else f"from:{s}"
        if from_tok.lower() not in q.lower():
            parts.append(from_tok)
    joined = " ".join(parts).strip()
    if not joined:
        return "in:inbox"
    if not any(tok in joined.lower() for tok in ("in:", "label:", "from:", "is:starred")):
        return f"in:inbox {joined}"
    return joined


async def search_mail(h, query: str = "", when: str = "", unread: bool = False, sender: str = "",
                      account: str | None = None, limit: int = 10) -> list[dict]:
    """Search inbox mail using structured filters and/or raw Gmail query syntax."""
    return (await _list(h, _gmail_query(query, when, unread, sender), account, limit))["messages"]


def render_search(result: list[dict], args: dict) -> View | None:
    if not result:
        return None
    who = [re.sub(r" <.*>", "", m["from"]) for m in result]
    text = "\n".join(f"- {'**' if m['unread'] else ''}{m['subject']}{'**' if m['unread'] else ''} from {w} ({m['date'][:16]}) [id {m['id']}]"
                     for m, w in zip(result, who))
    return View("Mail", [Item(m["subject"], detail=m["date"][:16], meta=w, actions=[Action("Open", "open_mail", id=m["id"], account=args.get("account"))])
                         for m, w in zip(result, who)], text=text)


async def open_mail(h, id: str = "", query: str = "", sender: str = "", account: str | None = None) -> dict:
    """Show one email's thread in the panel: by message id, else the newest that matches."""
    found = None
    if re.fullmatch(r"(?=.*\d)[\w-]+", id):
        try:
            found = _summary(await h.call("google.gmail.read", path=f"messages/{id}", params={"format": "metadata"}, account=account))
        except ToolError:
            pass
    if not found:
        words = (query or id).strip()
        who = f"({sender.strip()})" if " " in sender.strip() else sender.strip()
        search = _gmail_query(words, sender=who)
        hits = (await _list(h, search, account, 1))["messages"]
        if not hits and search.startswith("in:inbox "):   # it may be archived or sent
            hits = (await _list(h, search.removeprefix("in:inbox "), account, 1))["messages"]
        if not hits:
            raise ToolError(f"No email matches {' '.join(filter(None, (words, sender)))!r}.")
        found = hits[0]
    # The panel may be showing another account, so say whose thread this is.
    account = account or (await h.call("google.gmail.read", path="profile")).get("emailAddress", "")
    await h.call("ui.open", panel="gmail", params={"thread": found["thread_id"], "account": account})
    return {"opened": found["subject"], "from": found["from"], "id": found["id"]}


def render_opened_mail(result: dict, args: dict) -> str:
    return f"Opened “{result['opened']}” from {re.sub(r' <.*>', '', result['from'])}."


async def read_mail(h, id: str, account: str | None = None) -> dict:
    m = await h.call("google.gmail.read", path=f"messages/{id}", params={"format": "full"}, account=account)
    payload = m.get("payload") or {}
    body, html = _bodies(payload)
    if len(body) > 12000:
        body = body[:12000] + "\n[… the rest of this message is cut]"
    out = {**_summary(m), "to": _hdr(m, "To"), "cc": _hdr(m, "Cc"), "body": body}
    atts = _public_attachments(payload)
    if atts:
        out["attachments"] = atts
    if html:
        out["has_html"] = True
    return out


async def _original(h, id: str, account: str | None) -> dict:
    m = await h.call("google.gmail.read", path=f"messages/{id}", params={"format": "metadata", "metadataHeaders": HEADERS}, account=account)
    subj = _hdr(m, "Subject")
    return {"to": _hdr(m, "From"), "subject": subj if subj.lower().startswith("re:") else f"Re: {subj}",
            "thread_id": m.get("threadId"), "in_reply_to": _hdr(m, "Message-ID")}


_SPLIT = re.compile(r"[,;](?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)")   # commas outside "quoted, names"


def _parts(value: str | None) -> list[str]:
    return [p.strip() for p in _SPLIT.split(value or "") if p.strip()]


async def _addresses(h, value: str, purpose: str) -> str:
    """Names become addresses from Contacts; a partial match ("sam" for Samual) asks the owner first."""
    parts = _parts(value)
    return ", ".join(await h.call("contacts.resolve", names=parts, purpose=purpose)) if parts else ""


async def _remember(h, *values: str | None) -> list[str]:
    """Save who the owner just wrote to, if they are not a contact yet."""
    addrs = [p for v in values for p in _parts(v)]
    if not addrs:
        return []
    try:
        return (await h.call("contacts.remember", addresses=addrs))["added"]
    except (ToolError, Denied):
        return []   # a contact that could not be saved must not undo a sent mail


def _with_new(out: dict, added: list[str]) -> dict:
    return {**out, "new_contacts": added} if added else out


async def _read_file_attachments(h, paths: list[str] | None) -> list[dict]:
    out = []
    for p in paths or []:
        r = await h.call("fs.read", path=p, encoding="base64")
        out.append({"filename": Path(r["path"]).name, "mime_type": r["mime_type"], "data_b64": r["base64"]})
    return out


async def draft_reply(h, id: str, body: str = "", html: str = "", attachments: list[str] | None = None,
                      account: str | None = None) -> dict:
    if not body and not html:
        raise ToolError("Say what to write in the draft reply.")
    o = await _original(h, id, account)
    atts = await _read_file_attachments(h, attachments)
    d = await h.call("google.gmail.draft", to=o["to"], subject=o["subject"], body=body, html=html,
                     attachments=atts or None, thread_id=o["thread_id"], in_reply_to=o["in_reply_to"], account=account)
    return _with_new({"drafted": True, "to": o["to"], "subject": o["subject"], "draft_id": d["draft_id"]}, await _remember(h, o["to"]))


async def draft_mail(h, to: str = "", subject: str = "", body: str = "", cc: str = "", html: str = "",
                     attachments: list[str] | None = None, account: str | None = None) -> dict:
    if not to or (not body and not html):
        raise ToolError("Say who the draft is for and what to write.")
    to, cc = await _addresses(h, to, f"draft: {subject}"), await _addresses(h, cc, f"draft: {subject}")
    atts = await _read_file_attachments(h, attachments)
    d = await h.call("google.gmail.draft", to=to, subject=subject, body=body, cc=cc, html=html,
                     attachments=atts or None, account=account)
    return _with_new({"drafted": True, "to": to, "subject": subject, "draft_id": d["draft_id"]}, await _remember(h, to, cc))


async def send_mail(h, to: str = "", subject: str = "", body: str = "", reply_to: str | None = None, cc: str = "",
                    html: str = "", attachments: list[str] | None = None, account: str | None = None) -> dict:
    """Send a new message, or a reply when reply_to is a message id."""
    thread = in_reply_to = None
    if reply_to:
        o = await _original(h, reply_to, account)
        to, subject = to or o["to"], subject or o["subject"]
        thread, in_reply_to = o["thread_id"], o["in_reply_to"]
    if not to or (not body and not html):
        raise ToolError("Say who to send it to and what to say.")
    to, cc = await _addresses(h, to, f"mail: {subject}"), await _addresses(h, cc, f"mail: {subject}")
    atts = await _read_file_attachments(h, attachments)
    r = await h.call("google.gmail.send", to=to, subject=subject, body=body, cc=cc, html=html,
                     attachments=atts or None, thread_id=thread, in_reply_to=in_reply_to, account=account)
    return _with_new({"sent": True, "to": to, "subject": subject, "id": r.get("id")}, await _remember(h, to, cc))


async def forward_mail(h, id: str, to: str, note: str = "", account: str | None = None) -> dict:
    m = await h.call("google.gmail.read", path=f"messages/{id}", params={"format": "full"}, account=account)
    payload = m.get("payload") or {}
    body, _ = _bodies(payload)
    subj = _hdr(m, "Subject")
    head = (f"---------- Forwarded message ---------\nFrom: {_hdr(m, 'From')}\nDate: {_hdr(m, 'Date')}\n"
            f"Subject: {subj}\nTo: {_hdr(m, 'To')}\n")
    text = (note.strip() + "\n\n" if note.strip() else "") + head + "\n" + body
    atts = []
    for a in _attachments_raw(payload):
        att, b64 = await _fetch_attachment(h, id, a["id"], account)
        atts.append({"filename": att["filename"], "mime_type": att["mime_type"], "data_b64": b64})
    subject = subj if subj.lower().startswith(("fwd:", "fw:")) else f"Fwd: {subj}"
    to = await _addresses(h, to, f"forward: {subj}")
    r = await h.call("google.gmail.send", to=to, subject=subject, body=text, attachments=atts or None, account=account)
    return _with_new({"forwarded": True, "to": to, "subject": subject, "attachments": len(atts), "id": r.get("id")}, await _remember(h, to))


async def _list_drafts(h, account: str | None) -> list[dict]:
    return (await h.call("google.gmail.read", path="drafts", params={"maxResults": 500}, account=account)).get("drafts") or []


async def _find_draft(h, draft: str, account: str | None) -> dict:
    """A draft by its id or its message's id, or by words from its subject or recipient; the newest first."""
    listed = await _list_drafts(h, account)
    exact = [d for d in listed if draft in (d["id"], (d.get("message") or {}).get("id"))]
    out = []
    for d in exact or listed[:20]:
        full = await h.call("google.gmail.read", path=f"drafts/{d['id']}", params={"format": "metadata"}, account=account)
        msg = full.get("message") or {}
        out.append({"id": d["id"], "to": _hdr(msg, "To"), "subject": _hdr(msg, "Subject")})
    q = draft.strip().lower()
    hit = out[0] if exact else next((d for d in out if q and (q in d["subject"].lower() or q in d["to"].lower())), None)
    if not hit:
        names = "; ".join(f"{d['subject']} (to {d['to']})" for d in out[:8]) or "none"
        raise ToolError(f"No draft matches {draft!r}. Drafts: {names}.")
    return hit


async def send_draft(h, draft: str, account: str | None = None) -> dict:
    d = await _find_draft(h, draft, account)
    if not d["to"]:
        raise ToolError(f"The draft “{d['subject']}” has no recipient yet. Open it in Mail and add one.")
    r = await h.call("google.gmail.send_draft", draft_id=d["id"], to=d["to"], account=account)
    return _with_new({"sent": True, "to": d["to"], "subject": d["subject"], "id": r.get("id")}, await _remember(h, d["to"]))


async def trash_mail(h, id: str, account: str | None = None) -> dict:
    await h.call("google.gmail.modify", path=f"messages/{id}/trash", account=account, what="Move a message to the trash")
    return {"trashed": id}


async def _fetch_attachment(h, message_id: str, selector: str, account: str | None) -> tuple[dict, str]:
    m = await h.call("google.gmail.read", path=f"messages/{message_id}", params={"format": "full"}, account=account)
    atts = _attachments_raw(m.get("payload") or {})
    if not atts:
        raise ToolError("This message has no attachments.")
    q = selector.lower().strip()
    att = next((a for a in atts if a["id"] == selector or a["filename"].lower() == q), None) \
        or next((a for a in atts if q and q in a["filename"].lower()), None)
    if not att:
        raise ToolError(f"No attachment matches {selector!r}. Attachments: {', '.join(a['filename'] for a in atts)}.")
    raw_b64url = att.get("_inline")
    if not raw_b64url:
        res = await h.call("google.gmail.read", path=f"messages/{message_id}/attachments/{att['id']}", account=account)
        raw_b64url = res.get("data", "")
    b64_std = base64.b64encode(_decode_b64url(raw_b64url)).decode("ascii")
    return att, b64_std


async def save_attachment(h, message_id: str, attachment: str, folder: str = "", account: str | None = None) -> dict:
    att, b64_std = await _fetch_attachment(h, message_id, attachment, account)
    safe_name = Path(att["filename"]).name or "attachment"
    dest = str(Path(folder) / safe_name) if folder else safe_name
    r = await h.call("fs.write", path=dest, encoding="base64", base64_data=b64_std)
    return {"saved": r["path"], "filename": safe_name, "size": r["size"]}


async def archive_mail(h, id: str, account: str | None = None) -> dict:
    await h.call("google.gmail.modify", path=f"messages/{id}/modify", body={"removeLabelIds": ["INBOX"]}, account=account,
                 what="Archive a message")
    return {"archived": id}


async def label_mail(h, id: str, label: str, remove: bool = False, account: str | None = None) -> dict:
    labels = (await h.call("google.gmail.read", path="labels", account=account)).get("labels") or []
    match = next((lb for lb in labels if lb["name"].lower() == label.lower() or lb["id"].lower() == label.lower()), None)
    if not match:
        raise ToolError(f"There is no label {label!r}. Labels: {', '.join(lb['name'] for lb in labels if lb.get('type') == 'user')[:300]}.")
    key = "removeLabelIds" if remove else "addLabelIds"
    await h.call("google.gmail.modify", path=f"messages/{id}/modify", body={key: [match["id"]]}, account=account,
                 what=f"{'Remove' if remove else 'Add'} the label {match['name']}")
    return {"message": id, ("removed" if remove else "added"): match["name"]}


# panel only

async def inbox(h, query: str = "in:inbox", account: str | None = None, page: str | dict | None = None,
                accounts: list[str] | None = None) -> dict:
    target = list(dict.fromkeys(a for a in (accounts or []) if a))
    if not target:
        return await _list(h, query, account, 20, page if isinstance(page, str) else None)
    page_map = page if isinstance(page, dict) else None
    todo = [acc for acc in target if page_map is None or page_map.get(acc)]
    if not todo:
        return {"messages": [], "next_page": None}
    per_limit = 20 if len(todo) == 1 else max(10, min(20, 30 // len(todo)))

    async def fetch_acc(acc: str):
        tok = page_map.get(acc) if page_map is not None else (page if isinstance(page, str) else None)
        return await _list(h, query, acc, per_limit, tok)

    results = await asyncio.gather(*(fetch_acc(acc) for acc in todo), return_exceptions=True)
    messages: list[dict] = []
    next_map: dict[str, str] = {}
    errors: list[dict] = []
    for acc, r in zip(todo, results):
        if isinstance(r, Exception):
            errors.append({"account": acc, "error": str(r)})
            continue
        for m in r.get("messages") or []:
            m.setdefault("account", acc)
            messages.append(m)
        if r.get("next_page"):
            next_map[acc] = r["next_page"]
    if errors and not messages and not next_map:
        first = errors[0]["error"]
        raise ToolError(first)
    messages.sort(key=lambda m: m.get("ts", 0), reverse=True)
    out: dict = {"messages": messages, "next_page": next_map or None}
    if errors:
        out["errors"] = errors
    return out


async def thread(h, id: str, account: str | None = None) -> dict:
    t = await h.call("google.gmail.read", path=f"threads/{id}", params={"format": "full"}, account=account)
    msgs = []
    for m in t.get("messages") or []:
        payload = m.get("payload") or {}
        plain, html = _bodies(payload)
        if "DRAFT" not in (m.get("labelIds") or []):   # a draft can be edited, so it must be whole
            plain, html = plain[:50000], html[:200000]
        msgs.append({**_summary(m), "to": _hdr(m, "To"), "cc": _hdr(m, "Cc"), "body": plain, "body_html": html,
                     "attachments": _public_attachments(payload)})
    return {"id": id, "messages": msgs}


async def get_attachment(h, message_id: str, attachment_id: str, account: str | None = None) -> dict:
    att, b64_std = await _fetch_attachment(h, message_id, attachment_id, account)
    return {"filename": Path(att["filename"]).name or "attachment", "mime_type": att["mime_type"], "base64": b64_std}


async def send_panel_mail(h, to: str = "", subject: str = "", body: str = "", reply_to: str | None = None, cc: str = "",
                          html: str = "", attachments: list[dict] | None = None, account: str | None = None) -> dict:
    thread_id = in_reply_to = None
    if reply_to:
        o = await _original(h, reply_to, account)
        to, subject = to or o["to"], subject or o["subject"]
        thread_id, in_reply_to = o["thread_id"], o["in_reply_to"]
    if not to or (not body and not html):
        raise ToolError("Say who to send it to and what to say.")
    r = await h.call("google.gmail.send", to=to, subject=subject, body=body, cc=cc, html=html,
                     attachments=attachments or None, thread_id=thread_id, in_reply_to=in_reply_to, account=account)
    return _with_new({"sent": True, "to": to, "subject": subject, "id": r.get("id")}, await _remember(h, to, cc))


async def _draft_of(h, id: str, account: str | None) -> dict:
    """The saved draft whose message has this id. The id changes with every edit, so an old one means it changed elsewhere."""
    hit = next((d for d in await _list_drafts(h, account) if (d.get("message") or {}).get("id") == id), None)
    if not hit:
        raise ToolError("This draft was changed, sent or deleted somewhere else. Copy any text you need and open the draft again.")
    return hit


async def save_draft(h, id: str = "", reply_to: str | None = None, to: str = "", cc: str = "", subject: str = "", body: str | None = None, html: str | None = None,
                     remove: list[dict] | None = None, attachments: list[dict] | None = None, account: str | None = None) -> dict:
    """Save an edited draft, or a new one when there is no id: possibly a reply, and possibly unfinished."""
    hit = await _draft_of(h, id, account) if id else None
    to, cc = await _addresses(h, to, f"draft: {subject}"), await _addresses(h, cc, f"draft: {subject}")
    if hit:
        r = await h.call("google.gmail.update_draft", draft_id=hit["id"], to=to, cc=cc, subject=subject, body=body, html=html,
                         remove=remove or None, attachments=attachments or None, account=account)
    else:
        o = await _original(h, reply_to, account) if reply_to else {}
        r = await h.call("google.gmail.draft", to=to, cc=cc, subject=subject, body=body or "", html=html or "", attachments=attachments or None,
                         thread_id=o.get("thread_id"), in_reply_to=o.get("in_reply_to"), account=account)
    return {"saved": True, "id": r["id"], "thread_id": r["thread_id"], "to": to, "cc": cc}


async def delete_draft(h, id: str, subject: str = "", account: str | None = None) -> dict:
    d = await _draft_of(h, id, account)
    return await h.call("google.gmail.delete_draft", draft_id=d["id"], what=subject, account=account)


async def mark_read(h, id: str, account: str | None = None) -> dict:
    await h.call("google.gmail.modify", path=f"messages/{id}/modify", body={"removeLabelIds": ["UNREAD"]}, account=account, what="Mark as read")
    return {"read": id}


ACCOUNT = {"type": "string", "description": "which Google account; empty for the first"}
TO = {"type": "string", "description": "email addresses or contact names, separated by commas"}
PATHS = {"type": "array", "items": {"type": "string"}, "description": "file paths to attach"}

APP = App(
    id="gmail",
    name="Gmail",
    category="Communication",
    icon="mail",
    description="Your Gmail: search, read, reply, send, forward, send drafts, save attachments, archive, label and trash mail.",
    keywords=("mail", "email", "emails", "gmail", "inbox", "message", "messages", "unread", "reply", "send", "attachment", "attachments", "html", "forward", "draft", "drafts", "trash"),
    private=True,
    uses={"ui.open": {"panel": ["gmail"]}, "google.gmail.read": {}, "google.gmail.modify": {}, "google.gmail.draft": {}, "google.gmail.send": {},
          "google.gmail.update_draft": {}, "google.gmail.delete_draft": {}, "google.gmail.send_draft": {}, "contacts.resolve": {}, "contacts.remember": {}, "fs.read": {}, "fs.write": {}},
    tools=[
        Tool("search_mail", "Find or search mail (recent, today, unread, or words).", search_mail,
             {"when": {"type": "string", "description": "time range: today, yesterday, week, recent"},
              "unread": {"type": "boolean", "description": "true if only unread mail requested"},
              "sender": {"type": "string", "description": "sender email or name if specified"},
              "query": {"type": "string", "description": "only specific subject/topic words requested"},
              "account": ACCOUNT, "limit": {"type": "integer"}}, render=render_search),
        Tool("open_mail", "Open an email: show that one mail on screen. For 'open the mail from…'.", open_mail,
             {"id": {"type": "string", "description": "the message id, if known"},
              "query": {"type": "string", "description": "words from the subject or text"},
              "sender": {"type": "string", "description": "who it is from"}, "account": ACCOUNT}, render=render_opened_mail),
        Tool("read_mail", "Read one message and list its attachments by id.", read_mail, {"id": {"type": "string"}, "account": ACCOUNT}, ("id",)),
        Tool("draft_reply", "Save a draft reply to a message.", draft_reply,
             {"id": {"type": "string", "description": "the message id"}, "body": {"type": "string"},
              "html": {"type": "string", "description": "optional HTML body"}, "attachments": PATHS, "account": ACCOUNT},
             ("id",)),
        Tool("draft_mail", "Save a new email as a draft without sending it.", draft_mail,
             {"to": TO, "subject": {"type": "string"}, "body": {"type": "string"}, "cc": TO,
              "html": {"type": "string", "description": "optional HTML body"}, "attachments": PATHS, "account": ACCOUNT},
             ("to",)),
        Tool("send_mail", "Send an email (plain text or HTML, with optional file attachments), or a reply when reply_to is a message id.", send_mail,
             {"to": TO, "subject": {"type": "string"}, "body": {"type": "string"}, "reply_to": {"type": "string"},
              "cc": TO, "html": {"type": "string", "description": "optional HTML body"}, "attachments": PATHS, "account": ACCOUNT}),
        Tool("save_attachment", "Save an email attachment to your shared or project folder.", save_attachment,
             {"message_id": {"type": "string"}, "attachment": {"type": "string", "description": "filename or attachment id"},
              "folder": {"type": "string", "description": "destination folder, empty for default"}, "account": ACCOUNT},
             ("message_id", "attachment")),
        Tool("forward_mail", "Forward an email, with its attachments, to someone.", forward_mail,
             {"id": {"type": "string", "description": "the message id"}, "to": TO,
              "note": {"type": "string", "description": "a short note above the forwarded mail"}, "account": ACCOUNT}, ("id", "to")),
        Tool("send_draft", "Send an email draft that was saved earlier.", send_draft,
             {"draft": {"type": "string", "description": "the draft id, or words from its subject or recipient"}, "account": ACCOUNT}, ("draft",)),
        Tool("trash_mail", "Move an email to the trash.", trash_mail, {"id": {"type": "string", "description": "the message id"}, "account": ACCOUNT}, ("id",)),
        Tool("archive_mail", "Archive a message out of the inbox.", archive_mail, {"id": {"type": "string"}, "account": ACCOUNT}, ("id",)),
        Tool("label_mail", "Add or remove a label on a message.", label_mail,
             {"id": {"type": "string"}, "label": {"type": "string"}, "remove": {"type": "boolean"}, "account": ACCOUNT}, ("id", "label")),
        Tool("inbox", "A page of the inbox.", inbox,
             {"query": {"type": "string"}, "account": ACCOUNT, "page": {"type": ["string", "object", "null"]},
              "accounts": {"type": "array", "items": {"type": "string"}}}, model=False, cache=True),
        Tool("thread", "A whole thread.", thread, {"id": {"type": "string"}, "account": ACCOUNT}, ("id",), model=False),
        Tool("get_attachment", "Download an attachment.", get_attachment,
             {"message_id": {"type": "string"}, "attachment_id": {"type": "string"}, "account": ACCOUNT}, ("message_id", "attachment_id"), model=False),
        Tool("send_panel_mail", "Send mail with uploaded files from the panel.", send_panel_mail,
             {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}, "reply_to": {"type": "string"},
              "cc": {"type": "string"}, "html": {"type": "string"},
              "attachments": {"type": "array", "items": {"type": "object"}}, "account": ACCOUNT}, model=False),
        Tool("save_draft", "Save a new or changed draft from the panel.", save_draft,
             {"id": {"type": "string", "description": "the saved draft's message id, if there is one"}, "reply_to": {"type": ["string", "null"]}, "to": {"type": "string"}, "cc": {"type": "string"},
              "subject": {"type": "string"}, "body": {"type": ["string", "null"]}, "html": {"type": ["string", "null"]},
              "remove": {"type": "array", "items": {"type": "object"}}, "attachments": {"type": "array", "items": {"type": "object"}},
              "account": ACCOUNT}, model=False),
        Tool("delete_draft", "Delete a saved draft from the panel.", delete_draft,
             {"id": {"type": "string", "description": "the draft's message id"}, "subject": {"type": "string"}, "account": ACCOUNT}, ("id",), model=False),
        Tool("mark_read", "Mark an email as read.", mark_read, {"id": {"type": "string", "description": "the message id"}, "account": ACCOUNT}, ("id",)),
    ],
)
