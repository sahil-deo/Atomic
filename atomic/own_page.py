"""Only Atomic's own page may use the server.

Any website open in the browser can send requests and open sockets to this computer, so being on 127.0.0.1 protects
nothing by itself. Browsers say which site a request comes from (Origin); programs and plain links send none.
A site can also point its own domain name at 127.0.0.1 (DNS rebinding), which makes it look like the same site, so an
unknown name is refused too. An IP address cannot be faked that way.
"""
from __future__ import annotations

import ipaddress
import logging
import socket
from urllib.parse import urlsplit

from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse

log = logging.getLogger("atomic.http")


class OwnPageOnly:
    """ASGI middleware over every HTTP request and WebSocket."""

    def __init__(self, app, srv):
        self.app, self.srv = app, srv

    def problem(self, host: str, origin: str | None) -> str | None:
        if origin is not None and urlsplit(origin).netloc.lower() != host.lower():
            return "Another website may not use Atomic."
        if not self.known(urlsplit(f"//{host}").hostname or ""):
            return f'Atomic does not answer to this address. If it is yours, add it to "names" under "server" in settings.json: {host}'
        return None

    def known(self, name: str) -> bool:
        try:
            ipaddress.ip_address(name)
            return True
        except ValueError:
            pass
        server = self.srv.settings.get("server") or {}
        mine = socket.gethostname().lower()
        own = {"localhost", mine, f"{mine.removesuffix('.local')}.local", str(server.get("host", "")).lower(),
               str((self.srv.address or ("",))[0]).lower(), *(str(n).lower() for n in server.get("names") or [])}
        return bool(name) and (name in own or name.endswith(".localhost"))

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            headers = HTTPConnection(scope).headers
            try:
                problem = self.problem(headers.get("host", ""), headers.get("origin"))
            except ValueError:
                problem = "The address of this request is malformed."
            if problem:
                log.warning("refused %s from %s at %s", scope["path"], headers.get("origin", "-"), headers.get("host", "-"))
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008, "reason": ""})
                else:
                    await JSONResponse({"error": problem}, 403)(scope, receive, send)
                return
        await self.app(scope, receive, send)
