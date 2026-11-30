# Atomic: what is left

Status as of 2026-12-01. "Ran" means a test, the smoke check or the routing eval exercised it; nothing below is
claimed as working unless it was run.

Last runs: `pytest` 112 passed · `node scripts/smoke.mjs` passed (Settings, Files, Calendar, GitHub, Gmail, Reminders,
Scheduler, Terminal, Web) · `evals/routing.py` 60/60 with qwen3:4b-instruct.

## Not started

- **M13 Claude Code backend.** Atomic's own MCP server, headless Claude Code, its permission requests routed to Atomic's
  cards. Nothing is built: the provider is hidden in settings, and a conversation set to it says it is not built yet.
- **Agent Client Protocol backends** (v2 in the design).

## Built but unverified

- **Google sign-in against real Google.** The OAuth flow (Desktop client, loopback redirect to `/`, PKCE) is written
  and unit-tested, but has never run against Google. Gmail and Calendar are tested only against a stubbed API.
  Google's docs show the loopback redirect without a path, so Atomic registers `http://127.0.0.1:<port>/`; check that
  Google accepts it.
- **GitHub against real GitHub.** Tested only against a stubbed API.
- **Anthropic and Gemini providers.** Tested with recorded streams only (no key was available). The OpenAI-compatible
  provider ran for real against Ollama's `/v1`.
- **MCP over Streamable HTTP.** stdio ran against a real server (tests/mcp_notes_server.py); HTTP was never run.
- **Windows and Linux.** Everything ran on macOS only. The PowerShell command classes are unit-tested; pywinpty, Windows
  notifications and the Linux Secret Service have not run.
- **Notifications.** macOS `osascript` notifications were not checked by eye. The in-app toast fallback works.
- **Several conversations running at once, and replay on switching back.** Built; only one-at-a-time was run in the browser.
- **Layout changes by the owner** (drag to resize, tabs, floating). The renderer is smoke-checked; dragging was not
  exercised in a browser test.

## Stubbed or partly built

- **MCP OAuth** for HTTP servers: only static headers or bearer tokens (kept in the credential store) are supported.
- **Generic OAuth2 connector**: only the API-key connector exists (`atomic/connectors/generic.py`, with no services
  configured). OAuth2 services would follow `google.py`'s pattern.
- **Drag and drop to move panels**: panels move through the agent, the command bar (`panel.move`) or `ui_*` tools, not by dragging.
- **Calendar**: one-off events only (no recurring events). All-day events cannot be moved to a time.
- **Gmail**: plain-text messages only (no attachments, no HTML compose).
- **Settings for the leader key and key bindings**: defaults are in `atomic/web/js/keymap-defaults.js`; owner bindings
  come only through the `ui_keys` tool.
- **Model profiles**: three fixed profiles (small, medium, large); per-model overrides are possible in settings.json only.

## Decisions waiting on the owner

- **Shared folders by default.** Changed from the whole home folder to `~/Documents` (or the home folder if there is no
  Documents). Reads there need no card. Reads of credential folders (`.ssh`, `.aws`, `.gnupg`, key files) always ask.
  Alternative: ask for a folder on first run.
- **Port 5080** and the data folder (the OS's standard "atomic" folder, `ATOMIC_HOME` to override): chosen by the coding
  agent, not the owner.
- **Fresh rewrite vs Diatonic.** Written fresh. Diatonic was read only for reference (command classes, time parsing).
- **Archiving and labelling mail ask for a card** (they change Google, not local data). The owner may prefer "always allow" for these.
- **"Testing" Google OAuth clients** expire sign-ins after 7 days (from Google's docs). The owner can publish the client
  for their own use to avoid this.
