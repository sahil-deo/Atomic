# Atomic

An agent harness that runs on your own computer—built to work well even on a **4B local model** (`qwen3:4b-instruct` via Ollama).

Atomic pairs a tool-calling agent harness with a customizable, multi-pane workspace of built-in apps (**Notes**, **Gmail**, **Calendar**, **Files**, **To-dos**, **Automations**, **Terminal**, **GitHub**, and **Telemetry**) plus any **MCP servers** you connect. Every action that changes outside state asks for approval first, local writes can be undone, and you can rearrange the entire interface by dragging panels or asking the agent.

---

## Highlights

- **Local-first & model-flexible**: Add a local Ollama model (such as `qwen3:4b-instruct`), or connect OpenAI-compatible APIs (OpenAI, Groq, OpenRouter, LM Studio, llama.cpp, vLLM), Anthropic, or Gemini. Or use the Claude Code already logged in on your computer, with no API key.
- **Built-in Apps**:
  - **Notes**: Notion-style pages with seamless text, headings (`H1`/`H2`), bullet/numbered/checklist (`toggle`) lists, tables, and drag-and-drop block reordering.
  - **Gmail**: Combined multi-account inbox with **Inbox**, **Sent**, **Starred**, **Spam**, and **Unread** views, thread reader, and compose.
  - **Calendar**: Day, week, month, and agenda views across Google accounts.
  - **Files**: Browse and search your folders; read PDFs, images, Word documents, slides, spreadsheets and CSVs; get text out of scans with offline OCR.
  - **To-dos**: A to-do list with optional one-off or repeating reminders, system notifications and snooze.
  - **Automations**: Rules, agents and scheduled scripts in one list, with one run history.
  - **Terminal**: Live interactive shell over WebSocket.
  - **GitHub**: Repository browser, issues, pull requests, and README viewer.
- **MCP Support**: Connect `stdio` or Streamable HTTP (with optional OAuth2) MCP servers, toggle individual tools, and edit server configs right in Settings.
- **Customizable Workspace**: Split, tab, float, maximize, and drag-and-drop panels; save and switch named layouts; use the Command Bar (`Cmd/Ctrl+K` or `Commands` button) for quick actions.
- **Safe by Default**: Approval cards for external writes, OS credential store for secrets, project-level sandboxing, and one-click Undo for local changes.

---

## Quick Start

### Prerequisites

- [uv](https://docs.astral.sh/uv/) (Python 3.12+)
- [Ollama](https://ollama.com) (optional, for local models; then add the model in **Settings → Models**):
  ```bash
  ollama pull qwen3:4b-instruct
  ```

### Install & Run

| Platform | Install | Run |
|---|---|---|
| **macOS & Linux** | `uv venv --python 3.12 && uv pip install -e .` | `.venv/bin/atomic` |
| **Windows (PowerShell)** | `uv venv --python 3.12; uv pip install -e .` | `.venv\Scripts\atomic` |

Atomic starts at **http://127.0.0.1:5080**. Open that address in your browser.

CLI options:
- `--host <addr>` — address to listen on (default from `server.host` setting)
- `--port <port>` — port to listen on (default `5080`)

### Data & Secrets

- **Data folder** (settings, conversations, app data):
  - macOS: `~/Library/Application Support/atomic`
  - Linux: `~/.local/share/atomic`
  - Windows: `%LOCALAPPDATA%\atomic`
  - Override with `ATOMIC_HOME=/path/to/dir`
- **Secrets** (API keys, OAuth tokens, MCP secrets) are stored in your OS credential store via `keyring`.
- **Shared folders**: Files, Terminal, and the agent can access `~/Documents` by default (configurable in **Settings → General → Shared folders** or per project).

---

## License

[MIT](LICENSE)

---

## Documentation

Coding agents: see [AGENTS.md](AGENTS.md).

Detailed guides live in [`Docs/`](Docs/):

- **[Getting Started](Docs/getting-started.md)** — Setup for models, Google (Gmail & Calendar), GitHub, MCP servers, and projects.
- **[Apps & Workspace UI](Docs/apps-and-ui.md)** — Using the built-in apps, layouts, command bar, and shortcuts.
- **[Automations](Docs/automations.md)** — Rules, agents and scripts.
- **[Agents](Docs/agents.md)** — Give one a task and it stays on it.
- **[Building Apps](Docs/building-apps.md)** — How to scaffold, build, test, and evaluate a new Atomic app.
- **[Architecture](Docs/architecture.md)** — Core, agent loop, connectors, MCP client, server, and security model.
- **[Requirements & Design](Docs/requirements.md)** — Original product design and specification.

---

## Development

```bash
uv pip install -e ".[dev]"

.venv/bin/python -m pytest -q             # run unit & integration tests
node scripts/smoke.mjs                    # headless Chrome smoke test across panels
node scripts/verify_ui.mjs                # end-to-end UI checks, one suite per file in scripts/ui/
.venv/bin/python evals/routing.py         # routing eval against local 4B model (requires Ollama)
.venv/bin/python scripts/new_app.py <id>  # scaffold a new app in atomic/apps/<id>/
```

Apps live in `atomic/apps/<id>/` and interact with the system exclusively through `atomic.core.api`.
