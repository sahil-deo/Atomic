# Atomic: what is left

Status as of 2026-12-01. "Ran" means a test, the smoke check, the UI verification, or the routing eval exercised it; nothing below is claimed as working unless it was run.

Last runs: `pytest` 122 passed · `node scripts/smoke.mjs` passed · `node scripts/verify_ui.mjs` passed (concurrent runs & replay, layout drag-and-drop/tabs/floating, model overrides & custom shortcuts).

## Deferred to v2

- **Claude Code backend** (moved from v1 M13 to v2): Atomic's own MCP server, headless Claude Code, and routing permission requests to Atomic's approval cards. The provider stays hidden in settings, and a conversation set to it reports that it is planned for v2.
- **Agent Client Protocol backends** (v2 in the design).

## Built but unverified against real outside environments

- **Google sign-in against real Google.** The OAuth flow (Desktop client, loopback redirect to `/`, PKCE) is written and unit-tested, but has never run against Google. Gmail (including HTML & attachments) and Calendar (including recurring & all-day events) are tested only against a stubbed API.
- **GitHub against real GitHub.** Tested only against a stubbed API.
- **Anthropic and Gemini providers.** Tested with recorded streams only (no key was available). The OpenAI-compatible provider ran against Ollama's `/v1` previously and against a local mock `/v1` stream in `verify_ui.mjs`.
- **External MCP OAuth servers.** Tested end-to-end against a real local Streamable HTTP + OAuth2 server in `tests/test_mcp.py`, not against third-party hosted providers.
- **Windows and Linux.** Everything ran on macOS only. The PowerShell command classes are unit-tested; pywinpty, Windows notifications and the Linux Secret Service have not run.
- **Notifications.** macOS `osascript` notifications were not checked by eye. The in-app toast fallback works.
- **Live 4B routing eval after Calendar/Gmail additions.** BM25 tool routing passed in `pytest` for all apps and new tools, while `evals/routing.py` against `qwen3:4b-instruct` (Ollama) was not re-run because Ollama was offline.

## Notes on configurable connectors

- **Generic API-key & OAuth2 connector (`atomic/connectors/generic.py`):** supports both API-key and PKCE OAuth2 services (tested in `tests/test_connectors.py`), with `SERVICES` empty until a coding agent adds specific services.

## Decisions waiting on the owner

- **Shared folders by default.** Changed from the whole home folder to `~/Documents` (or the home folder if there is no Documents). Reads there need no card. Reads of credential folders (`.ssh`, `.aws`, `.gnupg`, key files) always ask. Alternative: ask for a folder on first run.
- **Port 5080** and the data folder (the OS's standard "atomic" folder, `ATOMIC_HOME` to override): chosen by the coding agent, not the owner.
- **Fresh rewrite vs Diatonic.** Written fresh. Diatonic was read only for reference (command classes, time parsing).
- **Archiving and labelling mail ask for a card** (they change Google, not local data). The owner may prefer "always allow" for these.
- **"Testing" Google OAuth clients** expire sign-ins after 7 days (from Google's docs). The owner can publish the client for their own use to avoid this.
