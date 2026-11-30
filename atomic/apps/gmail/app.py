"""Gmail: search, read, draft replies, send, archive and label mail, across several Google accounts.

Built only on the public core API (the completeness test): every request goes through the google.gmail.* entries.
"""
from __future__ import annotations

import base64
import re

from atomic.core.api import App, Tool, ToolError, extract_text

HEADERS = ["From", "To", "Cc", "Subject", "Date", "Message-ID"]


def _hdr(msg: dict, name: str) -> str:
    for h in (msg.get("payload") or {}).get("headers") or []:
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _body(payload: dict) -> str:
    """The plain-text body, or the text of the HTML body."""
    plain, html = [], []

    def walk(p):
        mt = p.get("mimeType", "")
        data = (p.get("body") or {}).get("data")
        if data and mt == "text/plain":
            plain.append(_decode(data))
        elif data and mt == "text/html":
            html.append(_decode(data))
        for c in p.get("parts") or []:
            walk(c)

    walk(payload)
    if plain:
        return "\n".join(plain)
    if html:
        return extract_text("\n".join(html))[1]
    return ""


def _summary(m: dict) -> dict:
    return {"id": m["id"], "thread_id": m.get("threadId"), "from": _hdr(m, "From"), "subject": _hdr(m, "Subject") or "(no subject)",
            "date": _hdr(m, "Date"), "snippet": m.get("snippet", ""), "unread": "UNREAD" in (m.get("labelIds") or []),
            "labels": m.get("labelIds") or []}


async def _list(h, query: str, account: str | None, limit: int = 10, page: str | None = None) -> dict:
    params = {"q": query, "maxResults": max(1, min(limit, 25))}
    if page:
        params["pageToken"] = page
    r = await h.call("google.gmail.read", path="messages", params=params, account=account)
    out = []
    for ref in r.get("messages") or []:
        m = await h.call("google.gmail.read", path=f"messages/{ref['id']}", params={"format": "metadata", "metadataHeaders": HEADERS},
                         account=account)
        out.append(_summary(m))
    return {"messages": out, "next_page": r.get("nextPageToken")}


async def search_mail(h, query: str = "in:inbox", account: str | None = None, limit: int = 10) -> list[dict]:
    """Gmail search syntax works: from:sam, is:unread, newer_than:2d, subject:invoice."""
    return (await _list(h, query or "in:inbox", account, limit))["messages"]


def render_search(result: list[dict], args: dict) -> str:
    if not result:
        return "No mail matches."
    return "\n".join(f"- {'**' if m['unread'] else ''}{m['subject']}{'**' if m['unread'] else ''} from {re.sub(r' <.*>', '', m['from'])}"
                     f" ({m['date'][:16]}) [id {m['id']}]" for m in result)


async def read_mail(h, id: str, account: str | None = None) -> dict:
    m = await h.call("google.gmail.read", path=f"messages/{id}", params={"format": "full"}, account=account)
    body = _body(m.get("payload") or {})
    if len(body) > 12000:
        body = body[:12000] + "\n[… the rest of this message is cut]"
    return {**_summary(m), "to": _hdr(m, "To"), "cc": _hdr(m, "Cc"), "body": body}


async def _original(h, id: str, account: str | None) -> dict:
    m = await h.call("google.gmail.read", path=f"messages/{id}", params={"format": "metadata", "metadataHeaders": HEADERS}, account=account)
    subj = _hdr(m, "Subject")
    return {"to": _hdr(m, "From"), "subject": subj if subj.lower().startswith("re:") else f"Re: {subj}",
            "thread_id": m.get("threadId"), "in_reply_to": _hdr(m, "Message-ID")}


async def draft_reply(h, id: str, body: str, account: str | None = None) -> dict:
    o = await _original(h, id, account)
    d = await h.call("google.gmail.draft", to=o["to"], subject=o["subject"], body=body, thread_id=o["thread_id"],
                     in_reply_to=o["in_reply_to"], account=account)
    return {"drafted": True, "to": o["to"], "subject": o["subject"], "draft_id": d["draft_id"]}


