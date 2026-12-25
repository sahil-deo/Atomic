"""Tool routing: offer only the tools a request is about, because a 4B model chooses badly from many."""
from __future__ import annotations

import math
import re
from dataclasses import replace

from .tools import Group, ModelTool

_WORD = re.compile(r"[a-z0-9]+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
STOP = set("a an as the to of in on at for and or is are be me my i you it this that with from by can could would please "
           "what whats do does how should will just some any all up out about into over your our we us".split())


def stem(w: str) -> str:
    for suf in ("ings", "ing", "ied", "ies", "ed", "es", "s"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf in ("ied", "ies") else "")
    return w


def words(text: str) -> list[str]:
    return [stem(w) for w in _WORD.findall(text.lower().replace("_", " ")) if w not in STOP]


def named(group: Group, text: str) -> bool:
    """The request names this app or server: its id, name or one of its keywords."""
    low = " " + " ".join(_WORD.findall(text.lower())) + " "
    toks = set(words(text))
    for k in (group.id, group.name, *group.keywords):
        k = k.lower().strip()
        if not k:
            continue
        if "-" in k:
            if k in text.lower():
                return True
        elif " " in k:
            if f" {k} " in low:
                return True
        elif stem(k) in toks:
            return True
    return False


def web_search(group: Group) -> bool:
    """A server that searches the web: where to look when no app is about the request."""
    toks = set(words(f"{group.name} {group.description} {' '.join(group.keywords)}"))
    return {"web", "search"} <= toks


def _doc(t: ModelTool, g: Group, with_group: bool) -> list[str]:
    own = f"{t.name.split('_', 1)[-1]} {t.description}"
    return words(f"{own} {g.name} {' '.join(g.keywords)}" if with_group else own)


def score_tools(text: str, groups: list[Group], with_group: bool = True) -> dict[str, float]:
    """BM25-ish overlap between the request and each tool's name and description (and its group's name and keywords)."""
    q = set(words(text))
    docs = {t.name: _doc(t, g, with_group) for g in groups for t in g.tools}
    n = len(docs) or 1
    df: dict[str, int] = {}
    for d in docs.values():
        for w in set(d):
            df[w] = df.get(w, 0) + 1
    avg = sum(len(d) for d in docs.values()) / n if docs else 1
    out = {}
    for name, d in docs.items():
        s = 0.0
        for w in q:
            tf = d.count(w)
            if not tf:
                continue
            idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            s += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(d) / avg))
        out[name] = s
    return out


# A command written out in the request ("cd x && python3 y.py"): the terminal must be offered, whatever else matches.
_COMMAND = re.compile(r"^\s*(?:\$ |cd |\./|~/|(?:python3?|pip3?|node|npm|npx|uv|git|bash|sh|make|docker|cargo|brew|curl) \S)|\S && \S", re.M)


# Item openers would crowd out the other tools, and "open the reminders panel" is the interface's job, not theirs.
_SHOW = re.compile(r"\b(open|show|view|display|pull up|bring up|go to|jump to|take me to)\b", re.I)
_LAYOUT = re.compile(r"\b(panel|tab|layout)\b", re.I)
_WHERE = re.compile(r"\b(in|on)\s+(the\s+)?(\w+\s+)?(panel|tab|app)\b", re.I)   # "…in the mail panel" says where, not what


def wants_item(text: str) -> bool:
    """The request asks to see something, and that something is not a panel, tab or layout."""
    return bool(_SHOW.search(text)) and not _LAYOUT.search(_WHERE.sub(" ", text))


def last_app(rows: list[dict]) -> str | None:
    """The app the conversation last worked with: what "open the first one" is about."""
    for r in reversed(rows):
        for call in reversed((r.get("data") or {}).get("tool_calls") or []):
            group = call["name"].split("_", 1)[0]
            if group == "ui":
                args = call.get("arguments") or {}
                group = str(args.get("panel") or args.get("app") or "").lower()
            if group and group not in ("tools", "memory", "skills", "chat", "settings"):
                return {"mail": "gmail", "email": "gmail", "calendar": "gcal"}.get(group, group)
    return None


