"""Search: web.search through one connector. DuckDuckGo's HTML page by default (no key; one search at a time, at least a
second apart, because it blocks clients that search too fast), Wikipedia when DuckDuckGo returns nothing, or the owner's
own SearXNG server (JSON format turned on). DuckDuckGo and Wikipedia receive the search words.
"""
from __future__ import annotations

import asyncio
import html
import re
import time
import urllib.parse

import httpx

from ..core.errors import ToolError
from ..core.registry import CoreTool

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
_RESULT = re.compile(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>.*?(?:<a[^>]+class="result__snippet"[^>]*>(.*?)</a>)?', re.S)
_TAG = re.compile(r"<[^>]+>")


def _clean(s: str) -> str:
    return html.unescape(_TAG.sub("", s or "")).strip()


def parse_ddg(page: str) -> list[dict]:
    out = []
    for href, title, snippet in _RESULT.findall(page):
        href = html.unescape(href)
        if "duckduckgo.com/l/?" in href:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(href if href.startswith("http") else "https:" + href).query)
            href = q.get("uddg", [href])[0]
        if not href.startswith("http") or "duckduckgo.com/y.js" in href:
            continue   # ads
        out.append({"title": _clean(title), "url": href, "snippet": _clean(snippet)})
    return out


class Search:
    def __init__(self, srv):
        self.srv = srv
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(15, connect=8), follow_redirects=True, headers={"User-Agent": UA})
        self.lock = asyncio.Lock()
        self.last = 0.0

    async def ddg(self, q: str, n: int) -> list[dict]:
        async with self.lock:   # one at a time, at least a second apart
            wait = 1.1 - (time.monotonic() - self.last)
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                r = await self.http.post("https://html.duckduckgo.com/html/", data={"q": q})
            finally:
                self.last = time.monotonic()
        if r.status_code != 200:
            return []
        return parse_ddg(r.text)[:n]

    async def wikipedia(self, q: str, n: int) -> list[dict]:
        r = await self.http.get("https://en.wikipedia.org/w/api.php",
                                params={"action": "query", "list": "search", "srsearch": q, "format": "json", "srlimit": n})
        if r.status_code != 200:
            return []
        return [{"title": x["title"], "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(x["title"].replace(" ", "_")),
                 "snippet": _clean(x.get("snippet", ""))} for x in r.json().get("query", {}).get("search", [])]

    async def searxng(self, q: str, n: int) -> list[dict]:
        base = (self.srv.settings.get("search", "searxng_url") or "").rstrip("/")
        if not base:
            raise ToolError("SearXNG is chosen but has no address. Set it in Settings, General.")
        r = await self.http.get(f"{base}/search", params={"q": q, "format": "json"})
        if r.status_code != 200:
            raise ToolError(f"SearXNG returned {r.status_code}. Is its JSON format turned on?")
        return [{"title": x.get("title", ""), "url": x.get("url", ""), "snippet": x.get("content", "")} for x in r.json().get("results", [])[:n]]

    async def search(self, q: str, n: int = 8) -> dict:
        backend = self.srv.settings.get("search", "backend") or "duckduckgo"
        try:
            if backend == "searxng":
                return {"backend": "searxng", "results": await self.searxng(q, n)}
            if backend == "duckduckgo":
                res = await self.ddg(q, n)
                if res:
                    return {"backend": "duckduckgo", "results": res}
            return {"backend": "wikipedia", "results": await self.wikipedia(q, n)}
        except httpx.HTTPError as e:
            raise ToolError(f"Search failed: {type(e).__name__}.")


def setup(srv) -> None:
    s = Search(srv)
    srv.search = s

    async def web_search(ctx, query: str, count: int = 8):
        q = (query or "").strip()
        if not q:
            raise ToolError("Say what to search for.")
        return await s.search(q, max(1, min(int(count), 20)))

    srv.core.registry.add(CoreTool("web.search", "read", web_search, describe="Search the web for {query}", untrusted=True))
