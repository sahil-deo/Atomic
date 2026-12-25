"""The terminal interface: `atomic --mode tui`. See Docs/terminal.md.

It is a client of the same local server the web page uses, so approvals, undo, scheduling and chats behave the same.
If Atomic is already running it joins that server; otherwise it runs one for as long as it is open.
"""
from __future__ import annotations


def run(host: str, port: int) -> int:
    import sys

    from .host import Host, HostError
    from .theme import ask_terminal

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("The terminal interface needs a terminal. Use `atomic` for the web interface.", file=sys.stderr)
        return 2
    terminal = ask_terminal()      # its colours, before Textual takes over the input
    try:
        server = Host.find_or_start(host, port)
    except HostError as e:
        print(e, file=sys.stderr)
        return 1
    try:
        from .app import Atomic
        app = Atomic(server.url, terminal=terminal, joined=server.joined)
        app.run()
        return app.return_code or 0
    finally:
        server.stop()
