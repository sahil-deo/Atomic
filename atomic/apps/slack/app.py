"""Slack: channels, messages, threads, search, catch-up, posting, and alerts for mentions and direct messages."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from atomic.core.api import App, Setting, Tool, ToolError

TIMER = "check"
CHECK_MINUTES = 5
TYPES = "public_channel,private_channel,mpim,im"


async def _me(h) -> str:
    return (await h.call("slack.read", method="auth.test"))["user_id"]


async def _user(h, uid: str) -> str:
    if not uid:
        return "app"
    cached = await h.call("cache.get", key=f"user:{uid}", max_age=86400)
    if cached:
        return cached
    u = (await h.call("slack.read", method="users.info", params={"user": uid}))["user"]
    name = (u.get("profile") or {}).get("display_name") or u.get("real_name") or u.get("name") or uid
    await h.call("cache.put", key=f"user:{uid}", value=name)
    return name


async def _text(h, text: str) -> str:
    """Slack markup to plain text: <@U1> becomes @name, links keep their address."""
    for uid in set(re.findall(r"<@([A-Z0-9]+)(?:\|[^>]*)?>", text)):
        text = re.sub(rf"<@{uid}(?:\|[^>]*)?>", "@" + await _user(h, uid), text)
    text = re.sub(r"<#[A-Z0-9]+\|([^>]*)>", r"#\1", text)
    text = re.sub(r"<!(channel|here|everyone)[^>]*>", r"@\1", text)
    text = re.sub(r"<([^>|]+)\|([^>]+)>", r"\2 (\1)", text)
    text = re.sub(r"<([^>]+)>", r"\1", text)
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def _when(h, ts: str) -> str:
    return datetime.fromtimestamp(float(ts), h.now().tzinfo).strftime("%a %d %b %H:%M")


async def _message(h, m: dict) -> dict:
    raw = m.get("text") or ""
    at = datetime.fromtimestamp(float(m["ts"]), h.now().tzinfo)
    return {"ts": m["ts"], "when": _when(h, m["ts"]), "day": at.strftime("%A, %d %B"), "time": at.strftime("%H:%M"),
            "from": await _user(h, m["user"]) if m.get("user") else m.get("username") or "app",
            "text": (await _text(h, raw))[:1500], "replies": m.get("reply_count", 0),
            "mentions": [await _user(h, u) for u in dict.fromkeys(re.findall(r"<@([A-Z0-9]+)", raw))]}


async def list_people(h) -> list[dict]:
    """Panel only: who can be @mentioned. Also used to turn @names into real mentions when sending."""
    cached = await h.call("cache.get", key="people", max_age=3600)
    if cached:
        return cached
    out, cursor = [], ""
    for _ in range(10):
        params = {"limit": 200, **({"cursor": cursor} if cursor else {})}
        data = await h.call("slack.read", method="users.list", params=params)
        for u in data.get("members", []):
            if u.get("deleted") or u.get("is_bot") or u["id"] == "USLACKBOT":
                continue
            profile = u.get("profile") or {}
            real = u.get("real_name") or profile.get("real_name") or u.get("name") or u["id"]
            out.append({"id": u["id"], "name": profile.get("display_name") or real, "real_name": real, "handle": u.get("name", "")})
        cursor = (data.get("response_metadata") or {}).get("next_cursor") or ""
        if not cursor:
            break
    out.sort(key=lambda p: p["name"].lower())
    await h.call("cache.put", key="people", value=out)
    return out


async def _mentions(h, text: str) -> dict:
    """{name written after @: user id}. A name two people share is left as plain text."""
    if not re.search(r"(?<![\w@])@\w", text):
        return {}
    ids: dict[str, set] = {}
    shown: dict[str, str] = {}
    for p in await list_people(h):
        for name in (p["name"], p["real_name"], p["handle"]):
            if name and re.search(rf"(?<![\w@])@{re.escape(name)}(?!\w)", text, re.IGNORECASE):
                ids.setdefault(name.lower(), set()).add(p["id"])
                shown[name.lower()] = name
    return {shown[k]: v.pop() for k, v in ids.items() if len(v) == 1}


async def _conversations(h) -> list[dict]:
    out, cursor = [], ""
    for _ in range(5):   # up to 1000 conversations
        params = {"types": TYPES, "exclude_archived": "true", "limit": 200}
        if cursor:
            params["cursor"] = cursor
        data = await h.call("slack.read", method="conversations.list", params=params)
        for c in data.get("channels", []):
            if c.get("is_channel") and not c.get("is_member"):
                continue
            if c.get("is_im"):
                out.append({"id": c["id"], "name": await _user(h, c.get("user", "")), "kind": "dm"})
            elif c.get("is_mpim"):   # Slack names these mpdm-ann--bob--cat-1
                people = re.sub(r"^mpdm-|-\d+$", "", c.get("name", c["id"])).replace("--", ", ")
                out.append({"id": c["id"], "name": people, "kind": "group"})
            else:
                out.append({"id": c["id"], "name": c.get("name", c["id"]), "kind": "channel", "private": bool(c.get("is_private"))})
        cursor = (data.get("response_metadata") or {}).get("next_cursor") or ""
        if not cursor:
            break
    return out


async def _find(h, channel: str) -> dict:
    """A conversation by id, #name or a person's name."""
    want = (channel or h.setting("default_channel") or "").strip().lstrip("#@").lower()
    if not want:
        raise ToolError("Say which channel or person (or set a default channel in Settings, Apps).")
    convs = await _conversations(h)
    for c in convs:
        if want in (c["id"].lower(), c["name"].lower()):
            return c
    near = [c for c in convs if want in c["name"].lower()]
    if len(near) == 1:
        return near[0]
    if near:
        raise ToolError(f"Which one: {', '.join(c['name'] for c in near[:8])}?")
    raise ToolError(f"You are not in a Slack channel or chat called {channel!r}.")


