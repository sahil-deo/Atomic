"""Tool routing: offer only the tools a request is about, because a 4B model chooses badly from many."""
from __future__ import annotations

import math
import re

from .tools import Group, ModelTool

_WORD = re.compile(r"[a-z0-9]+")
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
        if " " in k:
            if f" {k} " in low:
                return True
        elif stem(k) in toks:
            return True
    return False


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


def route(text: str, groups: list[Group], *, on_screen: list[str] = (), used: list[str] = (), max_tools: int = 8,
          threshold: float = 1.2, few: int = 4, strong: float = 3.0) -> list[ModelTool]:
    """Pick tools for one request. Returns them in a stable order (by group, then tool order)."""
    prio: dict[str, int] = {}
    for g in groups:
        if named(g, text):
            prio[g.id] = 3
    for gid in on_screen:
        prio.setdefault(gid, 2)
    for gid in used:
        prio.setdefault(gid, 1)
    scores = score_tools(text, groups)
    own = score_tools(text, groups, with_group=False)   # within an app, what tells its tools apart
    if prio:
        cands = [(prio[g.id], own.get(t.name, 0), t) for g in groups if g.id in prio for t in g.tools]
        # A group only on screen or used earlier contributes tools the request is actually about;
        # if nothing matched at all, fall back to the tools on screen so short titles ("General Todo") still work.
        cands = [c for c in cands if c[0] == 3 or c[1] > 0]
        if not cands:
            cands = _best(groups, scores, threshold, few)
        if not cands:
            cands = [(prio[g.id], 0, t) for g in groups if prio.get(g.id) == 2 for t in g.tools]
    else:
        cands = _best(groups, scores, threshold, few)
    cands.sort(key=lambda c: (-c[0], -c[1], c[2].order))
    # A request that clearly names one action ("snooze", "delete") drops the clearly weaker tools: fewer choices, better picks.
    best = max((c[1] for c in cands), default=0)
    if best >= strong:
        cands = [c for c in cands if c[1] >= best * 0.5]
    picked = [c[2] for c in cands[:max_tools]]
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
