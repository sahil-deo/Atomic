"""What rules and agents watch: GitHub issues and pull requests, email, Slack and Telegram. One place that knows how to look.

  when: {"type": "github_issue" | "github_pr" | "email" | "slack_message" | "telegram_message", "repo", "from", "account", "channel"}
Each caller keeps its own record of what it has already seen.
"""
from __future__ import annotations


def source(when: dict) -> tuple[str, dict]:
    """The app tool that lists what is watched, and its arguments."""
    if when["type"] in ("github_issue", "github_pr"):
        tool = "github_list_prs" if when["type"] == "github_pr" else "github_list_issues"
        return tool, {"repo": when["repo"]} if when["repo"] else {}
    if when["type"] == "email":
        args = {"sender": when["from"]} if when["from"] else {}
        return "gmail_search_mail", {**args, "account": when["account"]} if when.get("account") else args
    if when["type"] == "telegram_message":
        return "telegram_read_chat", {"chat": when["channel"]}
    return "slack_read_channel", {"channel": when["channel"]}


def item_key(when: dict, item: dict) -> str:
    field = {"github_issue": "number", "github_pr": "number", "email": "id", "slack_message": "ts", "telegram_message": "id"}[when["type"]]
    return f"{field}:{item[field]}"


def headline(when: dict, item: dict) -> str:
    if when["type"] in ("github_issue", "github_pr"):
        return f"#{item['number']} {item.get('title', '')} (by {item.get('author') or 'unknown'})"
    if when["type"] == "email":
        to = f" (to {item['account']})" if item.get("account") else ""
        return f"{item.get('subject', '')} — {item.get('from', '')}{to}"
    return f"{item.get('from', '')}: {item.get('text') or item.get('media', '')}"[:200]


def accounts(srv, when: dict) -> list[str]:
    """The addresses behind "all accounts" (*); empty for one account or the main one."""
    if when.get("account") != "*":
        return []
    return [x["email"] for x in srv.db.kv_get("google_accounts", [])]


async def call(srv, tool: str, args: dict, run):
    app, name = tool.split("_", 1)
    value, _ = await srv.core.call_app_tool(app, name, args, run=run)
    return value


async def look(srv, when: dict, new_run, thread: str = "") -> list[dict]:
    """What is there now, newest first. new_run makes the run each read happens in; thread adds a Slack thread."""
    kind = when["type"]
    everyone = accounts(srv, when)
    if everyone:
        found = []
        for email in everyone:
            found += await call(srv, *source({**when, "account": email}), new_run())
        return sorted(found, key=lambda m: m.get("ts", 0), reverse=True)
    result = await call(srv, *source(when), new_run())
    if kind in ("github_issue", "github_pr"):
        return result["issues" if kind == "github_issue" else "pulls"]
    if kind == "email":
        return result
    messages = result["messages"]
    if kind == "telegram_message":   # what you wrote is not news, except in your own notes
        return [m for m in reversed(messages) if result["kind"] == "saved" or not m["out"]]
    if thread:
        replies = (await call(srv, "slack_read_thread", {"channel": when["channel"], "ts": thread}, new_run()))["messages"]
        messages = sorted({m["ts"]: m for m in [*messages, *replies]}.values(), key=lambda m: float(m["ts"]))
    return list(reversed(messages))
