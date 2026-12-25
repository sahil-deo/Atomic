# Getting started

1. [Install](#1-install)
2. [Connect a model](#2-connect-a-model)
3. [Connect your accounts](#3-connect-your-accounts)
4. [Choose what Atomic can reach](#4-choose-what-atomic-can-reach)
5. [Add MCP servers](#5-add-mcp-servers)
6. [Skills, voice and notifications](#6-skills-voice-and-notifications)
7. [If something does not work](#7-if-something-does-not-work)

**Settings** is the gear at the right of the bottom bar.

## 1. Install

You need **Python 3.12+** and **[uv](https://docs.astral.sh/uv/)**. Run these in the repository folder.

```bash
# macOS and Linux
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

Open `http://127.0.0.1:5080` in your browser; Atomic does not open it for you.

| Option | Does |
|---|---|
| `--port <port>` | listens on another port (default 5080, or the `server.port` setting) |
| `--host <addr>` | listens on another address (default `127.0.0.1`, or the `server.host` setting) |
| `--mode tui` | works in this terminal instead of the browser ([guide](terminal.md)) |

## 2. Connect a model

A new setup has no models. The chat shows **Connect a model**: pick a provider, paste a key if it needs one, and choose a model. The first one you add becomes the default. Add more in **Settings → Models**.

| Provider | What you need |
|---|---|
| **Ollama** (local) | [Ollama](https://ollama.com) and a model. The reference is `ollama pull qwen3:4b-instruct`. |
| **OpenAI-compatible** | A URL, and a key if the service needs one: OpenAI, Groq, OpenRouter, LM Studio, llama.cpp, vLLM and others. |
| **Anthropic**, **Gemini** | An API key. |
| **Claude Code** | The `claude` command, installed and signed in on this computer. No API key; usage counts against your Claude plan. It acts only through Atomic's tools, so approvals still apply. |

Keys are kept in your operating system's credential store.

**Fallbacks.** In **Settings → Models**, press **Use as fallback** on one or more models. If the chosen model cannot be reached, or fails before it says anything, they are tried in order and the chat says which one answered.

**Private apps.** You can keep an app to local models only, so its data is never sent to a cloud model. While any app is set this way, a local model falls back only to other local ones. Local-only projects work the same way.

## 3. Connect your accounts

Open **Settings → Accounts**. All of these are optional.

### Google (Gmail and Calendar)

1. Follow the checklist under **Set up Google**. Each step links to the right Google Cloud page. At the end, import the client JSON you downloaded.
2. Press **Add a Google account**. Repeat for more accounts, and choose which ones show in Gmail and Calendar.

If you leave your Google client in "Testing", Google ends each sign-in after about 7 days.

### GitHub

Create a fine-grained personal access token at `github.com/settings/tokens` with access to the repositories you want, and paste it in.

### Slack

1. Create an app at `api.slack.com/apps` and add the **User Token Scopes** listed in the Slack section of Settings.
2. Install it to your workspace and paste the **User OAuth Token**. It starts with `xoxp-`.

### Telegram

1. At `my.telegram.org`, open "API development tools", create an app, and copy its `api_id` and `api_hash`.
2. Enter them with your phone number, then the login code, then your two-step password if you have one.

The session gives full access to your account. It is kept in your credential store, and **Sign out** ends it in Telegram too. Every message Atomic sends asks you first.

## 4. Choose what Atomic can reach

- **Shared folders** (**Settings → General → Shared folders**) are the folders Files, Code, Terminal and the assistant may use. The default is `~/Documents`.
- **Projects** are folders of code. **Code** asks which one to open; **Open folder…** adds a new one, and the name above the file tree switches between them. Opening a project shares its folder. **Settings → Projects** lists them.

Only Code starts in the open project. The terminal and everything else start in your first shared folder, and can still reach your projects.

## 5. Add MCP servers

Open **Settings → MCP servers**, or put an `mcp.json` file in the [data folder](../README.md#your-data).

- **Command (stdio):** a program on this computer, such as `npx -y @modelcontextprotocol/server-memory`.
- **URL (Streamable HTTP):** a server elsewhere, with optional OAuth2.
- **Secrets:** environment variables or headers, one `NAME=value` per line. They go in the credential store.

**Edit config** on a server's card changes any of this. Turn off the tools you do not need: a shorter list helps small models choose the right one.

## 6. Skills, voice and notifications

### Skills

A skill is a set of instructions you use often. Add one under **Settings → Personalize → Skills** with a name, an optional description and the instructions.

In chat, type `/` to pick it. Text after the name is added to the request: `/standup only the API work`. A skill uses the tools its words point to, so name the app or task in it ("read my unread mail").

You can also ask the assistant to list, read, add, change or delete skills; say "skill" in the request. Every change shows you the text and waits for your approval.

### Live voice

With a Google Gemini model and key saved, press **Talk to Atomic** in the bottom bar, or `⌘J` (`Ctrl+J`). It can open and close panels, read what is on the screen, click, and type what you dictate. Anything that needs approval shows a card for you to click.

- Your voice, what it reads on the screen and tool results go to Google. On Gemini's free tier, Google uses them to improve its products.
- The browser allows the microphone only at `127.0.0.1` or `localhost`, or over HTTPS.

### Notifications

**Settings → Notifications** sets each app to **Pop-up and bell**, **Bell only** or **Off**, and can turn off desktop pop-ups altogether. One **Sound** choice applies to all of them. Rules, agents and scripts share one entry. Approval requests and agents' questions always reach you.

## 7. If something does not work

| Problem | Try |
|---|---|
| The page does not open | Check that `atomic` is still running, and use the address it printed. |
| The port is in use | Start it with `--port 5081`. |
| The model is "not available" | For a local model, check that Ollama is running. For a cloud one, check the key in **Settings → Models**. |
| Google signs you out every week | The Google client is in "Testing". See [Google](#google-gmail-and-calendar). |
| The assistant cannot find a file | Add its folder under **Shared folders**. |
| A page opened at another host name is refused | Add the name to `server.names` in `settings.json` in the data folder. IP addresses and this computer's name always work. |

Next: [Apps and workspace](apps-and-ui.md).
