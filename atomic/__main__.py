"""`atomic` starts the server; open the address it prints. `atomic --mode tui` works in the terminal instead."""
from __future__ import annotations

import argparse
import asyncio


def serve(srv, host: str, port: int):
    """The uvicorn server for srv, ready to run."""
    import uvicorn

    from .logs import AccessLog
    from .server import create_app

    class _Server(uvicorn.Server):
        def handle_exit(self, sig, frame):
            # Ctrl+C: end the endless streams (events, terminals) at once, so shutdown does not wait on them.
            try:
                asyncio.get_event_loop().call_soon_threadsafe(srv.stopping.set)
            except RuntimeError:
                pass
            super().handle_exit(sig, frame)

    srv.address = (host, port)
    # log_config=None: uvicorn's lines go where Atomic's do (logs.py), never straight to the terminal.
    return _Server(uvicorn.Config(AccessLog(create_app(srv)), host=host, port=port, log_level="warning", log_config=None,
                                  timeout_graceful_shutdown=3))


def main() -> None:
    from . import config
    from .logs import setup as setup_logging

    ap = argparse.ArgumentParser(prog="atomic", description="Start Atomic.")
    ap.add_argument("--mode", choices=("gui", "tui"), default="gui", help="gui: serve the web interface (default); tui: work in this terminal")
    ap.add_argument("--host", help="address to listen on (setting: server.host)")
    ap.add_argument("--port", type=int, help="port to listen on (setting: server.port)")
    ap.add_argument("--no-browser", action="store_true", help=argparse.SUPPRESS)   # the default now; still accepted
    args = ap.parse_args()

    settings = config.Settings(config.home())
    host = args.host or settings.get("server", "host")
    port = args.port or settings.get("server", "port")
    if args.mode == "tui":
        from .tui import run
        raise SystemExit(run(host, port))

    from .server import Server
    setup_logging(config.home())
    server = serve(Server(), host, port)
    print(f"Atomic is running at http://{host}:{port}  (data: {config.home()})")
    server.run()


if __name__ == "__main__":
    main()