def route(text: str, groups: list[Group], *, on_screen: list[str] = (), used: list[str] = (), max_tools: int = 8,
          threshold: float = 1.2, few: int = 4, strong: float = 3.0) -> list[ModelTool]:
    """Pick tools for one request across all groups. Returns them in a stable order (by group, then tool order)."""
    text = _EMAIL.sub(" ", text)   # "sam@gmail.com" names a person, not the Gmail app
    groups = [g for g in groups if not g.named_only or named(g, text)]
    named_groups = [g for g in groups if named(g, text)]
    follow_up = []
    if wants_item(text):
        # No app named: the item is in the one just used, else in one on screen.
        if all(g.id == "ui" for g in named_groups):
            about = [a for a in used if any(g.id == a for g in groups)] or list(on_screen)
            follow_up = [t for a in about for g in groups if g.id == a for t in g.tools if t.opens]
    else:
        groups = [replace(g, tools=[t for t in g.tools if not t.opens]) for g in groups]
        named_groups = [g for g in groups if named(g, text)]
    scores = score_tools(text, groups)
    own = score_tools(text, groups, with_group=False)   # within an app, what tells its tools apart
    if named_groups:
        cands = [(3, own.get(t.name, 0), t) for g in named_groups for t in g.tools]
    else:
        best = _best(groups, scores, threshold, max_tools)
        on_set = set(on_screen)
        on_cands = [(2, max(scores.get(t.name, 0), own.get(t.name, 0)), t)
                    for g in groups if g.id in on_set for t in g.tools if own.get(t.name, 0) > 0]
        if on_cands:
            best_on = max(c[1] for c in on_cands)
            cands = on_cands + [(1, c[1], c[2]) for c in best if c[1] > best_on * 1.5 and c[2].group not in on_set]
        elif best:
            cands = [(1, c[1], c[2]) for c in best]
        else:
            cands = [(3, 0, t) for g in groups if web_search(g) for t in g.tools]
            cands += [(2, 0, t) for g in groups if g.id in on_set and not web_search(g) for t in g.tools]
    cands.sort(key=lambda c: (-c[0], -c[1], c[2].order))
    # A request that clearly names one action ("snooze", "delete") drops the clearly weaker tools: fewer choices, better picks.
    top = max((c[1] for c in cands), default=0)
    if top >= strong:
        cands = [c for c in cands if c[1] >= top * 0.5]
    picked = [c[2] for c in cands[:max_tools]]
    if _COMMAND.search(text):
        shell = [t for g in groups if g.id == "terminal" for t in g.tools if t not in picked]
        picked = shell + picked[:max_tools - len(shell)]
    # "open X from Sam in the mail panel" asks for an item: beside "panel", a small model picks the interface's focus tool instead.
    if wants_item(text) and _WHERE.search(text) and not re.search(r"\b(settings|chat)\b", text, re.I):
        if follow_up or any(t.opens for t in picked):
            picked = [t for t in picked if t.group != "ui"]
    extra = [t for t in follow_up if t not in picked]
    if extra:
        picked = extra + picked[:max_tools - len(extra)]
    gorder = {g.id: i for i, g in enumerate(groups)}
    picked.sort(key=lambda t: (gorder.get(t.group, 99), t.order))
    return picked


def _best(groups, scores, threshold, few):
    ranked = sorted(((0, s, t) for g in groups for t in g.tools if (s := scores.get(t.name, 0)) >= threshold),
                    key=lambda c: -c[1])
    return ranked[:few]


def rank_for_dropping(tools: list[ModelTool], text: str, groups: list[Group]) -> list[ModelTool]:
    """Lowest-ranked first, for fitting the context."""
    scores = score_tools(text, groups)
    return sorted(tools, key=lambda t: scores.get(t.name, 0))
