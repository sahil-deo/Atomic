"""A generic API-key connector: a coding agent adds a service to SERVICES and an app declares its entries.

Each service gets <id>.read (GET, untrusted) and <id>.write (other methods, card). The key is in the credential store
and is added to requests by the core, never given to the app. OAuth2 services follow google.py's pattern.

  SERVICES = {"weather": {"name": "OpenWeather", "base": "https://api.openweathermap.org/", "key_param": "appid"}}
  key_header: send the key in a header ("Authorization": "Bearer {key}") instead of a query parameter.
"""
from __future__ import annotations

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..core.errors import ToolError
from ..core.registry import CoreTool

SERVICES: dict[str, dict] = {}


def setup(srv) -> None:
    http = httpx.AsyncClient(timeout=httpx.Timeout(30, connect=8), follow_redirects=True)

    def make(sid: str, svc: dict):
        async def request(ctx, path: str, method: str = "GET", params: dict | None = None, body: dict | None = None, what: str = ""):
            key = srv.core.secrets.get(f"service:{sid}")
            if not key:
                raise ToolError(f"{svc['name']} has no API key yet. Add it in Settings, Accounts.")
            path = path.lstrip("/")
            if ".." in path or path.startswith("http"):
                raise ToolError(f"Give a {svc['name']} API path, not a full address.")
            params = dict(params or {})
            headers = {}
            if svc.get("key_header"):
                name, tmpl = next(iter(svc["key_header"].items()))
                headers[name] = tmpl.format(key=key)
            else:
                params[svc.get("key_param", "api_key")] = key
            r = await http.request(method, svc["base"] + path, params=params, json=body, headers=headers)
            if r.status_code >= 400:
                raise ToolError(f"{svc['name']} returned {r.status_code}: {r.text[:200]}")
            try:
                return r.json()
            except ValueError:
                return {"text": r.text[:100_000]}
        return request

    for sid, svc in SERVICES.items():
        req = make(sid, svc)

        async def read(ctx, path: str, params: dict | None = None, _r=req):
            return await _r(ctx, path, "GET", params)

        async def write(ctx, path: str, method: str = "POST", params: dict | None = None, body: dict | None = None, what: str = "", _r=req):
            if method == "GET":
                raise ToolError("Use the read entry for GET.")
            return await _r(ctx, path, method, params, body)

        srv.core.registry.add(CoreTool(f"{sid}.read", "read", read, describe=f"Read {svc['name']}", untrusted=True))
        srv.core.registry.add(CoreTool(f"{sid}.write", "write", write, describe="{what}"))

    async def set_key(req: Request):
        sid = req.path_params["sid"]
        if sid not in SERVICES:
            raise ToolError("Unknown service.")
        key = (await req.json()).get("key", "")
        if key:
            srv.core.secrets.set(f"service:{sid}", key)
        else:
            srv.core.secrets.delete(f"service:{sid}")
        return JSONResponse({"ok": True})

    srv.routes_extra.append(Route("/api/accounts/generic/{sid}", set_key, methods=["POST"]))
    srv.account_sections.append(lambda: {"generic": [{"id": k, "name": v["name"], "connected": bool(srv.core.secrets.get(f"service:{k}"))}
                                                     for k, v in SERVICES.items()]})
