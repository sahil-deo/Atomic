# Architecture

Atomic is organized into a small, capability-enforcing core, an agent runtime tuned for 4B local models, sandboxed apps, connectors, and a dependency-free vanilla JS frontend.

---

## Directory Overview

```text
atomic/
├── __main__.py          # CLI entry point (`atomic`)
├── config.py            # Data directory (ATOMIC_HOME) and paths
├── server.py            # Starlette ASGI app, SSE event stream, REST routes
├── mcp_client.py        # External MCP client (stdio & Streamable HTTP + OAuth2)
├── own_page.py          # Refuses requests from other websites
├── jobs.py              # Scheduled scripts
├── automations.py       # When something happens, ask the model, then act (see automations.md)
├── agents.py            # Dedicated agents that stay on one task (see agents.md)
├── proactive.py         # Background suggestions: notices what needs you (see proactive.md)
├── flows.py             # Agents with written-out steps: triggers, scripts, waiting for files (see agents.md)
├── watching.py          # How rules and agents look for new issues, mail, Slack and Telegram messages
├── core/                # Capability enforcement, DB, layout, approvals, undo
│   ├── api.py           # Public surface imported by apps
│   ├── core.py          # App/tool dispatch & permission checks
│   ├── approvals.py     # Confirmation queue for external/sensitive writes
│   ├── undo.py          # Undo stack for local writes
│   ├── layout.py        # Pure layout tree operations (splits, tabs, floating)
│   ├── ui.py            # Persisted UI state, saved layouts, theme, panel aliases
│   ├── builtin.py       # Built-in core tools (db.*, fs.*, doc.*, net.fetch, net.request, cache.*)
│   ├── projects.py      # Projects (folders) and which paths may be reached
│   ├── secrets.py       # OS credential store wrapper (keyring)
│   └── ...
├── agent/               # Model loop, tool routing, memory, providers
│   ├── loop.py          # Agent turn loop & single-render fast path
│   ├── router.py        # Intent/app routing for small models
│   ├── core_tools.py    # Core tools exposed to the model (ui_*, memory, etc.)
│   ├── voice.py         # Live voice, which can work the whole app, through Gemini's Live API
│   ├── guards.py        # Safety & untrusted-content guards
│   ├── providers/       # Ollama, OpenAI-compatible, Anthropic, Gemini, Claude Code
│   └── ...
├── connectors/          # Outside service integrations (google, github, slack, telegram, generic)
├── apps/                # One folder per app; _reference is the template
├── tui/                 # Terminal interface, a client of the same HTTP API and events (see terminal.md)
│   ├── host.py          # Joins the running server, or runs one in a thread
│   ├── app.py           # The screen, server events and commands
│   ├── lenses.py        # What each app shows beside the chat, and its keys
│   └── ...
└── web/                 # Vanilla JS + CSS frontend (index.html, css/app.css, js/*.js)
```

---

## How a request runs

```text
 you ──► chat ──► router.py ──► loop.py ◄──► model
                  picks a few      │
                  tools            ▼
                              app tool (apps/<id>/app.py)
                                   │  h.call(...)
                                   ▼
                              core tool: checks the app's grant and limits
                                   │
                     ┌─────────────┴─────────────┐
              read, or easy to undo       sends, deletes, writes, runs
                     │                           │
                  runs now              approval card ──► runs, or is refused
                     └─────────────┬─────────────┘
                                   ▼
                     events to every open panel (SSE)
```

---

## Claude Code backend

A saved model with the provider `claude-code` runs `claude -p` on this computer, using its own login. Claude Code's built-in tools, settings, hooks and MCP servers are left out; `agent/claude_code.py` serves Atomic's tools to it over MCP (`/mcp/claude`, with a token that lasts one request), so approvals and undo work as usual. It is offered every tool, counts as a cloud model, and is not used as a fallback.

## Code app

`apps/code` is an editor built on Monaco, the open-source editor inside VS Code. It is bundled in `web/vendor/monaco` (rebuild it with `node scripts/vendor_monaco.mjs`) and loads only when the panel opens.

