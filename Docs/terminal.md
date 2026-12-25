# Terminal interface

```bash
.venv/bin/atomic --mode tui
```

The chat is on the left, always. One app at a time opens on the right, when you type a command or when the assistant opens it. In a window narrower than 100 columns the app is above the chat instead.

`--mode gui`, the default, serves the web interface.

## Opening apps

| Type | To |
|---|---|
| `/mail` | open an app; `/` alone lists them all |
| `/mail invoices` | open it, searched for the words |
| "open the email from Maya" | have the assistant open it, at that item |
| `/close`, or `esc` | close the app |
| `/chats` | go on with an earlier chat |

The keyboard stays in the chat when an app opens. `tab` goes to the app and back.

The line above where you type shows what "this" is: the selected item. The assistant is told the same, so "reply that I agree" or "what changed in this?" works.

## Presentations

`/presentations` lists your decks; enter opens one, and enter again shows a slide with its speaker notes and first picture. `←` and `→` turn the slides.

`p` presents from there on the whole window, without the notes: arrows or `space` turn, `esc` ends. It also ends if an action needs your answer. `e` edits the slide in `$EDITOR`, `a` adds one after it and `d` removes it. As with other files, `/undo` does not cover these changes.

## Other things to type

| Type | To |
|---|---|
| any text | ask the assistant |
| `/new`, `/model`, `/connect`, `/project`, `/auto`, `/retry`, `/undo`, … | run a command, or one of your skills |
| `!git status` | run a command yourself; the assistant sees it and its output. `!` alone opens your shell |

When Atomic needs a detail, such as a time or a key, it asks in the same place.

## Keys

| Key | |
|---|---|
| `tab` | between the chat and the app |
| `esc` | stop the answer, go back, or close the app |
| `ctrl+y` / `ctrl+n` / `ctrl+l` | yes, no, or always, to an action that needs you |
| `pgup` / `pgdn` | scroll the chat; `shift+tab` steps through it |
| `ctrl+j` / `ctrl+g` | new line / write the text in `$EDITOR` |
| `ctrl+t` | new chat |
| `ctrl+c` | copy the selection, stop the answer, or twice to quit |
| `f1` | help |

In the app, use the arrows and enter, `[` `]` for its sections, `/` to find, `space` to select several, `o` to open the link, `y` to copy and `u` to undo. The other letters are shown under it. Anything that deletes for good or cannot be undone needs a second press.

A card that has only just appeared does not accept a yes, so typing cannot approve something by accident.

## With the web interface

If Atomic is already running on the port, the terminal joins it, so both have the same chats and data. Each keeps its own screen: what you open in one never moves the other, and an approval for something asked in the browser waits there. Otherwise the terminal starts the server itself, and `/web` opens the web interface, until you leave. Reminders and automations run only while a server does.

Only in the web interface: settings, signing in to accounts, voice, layouts, Telemetry, and editing code with live errors. `e` on a file opens it in `$EDITOR` instead.

The background and text are your terminal's own colours, and the accent is the one from the web interface's theme. Set `NO_MOTION=1` to keep everything still.