def _label(c: dict) -> str:
    return f"#{c['name']}" if c["kind"] == "channel" else c["name"]


async def _history(h, c: dict, hours: float | None = None, limit: int = 30) -> list[dict]:
    params = {"channel": c["id"], "limit": limit}
    if hours:
        params["oldest"] = f"{(h.now() - timedelta(hours=float(hours))).timestamp():.6f}"
    data = await h.call("slack.read", method="conversations.history", params=params)
    return [await _message(h, m) for m in reversed(data.get("messages", []))]


async def list_channels(h) -> list[dict]:
    return sorted(await _conversations(h), key=lambda c: (c["kind"] != "channel", c["name"].lower()))


def render_channels(result: list[dict], args: dict) -> str:
    if not result:
        return "You are not in any Slack channels."
    return "Your Slack conversations:\n" + "\n".join(f"- {_label(c)}" for c in result[:60])


async def read_channel(h, channel: str = "", hours: float = 0) -> dict:
    c = await _find(h, channel)
    return {"channel": _label(c), "id": c["id"], "messages": await _history(h, c, hours or None)}


async def open_channel(h, channel: str = "", ts: str = "") -> dict:
    c = await _find(h, channel)
    await h.call("ui.open", panel="slack", params={"channel": c["id"], "ts": ts})
    return {"opened": _label(c), "id": c["id"]}


def render_opened(result: dict, args: dict) -> str:
    return f"Opened {result['opened']}."


async def read_thread(h, channel: str, ts: str) -> dict:
    c = await _find(h, channel)
    data = await h.call("slack.read", method="conversations.replies", params={"channel": c["id"], "ts": ts, "limit": 50})
    return {"channel": _label(c), "id": c["id"], "ts": ts, "messages": [await _message(h, m) for m in data.get("messages", [])]}


async def _search(h, query: str, count: int = 20) -> list[dict]:
    data = await h.call("slack.read", method="search.messages",
                        params={"query": query, "count": count, "sort": "timestamp", "sort_dir": "desc"})
    out = []
    for m in (data.get("messages") or {}).get("matches", []):
        ch = m.get("channel") or {}
        name = await _user(h, ch.get("name", "")) if ch.get("is_im") else f"#{ch.get('name', '?')}"
        out.append({**await _message(h, m), "channel": name, "channel_id": ch.get("id", ""), "url": m.get("permalink", "")})
    return out


async def search_messages(h, query: str) -> list[dict]:
    if not query.strip():
        raise ToolError("Say what to search for.")
    return await _search(h, query.strip())


def render_search(result: list[dict], args: dict) -> str:
    if not result:
        return f"No Slack messages match {args.get('query', '')!r}."
    return "\n".join(f"- {m['channel']}, {m['from']}, {m['when']}: {m['text'][:200]}" for m in result[:15])


async def catch_up(h, hours: float = 24) -> dict:
    """Recent messages from the watched channels, for the model to summarize. No render: the summary is the answer."""
    names = [n.strip() for n in (h.setting("watch_channels") or "").split(",") if n.strip()]
    if names:
        chosen = [await _find(h, n) for n in names[:8]]
    else:
        chosen = [c for c in await _conversations(h) if c["kind"] == "channel"][:8]
    out = []
    for c in chosen:
        messages = await _history(h, c, hours or 24, limit=15)
        if messages:
            out.append({"channel": _label(c), "messages": [{k: m[k] for k in ("from", "when", "text")} | {"text": m["text"][:300]} for m in messages]})
    return {"hours": hours or 24, "looked_at": [_label(c) for c in chosen], "channels": out}


async def send_message(h, channel: str, text: str) -> dict:
    c = await _find(h, channel)
    if not text.strip():
        raise ToolError("Say what to send.")
    r = await h.call("slack.send", channel=c["id"], text=text.strip(), where=_label(c), mentions=await _mentions(h, text))
    return {"sent_to": _label(c), **({"ts": r["ts"]} if r.get("ts") else {})}


