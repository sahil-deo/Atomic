"""Markdown to safe HTML: CommonMark plus tables, strikethrough, task lists and bare links.

HTML written inside the markdown is cut down to a few plain tags, so the result can go into a page as it is.
Addresses that are not on the web come out as data attributes for the page to resolve: `data-link` on links,
`data-src` on pictures. HTML comments are left out of the page and returned beside it.
"""
from __future__ import annotations

import re
from html import escape
from html.parser import HTMLParser

from markdown_it import MarkdownIt

_TAGS = {"br", "hr", "p", "div", "span", "center", "b", "strong", "i", "em", "u", "s", "del", "ins", "mark", "small", "sub", "sup", "kbd",
         "code", "pre", "blockquote", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "thead", "tbody", "tr", "th", "td",
         "details", "summary", "figure", "figcaption"}
_HIDDEN = {"script", "style"}   # what is inside these is not text
_WEB = re.compile(r"(https?:|mailto:)", re.I)
_PICTURE = re.compile(r"(https?:|data:image/(png|gif|jpeg|webp);)", re.I)
_TASK = re.compile(r"\[([ xX])\]\s+")


def _link(url: str) -> str:
    if _WEB.match(url):
        return f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer">'
    return f'<a href="#" data-link="{escape(url)}">'


def _picture(src: str, alt: str, size: dict | None = None) -> str:
    where = f'src="{escape(src)}" referrerpolicy="no-referrer"' if _PICTURE.match(src) else f'data-src="{escape(src)}"'
    sizes = "".join(f' {k}="{v}"' for k, v in (size or {}).items() if re.fullmatch(r"\d{1,4}%?", v or ""))
    return f'<img {where} alt="{escape(alt)}"{sizes}>'


class _Clean(HTMLParser):
    def __init__(self, notes: list[str]):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.notes = notes
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag in _HIDDEN:
            self.hidden = True
        elif tag == "img":
            self.out.append(_picture(a.get("src", ""), a.get("alt", ""), {k: a.get(k, "") for k in ("width", "height")}))
        elif tag == "a":
            self.out.append(_link(a.get("href", "")) if _parser.validateLink(a.get("href", "")) else "<a>")
        elif tag in _TAGS:
            self.out.append(f"<{tag}>")

    def handle_startendtag(self, tag, attrs):
        if tag not in _HIDDEN:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in _HIDDEN:
            self.hidden = False
        elif tag in _TAGS or tag == "a":
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.hidden:
            self.out.append(escape(data))

    def handle_comment(self, data):
        if data.strip():
            self.notes.append(data.strip())


def _html(self, tokens, idx, options, env) -> str:
    c = _Clean(env["notes"])
    c.feed(tokens[idx].content)
    c.close()
    return "".join(c.out)


def _image(self, tokens, idx, options, env) -> str:
    t = tokens[idx]
    return _picture(str(t.attrs.get("src", "")), self.renderInlineAsText(t.children or [], options, env))


def _link_open(self, tokens, idx, options, env) -> str:
    return _link(str(tokens[idx].attrs.get("href", "")))


def _tasks(state) -> None:
    """`- [x] done`: a tick in place of the bullet."""
    for i in range(2, len(state.tokens)):
        item, para, line = state.tokens[i - 2:i + 1]
        if item.type != "list_item_open" or para.type != "paragraph_open" or not line.children or line.children[0].type != "text":
            continue
        first = line.children[0]
        if m := _TASK.match(first.content):
            item.attrSet("class", "task")
            first.content = ("☐ " if m[1] == " " else "☑ ") + first.content[m.end():]


def _make() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": True, "linkify": True}).enable(["table", "strikethrough", "linkify"])
    md.linkify.set({"fuzzy_link": False})   # notes.md is a file here, not a site in Moldova
    md.core.ruler.push("tasks", _tasks)
    for name, rule in (("html_block", _html), ("html_inline", _html), ("image", _image), ("link_open", _link_open)):
        md.add_render_rule(name, rule)
    return md


_parser = _make()


def markdown_tokens(text: str) -> tuple[list, dict]:
    """The document as markdown-it tokens, and the link definitions markdown_html needs with any part of them."""
    env: dict = {}
    return _parser.parse(text, env), env


def markdown_html(tokens: list, env: dict) -> tuple[str, list[str]]:
    """Safe HTML for some whole blocks of a document, and the comments that were in them."""
    env = {**env, "notes": []}
    return _parser.renderer.render(tokens, _parser.options, env), env["notes"]
