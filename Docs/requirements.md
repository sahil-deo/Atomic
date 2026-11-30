# Atomic: design

## 1. What it is

Atomic is a personal assistant that runs on your own computer. It works with your mail, calendar, code, files, terminal and the web through **apps** and through any **MCP server** you add. It asks before doing anything that matters, and you can rearrange its whole interface by asking.

It works with any model: a small local one through Ollama, any API with a key, or Claude Code as the backend. It is designed so that **a 4B local model is enough**, which keeps it fast and reliable everywhere. Larger models only make it better.

The model **uses** apps and tools. It never writes app code. New apps are written by a capable coding agent working in this repository, reviewed by the owner, and shipped like any other code.

## 2. Who it is for

One person on their own machine running macOS, Windows or Linux, who wants an assistant that works quickly on modest hardware, can use their own data locally, and does not act behind their back.

## 3. Goals

1. **Reliable on a 4B model.** Few, sharp tools per request; small, stable prompts; simple lookups answered without a second model call; guards against the ways small models fail. Every feature must work on the reference 4B model (`qwen3:4b-instruct` on Ollama).
2. **Any model.** Local or cloud, chosen per conversation or per project, without changing apps.
3. **Any OS.** The same features on macOS, Windows and Linux. Nothing assumes one platform.
4. **Extensible two ways.** Apps written by a coding agent against one small core, and any MCP server added by the owner without code.
5. **Yours to arrange.** Panels can be placed anywhere by asking; layouts can be saved and restored; every change can be undone.
6. **Asks before it acts.** Anything that sends, deletes, runs commands or cannot be undone shows exactly what will happen first.

## 4. Non-goals

- The model writing apps, tools, HTML, CSS or JavaScript.
- Installing or loading apps while the server runs. Apps arrive through the repository and a restart. (MCP servers can be added at runtime; see 9.)
- App or skill marketplaces.
- Several users or a hosted service.
- Voice input and spoken replies (v2).

## 5. Roles

| Who | When | Does |
|---|---|---|
| Model (any backend) | Runtime | Uses apps and MCP tools, answers questions, researches the web, schedules work, arranges the interface |
| Coding agent | Build time, in this repo | Writes apps and connectors and extends the core, following the app contract |
| Owner | Both | Approves actions at runtime, adds MCP servers, sets up projects, reviews and commits code |

## 6. Architecture

Three layers:

```
core   Runs the agent, talks to models, holds secrets, performs effects, asks for approval.
       Small. Changed only with the owner's review.
apps   Every app, including those that ship with Atomic. Built only on the public core API.
user   Settings, projects, MCP servers, layouts, theme and keys.
```

- **No privileged apps.** Shipped apps use exactly the API a new app would. If an app needs something the API lacks, extend the API; never reach into the core.
- Completeness test: Gmail, the most demanding app, is built on the public API alone with no workarounds.

```
 browser UI ──HTTP + event stream──► server
                                       ├─ agent loop ─── model providers (Ollama, OpenAI-compatible,
                                       │                  Anthropic, Gemini, ...) or an agent backend
                                       │                  (Claude Code)
                                       ├─ approvals, untrusted-content tracking
                                       ├─ projects (what each workspace may use)
                                       ├─ core tools ─── connectors ─── Google, GitHub, search, ...
                                       ├─ MCP client ─── any MCP server (stdio or HTTP)
                                       ├─ MCP server ─── exposes Atomic's tools to agent backends
                                       ├─ scheduler
                                       ├─ secrets (OS credential store)
                                       └─ apps
```

## 7. Technology

- **Server:** Python 3.12, an async web framework (Starlette or similar), server-sent events for live updates, SQLite for conversations, app data and schedules. Python runs the same on all three OSes and has mature libraries for OAuth, MCP and terminals.
- **Front end:** plain JavaScript ES modules, no framework and no build step. Third-party code (for example xterm.js for the terminal) is vendored in one folder.
- **Cross-platform libraries** (or equivalents): `platformdirs` for data and config folders, `keyring` for the OS credential store (macOS Keychain, Windows Credential Manager, Linux Secret Service), `send2trash` for deleting to the trash, `ptyprocess` on macOS and Linux with `pywinpty` on Windows for the terminal, the official MCP Python SDK.
- **Install and run:** one command to install and one to start, documented for each OS. Opens in the default browser.
- **Dependencies:** keep them few. Each one needs a reason.

### 7.1 OS rules

