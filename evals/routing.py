"""Routing eval: realistic requests run against the reference 4B model, scoring the tool it picks and its arguments.

Cases live next to what they test: atomic/apps/<id>/evals.json, and evals/ui.json for the interface tools.
Each case: {"text": "...", "tool": "<full tool name>" or null for "no tool", "args": {"name": "words that must appear"},
            "screen": ["files"], "this": "the file /x/a.txt" (optional: what is on screen)}

Run after changing tool names, descriptions or routing:
    .venv/bin/python evals/routing.py                 # everything
    .venv/bin/python evals/routing.py reminders ui    # some suites
    .venv/bin/python evals/routing.py --model qwen3.5:4b
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def load_suites(only: list[str]) -> dict[str, list[dict]]:
    suites = {}
    for f in sorted((ROOT / "atomic" / "apps").glob("*/evals.json")):
        if f.parent.name.startswith("_"):
            continue
        suites[f.parent.name] = json.loads(f.read_text())
    for f in sorted((ROOT / "evals").glob("*.json")):
        suites[f.stem] = json.loads(f.read_text())
    return {k: v for k, v in suites.items() if not only or k in only}


def matches(want: dict, got: dict) -> list[str]:
    bad = []
    for k, v in (want or {}).items():
        g = got.get(k)
        if g is None:
            bad.append(f"{k} missing")
        elif isinstance(v, (int, float, bool)) and not isinstance(v, str):
            if g != v:
                bad.append(f"{k}={g!r}, wanted {v!r}")
        elif str(v).lower() not in json.dumps(g).lower():
            bad.append(f"{k}={g!r}, wanted it to contain {v!r}")
    return bad


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("suites", nargs="*")
    ap.add_argument("--model", default="qwen3:4b-instruct", help="an installed Ollama model")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()

    home = tempfile.mkdtemp(prefix="atomic-eval-")
    os.environ["ATOMIC_HOME"] = home
    os.environ["ATOMIC_SECRETS"] = "file"
    from atomic.agent import prompt as P
    from atomic.agent.loop import _call_model
    from atomic.agent.providers import profile_for
    from atomic.agent.router import rank_for_dropping, route
    from atomic.agent.run import Run
    from atomic.server import Server

    srv = Server(Path(home))
    mid = a.model   # a new data folder has no saved models
    srv.settings.set({"default": mid, "saved": {mid: {"provider": "ollama", "model": mid, "profile": "small"}}}, "models")
    cfg = srv.runs.model_cfg(mid)
    profile = profile_for(cfg)
    provider = srv.runs.provider(mid)
    health = await provider.health()
    if not health.get("ok"):
        print(f"Model {mid} is not ready: {health.get('error')}")
        return 2
    suites = load_suites(a.suites)
    total = passed = 0
    t0 = time.time()
    for name, cases in suites.items():
        ok_n = 0
        for c in cases:
            total += 1
            groups = srv.groups(None, True)
            tools = route(c["text"], groups, on_screen=c.get("screen", []), max_tools=profile["max_tools"])
            system = P.system_prompt()
            screen = ""
            if c.get("screen"):
                screen = "panels " + ", ".join(c["screen"]) + (f'; "this" is {c["this"]}' if c.get("this") else "")
            user = P.user_prefix(srv.core.now(), screen) + c["text"]
            _, tools = P.fit(system, [], user, tools, lambda t: t.schema(profile["desc_chars"]), profile, rank_for_dropping(tools, c["text"], groups))
            run = Run("eval", srv.bus, dict(srv.settings.get("budgets")))
            schemas = [t.schema(profile["desc_chars"]) for t in tools]
            try:
                text, calls, _ = await _call_model(run, provider, [{"role": "system", "content": system}, {"role": "user", "content": user}], schemas)
            except Exception as e:
                text, calls = f"error: {e}", []
            got = calls[0] if calls else None
            problems = []
            if c["tool"] is None:
                if got:
                    problems.append(f"called {got['name']} but no tool was wanted")
            elif not got:
                offered = [t.name for t in tools]
                problems.append(f"no tool called (offered: {', '.join(offered) or 'none'}); said {text[:80]!r}")
            elif got["name"] != c["tool"]:
                problems.append(f"called {got['name']}, wanted {c['tool']}")
            else:
                args = got.get("arguments") or {}
                if isinstance(args, str):
                    args = json.loads(args or "{}")
                problems += matches(c.get("args"), args)
            if problems:
                print(f"FAIL [{name}] {c['text']!r}: {'; '.join(problems)}")
            else:
                ok_n += 1
                passed += 1
                if a.verbose:
                    print(f"ok   [{name}] {c['text']!r} -> {got and got['name']} {got and got.get('arguments')}")
        print(f"{name}: {ok_n}/{len(cases)}")
    print(f"\nrouting eval: {passed}/{total} passed with {mid} in {time.time() - t0:.0f}s")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