async def react_message(h, channel: str, ts: str, emoji: str) -> dict:
    name = emoji.strip().strip(":")
    if not name:
        raise ToolError("Say which emoji, like thumbsup or eyes.")
    c = await _find(h, channel)
    await h.call("slack.react", channel=c["id"], ts=ts, emoji=name, where=_label(c))
    return {"reacted": name, "in": _label(c)}


async def reply_thread(h, channel: str, ts: str, text: str) -> dict:
    c = await _find(h, channel)
    if not text.strip():
        raise ToolError("Say what to reply.")
    await h.call("slack.send", channel=c["id"], text=text.strip(), thread_ts=ts, where=_label(c),
                 mentions=await _mentions(h, text))
    return {"replied_in": _label(c)}


# alerts

async def check(h, payload: dict) -> None:
    """Every few minutes: notify about new mentions and direct messages. The first run only marks where we are."""
    if not h.setting("alerts"):
        return
    try:
        me = await _me(h)
        found = {}
        for query in (f"<@{me}>", "to:me"):
            for m in await _search(h, query):
                found[(m["channel_id"], m["ts"])] = m
    except ToolError:
        return   # not connected, or Slack is unreachable: try again next time
    seen = await h.call("cache.get", key="seen")
    newest = max([float(m["ts"]) for m in found.values()] + [seen or 0])
    if seen is None:
        await h.call("cache.put", key="seen", value=newest or h.now().timestamp())
        return
    mine = await _user(h, me)
    fresh = sorted((m for m in found.values() if float(m["ts"]) > seen and m["from"] != mine), key=lambda m: float(m["ts"]))
    await h.call("cache.put", key="seen", value=newest)
    for m in fresh[-3:]:
        await h.call("notify", title=f"Slack: {m['from']} in {m['channel']}", text=m["text"][:200])
    if len(fresh) > 3:
        await h.call("notify", title="Slack", text=f"{len(fresh) - 3} more new mentions and messages.")


async def start(h) -> None:
    if not await h.call("schedule.get", key=TIMER):
        await h.call("schedule.set", key=TIMER, schedule={"every_minutes": CHECK_MINUTES, "skip_missed": True}, payload={})


CHANNEL = {"type": "string", "description": "channel name like general, or a person's name"}
TS = {"type": "string", "description": "the ts of the thread's first message"}

APP = App(
    id="slack",
    name="Slack",
    category="Communication",
    icon="slack",
    description="Slack channels, direct messages, threads, search, catch-up and posting.",
    keywords=("slack", "channel", "channels", "dm", "dms", "workspace", "thread", "mention", "mentions", "catch up"),
    private=True,
    uses={"ui.open": {"panel": ["slack"]}, "slack.read": {}, "slack.send": {}, "slack.react": {}, "cache.get": {}, "cache.put": {}, "notify": {},
          "schedule.get": {}, "schedule.set": {}},
    tools=[
        Tool("list_channels", "List your Slack channels and chats.", list_channels, render=render_channels, cache=True),
        Tool("read_channel", "Read recent messages in one Slack channel or chat.", read_channel,
             {"channel": CHANNEL, "hours": {"type": "number", "description": "only the last N hours"}}),
        Tool("open_channel", "Open one Slack channel or chat on screen in the Slack panel.", open_channel,
             {"channel": CHANNEL, "ts": TS}, ("channel",), render=render_opened),
        Tool("read_thread", "Read the replies in a Slack thread.", read_thread, {"channel": CHANNEL, "ts": TS}, ("channel", "ts")),
        Tool("search_messages", "Search Slack messages for words.", search_messages, {"query": {"type": "string"}}, ("query",),
             render=render_search),
        Tool("catch_up", "Gather recent messages across Slack channels to summarize what you missed.", catch_up,
             {"hours": {"type": "number", "description": "how far back; default 24"}}),
        Tool("send_message", "Send a Slack message to a channel or person.", send_message,
             {"channel": CHANNEL, "text": {"type": "string"}}, ("channel", "text")),
        Tool("reply_thread", "Reply in a Slack thread.", reply_thread,
             {"channel": CHANNEL, "ts": TS, "text": {"type": "string"}}, ("channel", "ts", "text")),
        Tool("react_message", "Add an emoji reaction to a Slack message.", react_message,
             {"channel": CHANNEL, "ts": TS, "emoji": {"type": "string", "description": "emoji name, like thumbsup or eyes"}},
             ("channel", "ts", "emoji")),
        Tool("list_people", "People in your workspace.", list_people, model=False),
    ],
    settings=[
        Setting("default_channel", "Default channel", "text", ""),
        Setting("watch_channels", "Channels to catch up on (comma separated; empty for the first 8)", "text", ""),
        Setting("alerts", "Notify me about mentions and direct messages", "bool", True),
    ],
    on_start=start,
    on_timer=check,
)