- Paths are built with the path library, never by joining strings with `/` or `\`.
- Data and config live in the OS's standard folders (via `platformdirs`), overridable by one environment variable.
- The terminal uses the user's default shell: zsh or bash on macOS and Linux, PowerShell on Windows.
- Notifications use the OS's native mechanism, with an in-app fallback.
- The scheduler runs inside Atomic, not through cron, launchd or Task Scheduler.
- If no OS credential store is available (some headless Linux setups), fall back to a file only the user can read, and say so in settings.

## 8. Models

### 8.1 Providers

The agent loop talks to one interface. Each provider implements it:

| Provider | Covers |
|---|---|
| **Ollama** | local models; the reference 4B |
| **OpenAI-compatible** | any API with a base URL and key: OpenAI, Groq, OpenRouter, LM Studio, llama.cpp server, vLLM and others |
| **Anthropic** | Claude models through the API |
| **Google Gemini** | Gemini through the API |

Each saved model has a **profile**: context size, whether it supports native tool calls, sampling settings, and how many tools it can be offered at once. The 4B profile is the tightest; larger models get more room. Models without native tool calling are out of scope for v1.

The owner chooses a default model, and can override it per project and per conversation.

### 8.2 Agent backends: Claude Code

An agent backend is an outside agent that runs its own loop. The first is **Claude Code**:

- Atomic runs Claude Code headless (through the Claude Agent SDK or the CLI's streaming JSON mode; check the current docs for which fits best).
- Atomic exposes its own tools (apps, MCP servers, project limits) to Claude Code through a **local MCP server**, one session per conversation.
- Claude Code's own file and shell tools are limited to the project folder or turned off, so it acts through Atomic's tools.
- Claude Code's permission requests are routed to Atomic's approval cards (the SDK provides a permission callback for this). The owner approves in one place, whatever the backend.
- Its replies and tool calls stream into the normal chat.

Other agents that speak the Agent Client Protocol (ACP) can be added the same way later.

### 8.3 Private data and cloud models

Each app marks whether its data is private. When a conversation uses a cloud model or agent backend, the chat header shows it. The owner can mark a project or an app as "local models only".

## 9. MCP servers

An MCP server is a set of tools. The owner can add any MCP server, and its tools become available to the agent like an app's.

- **Adding:** in settings, or in a config file. Supports stdio servers (a command to run) and Streamable HTTP servers (a URL, with optional headers or OAuth). Secrets go in the credential store. Servers can be added, removed, restarted and turned off without restarting Atomic.
- **Where they apply:** globally or only in chosen projects (10).
- **Each tool can be turned on or off.** Many MCP servers offer dozens of tools, and a 4B model chooses badly from many. The owner can disable tools a server offers but they do not need.
- **Routing:** each server gets a name, a one-line description and keywords, so it takes part in tool routing like an app (11.5). Its tools are offered only when a request is about it. Long tool descriptions are shortened for small-model profiles.
- **Approvals:** an MCP tool runs outside Atomic, so the core cannot see what it does. A tool marked read-only by its server (the MCP `readOnlyHint` annotation) runs immediately; every other tool asks the first time, and the owner can set it to "always allow". Results from MCP tools count as untrusted content.
- **Status:** settings shows each server's state (running, failed with the error, turned off) and its tools.

## 10. Projects

A project is a workspace with a controlled environment. "No project" uses the global defaults.

A project has:

- **Name and instructions:** text added to every request in the project.
- **Folders:** the only folders Files, the terminal and the agent can reach in that project. The terminal opens in the first one.
- **Apps:** which apps are on. Apps that are off offer no tools, and calls to them are refused.
- **Tools:** individual tools, of apps or MCP servers, turned off inside the project.
- **MCP servers:** servers attached only to this project, plus which global ones apply.
- **Model:** the default model or backend for the project's conversations.
- **Layout:** a default saved layout that opens when the project is chosen.
- **Memory:** facts remembered in the project stay in it.
- **Schedules:** jobs created in a project run with its limits.

Rules:

- The core enforces project limits on every call, not only by hiding tools. A call outside the project's apps, tools or folders fails with a clear message.
- Conversations belong to a project. Switching to a conversation switches to its project.
- Projects are switched from the chat header, the command bar or a key.
- A project folder may contain an instructions file (`ATOMIC.md`). It is shown in project settings and used only after the owner accepts it; if it changes, it is not used until accepted again.

## 11. The core

### 11.1 Core tools

Every effect an app can cause goes through a core tool with a fixed entry. Apps do not touch the network, the filesystem, a shell or a secret directly.

```
gmail.send
  effect:      send          one of: read | write | delete | send | exec
  reversible:  no
  limits:      to             arguments a grant or project can restrict
  describe:    "Send an email to {to}: {subject}"   text for approval cards
