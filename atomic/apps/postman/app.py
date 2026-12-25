"""Postman: send HTTP requests to test an API, read the response, and save requests to run again."""
from __future__ import annotations

import json
import re
import uuid

from atomic.core.api import App, Tool, ToolError

TABLE = "requests"
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
_LOCAL = re.compile(r"(localhost|127\.|0\.0\.0\.0|\[::1\])", re.I)


def _request(method: str, url: str, headers: dict | None, body: str) -> dict:
    """A request as it is sent and saved. An address without a scheme gets http on this machine and https elsewhere."""
    url = url.strip()
    if not url:
        raise ToolError("Enter the URL to send the request to.")
    if "://" not in url:
        url = ("http://" if _LOCAL.match(url) else "https://") + url
    return {"method": method.upper(), "url": url, "headers": {k.strip(): v.strip() for k, v in (headers or {}).items() if k.strip()},
            "body": body}


async def send_request(h, url: str, method: str = "GET", headers: dict | None = None, body: str = "") -> dict:
    req = _request(method, url, headers, body)
    if body and not any(k.lower() == "content-type" for k in req["headers"]):
        try:
            json.loads(body)
            req["headers"]["Content-Type"] = "application/json"
        except ValueError:
            pass
    return await h.call("net.request", **req)


async def details(h) -> list[dict]:
    return sorted((r["value"] for r in await h.call("db.query", table=TABLE)), key=lambda r: r["name"].lower())


async def list_requests(h) -> list[dict]:
    """Without headers and bodies, which can hold credentials."""
    return [{k: r[k] for k in ("name", "method", "url")} for r in await details(h)]


def render_requests(result: list[dict], args: dict) -> str:
    return "\n".join(f"- **{r['name']}**: `{r['method']} {r['url']}`" for r in result) or "No saved requests yet."


async def run_request(h, name: str) -> dict:
    saved = await details(h)
    want = name.strip().lower()
    found = [r for r in saved if r["name"].lower() == want] or [r for r in saved if want in r["name"].lower()]
    if not found:
        raise ToolError(f"No saved request matches {name!r}. Saved: {', '.join(r['name'] for r in saved) or 'none'}.")
    if len(found) > 1:
        raise ToolError(f"Several saved requests match: {', '.join(r['name'] for r in found)}. Ask the owner which one.")
    r = found[0]
    return await send_request(h, r["url"], r["method"], r["headers"], r["body"])


async def save_request(h, name: str, url: str, method: str = "GET", headers: dict | None = None, body: str = "", id: str = "") -> dict:
    name = name.strip()
    if not name:
        raise ToolError("Give the request a name.")
    if any(r["name"].lower() == name.lower() and r["id"] != id for r in await details(h)):
        raise ToolError(f"A request named {name!r} is already saved. Choose another name.")
    req = {"id": id or uuid.uuid4().hex[:8], "name": name, **_request(method, url, headers, body)}
    await h.call("db.put", table=TABLE, key=req["id"], value=req)
    return req


async def delete_request(h, id: str) -> dict:
    await h.call("db.delete", table=TABLE, key=id)
    return {"deleted": id}


REQUEST = {
    "url": {"type": "string", "description": "The full address, with any query string"},
    "method": {"type": "string", "enum": list(METHODS)},
    "headers": {"type": "object", "additionalProperties": {"type": "string"}, "description": "Header names and values"},
    "body": {"type": "string", "description": "The request body, usually JSON"},
}
NAME = {"type": "string", "description": "The saved request's name"}

APP = App(
    id="postman",
    name="Postman",
    category="Developer",
    icon="send",
    description="Test API endpoints: send HTTP requests, see the response, save requests.",
    keywords=("postman", "api", "endpoint", "http", "https", "curl", "rest", "localhost"),
    private=True,
    uses={"net.request": {}, "db.query": {}, "db.put": {}, "db.delete": {}},
    tools=[
        Tool("send_request", "Send an HTTP request to an API endpoint and get the response.", send_request, REQUEST, ("url",)),
        Tool("run_request", "Run a saved API request by its name.", run_request, {"name": NAME}, ("name",)),
        Tool("list_requests", "List the saved API requests.", list_requests, render=render_requests),
        Tool("details", "Saved requests with headers and bodies.", details, model=False),
        Tool("save_request", "Save a request.", save_request, {"id": {"type": "string"}, "name": NAME, **REQUEST}, ("name", "url"), model=False),
        Tool("delete_request", "Delete a saved request.", delete_request, {"id": {"type": "string"}}, ("id",), model=False),
    ],
)
