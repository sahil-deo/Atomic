"""`atomic` starts the server; open the address it prints. Options override the bind address and port settings."""
from __future__ import annotations

import argparse


def main() -> None:
    from . import config
    from .logs import AccessLog
    from .server import Server, create_app

    ap = argparse.ArgumentParser(prog="atomic", description="Start Atomic.")
    ap.add_argument("--host", help="address to listen on (setting: server.host)")
    ap.add_argument("--port", type=int, help="port to listen on (setting: server.port)")
    ap.add_argument("--no-browser", action="store_true", help=argparse.SUPPRESS)   # the default now; still accepted
    args = ap.parse_args()

    from .logs import setup as setup_logging
    setup_logging(config.home())
    srv = Server()
    host = args.host or srv.settings.get("server", "host")
    port = args.port or srv.settings.get("server", "port")
    srv.address = (host, port)
    print(f"Atomic is running at http://{host}:{port}  (data: {config.home()})")

    import asyncio

    import uvicorn

    class _Server(uvicorn.Server):
        def handle_exit(self, sig, frame):
            # Ctrl+C: end the endless streams (events, terminals) at once, so shutdown does not wait on them.
            try:
                asyncio.get_event_loop().call_soon_threadsafe(srv.stopping.set)
            except RuntimeError:
                pass
            super().handle_exit(sig, frame)

    config = uvicorn.Config(AccessLog(create_app(srv)), host=host, port=port, log_level="warning", timeout_graceful_shutdown=3)
    _Server(config).run()


if __name__ == "__main__":
    main()
