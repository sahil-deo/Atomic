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

---

## 2. Configuring Models

On a new setup the chat shows **Connect a model**: pick a provider, paste a key if it needs one, and choose a model from the list. Later, use **Settings → Models** (the gear icon in the bottom status bar):

- **Ollama (local)**: Install [Ollama](https://ollama.com) and pull the reference model:
  ```bash
  ollama pull qwen3:4b-instruct
  ```
  A new setup has no models: add one here, with its id, before chatting. The first model you add becomes the default.
- **Cloud / OpenAI-compatible APIs**: Add providers for OpenAI, Anthropic, Gemini, Groq, OpenRouter, LM Studio, llama.cpp, or vLLM. API keys are saved in your OS credential store (`keyring`).
- **Claude Code**: if the `claude` command is installed and logged in on this computer, choose **Claude Code** as the provider and pick a model. No API key is needed and usage counts against your Claude plan. It acts only through Atomic's tools, so approvals still apply.
- **Private / Local-only apps**: You can mark apps as local-only so their data is never sent to cloud models.

---

## Skills

A skill is a set of instructions you use often. Add one under **Settings → Personalize → Skills** with a name, an optional description and the instructions. In chat, type `/` to pick it. Text after the name is added to the request: `/standup only the API work`. A skill uses the tools its instructions and your text point to, so name the app or task in the instructions ("read my unread mail"). 

You can also ask the agent to list, read, add, change or delete skills; say "skill" in the request. Every change waits for your approval and shows the text first.

---

## 3. Connecting Accounts

Open **Settings → Accounts**:

- **Google (Gmail & Calendar)**:
  1. Follow the checklist under **Set up Google**: each step links to the right Google Cloud page. At the end, import the client JSON you downloaded.
  2. Click **Add a Google account**.
  3. Multiple Google accounts are supported; you can toggle which accounts appear in your combined **Gmail** inbox and **Calendar** views.
- **GitHub**:
  - Create a fine-grained personal access token at `github.com/settings/tokens` and paste it into the GitHub section.

---
- **Telegram** (your own account):
  - At `my.telegram.org`, open “API development tools”, create an app, and copy its `api_id` and `api_hash`.
  - In **Settings → Accounts → Telegram**, enter them with your phone number, then the login code, then your two-step password if you have one.
  - The session gives full access to your account. It is kept in your credential store; **Sign out** ends it in Telegram too. Every message Atomic sends asks you first.

## Notifications

**Settings → Notifications** sets each app to **Pop-up and bell**, **Bell only** or **Off**, and can turn off desktop
pop-ups altogether. One **Sound** choice applies to all of them. Rules, agents and scripts share one entry. Approval requests and agents' questions always reach you.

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

- **Shared folders** (**Settings → General → Shared folders**): Controls which folders outside projects can be accessed by **Files**, **Terminal**, and the agent (`~/Documents` by default).
- **Projects** (**Settings → Projects**): Narrow what is available in a project—custom instructions, allowed folders, enabled apps, disabled tools, default model, default layout, and local-only mode.

## Fallback models

In **Settings → Models**, press **Use as fallback** on one or more saved models. If the chosen model cannot be reached or returns an error before it says anything, the fallbacks are tried in order and the chat says which one answered. A local model only falls back to local ones while any app is set to local models only, and so do local-only projects.
