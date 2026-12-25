"""Does live voice speak, pop something up, or open an app, as the owner's words ask? Tries phrases on the real Gemini.

    GEMINI_API_KEY=... .venv/bin/python evals/voice.py        or --saved, to use the key saved in Atomic
    .venv/bin/python evals/voice.py --saved --only apps       only phrases with this word

Phrases are sent as text, so this checks the rules and not the hearing. Nothing of the owner's is read or sent: Atomic
runs on an empty folder, and every tool answers with made-up results.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

TRACE = False
SHOW, OPEN, SAY = "show", "open", "say"
PHRASES = [
    (SHOW, "Show me a list of apps"), (SHOW, "Show me my top five emails today"), (SHOW, "Pop up my to-dos"),
    (SHOW, "Can you display what you can do?"), (SHOW, "Pull up tomorrow's events"), (SHOW, "Let me see my notes about the trip"),
    (OPEN, "Open the Today app"), (OPEN, "Show me my calendar"), (OPEN, "Take me to the models section in settings"),
    (SAY, "List my top five emails today"), (SAY, "What apps do you have?"), (SAY, "How many to-dos do I have left?"), (SAY, "Tell me what's on tomorrow"),
]
MAIL = [{"id": f"m{i}", "subject": s, "from": f, "date": "Mon, 21 Dec 2026 09:00", "unread": True} for i, (s, f) in enumerate(
    [("Invoice 204", "Sam"), ("Lunch on Friday?", "Priya"), ("Build failed", "CI"), ("Trip photos", "Lee"), ("Contract draft", "Ana")], 1)]
FAKE = {"gmail": MAIL, "gcal": {"range": "tomorrow", "events": [{"id": "e1", "title": "Standup", "when": "09:30"}, {"id": "e2", "title": "Dentist", "when": "14:00"}]},
        "reminders": [{"id": "r1", "text": "Buy milk"}, {"id": "r2", "text": "Call the bank"}], "notes": [{"id": "n1", "title": "Trip", "text": "Pack a coat", "items": []}]}


async def ask(voice, key: str, setup: dict, phrase: str) -> tuple[str, list[str]]:
    from websockets.asyncio.client import connect
    used: list[str] = []
    async with connect(voice.URL, additional_headers={"x-goog-api-key": key}, max_size=None) as ws:
        await ws.send(json.dumps(setup))
        await asyncio.wait_for(ws.recv(), 20)
        await ws.send(json.dumps({"clientContent": {"turns": [{"role": "user", "parts": [{"text": phrase}]}], "turnComplete": True}}))
        talking = False
        idle = False         # a turn ended: it may go on by itself once a tool's result reaches it
        start = asyncio.get_running_loop().time()
        note = lambda what: TRACE and print(f"  {asyncio.get_running_loop().time() - start:5.1f}s {what}")
        while True:
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), 6 if idle else 15))
            except TimeoutError:
                break
            calls = (msg.get("toolCall") or {}).get("functionCalls") or []
            if calls:
                used += [c["name"] for c in calls]
                for c in calls:
                    note(f"calls {c['name']} {json.dumps(c.get('args') or {})[:200]}")
                await ws.send(json.dumps({"toolResponse": {"functionResponses": [
                    {"id": c["id"], "name": c["name"], "response": {"result": json.dumps(FAKE.get(c["name"].split("_")[0], "Done."))}, "scheduling": "WHEN_IDLE"} for c in calls]}}))
            content = msg.get("serverContent") or {}
            if content.get("modelTurn"):
                if idle or not talking:
                    note("speaks")
                idle, talking = False, True
            if content.get("turnComplete"):
                note("turn ends")
                idle, talking = True, False
    if "screen_show" in used:
        return SHOW, used
    opened = any(n in ("ui_open_panel", "ui_focus_panel", "ui_maximize_panel", "screen_go") or n.split("_", 1)[-1].startswith("open_") for n in used)
    return (OPEN if opened else SAY), used


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--saved", action="store_true", help="use the Gemini key saved in Atomic")
    ap.add_argument("--only", default="", help="only phrases containing this")
    ap.add_argument("--times", type=int, default=1, help="try each phrase this many times")
    ap.add_argument("--trace", action="store_true", help="print what happens and when")
    a = ap.parse_args()
    global TRACE
    TRACE = a.trace
    key = os.environ.get("GEMINI_API_KEY", "")
    if a.saved:
        from atomic.server import Server
        key = Server().voice.key()
    if not key:
        print("Set GEMINI_API_KEY, or pass --saved.")
        return 2
    with tempfile.TemporaryDirectory() as home:
        os.environ.update(ATOMIC_HOME=home, ATOMIC_SECRETS="file")
        from atomic.agent import voice
        from atomic.server import Server
        srv = Server(Path(home))
        setup = voice.VoiceSession(srv, None, {"screen": {"describe": "panels Chat"}}, key)._setup()
        todo = [(want, p) for want, p in PHRASES if a.only.lower() in p.lower() for _ in range(a.times)]
        gate = asyncio.Semaphore(4)

        async def one(want, phrase):
            async with gate:
                try:
                    return want, phrase, *(await asyncio.wait_for(ask(voice, key, setup, phrase), 50))
                except Exception as e:
                    return want, phrase, f"failed: {type(e).__name__}: {str(e)[:120]}", []

        results = await asyncio.gather(*(one(*t) for t in todo))
    for want, phrase, got, used in results:
        print(f"{'ok  ' if got == want else 'MISS'} {phrase!r}: {got}" + ("" if got == want else f", wanted {want}") + (f"  [{', '.join(used)}]" if used else ""))
    good = sum(got == want for want, _, got, _ in results)
    print(f"{good} of {len(results)}")
    return 0 if good == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
