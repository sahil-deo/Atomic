# Atomic

A personal assistant that runs on your own computer. It works with your reminders, files, terminal, mail, calendar,
GitHub and the web through apps, and with any MCP server you add. It asks before doing anything that matters, and you
can rearrange its whole interface by asking. It is built so that a 4B local model (`qwen3:4b-instruct` on Ollama) is enough.

The design is in `Docs/requirements.md`. What is left is in `todo.md`.

## Install

You need [uv](https://docs.astral.sh/uv/) and, for the local model, [Ollama](https://ollama.com) with the reference model:

```
ollama pull qwen3:4b-instruct
```

Then, in this folder:

| | macOS and Linux | Windows (PowerShell) |
|---|---|---|
| Install | `uv venv --python 3.12 && uv pip install -e .` | `uv venv --python 3.12; uv pip install -e .` |
| Run | `.venv/bin/atomic` | `.venv\Scripts\atomic` |

Atomic opens in your browser at http://127.0.0.1:5080. Options: `--port`, `--host`, `--no-browser`.

Data (settings, conversations, app data) lives in your system's standard data folder
(macOS `~/Library/Application Support/atomic`, Linux `~/.local/share/atomic`, Windows `%LOCALAPPDATA%\atomic`).
Set `ATOMIC_HOME` to use another folder. Secrets go to the system credential store.

Out of the box Files, the terminal and the agent can reach `~/Documents`. Change the shared folders in
Settings, General, or give a project its own folders.

## Set up

- **Models:** Settings, Models. Ollama works with no setup. Add an OpenAI-compatible server (OpenAI, Groq, OpenRouter,
  LM Studio, llama.cpp, vLLM), Anthropic or Gemini with an API key.
- **Google (Gmail, Calendar):** Settings, Accounts explains how to create your own OAuth client (Desktop app).
- **GitHub:** Settings, Accounts, with a fine-grained personal access token.
- **MCP servers:** Settings, MCP servers, or a `mcp.json` in the data folder (`{"mcpServers": {"name": {"command": ..., "args": [...]}}}`).

## Develop

```
uv pip install -e ".[dev]"
.venv/bin/python -m pytest -q             # tests (no network, no real date or time zone)
node scripts/smoke.mjs                    # starts a throwaway server, opens every panel in headless Chrome, fails on console errors
node scripts/verify_ui.mjs                # exercises concurrent runs, replay, layout drag-and-drop, and settings in headless Chrome
.venv/bin/python evals/routing.py         # routing eval against the real 4B model (needs Ollama, about 2 minutes)
.venv/bin/python scripts/new_app.py <id>  # a new app from the commented reference app
```

Apps live in `atomic/apps/<id>/` and use only `atomic.core.api`.
