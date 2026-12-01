"""Generic API-key and OAuth2 connector: a coding agent adds a service to SERVICES and an app declares its entries.

Each service gets <id>.read (GET, untrusted) and <id>.write (other methods, card). Tokens/keys live in the credential
store and are added to requests by the core, never given to the app.

API-key service:
  {"name": "OpenWeather", "base": "https://api.openweathermap.org/", "key_param": "appid"}
  (or "key_header": {"Authorization": "Bearer {key}"})

OAuth2 service:
  {"name": "Notion", "auth": "oauth2", "base": "https://api.notion.com/v1/",
   "auth_url": "https://...", "token_url": "https://...", "scopes": ["read", "write"],
   "client_id": "..." (optional; owner can enter in Settings -> Accounts)}
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import urllib.parse

import httpx
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.routing import Route

from ..core.errors import ToolError
from ..core.registry import CoreTool

SERVICES: dict[str, dict] = {}


class GenericConnector:
    def __init__(self, srv, http: httpx.AsyncClient | None = None):
        self.srv = srv
        self.http = http or httpx.AsyncClient(timeout=httpx.Timeout(30, connect=8), follow_redirects=True)
        self.services: dict[str, dict] = {}
        self.pending: dict[str, dict] = {}   # state -> {sid, verifier, redirect, time}

    def client(self, sid: str) -> tuple[str, str | None]:
        svc = self.services[sid]
        cid = svc.get("client_id") or self.srv.settings.get("generic", sid, "client_id")
        if not cid:
            raise ToolError(f"{svc['name']} has no OAuth client ID yet. Add it in Settings, Accounts.")
        csec = svc.get("client_secret") or self.srv.core.secrets.get(f"service:{sid}:client_secret")
        return cid, csec

    def _oauth_data(self, sid: str) -> dict | None:
        raw = self.srv.core.secrets.get(f"service:{sid}:oauth")
        if not raw:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    async def oauth_token(self, sid: str) -> str:
        svc = self.services[sid]
        tok = self._oauth_data(sid)
        if not tok or not tok.get("access_token"):
            raise ToolError(f"{svc['name']} is not signed in yet. Connect it in Settings, Accounts.")
        exp = tok.get("expires_at")
        if exp and exp > time.time() + 60:
            return tok["access_token"]
        if not exp and tok.get("access_token"):
            return tok["access_token"]
        refresh = tok.get("refresh_token")
        if not refresh:
            raise ToolError(f"{svc['name']} sign-in expired. Sign in again in Settings, Accounts.")
        cid, csec = self.client(sid)
        data = {"grant_type": "refresh_token", "refresh_token": refresh, "client_id": cid}
        if csec:
            data["client_secret"] = csec
        r = await self.http.post(svc["token_url"], data=data, headers={"Accept": "application/json"})
        if r.status_code != 200:
            raise ToolError(f"{svc['name']} refused to refresh the sign-in ({r.status_code}). Sign in again in Settings, Accounts.")
        d = r.json()
        new_tok = {"access_token": d["access_token"], "refresh_token": d.get("refresh_token") or refresh,
                   "expires_at": time.time() + int(d["expires_in"]) if d.get("expires_in") else None,
                   "scope": d.get("scope", tok.get("scope", ""))}
        self.srv.core.secrets.set(f"service:{sid}:oauth", json.dumps(new_tok))
        return new_tok["access_token"]

    def start_oauth(self, sid: str, redirect: str) -> str:
        svc = self.services[sid]
        cid, _ = self.client(sid)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        self.pending[state] = {"sid": sid, "verifier": verifier, "redirect": redirect, "time": time.time()}
        q = {"client_id": cid, "redirect_uri": redirect, "response_type": "code", "state": state}
        if svc.get("scopes"):
            q["scope"] = " ".join(svc["scopes"])
        if svc.get("pkce", True):
            q["code_challenge"] = challenge
            q["code_challenge_method"] = "S256"
        q.update(svc.get("auth_params") or {})
        return f"{svc['auth_url']}?{urllib.parse.urlencode(q)}"

    async def finish_oauth(self, state: str, code: str) -> str:
        p = self.pending.pop(state, None)
        if not p or time.time() - p["time"] > 900:
            raise ToolError("That sign-in link is too old. Start again from Settings, Accounts.")
        sid = p["sid"]
        svc = self.services[sid]
        cid, csec = self.client(sid)
        data = {"grant_type": "authorization_code", "code": code, "redirect_uri": p["redirect"], "client_id": cid}
        if svc.get("pkce", True):
            data["code_verifier"] = p["verifier"]
        if csec:
            data["client_secret"] = csec
        r = await self.http.post(svc["token_url"], data=data, headers={"Accept": "application/json"})
        if r.status_code != 200:
            raise ToolError(f"{svc['name']} did not complete sign-in: {r.text[:200]}")
        d = r.json()
        if not d.get("access_token"):
            raise ToolError(f"{svc['name']} did not return an access token.")
        tok = {"access_token": d["access_token"], "refresh_token": d.get("refresh_token"),
               "expires_at": time.time() + int(d["expires_in"]) if d.get("expires_in") else None,
               "scope": d.get("scope", "")}
        self.srv.core.secrets.set(f"service:{sid}:oauth", json.dumps(tok))
        self.srv.bus.publish("accounts")
        return svc["name"]

    async def request(self, sid: str, path: str, method: str = "GET", params: dict | None = None, body: dict | None = None):
        svc = self.services[sid]
        path = path.lstrip("/")
        if ".." in path or path.startswith("http"):
            raise ToolError(f"Give a {svc['name']} API path, not a full address.")
        params = dict(params or {})
        headers = dict(svc.get("headers") or {})
        if svc.get("auth") == "oauth2":
            tok = await self.oauth_token(sid)
            headers["Authorization"] = f"Bearer {tok}"
        else:
            key = self.srv.core.secrets.get(f"service:{sid}")
            if not key:
                raise ToolError(f"{svc['name']} has no API key yet. Add it in Settings, Accounts.")
            if svc.get("key_header"):
                name, tmpl = next(iter(svc["key_header"].items()))
                headers[name] = tmpl.format(key=key)
            else:
                params[svc.get("key_param", "api_key")] = key
        r = await self.http.request(method, svc["base"].rstrip("/") + "/" + path, params=params, json=body, headers=headers)
        if r.status_code == 401 and svc.get("auth") == "oauth2":
            raise ToolError(f"{svc['name']} did not accept the sign-in. Sign in again in Settings, Accounts.")
        if r.status_code >= 400:
            raise ToolError(f"{svc['name']} returned {r.status_code}: {r.text[:200]}")
        if r.status_code == 204 or not r.content:
            return {"ok": True}
        try:
            return r.json()
        except ValueError:
            return {"text": r.text[:100_000]}

    def register(self, sid: str, svc: dict) -> None:
        self.services[sid] = svc

        async def read(ctx, path: str, params: dict | None = None, _sid=sid):
            return await self.request(_sid, path, "GET", params)

        async def write(ctx, path: str, method: str = "POST", params: dict | None = None, body: dict | None = None, what: str = "", _sid=sid):
            if method == "GET":
                raise ToolError("Use the read entry for GET.")
            return await self.request(_sid, path, method, params, body)

        self.srv.core.registry.add(CoreTool(f"{sid}.read", "read", read, describe=f"Read {svc['name']}", untrusted=True))
        self.srv.core.registry.add(CoreTool(f"{sid}.write", "write", write, describe="{what}"))

    def connected(self, sid: str) -> bool:
        svc = self.services[sid]
        if svc.get("auth") == "oauth2":
            return bool(self._oauth_data(sid))
        return bool(self.srv.core.secrets.get(f"service:{sid}"))

    def sign_out(self, sid: str) -> None:
        self.srv.core.secrets.delete(f"service:{sid}")
        self.srv.core.secrets.delete(f"service:{sid}:oauth")
        self.srv.bus.publish("accounts")


def _callback(gc: GenericConnector):
    async def handle(req: Request):
        state, code, err = req.query_params.get("state"), req.query_params.get("code"), req.query_params.get("error")
        if not state or state not in gc.pending:
            return None
        if err:
            p = gc.pending.pop(state, None)
            name = gc.services[p["sid"]]["name"] if p else "Service"
            return HTMLResponse(f"<p>{name} sign-in was cancelled ({err}). You can close this tab.</p>", 400)
        try:
            name = await gc.finish_oauth(state, code or "")
        except ToolError as e:
            return HTMLResponse(f"<p>{e}</p>", 400)
        gc.srv.bus.publish("notification", title=name, text="Connected.")
        return RedirectResponse("/")
    return handle


def setup(srv) -> None:
    gc = GenericConnector(srv)
    srv.generic = gc
    for sid, svc in SERVICES.items():
        gc.register(sid, svc)

    async def configure(req: Request):
        sid = req.path_params["sid"]
        if sid not in gc.services:
            raise ToolError("Unknown service.")
        svc = gc.services[sid]
        if req.method == "DELETE":
            gc.sign_out(sid)
            return JSONResponse({"ok": True})
        d = await req.json()
        if svc.get("auth") == "oauth2":
            if d.get("client_id") is not None:
                srv.settings.set(str(d["client_id"]).strip(), "generic", sid, "client_id")
            if d.get("client_secret"):
                srv.core.secrets.set(f"service:{sid}:client_secret", str(d["client_secret"]).strip())
            srv.bus.publish("accounts")
            return JSONResponse({"ok": True})
        key = d.get("key", "")
        if key:
            srv.core.secrets.set(f"service:{sid}", key)
        else:
            srv.core.secrets.delete(f"service:{sid}")
        srv.bus.publish("accounts")
        return JSONResponse({"ok": True})

    async def start(req: Request):
        sid = req.path_params["sid"]
        if sid not in gc.services or gc.services[sid].get("auth") != "oauth2":
            raise ToolError("Unknown OAuth2 service.")
        host = req.url.hostname if req.url.hostname in ("127.0.0.1", "localhost", "[::1]", "::1") else "127.0.0.1"
        redirect = f"http://{host}:{req.url.port}/"
        return JSONResponse({"url": gc.start_oauth(sid, redirect), "redirect": redirect})

    srv.oauth_callbacks.append(_callback(gc))
    srv.routes_extra += [
        Route("/api/accounts/generic/{sid}", configure, methods=["POST", "DELETE"]),
        Route("/api/accounts/generic/{sid}/start", start, methods=["POST"]),
    ]
    srv.account_sections.append(lambda: {
        "generic": [
            {
                "id": k,
                "name": v["name"],
                "auth": v.get("auth", "api_key"),
                "connected": gc.connected(k),
                **({"client_id": v.get("client_id") or srv.settings.get("generic", k, "client_id") or "",
                    "has_secret": bool(v.get("client_secret") or srv.core.secrets.get(f"service:{k}:client_secret")),
                    "fixed_client": bool(v.get("client_id"))} if v.get("auth") == "oauth2" else {}),
            }
            for k, v in gc.services.items()
        ]
    })
