# Apps & Workspace UI

Atomic combines a chat assistant with interactive app panels in a flexible, frosted-glass workspace.

---

## Built-in Apps

| App | ID | What it does |
|---|---|---|
| **Notes** | `notes` | Notion-style pages with seamless blocks: text, `Heading 1`, `Heading 2`, bullet/numbered/checklist (`toggle`) lists, and editable tables, plus drag-and-drop block reordering. |
| **Gmail** | `gmail` | Multi-account inbox with **Inbox**, **Sent**, **Starred**, **Spam**, and **Unread** filters, search, thread reader, and compose. |
| **Calendar** | `gcal` | Day, week, month, and agenda views across connected Google accounts, plus event creation. |
| **Files** | `files` | Browse project and shared folders, search filenames/contents, and preview files. |
| **Reminders** | `reminders` | One-off and repeating reminders with system notifications and 10-minute snooze. |
| **Scheduler** | `scheduler` | Create and monitor recurring cron/interval tasks and scripts with run logs. |
| **Terminal** | `terminal` | Live interactive shell session over WebSocket. |
| **GitHub** | `github` | Browse repositories, issues, pull requests, and READMEs. |

---

## Workspace & Layout System

### Managing Panels
- **Open panels**: Use the **Open panel** (`apps` icon) button in the bottom status bar, the Command Bar, or ask the assistant (e.g., *"open notes on the right"*).
- **Split & Tab**: Every panel header has controls to split horizontally, split vertically, add a tab, maximize, or close.
- **Drag & Drop**: Drag a panel by its grip (`⋮⋮`) to dock it left/right/top/bottom of another panel, merge it into a tab group, or drag an entire tab group at once.
- **Floating Panels**: Panels can also be floated and positioned freely.

### Saved Layouts
- Click the **Layouts** (`layers` icon) button in the bottom status bar to save, load, or delete named layouts.
- Saved layouts preserve panel arrangement, open apps, and stable view preferences (such as Calendar mode/accounts) without locking in volatile state like an older Calendar date or switching your active conversation.

### Top Bar & Bottom Bar
- **Top bar**: Sidebar toggle, project switcher, pinned commands, **Commands** button (`Cmd/Ctrl+K`), and **Refresh data** button.
- **Bottom status bar**: Connection status, running task count, **Open panel**, **Layouts**, and **Settings** (`gear` icon).

### Undo & Approvals
- **Approval cards**: External writes (sending email, creating calendar events, running commands, etc.) prompt you for confirmation before executing.
- **Undo**: Local writes (adding/editing notes, reminders, layout changes) can be undone directly from the chat UI.
