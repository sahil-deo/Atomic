# Atomic: guide for coding agents

Atomic is a local personal assistant: a Python (Starlette) server, an agent loop tuned for 4B models, apps in
`atomic/apps/`, and a vanilla JS frontend in `atomic/web/` with no build step.

## Setup

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/). Node and Chrome are needed only for the UI checks.

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
.venv/bin/atomic
```

On Windows use `.venv\Scripts\atomic` and `.venv\Scripts\python`.

- It serves http://127.0.0.1:5080. Flags: `--port`, `--host`, `--mode tui` (the terminal interface). It does not open a browser.
- A new setup has no models. The chat shows "Connect a model"; Ollama is optional.
- Do not develop against the owner's real data. Use a throwaway folder and file-based secrets:

```bash
ATOMIC_HOME=/tmp/atomic-dev ATOMIC_SECRETS=file .venv/bin/atomic --port 5081
```

## Checks

```bash
.venv/bin/python -m pytest -q          # unit and integration tests, no network or model needed
node scripts/smoke.mjs                 # opens every panel in headless Chrome, fails on console errors
node scripts/verify_ui.mjs             # UI flows; add suite names from scripts/ui/ to run only those
node scripts/screenshots.mjs           # retakes Docs/images with sample data; add names to retake only those
.venv/bin/python evals/routing.py <id> # tool routing against a local Ollama model (--model <ollama id>)
```

Run pytest after any change, and the UI checks after changing `atomic/web/` or a `panel.js`.
Restart the server after changing Python.

## Layout

| Path | What is there |
|---|---|
| `atomic/core/` | Permissions, approvals, undo, core tools (`builtin.py`), the app API (`api.py`) |
| `atomic/agent/` | Agent loop, tool routing, prompt, model providers |
| `atomic/apps/<id>/` | One folder per app; `_reference/` is the template |
| `atomic/connectors/` | Google, GitHub and generic OAuth |
| `atomic/web/` | Frontend |
| `atomic/tui/` | Terminal interface ([Docs/terminal.md](Docs/terminal.md)); what it shows for each app is in `lenses.py` |
| `tests/`, `scripts/ui/`, `evals/` | Tests, UI suites, routing cases |

More detail: [Docs/architecture.md](Docs/architecture.md), [Docs/building-apps.md](Docs/building-apps.md).

## Building a new app

### 1. Scaffold

```bash
.venv/bin/python scripts/new_app.py bookmarks "Bookmarks"
```

This copies `atomic/apps/_reference/` to `atomic/apps/bookmarks/` (`app.py`, `panel.js`, `evals.json`) and writes
`tests/test_app_bookmarks.py`. Read the comments in the copied files; they are the working reference.

The id is lower-case letters and digits. It must not be `ui`, `memory`, `skills`, `tools` or an existing app's id.

### 2. Backend (`app.py`)

- Import only from `atomic.core.api`. If it lacks something, extend the core API; do not reach into the core.
- Every effect goes through `await h.call("<core tool>", ...)`, and each core tool used must be listed in `APP.uses`.
  Grant only what is needed and limit arguments where possible: `"net.fetch": {"url": ["https://api.example.com/"]}`.
- Core tools include `db.get/query/put/delete`, `cache.get/put`, `fs.*`, `net.fetch`, `notify`,
  `schedule.set/get/cancel/pause/list`. Search for `CoreTool(` to see all of them and their arguments.
- Few tools, each doing one thing. `verb_noun` names, one-sentence descriptions, plain argument names. The model
  sees `<app>_<tool>`, and small models confuse tools that sound alike, across apps too.
- `model=False` for tools only the panel needs. `render=` on read tools whose result can be the whole answer; it may
  return a `View` (a list or details with buttons that run the app's own tools) instead of markdown.
- Raise `ToolError("what is wrong and what to do")` for anything the caller can fix.
- Set `keywords` to the words that mean a request is about this app, and `private=True` for personal data.
- Set `category` (`Productivity`, `Communication`, `Developer` or `Assistant`): its heading when picking an app to open.
- Secrets are `Setting(..., "secret")`; apps never read them.

### 3. Panel (`panel.js`)

- `export function render(el, ctx)`. No module-level state; use the closure or `ctx.state`.
- Build DOM with `ctx.h`. Never put untrusted text into `html:`.
- Use `ctx.icon` (names are in `atomic/web/js/dom.js`) and `ctx.uiSelect` instead of `<select>`.
- Call your own tools with `ctx.call(tool, args)`.
- For a list beside a detail view, call `ctx.collapsible(row)` once both are in the row, so the list can be resized and hidden.
- Subscribe with `ctx.on` and clean up anything else with `ctx.onClose`. Reload on `server:app_data` (for your
  `ctx.app`) and `server:undone`.
- `ctx.expose({ current, navigate, refresh })` tells the agent what "this" means and lets it open an item. `refresh`
  reloads the panel from its `⋯` menu; do not add a Refresh button.

### 4. Tests and evals

- `tests/test_app_<id>.py`: cover each tool's main path. Use the `srv` fixture and `make_run` from `conftest.py`;
  stub outside services. Tests use a fixed clock and never the network.
- `evals.json`: realistic requests with the expected tool and the words its arguments must contain.

### 5. Done means

1. `.venv/bin/python -m pytest -q` passes.
2. `node --check atomic/apps/<id>/panel.js` and `node scripts/smoke.mjs` pass.
3. `.venv/bin/python evals/routing.py <id>` passes, if Ollama is available; say so if it was not run.

## Themes

Glass is `atomic/web/css/app.css`. The others (matte, brutal, terminal, paper) are `atomic/web/css/themes/<id>.css`, which redefine its tokens
under `:root[data-style="<id>"]`. Build UI with the tokens and it works in all of them. Never change glass to suit another
theme; put the difference in that theme's file. A new theme also needs its id in `STYLES` (`atomic/core/ui.py` and
`atomic/web/js/theme.js`), a link in `index.html` and a `[data-look]` picture in `app.css`.

## Conventions

- Keep dependencies few. The frontend has none beyond what is vendored.
- External writes and shell commands must go through an approval card; local writes should be undoable.
- Never log or return secrets.
