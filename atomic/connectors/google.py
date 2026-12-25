"""Google: several accounts, OAuth with the owner's own client (Desktop app, loopback redirect, PKCE).

Entries (core tools), each limited to one API and access level:
  google.gmail.read      GET on the Gmail API                         read  (untrusted: mail from others)
  google.gmail.modify    labels, archive, trash on messages/threads   write (card)
  google.gmail.draft     create a draft                               write (undoable: the draft is deleted)
  google.gmail.update_draft change a saved draft                      write (undoable: the earlier draft is put back)
  google.gmail.delete_draft delete a saved draft                      delete (the owner's undo puts it back)
  google.gmail.send      send one message, built from its real fields send  (card shows to, subject, body)
  google.gmail.send_draft send a saved draft                          send  (card shows the draft as Google has it)
  google.calendar.read   GET on the Calendar API                      read  (untrusted: invites from others)
  google.calendar.write  create or change events                      write (card shows the event)
  google.calendar.delete delete an event                              delete (card)
Scopes are requested when an app first needs them: a call without the scope fails with a message to grant it.

Facts checked against Google's documentation (December 2026): Desktop clients use a loopback redirect with PKCE; an app
left in "Testing" gets refresh tokens that expire after 7 days; gmail.readonly and gmail.modify are restricted scopes
and gmail.send is sensitive, so sharing the client with others needs Google's verification.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import json
import secrets
import time
import urllib.parse
from email import message_from_bytes, policy
from email.message import EmailMessage

import httpx
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.routing import Route

from ..core.errors import ToolError
from ..core.registry import CoreTool
from ..core.text import extract_text

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me/"
CAL = "https://www.googleapis.com/calendar/v3/"
SCOPES = {
    "google.gmail.read": "https://www.googleapis.com/auth/gmail.readonly",
    "google.gmail.modify": "https://www.googleapis.com/auth/gmail.modify",
    "google.gmail.draft": "https://www.googleapis.com/auth/gmail.compose",
    "google.gmail.update_draft": "https://www.googleapis.com/auth/gmail.compose",
    "google.gmail.delete_draft": "https://www.googleapis.com/auth/gmail.compose",
    "google.gmail.send": "https://www.googleapis.com/auth/gmail.send",
    "google.gmail.send_draft": "https://www.googleapis.com/auth/gmail.compose",
    "google.calendar.read": "https://www.googleapis.com/auth/calendar.events.readonly",
    "google.calendar.write": "https://www.googleapis.com/auth/calendar.events",
    "google.calendar.delete": "https://www.googleapis.com/auth/calendar.events",
}
# A broader scope covers a narrower one.
COVERS = {"https://www.googleapis.com/auth/gmail.modify": {"https://www.googleapis.com/auth/gmail.readonly"},
          "https://www.googleapis.com/auth/calendar.events": {"https://www.googleapis.com/auth/calendar.events.readonly"}}
def client_from_json(text: str) -> tuple[str, str]:
    """The ID and secret from the file Google offers when a client is created."""
    try:
        data = json.loads(text)
        if "web" in data:
            raise ToolError("That is a Web application client. Create one of type Desktop app and import its file.")
        cid, secret = data["installed"]["client_id"], data["installed"]["client_secret"]
    except (ValueError, KeyError, TypeError):
        raise ToolError("That is not a Google client file. Download the JSON when you create a Desktop app client.")
    if not (isinstance(cid, str) and isinstance(secret, str) and cid and secret):
        raise ToolError("That client file has no ID or secret. Create the client again and download its JSON.")
    return cid, secret


class Google:
    def __init__(self, srv):
        self.srv = srv
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(30, connect=8))
        self.tokens: dict[str, tuple[str, float]] = {}   # email -> (access token, expiry)
        self._token_locks: dict[str, asyncio.Lock] = {}
        self.pending: dict[str, dict] = {}                # state -> {verifier, redirect, scopes}

    # accounts

    def accounts(self) -> list[dict]:
        return self.srv.db.kv_get("google_accounts", [])

    def _save_accounts(self, accts: list[dict]) -> None:
        self.srv.db.kv_set("google_accounts", accts)
        self.srv.bus.publish("accounts")

    def client(self) -> tuple[str, str | None]:
        cid = self.srv.settings.get("google", "client_id")
        if not cid:
            raise ToolError("Google is not set up yet. Add your OAuth client in Settings, Accounts.")
        return cid, self.srv.core.secrets.get("google:client_secret")

    def account(self, email: str | None, scope: str) -> dict:
        accts = self.accounts()
        if not accts:
            raise ToolError("No Google account is signed in. Add one in Settings, Accounts.")
        if email:
            a = next((a for a in accts if a["email"].lower() == email.lower()), None)
            if not a:
                raise ToolError(f"{email} is not signed in. Signed in: {', '.join(a['email'] for a in accts)}.")
        else:
            a = accts[0]
        have = set(a["scopes"])
        for s in list(have):
            have |= COVERS.get(s, set())
        if scope not in have:
            self.srv.bus.publish("google_scope_needed", email=a["email"], scope=scope)
            raise ToolError(f"{a['email']} has not given Atomic this permission yet ({scope.rsplit('/', 1)[-1]}). "
                            "Open Settings, Accounts and sign in again to grant it.")
        return a

    async def token(self, email: str) -> str:
        tok = self.tokens.get(email)
        if tok and tok[1] > time.time() + 60:
            return tok[0]
        lock = self._token_locks.setdefault(email, asyncio.Lock())
        async with lock:
            tok = self.tokens.get(email)
            if tok and tok[1] > time.time() + 60:
                return tok[0]
            refresh = self.srv.core.secrets.get(f"google:{email}")
            if not refresh:
                raise ToolError(f"{email} needs to sign in again in Settings, Accounts.")
            cid, csecret = self.client()
            data = {"client_id": cid, "grant_type": "refresh_token", "refresh_token": refresh}
            if csecret:
                data["client_secret"] = csecret
            r = await self.http.post(TOKEN, data=data)
            if r.status_code != 200:
                err = r.json().get("error", "") if r.headers.get("content-type", "").startswith("application/json") else ""
                if err == "invalid_grant":
                    raise ToolError(f"Google ended the sign-in for {email} (apps in Testing mode expire after 7 days). Sign in again in Settings, Accounts.")
                raise ToolError(f"Google refused to refresh the sign-in for {email} ({r.status_code}).")
            d = r.json()
            self.tokens[email] = (d["access_token"], time.time() + int(d.get("expires_in", 3600)))
            return d["access_token"]

    async def request(self, entry: str, account: str | None, method: str, url: str, params: dict | None = None,
                      body: dict | None = None, raw: bool = False):
        a = self.account(account, SCOPES[entry])
        tok = await self.token(a["email"])
        try:
            r = await self.http.request(method, url, params=params, json=body, headers={"Authorization": f"Bearer {tok}"})
        except httpx.HTTPError as e:
            raise ToolError(f"Could not reach Google: {type(e).__name__}.")
        if r.status_code == 401:
            self.tokens.pop(a["email"], None)
            raise ToolError(f"Google did not accept the sign-in for {a['email']}. Try again, or sign in again in Settings.")
        if r.status_code >= 400:
            try:
                msg = r.json()["error"]["message"]
            except Exception:
                msg = r.text[:200]
            if r.status_code == 403 and ("has not been used" in str(msg) or "is disabled" in str(msg)):
                api = "Gmail" if url.startswith(GMAIL) else "Google Calendar"
                raise ToolError(f"The {api} API is not enabled for your Google Cloud project. Settings, Accounts has the link to enable it.")
            raise ToolError(f"Google returned {r.status_code}: {msg}")
        if r.status_code == 204 or not r.content:
            return {"ok": True, "account": a["email"]}
        return r.json()

    # sign-in

    def start(self, redirect: str, scopes: list[str]) -> str:
        cid, _ = self.client()
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        want = sorted({"openid", "email", *scopes} or {"openid", "email"})
        self.pending[state] = {"verifier": verifier, "redirect": redirect, "time": time.time()}
        q = {"client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": " ".join(want), "state": state,
             "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent",
             "include_granted_scopes": "true"}
        return f"{AUTH}?{urllib.parse.urlencode(q)}"

    async def finish(self, state: str, code: str) -> str:
        p = self.pending.pop(state, None)
        if not p or time.time() - p["time"] > 900:
            raise ToolError("That sign-in link is too old. Start again from Settings, Accounts.")
        cid, csecret = self.client()
        data = {"client_id": cid, "code": code, "code_verifier": p["verifier"], "grant_type": "authorization_code", "redirect_uri": p["redirect"]}
        if csecret:
            data["client_secret"] = csecret
        r = await self.http.post(TOKEN, data=data)
        if r.status_code != 200:
            raise ToolError(f"Google did not complete the sign-in: {r.text[:200]}")
        d = r.json()
        info = (await self.http.get(USERINFO, headers={"Authorization": f"Bearer {d['access_token']}"})).json()
        email = info.get("email")
        if not email:
            raise ToolError("Google did not say which account signed in.")
        if d.get("refresh_token"):
            self.srv.core.secrets.set(f"google:{email}", d["refresh_token"])
        self.tokens[email] = (d["access_token"], time.time() + int(d.get("expires_in", 3600)))
        accts = [a for a in self.accounts() if a["email"] != email]
        accts.append({"email": email, "scopes": d.get("scope", "").split()})
        self._save_accounts(accts)
        return email

    def sign_out(self, email: str) -> None:
        self.srv.core.secrets.delete(f"google:{email}")
        self.tokens.pop(email, None)
        self._save_accounts([a for a in self.accounts() if a["email"] != email])


def _gmail_path(path: str) -> str:
    path = path.lstrip("/")
    if ".." in path or path.startswith("http"):
        raise ToolError("Give a Gmail API path like messages or threads/<id>.")
    return GMAIL + path


def _cal_path(path: str) -> str:
    path = path.lstrip("/")
    if ".." in path or path.startswith("http"):
        raise ToolError("Give a Calendar API path like calendars/primary/events.")
    return CAL + path


def setup(srv) -> None:
    g = Google(srv)
    srv.google = g
    reg = srv.core.registry

    async def gmail_read(ctx, path: str, params: dict | None = None, account: str | None = None):
        return await g.request("google.gmail.read", account, "GET", _gmail_path(path), params)

    async def gmail_modify(ctx, path: str, body: dict | None = None, account: str | None = None, what: str = ""):
        p = path.lstrip("/")
        if not (p.endswith("/modify") or p.endswith("/trash") or p.endswith("/untrash") or p in ("messages/batchModify",)):
            raise ToolError("google.gmail.modify only changes labels or moves to the trash.")
        return await g.request("google.gmail.modify", account, "POST", _gmail_path(p), None, body or {})

    async def gmail_draft(ctx, to: str, subject: str, body: str = "", account: str | None = None, cc: str = "",
                          thread_id: str | None = None, in_reply_to: str | None = None,
                          html: str = "", attachments: list[dict] | None = None):
        raw = _mime(to, subject, body, cc, "", in_reply_to, html=html, attachments=attachments, unfinished=True)
        msg = {"raw": raw, **({"threadId": thread_id} if thread_id else {})}
        d = await g.request("google.gmail.draft", account, "POST", GMAIL + "drafts", None, {"message": msg})

        async def undo():
            await g.request("google.gmail.draft", account, "DELETE", GMAIL + f"drafts/{d['id']}")

        ctx.add_undo(f"Drafted {subject[:50]}", undo)
        m = d.get("message") or {}
        return {"draft_id": d["id"], "id": m.get("id"), "thread_id": m.get("threadId")}

    async def gmail_update_draft(ctx, draft_id: str, to: str = "", subject: str = "", cc: str = "", body: str | None = None,
                                 html: str | None = None, remove: list[dict] | None = None, attachments: list[dict] | None = None,
                                 account: str | None = None):
        url = GMAIL + f"drafts/{draft_id}"
        old = (await g.request("google.gmail.update_draft", account, "GET", url, {"format": "raw"}))["message"]
        thread = {"threadId": old["threadId"]} if old.get("threadId") else {}

        async def put(raw: str) -> dict:
            return await g.request("google.gmail.update_draft", account, "PUT", url, None, {"message": {"raw": raw, **thread}})

        d = await put(_edit_mime(old["raw"], to, subject, cc, body, html, remove, attachments))
        ctx.add_undo(f"Edited the draft {subject[:50]}", lambda: put(old["raw"]))
        m = d.get("message") or {}
        return {"draft_id": draft_id, "id": m.get("id"), "thread_id": m.get("threadId")}

    async def gmail_delete_draft(ctx, draft_id: str, what: str = "", account: str | None = None):
        url = GMAIL + f"drafts/{draft_id}"
        old = (await g.request("google.gmail.delete_draft", account, "GET", url, {"format": "raw"}))["message"]
        await g.request("google.gmail.delete_draft", account, "DELETE", url)

        async def undo():
            msg = {k: old[k] for k in ("raw", "threadId") if old.get(k)}
            await g.request("google.gmail.delete_draft", account, "POST", GMAIL + "drafts", None, {"message": msg})

        ctx.add_undo(f"Deleted the draft {what[:50]}".rstrip(), undo)
        return {"deleted": True}

    async def gmail_send(ctx, to: str, subject: str, body: str = "", account: str | None = None, cc: str = "", bcc: str = "",
                         thread_id: str | None = None, in_reply_to: str | None = None,
                         html: str = "", attachments: list[dict] | None = None):
        raw = _mime(to, subject, body, cc, bcc, in_reply_to, html=html, attachments=attachments)
        msg = {"raw": raw, **({"threadId": thread_id} if thread_id else {})}
        d = await g.request("google.gmail.send", account, "POST", GMAIL + "messages/send", None, msg)
        return {"sent": True, "id": d.get("id"), "thread_id": d.get("threadId")}

    async def _draft(draft_id: str, account: str | None) -> dict:
        d = await g.request("google.gmail.send_draft", account, "GET", GMAIL + f"drafts/{draft_id}", {"format": "full"})
        m = d.get("message") or {}
        hdr = {x["name"].lower(): x["value"] for x in (m.get("payload") or {}).get("headers") or []}
        return {"to": hdr.get("to", ""), "cc": hdr.get("cc", ""), "subject": hdr.get("subject", ""), "snippet": m.get("snippet", "")}

    async def gmail_send_draft(ctx, draft_id: str, to: str, account: str | None = None):
        # `to` is what the card and any grant limits were checked against: the draft must still say the same.
        if (await _draft(draft_id, account))["to"].strip().lower() != to.strip().lower():
            raise ToolError("The draft's recipients changed since it was read. Look at it again before sending.")
        r = await g.request("google.gmail.send_draft", account, "POST", GMAIL + "drafts/send", None, {"id": draft_id})
        return {"sent": True, "id": r.get("id"), "thread_id": r.get("threadId")}

    async def send_draft_detail(args: dict) -> dict:
        d = await _draft(args.get("draft_id", ""), args.get("account"))
        fields = {"To": d["to"], **({"Cc": d["cc"]} if d["cc"] else {}), "Subject": d["subject"]}
        if args.get("account"):
            fields["From"] = args["account"]
        return {"fields": fields, "body": d["snippet"]}

    async def send_detail(args: dict) -> dict:
        fields = {"To": args.get("to", "")}
        if args.get("cc"):
            fields["Cc"] = args["cc"]
        if args.get("bcc"):
            fields["Bcc"] = args["bcc"]
        fields["Subject"] = args.get("subject", "")
        if args.get("account"):
            fields["From"] = args["account"]
        if args.get("html"):
            fields["Format"] = "HTML"
        if args.get("attachments"):
            fields["Attachments"] = ", ".join(a.get("filename", "file") for a in args["attachments"])
        body_text = args.get("body") or (extract_text(args["html"], short_lines=True)[1] if args.get("html") else "")
        return {"fields": fields, "body": body_text}

    async def modify_detail(args: dict) -> dict:
        return {"fields": {"Change": args.get("what") or args.get("path", ""), **({"Account": args["account"]} if args.get("account") else {})},
                "body": json.dumps(args.get("body") or {}, indent=1)}

    async def cal_read(ctx, path: str, params: dict | None = None, account: str | None = None):
        return await g.request("google.calendar.read", account, "GET", _cal_path(path), params)

    async def cal_write(ctx, path: str, body: dict, method: str = "POST", params: dict | None = None, account: str | None = None, what: str = ""):
        if method not in ("POST", "PATCH", "PUT"):
            raise ToolError("google.calendar.write creates or changes events (POST, PATCH or PUT).")
        if "/events" not in "/" + path.lstrip("/"):
            raise ToolError("google.calendar.write only changes events.")
        return await g.request("google.calendar.write", account, method, _cal_path(path), params, body)

    async def cal_delete(ctx, path: str, account: str | None = None, what: str = ""):
        if "/events/" not in "/" + path.lstrip("/"):
            raise ToolError("google.calendar.delete only deletes one event.")
        return await g.request("google.calendar.delete", account, "DELETE", _cal_path(path))

    async def cal_detail(args: dict) -> dict:
        b = args.get("body") or {}
        fields = {}
        for k, label in (("summary", "Title"), ("location", "Where")):
            if b.get(k):
                fields[label] = b[k]
        for k, label in (("start", "Starts"), ("end", "Ends")):
            if isinstance(b.get(k), dict):
                fields[label] = b[k].get("dateTime") or b[k].get("date")
        if b.get("attendees"):
            fields["Guests"] = ", ".join(a.get("email", "") for a in b["attendees"])
        if b.get("recurrence"):
            fields["Repeats"] = ", ".join(b["recurrence"])
        if "conferenceData" in b:
            fields["Google Meet"] = "add a link" if b["conferenceData"] else "remove the link"
        if (args.get("params") or {}).get("sendUpdates") not in (None, "none"):
            fields["Emails guests"] = "yes"
        return {"fields": fields or {"Change": args.get("path", "")}, "body": b.get("description", "")}

    reg.add(CoreTool("google.gmail.read", "read", gmail_read, describe="Read mail", limits=("account",), untrusted=True))
    reg.add(CoreTool("google.gmail.modify", "write", gmail_modify, describe="{what}", limits=("account",), detail=modify_detail))
    reg.add(CoreTool("google.gmail.draft", "write", gmail_draft, reversible=True, describe="Draft an email to {to}: {subject}", limits=("account", "to")))
    reg.add(CoreTool("google.gmail.update_draft", "write", gmail_update_draft, reversible=True, describe="Change the draft to {to}: {subject}",
                     limits=("account", "to")))
    reg.add(CoreTool("google.gmail.delete_draft", "delete", gmail_delete_draft, describe="Delete the draft {what}", limits=("account",)))
    reg.add(CoreTool("google.gmail.send", "send", gmail_send, describe="Send an email to {to}: {subject}", limits=("account", "to"), detail=send_detail))
    reg.add(CoreTool("google.gmail.send_draft", "send", gmail_send_draft, describe="Send the draft to {to}", limits=("account", "to"),
                     detail=send_draft_detail))
    reg.add(CoreTool("google.calendar.read", "read", cal_read, describe="Read the calendar", limits=("account",), untrusted=True))
    reg.add(CoreTool("google.calendar.write", "write", cal_write, describe="{what}", limits=("account",), detail=cal_detail))
    reg.add(CoreTool("google.calendar.delete", "delete", cal_delete, describe="{what}", limits=("account",)))

    async def start(req: Request):
        d = await req.json()
        entries = d.get("entries") or []
        scopes = {SCOPES[e] for e in entries if e in SCOPES}
        if not scopes:   # by default ask for what the installed apps declare
            for app in srv.core.apps.values():
                scopes |= {SCOPES[e] for e in app.uses if e in SCOPES}
        host = req.url.hostname if req.url.hostname in ("127.0.0.1", "localhost", "[::1]", "::1") else "127.0.0.1"
        redirect = f"http://{host}:{req.url.port}/"
        return JSONResponse({"url": g.start(redirect, sorted(scopes)), "redirect": redirect})

    async def client(req: Request):
        d = await req.json()
        if d.get("json"):
            d["client_id"], d["client_secret"] = client_from_json(d["json"])
        if d.get("client_id"):
            srv.settings.set(d["client_id"].strip(), "google", "client_id")
        if d.get("client_secret"):
            srv.core.secrets.set("google:client_secret", d["client_secret"].strip())
        srv.bus.publish("accounts")
        return JSONResponse({"ok": True})

    async def sign_out(req: Request):
        g.sign_out(req.path_params["email"])
        return JSONResponse({"ok": True})

    srv.oauth_callbacks.append(_callback(g))
    srv.routes_extra += [
        Route("/api/accounts/google/start", start, methods=["POST"]),
        Route("/api/accounts/google/client", client, methods=["POST"]),
        Route("/api/accounts/google/{email}", sign_out, methods=["DELETE"]),
    ]
    srv.account_sections.append(lambda: {"google": {"client_id": srv.settings.get("google", "client_id") or "",
                                                    "has_secret": bool(srv.core.secrets.get("google:client_secret")),
                                                    "accounts": g.accounts()}})


def _callback(g: Google):
    async def handle(req: Request):
        """The loopback redirect lands on "/" with ?code&state (Google's documented form has no path)."""
        state, code, err = req.query_params.get("state"), req.query_params.get("code"), req.query_params.get("error")
        if not state or state not in g.pending:
            return None
        if err:
            g.pending.pop(state, None)
            hint = " If Google said access is blocked, publish your app or add this address as a test user." if err == "access_denied" else ""
            return HTMLResponse(f"<p>Google sign-in was cancelled ({html.escape(err)}).{hint} You can close this tab.</p>", 400)
        try:
            email = await g.finish(state, code)
        except ToolError as e:
            return HTMLResponse(f"<p>{e}</p>", 400)
        g.srv.bus.publish("notification", title="Google", text=f"Signed in as {email}.")
        return RedirectResponse("/")
    return handle


def _mime(to: str, subject: str, body: str = "", cc: str = "", bcc: str = "", in_reply_to: str | None = None,
          html: str = "", attachments: list[dict] | None = None, unfinished: bool = False) -> str:
    """`unfinished` is a draft: it may still lack a recipient or text."""
    if not unfinished and not to.strip():
        raise ToolError("Say who to send it to.")
    if not unfinished and not body and not html:
        raise ToolError("Say what to write in the message.")
    m = EmailMessage()
    if to.strip():
        m["To"] = to
    if cc:
        m["Cc"] = cc
    if bcc:
        m["Bcc"] = bcc
    m["Subject"] = subject
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
        m["References"] = in_reply_to
    plain = body or (extract_text(html, short_lines=True)[1] if html else "")
    m.set_content(plain)
    if html:
        m.add_alternative(html, subtype="html")
    _attach(m, attachments)
    return base64.urlsafe_b64encode(m.as_bytes()).decode()


def _edit_mime(raw: str, to: str, subject: str, cc: str = "", body: str | None = None, html_body: str | None = None,
               remove: list[dict] | None = None, attachments: list[dict] | None = None) -> str:
    """Change a message in place, so what is not edited (Bcc, reply headers, inline images, attachments) stays.

    With neither body nor html_body the text stays as it is. `remove` lists attachments as {filename, size}."""
    m = message_from_bytes(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)), policy=policy.default)
    for name, value in (("To", to), ("Cc", cc), ("Subject", subject)):
        del m[name]
        if value:
            m[name] = value
    for gone in remove or []:
        found = [(box, p) for box in m.walk() if box.is_multipart() for p in box.get_payload()
                 if (p.get_filename() or "attachment") == gone.get("filename")]
        same = [x for x in found if len(x[1].get_payload(decode=True) or b"") == gone.get("size")] or found
        if not same:
            raise ToolError(f"The draft has no attachment {gone.get('filename')!r}. Open it again.")
        box, part = same[0]
        box.set_payload([p for p in box.get_payload() if p is not part])
    if body is not None or html_body is not None:
        text = body if html_body is None else extract_text(html_body, short_lines=True)[1]
        plain, rich = m.get_body(("plain",)), m.get_body(("html",))
        if not plain and not rich:
            if not m.is_multipart():
                m.make_mixed()
            plain = EmailMessage()
            m.set_payload([plain, *m.get_payload()])
        if plain:
            plain.set_content(text)
        if rich:
            rich.set_content(html.escape(text).replace("\n", "<br>\n") if html_body is None else html_body, subtype="html")
        elif html_body is not None:
            plain.add_alternative(html_body, subtype="html")
    _attach(m, attachments)
    return base64.urlsafe_b64encode(m.as_bytes()).decode()


def _attach(m: EmailMessage, attachments: list[dict] | None) -> None:
    for att in attachments or []:
        raw_b64 = att.get("data_b64", "")
        if not raw_b64:
            continue
        if "-" in raw_b64 or "_" in raw_b64:
            data = base64.urlsafe_b64decode(raw_b64 + "=" * (-len(raw_b64) % 4))
        else:
            data = base64.b64decode(raw_b64)
        mt = att.get("mime_type") or "application/octet-stream"
        maintype, _, subtype = mt.partition("/")
        m.add_attachment(data, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=att.get("filename") or "attachment")
