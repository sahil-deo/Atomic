"""The server behind the terminal interface: the one already running, or our own in a background thread.

Two servers on one data folder would run every reminder and agent twice, so a running one is always joined.
"""
from __future__ import annotations

import socket
import threading
import time

import httpx

from .. import config


class HostError(Exception):
    pass


class Host:
    def __init__(self, url: str, server=None, thread=None, srv=None):
        self.url, self.server, self.thread, self.srv = url, server, thread, srv

    @property
    def joined(self) -> bool:
        return self.server is None

    @classmethod
    def find_or_start(cls, host: str, port: int) -> "Host":
        reach = "127.0.0.1" if host in ("0.0.0.0", "", "::") else host
        url = f"http://{f'[{reach}]' if ':' in reach else reach}:{port}"
        if _listening(reach, port):
            return cls._join(url, port)
        return cls._start(url, host, port)

    @classmethod
    def _join(cls, url: str, port: int) -> "Host":
        other = f"Use another port with --port, for example --port {port + 1}."
        try:
            home = httpx.get(f"{url}/api/state", timeout=10, trust_env=False).json()["home"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise HostError(f"Port {port} is in use by something else, or by an older Atomic that needs a restart. {other}") from None
        if home != str(config.home()):
            raise HostError(f"The Atomic on port {port} uses another data folder ({home}). {other}")
        return cls(url)

    @classmethod
    def _start(cls, url: str, host: str, port: int) -> "Host":
        from ..__main__ import serve
        from ..logs import setup as setup_logging
        from ..server import Server

        setup_logging(config.home(), console=False)
        srv = Server()
        server = serve(srv, host, port)
        thread = threading.Thread(target=server.run, name="atomic-server", daemon=True)
        thread.start()
        end = time.monotonic() + 30
        while not server.started:
            if not thread.is_alive() or time.monotonic() > end:
                raise HostError(f"Atomic could not start on port {port}. The details are in {config.home() / 'logs' / 'atomic.log'}.")
            time.sleep(0.02)
        return cls(url, server, thread, srv)

    def stop(self) -> None:
        if self.joined:
            return
        try:   # end the event streams first, or shutdown waits for them
            self.server.servers[0].get_loop().call_soon_threadsafe(self.srv.stopping.set)
        except (AttributeError, IndexError, RuntimeError):
            pass
        self.server.should_exit = True
        self.thread.join(8)


def _listening(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False
