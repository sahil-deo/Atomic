"""Create a new app folder from the commented reference app.

    .venv/bin/python scripts/new_app.py notes "Notes"

Creates atomic/apps/<id>/ (app.py, panel.js, evals.json) and tests/test_app_<id>.py. Then: write the app using only
atomic.core.api, make its tests pass, open its panel with no console errors (node scripts/smoke.mjs), and make its
routing eval pass (.venv/bin/python evals/routing.py <id>). Restart the server to load it.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "atomic" / "apps" / "_reference"


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    app_id = sys.argv[1]
    name = sys.argv[2] if len(sys.argv) > 2 else app_id.replace("_", " ").title()
    if not re.fullmatch(r"[a-z][a-z0-9]*", app_id):
        print("The id is lower-case letters and digits, starting with a letter (it prefixes tool names with _).")
        return 2
    dest = ROOT / "atomic" / "apps" / app_id
    if dest.exists():
        print(f"{dest} already exists.")
        return 1
    dest.mkdir()
    for f in ("app.py", "panel.js", "evals.json"):
        text = (REF / f).read_text("utf-8").replace("__ID__", app_id).replace("__NAME__", name)
        (dest / f).write_text(text, "utf-8")
    test = (REF / "test_app.py").read_text("utf-8").replace("__ID__", app_id).replace("__NAME__", name)
    (ROOT / "tests" / f"test_app_{app_id}.py").write_text(test, "utf-8")
    print(f"Created {dest.relative_to(ROOT)} and tests/test_app_{app_id}.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
