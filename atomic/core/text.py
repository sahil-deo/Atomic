"""Text helpers for apps: main text from a web page, splitting into passages, and BM25 ranking. Pure functions."""
from __future__ import annotations

import math
import re
from html.parser import HTMLParser

_SKIP = {"script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg", "button", "iframe", "template"}
_BLOCK = {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "td", "th", "dd", "dt", "div", "section", "article", "br", "tr"}


class _Extract(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.parts: list[str] = []
        self.title = ""
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self.skip += 1
        elif tag == "title":
            self.in_title = True
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP and self.skip:
            self.skip -= 1
        elif tag == "title":
            self.in_title = False
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)


def extract_text(html: str, short_lines: bool = False) -> tuple[str, str]:
    """(title, main text) of an HTML page: scripts, menus and footers dropped, short lines (menus, buttons) removed.
    `short_lines` keeps those, for text where every line counts, such as mail."""
    p = _Extract()
    try:
        p.feed(html)
    except Exception:
        pass
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in "".join(p.parts).split("\n")]
    keep = [ln for ln in lines if (short_lines and ln) or len(ln) > 40 or (ln.endswith((".", ":", "?")) and len(ln) > 15)]
    return re.sub(r"\s+", " ", p.title).strip(), "\n".join(keep)


def passages(text: str, size: int = 700) -> list[str]:
    """Split text into passages of about `size` characters at paragraph and sentence breaks."""
    out, cur = [], ""
    for para in text.split("\n"):
        for sent in re.split(r"(?<=[.!?])\s+", para):
            if len(cur) + len(sent) > size and cur:
                out.append(cur.strip())
                cur = ""
            cur += sent + " "
        if len(cur) > size * 0.6:
            out.append(cur.strip())
            cur = ""
    if cur.strip():
        out.append(cur.strip())
    return out


_WORD = re.compile(r"[a-z0-9]+")
_STOP = set("a an the of to in on at for and or is are was were be been it this that with as by from what who when where why how which "
            "do does did i you he she we they my your its their".split())


def _tok(s: str) -> list[str]:
    return [w for w in _WORD.findall(s.lower()) if w not in _STOP]


def bm25(query: str, docs: list[str], k1: float = 1.4, b: float = 0.75) -> list[float]:
    """BM25 score of each doc for the query."""
    q = set(_tok(query))
    toks = [_tok(d) for d in docs]
    n = len(docs) or 1
    avg = sum(len(t) for t in toks) / n or 1
    df: dict[str, int] = {}
    for t in toks:
        for w in set(t):
            df[w] = df.get(w, 0) + 1
    scores = []
    for t in toks:
        s = 0.0
        for w in q:
            tf = t.count(w)
            if tf:
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(t) / avg))
        scores.append(s)
    return scores
