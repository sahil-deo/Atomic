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
├── mcp_server.py        # Exposes Atomic tools as an MCP server
├── jobs.py              # Scheduled scripts
├── automations.py       # When something happens, ask the model, then act (see automations.md)
├── agents.py            # Dedicated agents that stay on one task (see agents.md)
├── flows.py             # Agents with written-out steps: triggers, scripts, waiting for files (see agents.md)
├── watching.py          # How rules and agents look for new issues, mail, Slack and Telegram messages
├── core/                # Capability enforcement, DB, layout, approvals, undo
│   ├── api.py           # Public surface imported by apps
│   ├── core.py          # App/tool dispatch & permission checks
│   ├── approvals.py     # Confirmation queue for external/sensitive writes
│   ├── undo.py          # Undo stack for local writes
│   ├── layout.py        # Pure layout tree operations (splits, tabs, floating)
│   ├── ui.py            # Persisted UI state, saved layouts, theme, panel aliases
│   ├── builtin.py       # Built-in core tools (db.*, fs.*, doc.*, net.fetch, cache.*)
│   ├── projects.py      # Project scoping & sandboxing
│   ├── secrets.py       # OS credential store wrapper (keyring)
│   └── ...
├── agent/               # Model loop, tool routing, memory, providers
│   ├── loop.py          # Agent turn loop & single-render fast path
│   ├── router.py        # Intent/app routing for small models
│   ├── core_tools.py    # Core tools exposed to the model (ui_*, memory, etc.)
│   ├── guards.py        # Safety & untrusted-content guards
│   ├── providers/       # Ollama, OpenAI-compatible, Anthropic, Gemini, Claude Code
│   └── ...
├── connectors/          # Outside service integrations (google, github, slack, telegram, generic)
├── apps/                # Sandboxed apps (notes, gmail, gcal, files, reminders, scheduler, automations, agents, terminal, github, slack, telegram)
└── web/                 # Vanilla JS + CSS frontend (index.html, css/app.css, js/*.js)
```

---

## Claude Code backend

A saved model with the provider `claude-code` runs `claude -p` on this computer, using its own login. Claude Code's built-in tools, settings, hooks and MCP servers are left out; `agent/claude_code.py` serves Atomic's tools to it over MCP (`/mcp/claude`, with a token that lasts one request), so approvals and undo work as usual. It is offered every tool, counts as a cloud model, and is not used as a fallback.

## Security & Trust Model

1. **Capability-based app sandbox**: Apps only import `atomic.core.api` and can only invoke core tools declared in `APP.uses` (with optional argument/URL limits).
2. **Untrusted content tracking**: Content from external sources (emails, MCP tools, `net.fetch`) is marked untrusted in the run context so guards can enforce confirmation before sensitive follow-up actions.
3. **Approval gates**: Read operations and easily undoable local writes (`db.put`, `db.delete`) run immediately; external writes and shell commands request explicit user approval via approval cards.
4. **Credential isolation**: API keys, OAuth tokens, and MCP secrets live in the OS credential store and are never exposed to apps or the frontend.

---

## Agent Loop & 4B Model Design

- **Narrowed toolsets**: `router.py` selects relevant app/MCP tool groups per request so a 4B model only sees a small, high-signal set of tools.
- **Plain-lookup fast path**: Tools with a `render` formatter return formatted Markdown directly on a single-call first turn in `loop.py`, avoiding an unnecessary second model call.
- **Live event bus**: Server state changes (`app_data`, `layout`, `layouts`, `conversations`, `approvals`, `undone`, `timers`) are pushed over SSE to keep all open panels synchronized.
