# Apps & Workspace UI

Atomic pairs an agent harness with interactive app panels in a flexible, flat and minimal workspace.

---

## Built-in Apps

| App | ID | What it does |
|---|---|---|
| **Notes** | `notes` | Notion-style pages with seamless blocks: text, `Heading 1`, `Heading 2`, bullet/numbered/checklist (`toggle`) lists, and editable tables, plus drag-and-drop block reordering. |
| **Gmail** | `gmail` | Multi-account inbox with **Inbox**, **Sent**, **Starred**, **Spam**, and **Unread** filters, search, thread reader, and compose. |
| **Calendar** | `gcal` | Day, week, month, and agenda views across connected Google accounts, plus event creation. |
| **Files** | `files` | Browse project and shared folders, search filenames/contents, and preview files. |
| **To-dos** | `reminders` | To-do list with optional one-off or repeating reminders, system notifications and 10-minute snooze. |
| **Automations** | `automations` | Rules, [agents](agents.md) and scheduled scripts in one list, with one run history. |
| **Terminal** | `terminal` | Live interactive shell session over WebSocket. |
| **GitHub** | `github` | Browse repositories, issues, pull requests, and READMEs. |

---

## Workspace & Layout System

### Managing Panels
- **Open panels**: Use the **Open panel** (`apps` icon) button in the bottom status bar, the Command Bar, or ask the agent (e.g., *"open notes on the right"*).
- **Split & Tab**: Every panel header has controls to split horizontally, split vertically, add a tab, maximize, or close.
- **Drag & Drop**: Drag a panel by its grip (`⋮⋮`) to dock it left/right/top/bottom of another panel, merge it into a tab group, or drag an entire tab group at once.
- **Reorder Tabs**: Drag a tab sideways inside its own tab bar. It follows the pointer and the other tabs slide aside to open its slot; release to drop it. Moving the pointer out of the bar switches back to docking.
- **Floating Panels**: Panels can also be floated and positioned freely.

### Motion
- Toolbar buttons that move behind or out of the **More** button slide to their new place, and new ones fade in (`toolbar.js`).
- In narrow panels the list/detail swap slides: the detail pane in from the right, the list back from the left.
- Dragged tabs slide live and glide into place on drop.
- All of it is skipped when the system asks for reduced motion.

### Saved Layouts
- Click the **Layouts** (`layers` icon) button in the bottom status bar to save, load, or delete named layouts.
- Saved layouts preserve panel arrangement, open apps, and stable view preferences (such as Calendar mode/accounts) without locking in volatile state like an older Calendar date or switching your active conversation.

### Top Bar & Bottom Bar
- **Top bar**: Sidebar toggle, project switcher, pinned commands, **Commands** button (`Cmd/Ctrl+K`), and **Refresh data** button.
- **Bottom status bar**: Connection status, running task count, **Open panel**, **Layouts**, and **Settings** (`gear` icon).
- **Today**: coming events, open to-dos, unread mail, waiting approvals and a box to ask the assistant. Open it from **Open panel**, or use the **Today** layout preset.

### Undo & Approvals
- **Approval cards**: External writes (sending email, creating calendar events, running commands, etc.) prompt you for confirmation before executing.
- **Model list**: The chat lists only models that answer a health check. While a conversation's model is down, the first working fallback is shown, and the model itself returns once it answers again. With no working fallback, it stays listed as not available.
- **Notifications**: The bell in the top bar counts unread notifications and lists the last 50, including ones that arrived while no page was open. Waiting approvals appear at the top and can be approved or denied there.
- **Desktop notifications**: Choose **Turn on desktop notifications** in the bell's list to have the browser show them; clicking one opens the app or conversation it came from. With no allowed page open, the operating system's own mechanism is used (on macOS, AppleScript).
- **Undo**: Local writes (adding/editing notes, reminders, layout changes) can be undone directly from the chat UI.