async def send_mail(h, to: str = "", subject: str = "", body: str = "", reply_to: str | None = None, cc: str = "",
                    account: str | None = None) -> dict:
    """Send a new message, or a reply when reply_to is a message id."""
    thread = in_reply_to = None
    if reply_to:
        o = await _original(h, reply_to, account)
        to, subject = to or o["to"], subject or o["subject"]
        thread, in_reply_to = o["thread_id"], o["in_reply_to"]
    if not to or not body:
        raise ToolError("Say who to send it to and what to say.")
    r = await h.call("google.gmail.send", to=to, subject=subject, body=body, cc=cc, thread_id=thread, in_reply_to=in_reply_to, account=account)
    return {"sent": True, "to": to, "subject": subject, "id": r.get("id")}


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

async def inbox(h, query: str = "in:inbox", account: str | None = None, page: str | None = None) -> dict:
    return await _list(h, query, account, 20, page)


async def thread(h, id: str, account: str | None = None) -> dict:
    t = await h.call("google.gmail.read", path=f"threads/{id}", params={"format": "full"}, account=account)
    msgs = []
    for m in t.get("messages") or []:
        msgs.append({**_summary(m), "to": _hdr(m, "To"), "body": _body(m.get("payload") or {})[:50000]})
    return {"id": id, "messages": msgs}


async def mark_read(h, id: str, account: str | None = None) -> dict:
    await h.call("google.gmail.modify", path=f"messages/{id}/modify", body={"removeLabelIds": ["UNREAD"]}, account=account, what="Mark as read")
    return {"read": id}


ACCOUNT = {"type": "string", "description": "which Google account; empty for the first"}

APP = App(
    id="gmail",
    name="Gmail",
    icon="mail",
    description="Your Gmail: search, read, reply, send, archive and label mail.",
    keywords=("mail", "email", "emails", "gmail", "inbox", "message", "messages", "unread", "reply", "send"),
    private=True,
    uses={"google.gmail.read": {}, "google.gmail.modify": {}, "google.gmail.draft": {}, "google.gmail.send": {}},
    tools=[
        Tool("search_mail", "Search mail with Gmail search words, like from:sam or is:unread.", search_mail,
             {"query": {"type": "string"}, "account": ACCOUNT, "limit": {"type": "integer"}}, render=render_search),
        Tool("read_mail", "Read one message by its id.", read_mail, {"id": {"type": "string"}, "account": ACCOUNT}, ("id",)),
        Tool("draft_reply", "Save a draft reply to a message.", draft_reply,
             {"id": {"type": "string", "description": "the message id"}, "body": {"type": "string"}, "account": ACCOUNT}, ("id", "body")),
        Tool("send_mail", "Send an email, or a reply when reply_to is a message id.", send_mail,
             {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}, "reply_to": {"type": "string"},
              "cc": {"type": "string"}, "account": ACCOUNT}, ("body",)),
        Tool("archive_mail", "Archive a message out of the inbox.", archive_mail, {"id": {"type": "string"}, "account": ACCOUNT}, ("id",)),
        Tool("label_mail", "Add or remove a label on a message.", label_mail,
             {"id": {"type": "string"}, "label": {"type": "string"}, "remove": {"type": "boolean"}, "account": ACCOUNT}, ("id", "label")),
        Tool("inbox", "A page of the inbox.", inbox, {"query": {"type": "string"}, "account": ACCOUNT, "page": {"type": "string"}}, model=False),
        Tool("thread", "A whole thread.", thread, {"id": {"type": "string"}, "account": ACCOUNT}, ("id",), model=False),
        Tool("mark_read", "Mark a message read.", mark_read, {"id": {"type": "string"}, "account": ACCOUNT}, ("id",), model=False),
    ],
)
