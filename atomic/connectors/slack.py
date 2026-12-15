"""Slack: a user token (xoxp-...) in the credential store.

Entries:
  slack.read  a fixed list of Slack Web API reads           read  (untrusted: messages are written by others)
  slack.send  post a message or a thread reply as you       send  (card; cannot be undone)
  slack.react add an emoji reaction as you                   write (undoable: the reaction is removed)
"""
from __future__ import annotations

import re

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..core.errors import ToolError
from ..core.registry import CoreTool

API = "https://slack.com/api/"
READS = ("auth.test", "conversations.list", "conversations.info", "conversations.history", "conversations.replies",
         "users.info", "users.list", "search.messages")


class Slack:
    def __init__(self, srv):
        self.srv = srv
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(30, connect=8))

    def token(self) -> str:
        t = self.srv.core.secrets.get("slack:token")
        if not t:
            raise ToolError("Slack is not connected. Add a user token in Settings, Accounts.")
        return t

    async def request(self, method: str, params: dict | None = None, body: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self.token()}"}
        try:
            if body is None:
                r = await self.http.get(API + method, params=params, headers=headers)
            else:
                r = await self.http.post(API + method, json=body, headers=headers)
        except httpx.HTTPError as e:
            raise ToolError(f"Could not reach Slack: {type(e).__name__}.")
        if r.status_code == 429:
            raise ToolError(f"Slack is rate limiting. Try again in {r.headers.get('Retry-After', '60')} seconds.")
        try:
            data = r.json()
        except ValueError:
            raise ToolError(f"Slack returned {r.status_code}.")
        if data.get("ok"):
            return data
        err = data.get("error", "unknown_error")
        if err in ("invalid_auth", "token_revoked", "token_expired", "account_inactive", "not_authed"):
            raise ToolError("Slack refused the token. Check it in Settings, Accounts.")
        if err == "missing_scope":
            raise ToolError(f"The Slack token is missing the permission {data.get('needed', '')}. Add it to your Slack app and reinstall.")
        raise ToolError(f"Slack error: {err}")


def setup(srv) -> None:
    slack = Slack(srv)
    srv.slack = slack
    reg = srv.core.registry

    async def read(ctx, method: str, params: dict | None = None):
        if method not in READS:
            raise ToolError(f"slack.read only reads: {', '.join(READS)}.")
        return await slack.request(method, params)

    async def send(ctx, channel: str, text: str, thread_ts: str = "", where: str = "", mentions: dict | None = None):
        # parse=none and no link_names: text copied from elsewhere cannot ping @channel by name.
        text = text.replace("<!", "&lt;!")
        # mentions: {name as written: user id}; longest first so "@Sam Lee" wins over "@Sam". People only.
        for name, uid in sorted((mentions or {}).items(), key=lambda x: -len(x[0])):
            if re.fullmatch(r"[UW][A-Z0-9]+", uid):
                text = re.sub(rf"(?<![\w@<])@{re.escape(name)}(?!\w)", f"<@{uid}>", text, flags=re.IGNORECASE)
        body = {"channel": channel, "text": text, "parse": "none"}
        if thread_ts:
            body["thread_ts"] = thread_ts
        return await slack.request("chat.postMessage", body=body)

    async def send_detail(args: dict) -> dict:
        fields = {"Where": args.get("where") or args.get("channel", "")}
        if args.get("thread_ts"):
            fields["Reply"] = "in a thread"
        if args.get("mentions"):
            fields["Notifies"] = ", ".join(args["mentions"])
        return {"fields": fields, "body": args.get("text", "")}

    reg.add(CoreTool("slack.read", "read", read, describe="Read Slack", untrusted=True, limits=("method",)))
    reg.add(CoreTool("slack.send", "send", send, describe="Post to Slack {where}", limits=("channel",), detail=send_detail))

    async def react(ctx, channel: str, ts: str, emoji: str, where: str = ""):
        name = emoji.strip().strip(":")
        await slack.request("reactions.add", body={"channel": channel, "timestamp": ts, "name": name})

        async def undo():
            await slack.request("reactions.remove", body={"channel": channel, "timestamp": ts, "name": name})

        ctx.add_undo(f"Reacted :{name}: in {where or channel}", undo)
        return {"reacted": name}

    reg.add(CoreTool("slack.react", "write", react, reversible=True, describe="React :{emoji}: in Slack {where}", limits=("channel",)))

    async def set_token(req: Request):
        d = await req.json()
        tok = (d.get("token") or "").strip()
        if tok and not tok.startswith("xoxp-"):
            raise ToolError("Use the User OAuth Token. It starts with xoxp-.")
        if not tok:
            srv.core.secrets.delete("slack:token")
            srv.db.kv_set("slack_login", None)
        else:
            srv.core.secrets.set("slack:token", tok)
            try:
                me = await slack.request("auth.test")
            except ToolError:
                srv.core.secrets.delete("slack:token")
                raise
            srv.db.kv_set("slack_login", f"{me.get('user')} in {me.get('team')}")
        srv.bus.publish("accounts")
        return JSONResponse({"ok": True})

    srv.routes_extra.append(Route("/api/accounts/slack", set_token, methods=["POST"]))
    srv.account_sections.append(lambda: {"slack": {"connected": bool(srv.core.secrets.get("slack:token")), "login": srv.db.kv_get("slack_login")}})
