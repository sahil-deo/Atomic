"""Telegram: your chats, messages, search, catch-up, sending, and alerts for private messages and mentions."""
from __future__ import annotations

from datetime import datetime, timedelta

from atomic.core.api import App, Setting, Tool, ToolError

TIMER = "check"
CHECK_MINUTES = 5
SELF = ("me", "myself", "saved", "saved messages")


async def _chats(h, limit: int = 200) -> list[dict]:
    return await h.call("telegram.read", method="chats", params={"limit": limit})


async def _find(h, chat: str) -> dict:
    """A chat by id, @username or name. Two chats that fit are never guessed between."""
    asked = (chat or "").strip()
    want = asked.lstrip("@#").lower()
    if not want:
        raise ToolError("Say which Telegram chat or person.")
    chats = await _chats(h, 500)
    if want in SELF:
        found = [c for c in chats if c["kind"] == "saved"]
    elif asked.startswith("@"):
        found = [c for c in chats if c["username"].lower() == want]
    else:
        # A bare word that is one person's username may still be another's first name, so both count.
        found = ([c for c in chats if c["id"] == want] or [c for c in chats if c["name"].lower() == want]
                 or [c for c in chats if want in c["name"].lower() or want == c["username"].lower()])
    if len(found) == 1:
        return found[0]
    if found:
        names = ", ".join(c["name"] + (f" (@{c['username']})" if c["username"] else f" (id {c['id']})") for c in found[:8])
        raise ToolError(f"Which one: {names}?")
    raise ToolError(f"There is no Telegram chat called {asked!r}.")


def _when(h, ts: float) -> str:
    return datetime.fromtimestamp(ts, h.now().tzinfo).strftime("%a %d %b %H:%M")


async def _messages(h, chat: dict, limit: int = 40, before: int = 0, hours: float = 0) -> list[dict]:
    found = await h.call("telegram.read", method="messages", params={"chat": chat["id"], "limit": limit, "before": before})
    since = (h.now() - timedelta(hours=float(hours))).timestamp() if hours else 0
    return [{**m, "when": _when(h, m["ts"])} for m in found if m["ts"] >= since]


async def list_chats(h) -> list[dict]:
    return [{**c, "last": c["last"] and {**c["last"], "when": _when(h, c["last"]["ts"])}} for c in await _chats(h)]


def render_chats(result: list[dict], args: dict) -> str:
    if not result:
        return "You have no Telegram chats."
    return "Your Telegram chats:\n" + "\n".join(
        f"- {c['name']}" + (f" ({c['unread']} unread)" if c["unread"] else "") for c in result[:40])


async def read_chat(h, chat: str, hours: float = 0, before: int = 0) -> dict:
    c = await _find(h, chat)
    return {"chat": c["name"], "id": c["id"], "kind": c["kind"], "can_send": c["can_send"],
            "messages": await _messages(h, c, before=before, hours=hours)}


async def open_chat(h, chat: str) -> dict:
    c = await _find(h, chat)
    await h.call("ui.open", panel="telegram", params={"chat": c["id"]})
    return {"opened": c["name"], "id": c["id"]}


def render_opened(result: dict, args: dict) -> str:
    return f"Opened the chat with {result['opened']}."


async def load_older(h, chat: str, before: int) -> dict:
    """Panel only: the page of messages before one already shown."""
    return await read_chat(h, chat, before=before)


async def search_messages(h, query: str, chat: str = "") -> list[dict]:
    if not query.strip():
        raise ToolError("Say what to search for.")
    params = {"query": query.strip(), "limit": 30}
    if chat:
        c = await _find(h, chat)
        params["chat"] = c["id"]
    found = await h.call("telegram.read", method="search", params=params)
    return [{**m, "when": _when(h, m["ts"]), "chat": m["chat"] or "Unknown chat"} for m in found]


def render_search(result: list[dict], args: dict) -> str:
    if not result:
        return f"No Telegram messages match {args.get('query', '')!r}."
    return "\n".join(f"- {m['chat']}, {m['from']}, {m['when']}: {(m['text'] or m['media'])[:200]}" for m in result[:15])


async def catch_up(h, hours: float = 24) -> dict:
    """Recent messages from unmuted chats, for the model to summarize. No render: the summary is the answer."""
    hours = float(hours or 24)
    since = (h.now() - timedelta(hours=hours)).timestamp()
    active = [c for c in await _chats(h) if not c["muted"] and c["kind"] != "saved" and c["last"] and c["last"]["ts"] >= since]
    active.sort(key=lambda c: (not c["mentions"], not (c["unread"] and c["kind"] == "private"), not c["unread"]))
    out = []
    for c in active[:8]:
        messages = await _messages(h, c, limit=15, hours=hours)
        if messages:
            out.append({"chat": c["name"], "unread": c["unread"], "messages": [
                {"from": m["from"], "when": m["when"], "text": (m["text"] or f"[{m['media']}]")[:300]} for m in messages]})
    return {"hours": hours, "chats_with_activity": len(active), "chats": out}


