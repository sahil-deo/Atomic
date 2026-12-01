# Getting Started

This guide covers installing Atomic, configuring models, connecting accounts, and adding MCP servers.

---

## 1. Installation

Atomic requires **Python 3.12+** and **[uv](https://docs.astral.sh/uv/)**.

```bash
# macOS / Linux
uv venv --python 3.12
uv pip install -e .
.venv/bin/atomic
```

```powershell
# Windows (PowerShell)
uv venv --python 3.12
uv pip install -e .
.venv\Scripts\atomic
```

By default, Atomic serves the web UI at `http://127.0.0.1:5080`.

### CLI Options

| Flag | Description |
|---|---|
| `--host <addr>` | Bind address (overrides `server.host` setting) |
| `--port <port>` | Bind port (overrides `server.port` setting) |
| `--no-browser` | Do not automatically open a browser tab on startup |

---

## 2. Configuring Models

Open **Settings → Models** (click the gear icon in the bottom status bar):

- **Ollama (local)**: Install [Ollama](https://ollama.com) and pull the reference model:
  ```bash
  ollama pull qwen3:4b-instruct
  ```
  Ollama works with zero extra configuration.
- **Cloud / OpenAI-compatible APIs**: Add providers for OpenAI, Anthropic, Gemini, Groq, OpenRouter, LM Studio, llama.cpp, or vLLM. API keys are saved in your OS credential store (`keyring`).
- **Private / Local-only apps**: You can mark apps as local-only so their data is never sent to cloud models.

---

## 3. Connecting Accounts

Open **Settings → Accounts**:

- **Google (Gmail & Calendar)**:
  1. Create a Google Cloud Desktop OAuth client (instructions are shown inline in Settings).
  2. Enter your Client ID and Client Secret, save, and click **Add a Google account**.
  3. Multiple Google accounts are supported; you can toggle which accounts appear in your combined **Gmail** inbox and **Calendar** views.
- **GitHub**:
  - Create a fine-grained personal access token at `github.com/settings/tokens` and paste it into the GitHub section.

---

## 4. Connecting MCP Servers

Open **Settings → MCP servers** (or place an `mcp.json` file in your `ATOMIC_HOME` data directory):

- **Command (`stdio`)**: Run local MCP servers via command + arguments (e.g., `npx -y @modelcontextprotocol/server-memory`).
- **URL (`http`)**: Connect Streamable HTTP MCP servers, with optional **OAuth2** (dynamic client registration or custom Client ID / Client Secret).
- **Secrets**: Environment variables or headers (`NAME=value`, one per line) are stored in the OS credential store.
- **Editing & Tool Toggles**:
  - Click **Edit config** on any server card to update its name, description, keywords, transport, command/URL, secrets, or project scope.
  - Toggle individual MCP tools on/off—disabling unused tools keeps the tool list small and improves routing accuracy for 4B models.

---

## 5. Projects & Shared Folders

- **Shared folders** (**Settings → General**): Controls which folders outside projects can be accessed by **Files**, **Terminal**, and the assistant (`~/Documents` by default).
- **Projects** (**Settings → Projects**): Narrow what is available in a project—custom instructions, allowed folders, enabled apps, disabled tools, default model, default layout, and local-only mode.
