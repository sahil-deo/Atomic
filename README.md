# Atomic

**A personal assistant that runs on your own computer.** It works with your mail, calendar, code, files and notes, asks before it does anything that matters, and is designed so that a 4B local model is enough.

![Atomic with the Today panel open beside a chat that has just set a reminder](Docs/images/workspace.webp)

- **Local first, any model.** Run a small model with [Ollama](https://ollama.com), use an API key, or use the Claude Code already signed in on your computer.
- **Real apps, not only a chat.** You and the assistant work in the same panels, on the same data.
- **Asks first.** Sending, deleting and running commands wait for your approval. Changes to notes, to-dos and layouts can be undone.
- **Yours to arrange.** Drag panels where you want them, or ask: "open notes on the right".

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or later. Run these in a copy of this repository.

**macOS and Linux**

```bash
uv venv --python 3.12
uv pip install -e .
.venv/bin/atomic
```

**Windows (PowerShell)**

```powershell
uv venv --python 3.12
uv pip install -e .
.venv\Scripts\atomic
```

Open **http://127.0.0.1:5080**. The chat asks you to connect a model. To use a local one, install Ollama and pull the reference model first:

```bash
ollama pull qwen3:4b-instruct
```

[Getting started](Docs/getting-started.md) covers the other models, Google, GitHub, Slack, Telegram and MCP servers.

## A look around

### It shows you before it acts

An approval card shows the exact message, command or change. Once a request has read something written by others, such as an email, every change it makes needs a card.

![An approval card in the chat showing the text of a file before it is written](Docs/images/approval.webp)

### Mail and calendar

Several Google accounts in one inbox and one calendar.

![A combined Gmail inbox beside a week in the calendar](Docs/images/mail-calendar.webp)

### Code

An editor with tabs, splits, search and live errors. The assistant can read, search, change and check the same files.

![The code editor with a Python file open and the assistant explaining a function](Docs/images/code.webp)

### Notes and to-dos

Cards with colors and checklists, and to-dos with reminders in plain words such as "every Sunday at 10am". There are five themes, Glass, Matte, Neo-brutalism, Terminal and Paper, each in light and dark.

![Notes and to-dos side by side in the light theme](Docs/images/notes-light.webp)

### Presentations

Slides written in markdown, with speaker notes and a full-screen mode.

![A slide with a table, its speaker notes and the slide strip](Docs/images/presentations.webp)

### Whiteboard

A canvas for drawing by hand, or describe a system design and the assistant draws it.

![A system design on the whiteboard, drawn from a description in the chat](Docs/images/whiteboard.webp)

### Automations

Rules, agents and scripts that run by themselves, in one list.

![The automations list with a rule for new email open](Docs/images/automations.webp)

<sub>The screenshots show the real app with sample data and scripted model replies.</sub>

## What is included

| | Apps |
|---|---|
| **Productivity** | Today, Notes, To-dos, Calendar, Files, Presentations, Whiteboard |
| **Communication** | Gmail, Slack, Telegram, Contacts |
| **Developer** | Code, Terminal, GitHub, Postman, Telemetry |
| **Assistant** | Automations, Suggestions |

There is also:

- **MCP servers:** add your own, by command or URL, and choose which of their tools to use.
- **Skills:** save instructions you use often and run them with `/name`.
- **Live voice:** talk to Atomic and have it work the app, through Google Gemini.
- **A terminal interface:** `atomic --mode tui`. See [the guide](Docs/terminal.md).

[Apps and workspace](Docs/apps-and-ui.md) describes each app, layouts and keyboard shortcuts.

## Your data

- Conversations, settings and app data stay in a folder on your computer. API keys and sign-ins go in the operating system's credential store.
- With a cloud model, your requests and what the assistant reads for them go to that provider. You can keep chosen apps to local models only.
- The assistant can reach `~/Documents` and the projects you open in Code. Change this in **Settings → General → Shared folders**.

| System | Data folder |
|---|---|
| macOS | `~/Library/Application Support/atomic` |
| Linux | `~/.local/share/atomic` |
| Windows | `%LOCALAPPDATA%\atomic` |

Set `ATOMIC_HOME` to use another folder.

## Documentation

| Using Atomic | Building on it |
|---|---|
| [Getting started](Docs/getting-started.md) | [Building apps](Docs/building-apps.md) |
| [Apps and workspace](Docs/apps-and-ui.md) | [Architecture](Docs/architecture.md) |
| [Automations](Docs/automations.md) and [agents](Docs/agents.md) | [Design](Docs/requirements.md) |
| [Suggestions](Docs/proactive.md) | [Guide for coding agents](AGENTS.md) |
| [Terminal interface](Docs/terminal.md) | |

## Development

```bash
uv pip install -e ".[dev]"
.venv/bin/python -m pytest -q      # unit and integration tests
node scripts/smoke.mjs             # opens every panel in headless Chrome
node scripts/verify_ui.mjs         # UI flows
node scripts/screenshots.mjs       # retakes the screenshots above
```

Each app is one folder in `atomic/apps/`. To start a new one, run `.venv/bin/python scripts/new_app.py <id> "<Name>"` and follow [Building apps](Docs/building-apps.md).

## License

[MIT](LICENSE)
