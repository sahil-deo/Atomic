"""Checks against the ways small models fail: loops, narration, and answers no tool backs up."""
from __future__ import annotations

import json
import re

_SENT = re.compile(r"[^.!?\n]{20,}[.!?\n]")


def repeating(text: str) -> bool:
    """True when the tail of a streaming reply has started to loop."""
    if len(text) < 60:
        return False
    tail = text[-600:]
    # A short unit repeated back to back: "lalala...", "| | | |", "1. 1. 1. 1."
    for size in range(1, 41):
        unit = tail[-size:]
        if not unit.strip():
            continue
        need = max(4, 48 // size)
        if len(tail) >= size * need and tail.endswith(unit * need):
            return True
    # The same sentence three times.
    counts: dict[str, int] = {}
    for s in _SENT.findall(text[-4000:]):
        key = " ".join(s.lower().split())
        counts[key] = counts.get(key, 0) + 1
        if counts[key] >= 3:
            return True
    return False


_NARRATE = re.compile(r"\b(i'll|i will|let me|i'm going to|i am going to|i can now|next,? i)\b.{0,80}\b("
                      r"check|look|search|find|list|open|create|add|send|read|fetch|run|move|delete|schedule|remind|get|update|save|close|put)\b",
                      re.I | re.S)


_REFUSE = re.compile(
    r"\b(i\s+(?:cannot|can't|do not|don't|am unable to)\b.{0,90}\b(tool|tools|available|access|search|web|research|browse|look up|fetch|open|app|panel))\b"
    r"|\b(?:not available to me|not a recognized app|no (?:specific )?(?:app|panel|tool))\b",
    re.I | re.S,
)


_FAKE_PAST = re.compile(r"(?:^|\n)\s*(?:[-*•]\s*)?(?:opened|searched(?:\s+for)?|checked|looked\s+up|found\s+no)\b", re.I)


def narrates(text: str) -> bool:
    """A reply that promises an action or fakes a past lookup instead of calling a tool."""
    return bool(_NARRATE.search(text[:400]) or _FAKE_PAST.search(text[:400]))


def refuses(text: str) -> bool:
    """A reply that falsely claims no tool is available."""
    return bool(_REFUSE.search(text[:500]))


_CLAIM = re.compile(r"\b(i(?:'ve| have)?|done[,:]?|successfully)\s+(created|added|sent|deleted|removed|moved|scheduled|saved|updated|archived|"
                    r"renamed|wrote|written|set up|booked|merged|closed)\b", re.I)
_QUOTED = re.compile(r"`([^`\n]{3,80})`|\"([^\"\n]{3,80})\"")
_URL = re.compile(r"https?://[^\s<>()\[\]\"'`]+")
_PATHLIKE = re.compile(r"(?<![\w/])((?:~|\.{1,2})?/?(?:[\w.-]+/)+[\w.-]+\.\w{1,6}|[\w-]+\.(?:py|js|md|txt|json|csv|pdf|docx|html|css|toml|yaml|yml))\b")


def unbacked(answer: str, user_text: str, calls: list[dict]) -> str | None:
    """Why the answer is not backed by tool results, or None if it is.

    calls: [{"name", "args", "ok", "effect", "content"}] from this run.
    """
    seen = user_text + "\n" + "\n".join(json.dumps(c.get("args", {})) + "\n" + str(c.get("content", "")) for c in calls)
    seen_l = seen.lower()
    if _CLAIM.search(answer) and not any(c["ok"] and c.get("effect") != "read" for c in calls):
        return "Your answer says a change was made, but no tool made one. Call the right tool, or say it was not done."
    if not calls:
        return None
    missing = []
    for m in _URL.finditer(answer):
        url = m.group(0).rstrip(".,;:)]")
        if url.lower() not in seen_l and url.lower().rstrip("/") not in seen_l:
            missing.append(url)
    no_urls = _URL.sub(" ", answer)
    for m in _PATHLIKE.finditer(no_urls):
        if m.group(1).lower() not in seen_l:
            missing.append(m.group(1))
    for m in _QUOTED.finditer(no_urls):
        s = (m.group(1) or m.group(2)).strip()
        if s.lower() not in seen_l and not re.fullmatch(r"[\w ]{0,12}", s):
            missing.append(s)
    if missing:
        return f"Your answer mentions {', '.join(missing[:3])}, which no tool returned. Answer only from the tool results."
    return None
