"""Telegram: your own account over MTProto (Telethon). The API hash and the session stay in the credential store.

Entries:
  telegram.read  chats, messages and search          read  (untrusted: messages are written by others)
  telegram.send  send a message or a reply as you    send  (card; cannot be undone)

Sign-in is three owner-only requests: api id, hash and phone, then the code, then the password if the account has one.
"""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..core.errors import ToolError
from ..core.registry import CoreTool

READS = ("me", "chats", "messages", "search")
SESSION, HASH = "telegram:session", "telegram:api_hash"
LIST_SECONDS = 10


def _client(session: str, api_id: int, api_hash: str):
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    # receive_updates=False: nothing listens for live events; every read asks.
    return TelegramClient(StringSession(session), api_id, api_hash, receive_updates=False, flood_sleep_threshold=5)


def _explain(e: Exception) -> str:
    """Telegram's errors in plain words. Only the error's type is used: messages could carry what was typed."""
    name = type(e).__name__
    known = {
        "ApiIdInvalidError": "Telegram refused the API ID and hash. Check them at my.telegram.org.",
        "PhoneNumberInvalidError": "That phone number is not valid. Include the country code, like +91…",
        "PhoneNumberBannedError": "Telegram has banned that phone number.",
        "PhoneCodeInvalidError": "That code is not right.",
        "PhoneCodeExpiredError": "That code has expired. Start again to get a new one.",
        "PasswordHashInvalidError": "That password is not right.",
        "ChatWriteForbiddenError": "You cannot write in that chat.",
        "ChatAdminRequiredError": "Only admins can do that in this chat.",
        "UserBannedInChannelError": "You are not allowed to write there.",
        "UserIsBlockedError": "That person has blocked you.",
        "MessageTooLongError": "That message is too long for Telegram.",
    }
    if name == "FloodWaitError":
        return f"Telegram is rate limiting. Try again in {getattr(e, 'seconds', 60)} seconds."
    if name in ("AuthKeyUnregisteredError", "AuthKeyDuplicatedError", "SessionRevokedError", "SessionExpiredError", "UserDeactivatedError"):
        return "Telegram signed this session out. Connect again in Settings, Accounts."
    if isinstance(e, (OSError, asyncio.TimeoutError)):
        return "Could not reach Telegram."
    return known.get(name, f"Telegram error: {name}.")


def _name(entity) -> str:
    if entity is None:
        return ""
    title = getattr(entity, "title", None)
    if title:
        return title
    full = " ".join(x for x in (getattr(entity, "first_name", None), getattr(entity, "last_name", None)) if x)
    return full or getattr(entity, "username", None) or ("Deleted account" if getattr(entity, "deleted", False) else "Unknown")


def _media(m) -> str:
    if not getattr(m, "media", None):
        return ""
    for attr, label in (("photo", "Photo"), ("voice", "Voice message"), ("video_note", "Video message"), ("sticker", "Sticker"),
                        ("gif", "GIF"), ("video", "Video"), ("audio", "Audio"), ("poll", "Poll"), ("contact", "Contact"),
                        ("geo", "Location")):
        if getattr(m, attr, None):
            return label
    if getattr(m, "document", None):
        return getattr(getattr(m, "file", None), "name", None) or "File"
    return "" if getattr(m, "web_preview", None) else "Attachment"


def _text(m) -> str:
    if getattr(m, "action", None):   # joins, pins, title changes
        return ""
    return (getattr(m, "raw_text", None) or getattr(m, "message", None) or "")[:4000]


def _message(m) -> dict:
    sender = getattr(m, "sender", None)
    out = bool(getattr(m, "out", False))
    return {"id": m.id, "ts": m.date.timestamp(), "out": out,
            "from": "You" if out else _name(sender) or getattr(m, "post_author", None) or _name(getattr(m, "chat", None)),
            "from_id": str(getattr(m, "sender_id", "") or ""), "text": _text(m), "media": _media(m),
            "reply_to": getattr(m, "reply_to_msg_id", None), "mentioned": bool(getattr(m, "mentioned", False))}


def _muted(dialog) -> bool:
    until = getattr(getattr(getattr(dialog, "dialog", None), "notify_settings", None), "mute_until", None)
    return bool(until and until > datetime.now(timezone.utc))


def _can_send(entity) -> bool:
    if getattr(entity, "left", False) or getattr(entity, "deactivated", False):
        return False
    if getattr(entity, "creator", False) or getattr(entity, "admin_rights", None):
        return True
    if getattr(entity, "broadcast", False):
        return False
    rights = getattr(entity, "banned_rights", None) or getattr(entity, "default_banned_rights", None)
    return not getattr(rights, "send_messages", False)


