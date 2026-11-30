"""GitHub: a fine-grained personal access token in the credential store.

Entries:
  github.read   GET on the GitHub REST API                  read  (untrusted: issues and PRs are written by others)
  github.write  create issues and comments, change labels   write (card shows what is posted)
  github.merge  merge a pull request                        send  (card; cannot be undone)
"""
from __future__ import annotations

import json

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..core.errors import ToolError
from ..core.registry import CoreTool

API = "https://api.github.com/"


class GitHub:
    def __init__(self, srv):
        self.srv = srv
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(30, connect=8))

    def token(self) -> str:
        t = self.srv.core.secrets.get("github:token")
        if not t:
            raise ToolError("GitHub is not connected. Add a personal access token in Settings, Accounts.")
        return t

    async def request(self, method: str, path: str, params: dict | None = None, body: dict | None = None):
        path = path.lstrip("/")
        if ".." in path or path.startswith("http"):
            raise ToolError("Give a GitHub API path like repos/owner/name/issues.")
        try:
            r = await self.http.request(method, API + path, params=params, json=body,
                                        headers={"Authorization": f"Bearer {self.token()}", "Accept": "application/vnd.github+json",
                                                 "X-GitHub-Api-Version": "2022-11-28"})
        except httpx.HTTPError as e:
            raise ToolError(f"Could not reach GitHub: {type(e).__name__}.")
        if r.status_code == 401:
            raise ToolError("GitHub refused the token. Check it in Settings, Accounts.")
        if r.status_code >= 400:
            try:
                msg = r.json().get("message", "")
            except Exception:
                msg = r.text[:200]
            raise ToolError(f"GitHub returned {r.status_code}: {msg}")
        return r.json() if r.content else {"ok": True}


def setup(srv) -> None:
    gh = GitHub(srv)
    srv.github = gh
    reg = srv.core.registry

    async def read(ctx, path: str, params: dict | None = None):
        return await gh.request("GET", path, params)

    async def write(ctx, path: str, body: dict, method: str = "POST", what: str = ""):
        p = path.lstrip("/")
        if method not in ("POST", "PATCH", "PUT"):
            raise ToolError("github.write creates or changes things (POST, PATCH or PUT).")
        if "/merge" in p:
            raise ToolError("Merging uses github.merge.")
        return await gh.request(method, p, None, body)

    async def merge(ctx, repo: str, number: int, method: str = "merge", title: str = ""):
        return await gh.request("PUT", f"repos/{repo}/pulls/{int(number)}/merge", None, {"merge_method": method})

    async def write_detail(args: dict) -> dict:
        b = args.get("body") or {}
        fields = {k.title(): v for k, v in b.items() if k in ("title", "labels", "state", "assignees") and v}
        fields["Where"] = args.get("path", "")
        return {"fields": fields, "body": b.get("body", "") if isinstance(b.get("body"), str) else json.dumps(b, indent=1)}

    async def merge_detail(args: dict) -> dict:
        return {"fields": {"Repository": args.get("repo"), "Pull request": f"#{args.get('number')} {args.get('title', '')}".strip(),
                           "Method": args.get("method", "merge")}}

    reg.add(CoreTool("github.read", "read", read, describe="Read GitHub", untrusted=True, limits=("path",)))
    reg.add(CoreTool("github.write", "write", write, describe="{what}", limits=("path",), detail=write_detail))
    reg.add(CoreTool("github.merge", "send", merge, describe="Merge pull request #{number} in {repo}", limits=("repo",), detail=merge_detail))

    async def set_token(req: Request):
        d = await req.json()
        tok = (d.get("token") or "").strip()
        if not tok:
            srv.core.secrets.delete("github:token")
            srv.db.kv_set("github_login", None)
        else:
            srv.core.secrets.set("github:token", tok)
            try:
                me = await gh.request("GET", "user")
            except ToolError:
                srv.core.secrets.delete("github:token")
                raise
            srv.db.kv_set("github_login", me.get("login"))
        srv.bus.publish("accounts")
        return JSONResponse({"ok": True})

    srv.routes_extra.append(Route("/api/accounts/github", set_token, methods=["POST"]))
    srv.account_sections.append(lambda: {"github": {"connected": bool(srv.core.secrets.get("github:token")), "login": srv.db.kv_get("github_login")}})