async def _send(h, chat: str, text: str, reply_to: int = 0, quoted: str = "") -> dict:
    c = await _find(h, chat)
    if not text.strip():
        raise ToolError("Say what to send.")
    if not c["can_send"]:
        raise ToolError(f"You cannot write in {c['name']}.")
    where = c["name"] + (f" (@{c['username']})" if c["username"] else "")
    r = await h.call("telegram.send", chat=c["id"], text=text.strip(), where=where, reply_to=reply_to, quoted=quoted)
    return {"sent_to": c["name"], "id": r["id"], "ts": str(int(r["ts"]))}


async def send_message(h, chat: str, text: str) -> dict:
    return await _send(h, chat, text)


async def reply_message(h, chat: str, message_id: int, text: str) -> dict:
    c = await _find(h, chat)
    near = await _messages(h, c, limit=1, before=int(message_id) + 1)
    if not near or near[-1]["id"] != int(message_id):
        raise ToolError("That message is not in this chat.")
    m = near[-1]
    return await _send(h, c["id"], text, reply_to=m["id"], quoted=f"{m['from']}: {(m['text'] or m['media'])[:160]}")


# alerts

async def check(h, payload: dict) -> None:
    """Every few minutes: notify about new private messages and mentions. The first run only marks where we are."""
    if not h.setting("alerts"):
        return
    try:
        chats = await _chats(h, 100)
    except ToolError:
        return   # not connected, or Telegram is unreachable: try again next time
    seen = await h.call("cache.get", key="seen")
    newest = max([c["last"]["ts"] for c in chats if c["last"]] + [seen or 0])
    await h.call("cache.put", key="seen", value=newest or h.now().timestamp())
    if seen is None:
        return
    fresh = [c for c in chats if c["last"] and c["last"]["ts"] > seen and not c["last"]["out"] and not c["muted"]
             and (c["mentions"] or (c["kind"] == "private" and c["unread"]))]
    fresh.sort(key=lambda c: c["last"]["ts"])
    for c in fresh[-3:]:
        await h.call("notify", title=f"Telegram: {c['name']}", text=c["last"]["text"][:200])
    if len(fresh) > 3:
        await h.call("notify", title="Telegram", text=f"{len(fresh) - 3} more chats have new messages.")


async def start(h) -> None:
    if not await h.call("schedule.get", key=TIMER):
        await h.call("schedule.set", key=TIMER, schedule={"every_minutes": CHECK_MINUTES, "skip_missed": True}, payload={})


CHAT = {"type": "string", "description": "a person's name, group name or @username"}

APP = App(
    id="telegram",
    name="Telegram",
    category="Communication",
    icon="telegram",
    description="Telegram chats, groups and channels: read, search, catch up and send as you.",
    keywords=("telegram", "tg", "saved messages"),
    private=True,
    uses={"ui.open": {"panel": ["telegram"]}, "telegram.read": {}, "telegram.send": {}, "cache.get": {}, "cache.put": {}, "notify": {},
          "schedule.get": {}, "schedule.set": {}},
    tools=[
        Tool("list_chats", "List your Telegram chats with unread counts.", list_chats, render=render_chats, cache=True),
        Tool("read_chat", "Read recent messages in one Telegram chat.", read_chat,
             {"chat": CHAT, "hours": {"type": "number", "description": "only the last N hours"}}, ("chat",)),
        Tool("open_chat", "Open one Telegram chat on screen in the Telegram panel.", open_chat,
             {"chat": {"type": "string", "description": "the person or group"}}, ("chat",), render=render_opened),
        Tool("search_messages", "Search Telegram messages for words.", search_messages,
             {"query": {"type": "string"}, "chat": CHAT}, ("query",), render=render_search),
        Tool("catch_up", "Gather recent messages across Telegram chats to summarize what you missed.", catch_up,
             {"hours": {"type": "number", "description": "how far back; default 24"}}),
        Tool("send_message", "Send a Telegram message to a person or group.", send_message,
             {"chat": CHAT, "text": {"type": "string"}}, ("chat", "text")),
        Tool("reply_message", "Reply to one Telegram message.", reply_message,
             {"chat": CHAT, "message_id": {"type": "integer", "description": "id of the message"}, "text": {"type": "string"}},
             ("chat", "message_id", "text")),
        Tool("load_older", "Messages before one already shown.", load_older,
             {"chat": CHAT, "before": {"type": "integer"}}, ("chat", "before"), model=False),
    ],
    settings=[Setting("alerts", "Notify me about private messages and mentions", "bool", True)],
    on_start=start,
    on_timer=check,
)