- **Problems**: Monaco checks JavaScript, TypeScript, JSON, CSS and HTML in the page, knowing only the open files, so it does not report imports it cannot find. `core/code.py` checks Python with Ruff, and TOML. Nothing from the project is run, so a project's own ESLint is not used.
- **Saving**: `fs.write` takes the time the file had when it was read and refuses if it has changed since. Unsaved text is kept in the browser, and files changed elsewhere reload unless they have unsaved text. Files that are not plain UTF-8, or are over 400,000 characters, are read-only.
- **The agent**: `edit_code` replaces exact text, shows the diff on an approval card, and returns the problems left in the file. With the Code panel on screen, cloud models get more steps per request (`CODING` in `agent/runs.py`).

## Live voice

The voice button in the status bar (or `mod+j`, or the leader key then `v`) starts a live session with Gemini (`gemini-4-live`). It is not a chat: it has no conversation, and nothing said is transcribed or saved.

- `web/js/voice.js` streams the microphone to `/api/voice/ws`; `agent/voice.py` joins it to Gemini's Live API, so the API key stays on the server. `web/js/voice-ui.js` draws the orb and its approval cards.
- Gemini gets every app tool cloud models may use, the `ui_` tools, and `screen_look`, `screen_read`, `screen_go` (to a section inside an app, opening it if needed), `screen_click`, `screen_type`, `screen_key` and `screen_scroll`, which the page carries out in `web/js/hands.js`. It reads the page's text and controls, not pixels, so PDFs, embedded mail and pictures are not seen. Panels of local-only apps are not read.
- **Speak, show or open**: `SPOKEN` in `agent/voice.py` holds the rules. The verb decides: "show" and the like always call `screen_show`, "open" or only an app's name opens the app, and anything else is spoken, unless it is no use by ear. `evals/voice.py` tries phrases on the real model. `screen_show` draws what the last app tool found from its own result (its `View`, with working buttons, or markdown), so the model picks items but does not retype them.
- **Approvals**: a click in a panel normally counts as the owner's and needs no card. After voice worked the page, `api.js` marks its requests until the owner clicks or types again. App calls then run with the origin `voice`, which follows the assistant's rules in `core.needs_card`; `agent/voice_guard.py` covers settings, accounts and other routes. Typing in a terminal always shows a card. Voice cannot approve, turn on auto-approve, or type passwords, and things only the owner may do in a panel (such as editing automations and agents) are refused.
- Reading a panel that can show outside content marks the request as untrusted, so changes need a card until Gemini has finished that turn.
- It reconnects when Gemini closes a session, turns itself off after 10 quiet minutes, and hangs up when asked (`voice_hang_up`).
- Settings (in `settings.json`): `voice.model`, and `voice.voice` for a Gemini voice name.

## Security & Trust Model

1. **Capability-based app sandbox**: Apps only import `atomic.core.api` and can only invoke core tools declared in `APP.uses` (with optional argument/URL limits).
2. **Untrusted content tracking**: Content from external sources (emails, MCP tools, `net.fetch`, `net.request`) is marked untrusted in the run context so guards can enforce confirmation before sensitive follow-up actions.
3. **Approval gates**: Read operations and easily undoable local writes (`db.put`, `db.delete`) run immediately; external writes and shell commands request explicit user approval via approval cards.
4. **Credential isolation**: API keys, OAuth tokens, and MCP secrets live in the OS credential store and are never exposed to apps or the frontend.
5. **Own page only**: `own_page.py` refuses requests and sockets that come from another website, and host names it does not know. To open Atomic at a name of your own, add it to `server.names` in `settings.json`; IP addresses and this computer's name always work.

---

## Agent Loop & 4B Model Design

- **Narrowed toolsets**: `router.py` selects relevant app/MCP tool groups per request so a 4B model only sees a small, high-signal set of tools.
- **Plain-lookup fast path**: Tools with a `render` formatter return formatted Markdown directly on a single-call first turn in `loop.py`, avoiding an unnecessary second model call.
- **Live panels**: a change to an app's own data sends `app_data`, and to files `files_changed`. A change through a connector sends `app_changed` from `core.call_app_tool`, which also drops the server's saved copy of that app's slow reads; `web/js/panels.js` then calls the `refresh` each panel exposes, waiting while the owner is typing in it.
- **Live event bus**: Server state changes (`app_data`, `layout`, `layouts`, `conversations`, `approvals`, `undone`, `timers`) are pushed over SSE to keep all open panels synchronized.
