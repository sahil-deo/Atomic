"""Web: research a question and read pages. The research pipeline runs in code so the model never browses step by step.

1. The model writes one to three search queries. 2. Code searches, fetches the top few pages and extracts the main text.
3. Code ranks passages against the question (BM25). 4. The best few passages return with URL and date.
5. The model answers from them and cites URLs (the loop sends back an answer naming a URL no passage had).
Pages are cached by URL with their fetch date.
"""
from __future__ import annotations

import asyncio
import hashlib
from urllib.parse import urlparse

from atomic.core.api import App, Tool, ToolError, bm25, extract_text, passages

CACHE_HOURS = 24
SKIP_HOSTS = ("youtube.com", "youtu.be", "facebook.com", "instagram.com", "tiktok.com", "x.com", "twitter.com", "linkedin.com")


async def _page(h, url: str) -> dict | None:
    """A page's title and text, from the cache when it is fresh."""
    key = hashlib.sha1(url.encode()).hexdigest()
    now = h.now()
    cached = await h.call("cache.get", key=key, max_age=CACHE_HOURS * 3600)
    if cached:
        return cached
    try:
        r = await h.call("net.fetch", url=url)
    except ToolError:
        return None
    if r["status"] >= 400:
        return None
    ctype = r["type"].lower()
    if "html" in ctype or not ctype:
        title, text = extract_text(r["text"])
    elif ctype.startswith("text/") or "json" in ctype:
        title, text = url, r["text"]
    else:
        return None
    page = {"url": r["url"], "title": title or r["url"], "text": text[:200_000], "fetched": now.strftime("%Y-%m-%d")}
    await h.call("cache.put", key=key, value=page)
    return page


async def research(h, question: str, queries: list[str] | None = None) -> dict:
    qs = [q.strip() for q in (queries or []) if q and q.strip()][:3] or [question]
    urls: list[tuple[str, str]] = []
    backend = ""
    for q in qs:   # one search at a time: the search connector spaces them out
        res = await h.call("web.search", query=q, count=6)
        backend = res["backend"]
        for r in res["results"]:
            host = urlparse(r["url"]).netloc.lower()
            if any(host.endswith(s) for s in SKIP_HOSTS) or any(u == r["url"] for u, _ in urls):
                continue
            urls.append((r["url"], r["title"]))
    if not urls:
        return {"question": question, "passages": [], "note": "The search found nothing. Try other words."}
    pages = [p for p in await asyncio.gather(*(_page(h, u) for u, _ in urls[:5])) if p and p["text"]]
    chunks = [(p, c) for p in pages for c in passages(p["text"])]
    if not chunks:
        return {"question": question, "passages": [], "note": "The pages found could not be read.", "sources": [u for u, _ in urls[:5]]}
    scores = bm25(question + " " + " ".join(qs), [c for _, c in chunks])
    ranked = sorted(zip(scores, chunks), key=lambda x: -x[0])
    out, per_page = [], {}
    for score, (p, c) in ranked:
        if per_page.get(p["url"], 0) >= 2:
            continue
        per_page[p["url"]] = per_page.get(p["url"], 0) + 1
        out.append({"url": p["url"], "title": p["title"][:120], "fetched": p["fetched"], "text": c[:900]})
        if len(out) >= 5:
            break
    return {"question": question, "search": backend, "passages": out}


async def read_page(h, url: str) -> dict:
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    p = await _page(h, url)
    if not p:
        raise ToolError(f"Could not read {url}.")
    text = p["text"]
    if len(text) > 8000:
        text = text[:8000] + "\n[… the rest of the page is cut]"
    return {"url": p["url"], "title": p["title"], "fetched": p["fetched"], "text": text}


async def reader(h, url: str) -> dict:
    """Panel only: the whole extracted text."""
    p = await _page(h, url if url.startswith("http") else "https://" + url)
    if not p:
        raise ToolError(f"Could not read {url}.")
    return p


APP = App(
    id="web",
    name="Web",
    icon="globe",
    description="Research questions on the web and read web pages.",
    keywords=("web", "internet", "online", "search", "google", "research", "look up", "news", "website", "page", "url", "http", "latest"),
    uses={"web.search": {}, "net.fetch": {}, "cache.get": {}, "cache.put": {}},
    tools=[
        Tool("research", "Search the web and return passages that answer a question, with their URLs.", research,
             {"question": {"type": "string"}, "queries": {"type": "array", "items": {"type": "string"}, "description": "one to three search queries"}},
             ("question",)),
        Tool("read_page", "Read a web page by its URL.", read_page, {"url": {"type": "string"}}, ("url",)),
        Tool("reader", "A page for the reader panel.", reader, {"url": {"type": "string"}}, ("url",), model=False),
    ],
)