```

Starting set:

| Core tool | Effect | Notes |
|---|---|---|
| `fs.read`, `fs.list` | read | within the owner's shared folders and the project's folders |
| `fs.write`, `fs.move` | write | shows a diff on approval |
| `fs.delete` | delete | to the trash |
| `db.get`, `db.query`, `db.put`, `db.delete` | read / write | the app's own tables |
| `net.fetch` | read | web pages and APIs |
| `web.search` | read | through the search connector |
| `<service>.<api>.read/write/send` | per entry | one per connector API, e.g. `google.calendar.write` |
| `shell.run` | exec | through the command classes (12.6) |
| `notify` | write | a system notification |
| `schedule.*` | write | create, change and remove scheduled jobs |

- Each app declares the core tools it uses and gets a handle that allows only those.
- Approval cards are written from `describe` and the real arguments.

### 11.2 Approvals

| Kind of action | What happens |
|---|---|
| Reads | Run immediately |
| Local writes that are easy to undo (a reminder, a layout change, a note edit) | Run immediately, shown in the chat with an Undo |
| Send, delete, exec, anything irreversible | A card showing exactly what will happen: the message, the diff, the command |

- Cards have Approve and Deny with keyboard shortcuts. Stop cancels a waiting card.
- The owner can set any tool to "always allow" in settings.
- Approvals work in background conversations; a conversation waiting for one is marked in the sidebar.

### 11.3 Untrusted content

A run that has read untrusted content (mail, web pages, MCP results, files and invites from others) is marked. After that, nothing that changes things happens without a card, even tools set to "always allow". The card says what the run read.

### 11.4 Connectors

Sign-in and access to outside services live in the core, written once.

- First connectors: **Google** (several accounts), **GitHub**, a **generic OAuth2 / API-key connector**, and **search**.
- A connector holds tokens and offers a request function for its service. It contains no app logic. Apps never see tokens.
- Each service is split into entries per API and access level (`google.gmail.read`, `google.gmail.send`), so one sign-in does not give every app everything.
- Scopes are requested when an app first needs them.

Check against Google's current documentation before building (believed but unverified):

- A personal tool usually needs the owner to create their own Google Cloud project and OAuth client. Write clear setup steps.
- OAuth clients left in "Testing" mode issue refresh tokens that expire after about 7 days.
- Gmail and some Drive scopes are "restricted"; sharing the app with others requires Google verification.

### 11.5 The agent loop

**Mechanism (core):** the loop, budgets, approvals, untrusted-content tracking, project limits, cancelling, streaming to the UI.

**Policy (separate modules):** tool routing, prompt assembly, memory, guards, answer checking.

Guards, because small models loop, narrate and repeat:

- **Budgets per run:** model calls, tool calls, wall-clock time, reply length, time to first token, idle time. Hitting one gives a clear message, never a hang.
- **Repetition cut off mid-stream:** detect repeated sentences and character loops as tokens arrive, stop, retry once with stronger repetition settings, then end with a partial answer and a notice.
- **No identical calls twice:** a repeated read returns the earlier result; a repeated write is refused.
- **Narration nudge:** a reply that says it will do something but calls no tool gets one nudge.
- **Answers checked against tool results:** an answer naming a file, item or change that no tool returned or performed goes back to the model once.
- **Honest errors:** unknown tools, bad arguments and failures go back to the model as short messages and are shown in the chat.
- **Several conversations at once,** each a background run; switching back replays progress and continues live.

Speed:

- **Tool routing:** only the apps and MCP servers the request names, the app on screen and those already used in the conversation offer tools, within the project's limits. A request naming nothing gets its few best-matching tools; plain chat gets none.
- **Fit the context:** drop the lowest-ranked tools until the prompt plus room for the reply fits the model's profile.
- **Compact:** short schemas, clipped results, history capped by size.
- **Lookups in code:** a list tool can provide `render(result, args) -> markdown`. For a plain lookup ("list my reminders") that is the answer, with no second model call.
- **Stable prompt:** the system prompt and tool list stay byte-identical between turns about the same app, so the model server can reuse its cache. The clock goes in the user message.

### 11.6 Web research

`web.research(question)` runs the pipeline in code so the model never browses step by step:

1. The model writes one to three search queries.
2. Code searches, fetches the top few pages and extracts the main text.
3. Code ranks passages against the question locally (BM25).
4. The best few passages return with URL and date.
5. The model answers from them and cites URLs. An answer stating a fact or URL not in the passages goes back once.

Backend, behind one search connector and chosen in settings:

- **DuckDuckGo** (default): its HTML results page, no key or account. It blocks clients that search too fast, so run one search at a time, at least a second apart.
- **Wikipedia**: used automatically when DuckDuckGo returns nothing (blocked or page changed), and selectable on its own.
- **SearXNG**: a server the owner runs, with its JSON format enabled. The private option.

DuckDuckGo and Wikipedia receive the search words; settings says so. Cache pages by URL with the fetch date.

### 11.7 Memory

The owner can ask the agent to remember facts. Each fact records its source and, if relevant, its project or app. The owner can see, edit and delete every fact.

### 11.8 Server

- The bind address and port are settings.
- Secrets live in the OS credential store and are never shown to the model or apps.
- Errors return a short JSON message with the right status code, never a traceback.

## 12. Apps

### 12.1 The app contract

An app is one folder containing:

- **Identity:** id, name, icon, one-line description, keywords for routing, whether its data is private.
- **Core tools used,** with limits. This becomes the app's grant.
- **Tools for the model:** `verb_noun` names (the model sees `<app>_<tool>`), a short description, JSON Schema arguments, the handler, an optional `render`.
- **Panel (optional):** a front-end module exporting `render(el, ctx)`, plus optional `navigate(params, ctx)` to open an item and `current()` to tell the agent what "this" refers to. No module-level state; state lives in the render closure or `ctx.state`; listeners and timers are removed in `ctx.onClose`.
- **Settings (optional):** fields shown in settings; secret fields go in the credential store.
- **Tests** for its tools.

Tool design rules, because a 4B model picks the tool:

- Few tools per app; each does one clear thing.
- Descriptions are one short sentence; argument names are plain words.
- No two tools across apps should sound alike.

### 12.2 Building an app (coding agent)

1. `scripts/new_app <id>` creates the folder from a commented reference app.
2. Write the app using only the public core API.
3. The app is done when its tests pass, its panel opens with no console errors, and its routing eval passes (14).
4. The owner reviews, commits and restarts.

### 12.3 First apps

| App | Panel | Model tools (indicative) |
|---|---|---|
| **Gmail** | inbox, thread view, compose | `search_mail`, `read_mail`, `draft_reply`, `send_mail`, `archive_mail`, `label_mail` |
| **Google Calendar** | day and week views | `list_events`, `create_event`, `move_event`, `delete_event`, `find_free_time` |
| **GitHub** | repos, issues, pull requests | `list_issues`, `read_issue`, `create_issue`, `comment`, `list_prs`, `read_pr`, `merge_pr` |
| **Web** | reader | `research`, `read_page` |
| **Files** | browser and preview | `list_files`, `read_file`, `write_file`, `move_file`, `delete_file`, `search_files` |
| **Terminal** | interactive terminal | `run_command` (12.6) |
| **Scheduler** | list of jobs and their runs | `schedule_task`, `schedule_script`, `list_jobs`, `pause_job`, `delete_job` |
| **Reminders** | upcoming and past | `add_reminder`, `list_reminders`, `snooze_reminder`, `delete_reminder` |

Gmail and Calendar can use several Google accounts.

### 12.4 Scheduler

Two kinds of job, both run by Atomic's own scheduler (cross-platform, survives restarts):

- **Agentic:** a prompt run by the agent on a schedule ("every weekday at 8, summarise unread mail and today's calendar"). It runs in its job's project, with its model, and posts the result as a conversation. Actions that need a card wait for the owner; the job notifies and the card is shown when they open it.
- **Script:** a command or script file run on a schedule. Creating or changing one shows the exact command for approval. Output and exit code are kept per run.

Schedules: once at a time, every N minutes or hours, daily or weekly at a time, or cron syntax. Missed runs while Atomic was closed run once on the next start, unless the job says otherwise. The owner can run any job now.

### 12.5 Reminders

A reminder is text plus a time ("remind me to call Sam at 4", "in 20 minutes", "every Monday at 9"). At the time, Atomic sends a system notification and shows it in the app. Reminders can be snoozed and repeated. Reminders tell the owner something; the scheduler does something.

### 12.6 Terminal

- The panel is a real interactive terminal in the project's folder, using the OS's default shell.
- The model runs commands with `run_command`. Each command is classified:
  - **read-only** (listing, reading, status commands): runs immediately
  - **needs approval** (anything that writes, installs, deletes or reaches the network): a card with the exact command
  - **refused**: a short list of destructive patterns (formatting disks, deleting home, and similar)
- Output is clipped for the model; the full output is in the panel.
- The classifier covers the common commands of zsh, bash and PowerShell. When unsure, it asks.

## 13. Interface

### 13.1 Shape

- A chat and a workspace of **panels**, laid out as the owner or the agent likes.
- **Everything is a command** with an id (`panel.close`, `chat.new`, `layout.save`). Keys, the command bar, top-bar pins and the agent all run commands by id.
- A command bar opens with a key and narrows as you type.
- A **leader key** gives short sequences for common actions. Defaults are in one file.
- Light and dark themes built on CSS variables.

### 13.2 Layout model

The whole screen is one **layout tree**: splits (horizontal or vertical, with sizes), tab groups, and leaves that hold a panel. The chat is a panel like any other, so it can go anywhere too. Floating panels and a maximised panel are supported.

The agent can put anything anywhere:

| Tool | Does |
|---|---|
| `ui.open_panel` | open a panel at a place: left, right, top, bottom of another panel, as a tab with it, or floating |
| `ui.move_panel` | move a panel to a place, in the same terms |
| `ui.resize_panel` | set a panel's share of its split, or its size |
| `ui.swap_panels` | swap two panels |
| `ui.close_panel` | close a panel |
| `ui.maximize_panel` | maximise or restore a panel |
| `ui.set_layout` | replace the whole layout with a tree (for larger changes in one step) |

Places are given in plain terms ("left of mail", "bottom half", "as a tab with calendar"), which a 4B model handles reliably. Every change is validated, appears in the chat and can be undone.

### 13.3 Saved layouts

- Save the current layout under a name, open it, rename it, delete it. By asking ("save this as Morning") or from the command bar.
- A saved layout records the tree, which panels are open, what each panel shows (the open thread, the folder, the day), and optionally a project and conversation.
- A project can have a default layout.

### 13.4 Other interface tools

| Tool | Changes |
|---|---|
| `ui.theme` | colour tokens, font, font size, density, corner radius, light or dark |
| `ui.visibility` | show or hide sidebar, status bar, named parts of a panel |
| `ui.keys` | bind a key to an existing command |
| `ui.pins` | add or remove top-bar buttons that run commands |

The model does not write CSS, HTML or JavaScript; theme values come from fixed lists and ranges. This keeps changes reliable on a 4B model and always undoable.

## 14. Testing

Keep it lean. Test what would hurt if it broke.

- **Core tests:** approvals, the untrusted-content rule, project limits, app grants, the scheduler, layout tree changes and undo. Tests do not depend on the date, time zone, network or the owner's folders.
- **App tests:** each tool's main path, with outside services stubbed.
- **Smoke check:** a script starts the server, opens the UI in a headless browser, opens every panel and fails on console errors.
- **Routing eval:** for each app and for the interface tools, a short list of realistic requests run against the reference 4B model, scoring tool and arguments. Run after changing tool names, descriptions or routing. This is the one eval that matters, because it is what keeps the 4B reliable.

## 15. Milestones

Each ends with tests green, the smoke check clean, and a short report of what was run and what it printed.

1. **Skeleton.** Server, front end with chat, layout tree, command registry, command bar and themes. Agent loop with budgets and streaming, the Ollama provider. Runs on all three OSes.
2. **Core.** Core tools, app handles, approvals, untrusted-content tracking, undo, secrets in the credential store.
3. **First app: Reminders.** Built only from the contract, with panel, `render`, tests and a routing eval. The scaffold script and reference app are written from it.
4. **Guards and speed.** Repetition cut-off, duplicate calls, narration nudge, answer checking, tool routing, fitting the context, stable prompt.
5. **Layout.** All `ui.*` tools, saved layouts, undo.
6. **Projects.** Folders, apps, tools, model, layout, instructions, enforced on every call.
7. **Files and Terminal.** Including command classes on zsh, bash and PowerShell.
8. **Models.** OpenAI-compatible, Anthropic and Gemini providers, model profiles, per-project and per-conversation choice.
9. **MCP.** Adding servers (stdio and HTTP), turning tools off, routing, approvals, per-project servers.
10. **Google.** Connector with several accounts; Gmail (the completeness test), Calendar.
11. **GitHub and Web.** GitHub connector and app; search connector and web research.
12. **Scheduler.** Agentic and script jobs.
13. **Claude Code backend.** Atomic's MCP server, headless Claude Code, approvals routed to Atomic's cards.

## 16. Later (v2)

- Voice input and spoken replies. Voice never approves anything.
- Other ACP agent backends.
- Packaged installers for each OS.
