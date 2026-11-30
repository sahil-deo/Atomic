"""`atomic` starts the server and opens the browser. Options override the bind address and port settings."""
from __future__ import annotations

import argparse
import logging
import threading
import webbrowser


def main() -> None:
    from . import config
    from .server import Server, create_app

    ap = argparse.ArgumentParser(prog="atomic", description="Start Atomic.")
    ap.add_argument("--host", help="address to listen on (setting: server.host)")
    ap.add_argument("--port", type=int, help="port to listen on (setting: server.port)")
    ap.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    srv = Server()
    host = args.host or srv.settings.get("server", "host")
    port = args.port or srv.settings.get("server", "port")
    print(f"Atomic is running at http://{host}:{port}  (data: {config.home()})")
    if not args.no_browser and srv.settings.get("server", "open_browser"):
        threading.Timer(1.0, lambda: webbrowser.open(f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}")).start()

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

    config = uvicorn.Config(create_app(srv), host=host, port=port, log_level="warning", timeout_graceful_shutdown=3)
    _Server(config).run()


if __name__ == "__main__":
    main()