class Telegram:
    def __init__(self, srv):
        self.srv = srv
        self.factory = _client            # tests replace this
        self.client = None
        self.lock = asyncio.Lock()
        self.peers: dict[int, object] = {}   # chat id -> what Telethon needs to address it
        self.login: dict | None = None       # a sign-in that is under way
        self.listed: tuple | None = None     # (when, limit, chats): one look serves the calls that follow it

    # connection

    def connected(self) -> bool:
        return bool(self.srv.core.secrets.get(SESSION))

    async def _open(self):
        async with self.lock:
            if self.client is not None and self.client.is_connected():
                return self.client
            session = self.srv.core.secrets.get(SESSION)
            api_id, api_hash = self.srv.db.kv_get("telegram_api_id"), self.srv.core.secrets.get(HASH)
            if not (session and api_id and api_hash):
                raise ToolError("Telegram is not connected. Sign in under Settings, Accounts.")
            client = self.factory(session, int(api_id), api_hash)
            await client.connect()
            if not await client.is_user_authorized():
                await client.disconnect()
                raise ToolError("Telegram signed this session out. Connect again in Settings, Accounts.")
            self.client = client
            return client

    @asynccontextmanager
    async def session(self):
        try:
            yield await self._open()
        except ToolError:
            raise
        except Exception as e:
            raise ToolError(_explain(e))

    async def close(self) -> None:
        for client in (self.client, (self.login or {}).get("client")):
            if client is not None:
                try:
                    await asyncio.wait_for(client.disconnect(), 3)
                except Exception:
                    pass
        self.client, self.login, self.peers, self.listed = None, None, {}, None

    # reads

    def _chat(self, d) -> dict:
        entity = d.entity
        me = bool(getattr(entity, "is_self", False))
        if me:
            kind = "saved"
        elif d.is_user:
            kind = "bot" if getattr(entity, "bot", False) else "private"
        else:
            kind = "group" if d.is_group else "channel"
        self.peers[d.id] = d.input_entity
        last = d.message
        return {"id": str(d.id), "name": "Saved Messages" if me else d.name or _name(entity), "kind": kind,
                "username": getattr(entity, "username", None) or "", "unread": d.unread_count or 0,
                "mentions": getattr(d, "unread_mentions_count", 0) or 0, "pinned": bool(d.pinned), "muted": _muted(d),
                "can_send": me or d.is_user or _can_send(entity),
                "last": None if last is None else {"id": last.id, "ts": last.date.timestamp(), "out": bool(last.out),
                                                    "text": _text(last)[:200] or _media(last)}}

    async def chats(self, client, limit: int = 200) -> list[dict]:
        limit = min(int(limit), 500)
        # Reading one chat means finding it first; without this each look would list every chat again and hit rate limits.
        if self.listed and time.monotonic() - self.listed[0] < LIST_SECONDS and self.listed[1] >= limit:
            return self.listed[2][:limit]
        found = [self._chat(d) async for d in client.iter_dialogs(limit=limit, archived=False)]
        self.listed = (time.monotonic(), limit, found)
        return found

    async def peer(self, client, chat: str):
        try:
            cid = int(chat)
        except (TypeError, ValueError):
            raise ToolError("Unknown Telegram chat.")
        if cid not in self.peers:
            async for d in client.iter_dialogs(limit=500):
                self.peers[d.id] = d.input_entity
        if cid not in self.peers:
            raise ToolError("Unknown Telegram chat.")
        return self.peers[cid]

    async def read(self, method: str, params: dict) -> object:
        async with self.session() as client:
            if method == "me":
                me = await client.get_me()
                return {"id": str(me.id), "name": _name(me), "username": me.username or ""}
            if method == "chats":
                return await self.chats(client, params.get("limit", 200))
            limit = max(1, min(int(params.get("limit", 40)), 100))
            chat = params.get("chat")
            peer = await self.peer(client, chat) if chat else None
            if method == "messages":
                found = [m async for m in client.iter_messages(peer, limit=limit, offset_id=int(params.get("before", 0)))]
                return [_message(m) for m in reversed(found) if _text(m) or _media(m)]
            out = []
            async for m in client.iter_messages(peer, limit=limit, search=str(params.get("query", ""))):
                self.peers.setdefault(m.chat_id, getattr(m, "input_chat", None) or m.chat_id)
                out.append({**_message(m), "chat_id": str(m.chat_id), "chat": _name(getattr(m, "chat", None))})
            return out

    async def send(self, chat: str, text: str, reply_to: int = 0) -> dict:
        async with self.session() as client:
            # parse_mode=None: the text arrives exactly as the approval card showed it, with no hidden links.
            m = await client.send_message(await self.peer(client, chat), text, reply_to=int(reply_to) or None, parse_mode=None)
            self.listed = None
            return {"id": m.id, "ts": m.date.timestamp()}

    # sign-in

    async def send_code(self, api_id: str, api_hash: str, phone: str) -> None:
        api_id, api_hash, phone = str(api_id).strip(), str(api_hash).strip(), str(phone).strip()
        api_hash = api_hash or self.srv.core.secrets.get(HASH) or ""
        if not api_id.isdigit() or not api_hash or not phone:
            raise ToolError("Fill in the API ID (a number), the API hash and your phone number.")
        await self.close()
        client = None
        try:
            client = self.factory("", int(api_id), api_hash)
            await client.connect()
            sent = await client.send_code_request(phone)
        except Exception as e:
            if client is not None:
                await client.disconnect()
            raise ToolError(_explain(e))
        self.login = {"client": client, "phone": phone, "hash": sent.phone_code_hash, "api_id": api_id,
                      "api_hash": api_hash, "step": "code"}

    async def verify(self, code: str = "", password: str = "") -> str:
        """Returns the next step: "password" or "done"."""
        pending = self.login
        if not pending:
            raise ToolError("Start again: ask for a new code first.")
        client = pending["client"]
        try:
            if pending["step"] == "code":
                if not code.strip():
                    raise ToolError("Enter the code Telegram sent you.")
                await client.sign_in(phone=pending["phone"], code=code.strip().replace(" ", ""), phone_code_hash=pending["hash"])
            else:
                if not password:
                    raise ToolError("Enter your two-step verification password.")
                await client.sign_in(password=password)
        except ToolError:
            raise
        except Exception as e:
            if type(e).__name__ == "SessionPasswordNeededError":
                pending["step"] = "password"
                return "password"
            raise ToolError(_explain(e))
        me = await client.get_me()
        secrets = self.srv.core.secrets
        secrets.set(HASH, pending["api_hash"])
        secrets.set(SESSION, client.session.save())
        self.srv.db.kv_set("telegram_api_id", pending["api_id"])
        self.srv.db.kv_set("telegram_login", _name(me) + (f" (@{me.username})" if me.username else ""))
        self.client, self.login = client, None
        return "done"

    async def sign_out(self) -> None:
        if self.connected():
            try:   # ends the session on Telegram's side too; forget it here even if that fails
                async with self.session() as client:
                    await client.log_out()
            except ToolError:
                pass
        await self.close()
        self.srv.core.secrets.delete(SESSION)
        self.srv.core.secrets.delete(HASH)
        self.srv.db.kv_set("telegram_login", None)

    def section(self) -> dict:
        return {"connected": self.connected(), "login": self.srv.db.kv_get("telegram_login"),
                "pending": self.login["step"] if self.login else None,
                "api_id": self.srv.db.kv_get("telegram_api_id") or "", "has_hash": bool(self.srv.core.secrets.get(HASH))}


