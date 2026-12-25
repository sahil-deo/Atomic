# UI audit, 3 December 2026

## What was checked

- `scripts/smoke.mjs` and `scripts/verify_ui.mjs`: all pass. Nothing is functionally broken as far as they cover.
- The running app at 1440 and 1024 wide, looking only (nothing was clicked that changes data).
- An empty throwaway instance: first run, command bar, Settings (General), panel menu, Gmail and Notes empty
  states, light theme, 390 wide.
- Not checked: a live chat with a model, approval cards, editing in Notes, Settings tabs other than General,
  keyboard-only use, screen readers.

The base is solid. What holds it back is hierarchy: everything is the same grey box, the same small text and the
same weight, so nothing leads the eye.

## Status

Done since the later notes below: grouped to-dos, calendar account bars, empty states, simpler Settings,
first-run model suggestions with Retry, icon-only Commands on narrow screens, and approval cards reusing an
open Automations panel. Still open: merging a single panel's tab strip with its toolbar; the second chat header
under the tab strip on narrow screens; a full spacing scale (only odd paddings and gaps were snapped).

## Issues

From overhaul step 5: lists now share one row style and loading shows placeholder rows. To-do grouping and
tighter calendar rows are not done.

Chat (overhaul step 4) has clickable starters, readable tool steps, a labelled approval card and a working
indicator.

The Today view (overhaul step 3) is built as its own app, with a Today layout preset. It does not replace the
default layout.

A left rail (overhaul step 2) was tried and removed: the owner did not like it. Do not bring it back.

Fixed since the audit: 1, 2, 3, 4, 5, 6, 11, the header "New" button in 12, and 8 for the signed-out Gmail and
Calendar states. Design tokens (overhaul step 1) are in, except the spacing scale and accent use.

| # | Issue | Fix |
|---|---|---|
| 1 | The Commands button shows a custom shortcut as raw text: `meta '`. | Format all bindings the same way (`⌘ '`). |
| 2 | The command bar lists "Open the command bar" first, inside the command bar. | Hide it; show recent and context commands first. |
| 3 | Shortcut hints say "Leader x", which means nothing to a new user. | Show the actual keys. |
| 4 | Gmail's search box is pre-filled with `in:inbox`. | Empty box with "Search mail"; show Inbox/Sent/Starred as tabs. |
| 5 | At 1024 wide, mail senders cut to a few letters ("ganeshb…") because the account badge takes the row. | Show the account as a colour dot; name on hover. |
| 6 | The reminder field's placeholder is cut off at both widths. | Shorter placeholder ("When?") with examples below on focus. |
| 7 | The Automations panel was open in two panel groups at once. | Confirm whether intended; if not, focus the existing one. |
| 8 | Empty states are one grey line ("No Google account is signed in. Add one in Settings, Accounts."). | Icon, one sentence and a button that does it. |
| 9 | Opening panels is an unlabelled icon at the bottom right. | Label it, or add a launcher (not a rail). |
| 10 | First run asks for a "model id, as the provider names it", even when Ollama is unreachable. | Offer detected or suggested models as choices; add "Retry". |
| 11 | Settings options are inconsistently cased ("auto", "system", "normal" beside "Neutral", "Normal"). | Sentence case everywhere. |
| 12 | Chat has "New" in its header as well as "New conversation" in the sidebar, and a second header under its tab on narrow screens. | One header, one compose icon. |
| 13 | At 390 wide the top bar is full to the edge. | Commands becomes an icon; move Refresh into a menu. |

## Overhaul, in order

### 1. Design tokens (do this first)

- **Type:** `app.css` mostly uses 12px (60 times) and 11px (36), with some twenty sizes in all. Move to five:
  11, 12.5, 14, 16, 22. Body text 14, metadata 12.5.
- **Radius:** about fifteen variants. Move to three: 6, 10, pill.
- **Spacing:** a 4px scale, with more air in list rows.
- **Surfaces:** one liquid glass style everywhere, with no flat screens and no switch for it. (This replaces the
  audit's first advice, to drop most glass.) See "The look" in [building-apps.md](building-apps.md).
- **Colour:** the accent marks one primary action per view. Today Compose, New event and Add all compete.

### 2. Shell

- Conversations become a list that opens from Chat.
- Merge each panel's tab strip and toolbar into one header where there is only one tab.

### 3. Home screen

- A "Today" view: next events, due to-dos, unread mail, waiting approvals, and the chat box. This is what an
  assistant should open to, instead of a six-panel grid. Keep the grid as a layout preset.

### 4. Chat

- Make it the centrepiece: readable column width, suggested prompts as clickable starters in the empty state,
  clear tool-step and approval cards.

### 5. Lists and states

- One shared row component for mail, to-dos, events, issues and messages (title, secondary line, time, hover
  actions). Each panel currently styles its own.
- Skeleton rows instead of "Loading…".
- To-dos: group by Overdue, Today, Later; segmented control for Open/Done/All.
- Calendar agenda: tighter rows, a colour bar per account instead of badges.

### 6. Settings

- General: keep theme, accent, density, font size. Move glass, backdrop, surface tint, gap and radius to
  "Advanced", or remove them. Fewer knobs make one look that can be polished.

## Suggested order of work

1. Issues 1 to 6, 8 and 11: small, safe fixes.
2. Tokens: changes the whole look without changing behaviour.
3. Shell and shared rows.
4. Today view and chat.

Run `node scripts/smoke.mjs` and `node scripts/verify_ui.mjs` after each step.
