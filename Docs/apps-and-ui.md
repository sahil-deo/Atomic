# Apps and workspace

Atomic is a chat and a set of app panels that you arrange as you like. You and the assistant use the same panels, so what one changes the other sees.

![The Today panel beside a chat](images/workspace.webp)

- [Apps](#apps)
- [Panels and layouts](#panels-and-layouts)
- [Themes](#themes)
- [Approvals and undo](#approvals-and-undo)
- [Notifications](#notifications)
- [Keyboard shortcuts](#keyboard-shortcuts)

## Apps

### Productivity

| App | What it does |
|---|---|
| **Today** | Coming events, open to-dos, unread mail, waiting approvals, and a box to ask the assistant. |
| **Notes** | Text notes and checklists as cards, with colors, pinning, archive and search. Click a card to edit it. |
| **To-dos** | A to-do list with optional reminders, once or repeating, and snooze. |
| **Calendar** | Day, week, month and agenda views across your Google accounts. Create and edit events, invite people and add Meet links. |
| **Files** | Browse and search your folders. Reads PDFs, images, Word documents, slides, spreadsheets and CSVs, and gets text out of scans offline. |
| **Presentations** | Slides written in markdown. See [below](#presentations). |
| **Whiteboard** | A canvas for drawings and diagrams, by hand or by describing them. See [below](#whiteboard). |

![Notes and to-dos in the light theme](images/notes-light.webp)

### Communication

| App | What it does |
|---|---|
| **Gmail** | One inbox for several accounts, with Inbox, Sent, Drafts, Starred, Spam and Unread views, search, threads, compose and drafts. |
| **Slack** | Channels, direct messages, threads, search, catching up and posting. |
| **Telegram** | Chats, groups and channels: read, search, catch up and send as you. |
| **Contacts** | Names, email addresses and phone numbers. The assistant uses them when you say "email Maya". |

![Gmail beside the calendar](images/mail-calendar.webp)

### Developer

| App | What it does |
|---|---|
| **Code** | An editor with a file tree, tabs, splits, search, live errors and formatting. **Ask** hands the open file to the assistant. |
| **Terminal** | Your own shell in a panel. |
| **GitHub** | Repositories, READMEs, issues and pull requests. |
| **Postman** | Send HTTP requests, see the response and save requests. |
| **Telemetry** | System, storage and activity numbers for Atomic. |

![The code editor beside a chat](images/code.webp)

### Assistant

| App | What it does |
|---|---|
| **Automations** | [Rules, agents and scripts](automations.md) in one list, with one run history. |
| **Suggestions** | What Atomic [noticed by itself](proactive.md) and offers to do. Off until you turn it on. |

### Presentations

A presentation is a markdown file in the `Presentations` folder, or any `.md` file with **Open file**.

- A line of `---` starts a slide. Without one, each `#` or `##` heading does.
- Tables, links, pictures, task lists and code work. Drop or paste a picture into the editor to add it.
- `<!-- comments -->` are speaker notes.
- **Present** fills the screen.
- **Slide theme**, in the `⋯` menu, changes how the slides look: Light, Dark, Paper, Terminal, Bold, or Match app. It is kept in the file as `theme: paper` between two `---` lines at the top. You can also ask: "use the paper theme for the roadmap presentation".
- **Download as PDF**, in the same menu, saves the deck with one slide to a page. Text can be selected and searched, and links work. Speaker notes are left out.

![A slide with its speaker notes](images/presentations.webp)

### Whiteboard

Draw with the tools at the top: shapes, arrows, lines, a pen and text. What you draw is saved by itself.

- An arrow that starts or ends on a shape stays attached when the shape moves. Double-click a shape or an arrow to write on it.
- Scroll to move around, and hold `⌘` or `Ctrl` while scrolling to zoom. The percentage fits the drawing to the panel.
- Each tool's key is in its tooltip. `⌘Z` undoes on the canvas, `⌘D` duplicates, `Delete` removes, and holding `Shift` keeps proportions.
- The `⋯` menu tidies a diagram, renames, duplicates or deletes the drawing, and downloads it as PNG or SVG.

Or ask: "draw a system design for a URL shortener", "add a queue between the API and the worker", "make the database red", "sketch a cat". Boxes of a diagram are placed for you, and pictures are drawn freehand with the pen as well as with shapes. When the assistant changes a drawing, what you drew stays, and **Undo** in the chat takes its change back.

![A system design drawn from a description](images/whiteboard.webp)

## Panels and layouts

### Open and arrange

- **Open** a panel from the sidebar, with **Open panel** in the bottom bar, from the command bar (`⌘K` or `Ctrl+K`), or by asking: "open notes on the right".
- **Split, tab, maximize or close** it with the controls in its header.
- **Move** it by dragging its grip (`⋮⋮`): to a side of another panel to dock it, or onto it to make a tab. A whole tab group can be dragged at once. Panels can also float.
- **Reorder tabs** by dragging one along its own bar. Move the pointer out of the bar to dock it instead.

### Save a layout

**Layouts** in the bottom bar saves, opens and deletes named layouts, and has presets such as Today and Writing. A saved layout keeps the arrangement and lasting choices, such as the calendar's view and accounts. It does not bring back an old date or change your conversation.

### The bottom bar

| Where | What |
|---|---|
| Left | Connection status and how many tasks are running. A button to bring back the sidebar when it is hidden. |
| Middle | **Talk to Atomic** ([live voice](getting-started.md#live-voice)) |
| Right | Search, Open panel, Layouts, Refresh data, notifications and Settings |

Animations are skipped when your system asks for reduced motion.

## Themes

Pick one in **Settings → General → Appearance**, or ask: "use the matte theme".

| Theme | Look |
|---|---|
| **Glass** | Liquid glass that bends what is behind it. The default. |
| **Matte** | Minimal: flat neutral surfaces and thin lines. |
| **Neo-brutalism** | Thick outlines, hard shadows and loud color. The page takes your accent. |
| **Terminal** | Monospaced text in ruled panes, with choices in reverse video. The text is tinted with your accent, so a green accent gives a green screen. |
| **Paper** | Warm sheets on a desk, a book typeface, and choices underlined in ink. |

Each has a light and a dark mode, and keeps your accent, font and corner radius. **Background** gradients are for Glass only.

Terminal and Paper bring their own typeface while **Font** is on **Default**; any other font you pick is kept.

**Advanced appearance → Toolbar → Beside tab** saves a row in panels with a single tab. A panel keeps both rows if it is
too narrow or its app has no toolbar across the top.

## Approvals and undo

![An approval card in the chat](images/approval.webp)

| Kind of action | What happens |
|---|---|
| Reading | Runs at once. |
| A local change that is easy to undo, such as a note, a to-do or the layout | Runs at once, with **Undo** in the chat. |
| Sending, deleting files or mail, writing files, running commands that change things | Waits for **Approve** or **Deny** on a card that shows exactly what will happen. |

**Always allow** on a card stops asking for that tool. Even then, once a request has read something written by others (mail, web pages, MCP results), its changes need a card.

## Notifications

The bell counts what is unread and lists the last 50, including ones that came while no page was open. Waiting approvals are at the top and can be answered there.

**Turn on desktop notifications** in the bell's list lets the browser show them; click one to open what it is about. With no page open, your operating system shows them instead.

## Models in the chat

The chat lists only models that answer a health check. While a conversation's model is down, the first working [fallback](getting-started.md#2-connect-a-model) is shown, and the model returns once it answers again. With no working fallback it stays listed as not available.

## Keyboard shortcuts

On Windows and Linux, use `Ctrl` in place of `⌘`. Change any of these in **Settings → Shortcuts**.

| Keys | Does |
|---|---|
| `⌘K` | open the command bar |
| `Shift+?` | show all shortcuts |
| `⌘Enter` / `⌘Backspace` | approve / deny the card on screen |
| `⌘Z` | undo |
| `Esc` | stop the answer |
| `⌘Shift+O` | new chat |
| `⌘\` | maximize the panel |
| `⌘B` | show or hide the sidebar |
| `⌘J` | live voice |

Less common actions use two steps: press `Ctrl+Space`, then a key.

| Then | Does | Then | Does |
|---|---|---|---|
| `n` | new chat | `w` `c` | close the panel |
| `c` | go to the chat | `w` `r` | reopen it |
| `o` | open a panel | `w` `m` | maximize it |
| `p` | switch project | `l` `s` | save the layout |
| `s` | Settings | `l` `o` | open a layout |
| `t` | light or dark | `v` | live voice |