def setup(srv) -> None:
    tg = Telegram(srv)
    srv.telegram = tg
    srv.closers.append(tg.close)
    reg = srv.core.registry

    async def read(ctx, method: str, params: dict | None = None):
        if method not in READS:
            raise ToolError(f"telegram.read only reads: {', '.join(READS)}.")
        return await tg.read(method, params or {})

    async def send(ctx, chat: str, text: str, reply_to: int = 0, where: str = "", quoted: str = ""):
        return await tg.send(chat, text, reply_to)

    async def send_detail(args: dict) -> dict:
        fields = {"To": args.get("where") or args.get("chat", "")}
        if args.get("reply_to"):
            fields["Replying to"] = args.get("quoted") or f"message {args['reply_to']}"
        return {"fields": fields, "body": args.get("text", "")}

    reg.add(CoreTool("telegram.read", "read", read, describe="Read Telegram", untrusted=True, limits=("method",)))
    reg.add(CoreTool("telegram.send", "send", send, describe="Send a Telegram message to {where}", limits=("chat",), detail=send_detail))

    async def done(step: str) -> JSONResponse:
        srv.bus.publish("accounts")
        return JSONResponse({"step": step})

    async def start_login(req: Request):
        d = await req.json()
        await tg.send_code(d.get("api_id", ""), d.get("api_hash", ""), d.get("phone", ""))
        return await done("code")

    async def verify(req: Request):
        d = await req.json()
        return await done(await tg.verify(str(d.get("code") or ""), str(d.get("password") or "")))

    async def sign_out(req: Request):
        await tg.sign_out()
        return await done("out")

    srv.routes_extra += [Route("/api/accounts/telegram/code", start_login, methods=["POST"]),
                         Route("/api/accounts/telegram/verify", verify, methods=["POST"]),
                         Route("/api/accounts/telegram", sign_out, methods=["DELETE"])]
    srv.account_sections.append(lambda: {"telegram": tg.section()})
