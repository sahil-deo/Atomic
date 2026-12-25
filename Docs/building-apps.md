# Building Apps

Apps live in `atomic/apps/<id>/` and interact with the rest of Atomic exclusively through `atomic.core.api`. The commented template in `atomic/apps/_reference/` is the working reference, and [AGENTS.md](../AGENTS.md) has the short checklist.

---

## 1. Scaffold a New App

Run the generator script from the repository root:

```bash
.venv/bin/python scripts/new_app.py <id> "<Display Name>"
# Example:
.venv/bin/python scripts/new_app.py bookmarks "Bookmarks"
```

This creates:
- `atomic/apps/<id>/app.py` — backend tools and `APP = App(...)` definition
- `atomic/apps/<id>/panel.js` — ES module UI (`export function render(el, ctx)`)
- `atomic/apps/<id>/evals.json` — routing evaluation cases
- `tests/test_app_<id>.py` — pytest unit tests

---

## 2. Backend Rules (`app.py`)

- **Import only `atomic.core.api`**: Never reach into `atomic.core.*` internals or `atomic.server`.
- **Declare core capabilities in `uses`**: Every side effect (database, files, HTTP, timers, notifications) goes through `await h.call("<core_tool>", ...)` and must be listed in `APP.uses`.
  - Common core tools: `db.get`, `db.query`, `db.put`, `db.delete`, `doc.read` (PDF, Office and CSV files), `doc.ocr`, `schedule.set`, `schedule.get`, `schedule.cancel`, `notify`, `net.fetch` (GET only), `net.request` (any method; the agent asks before anything but a read).
  - People: `contacts.resolve` turns names into email addresses (a partial match like "sam" for Samual asks the owner first; several matches come back as a question), and `contacts.remember` saves addresses the owner just wrote to. Use both for any recipient or guest field.
- **Keep tools focused**: Use `verb_noun` names (the model sees `<app>_<tool>`), one-sentence descriptions, and plain argument names.
- **Panel-only tools**: Pass `model=False` on `Tool(...)` for UI-only actions (such as auto-saving editor state) so the model doesn't see or call them.
- **Slow reads**: Pass `cache=True` on a panel read that calls an outside service (inbox, repository lists). When the panel asks again it gets the last result at once; if that is over 15 seconds old, a new one is fetched behind it and, if it differs, the server publishes `app_fresh` (`app`, `tool`). Listen with `ctx.on("server:app_fresh", (m) => ...)` and redraw. Results are kept in memory, and any other panel call to the same app drops that app's saved results.
- **Plain-lookup rendering**: Provide a `render(result, args)` function on read tools when the formatted answer can be returned directly without a second model call. It returns Markdown, or a `View` for a list or details with buttons:
  ```python
  from atomic.core.api import Action, Item, View
  def render_list(result, args):
      return View("Open to-dos", [Item(r["text"], meta=r.get("when", ""),
                                       actions=[Action("Done", "complete_todo", todo=r["id"])]) for r in result],
                  empty="You have no open to-dos.")
  ```
  The model never writes a view: your code builds it. A button runs one of the app's own tools with those arguments, as the owner (no model call, no approval card), so give `confirm=True` to anything that deletes or sends. `Item(link=...)` adds an `https` link. `View(text=...)` sets the Markdown kept in the conversation for the model; left out, it is made from the items.
- **Forms come free**: if the model calls a tool without a `required` argument, the chat shows a form built from the tool's `params` (types, `enum`, `description`) instead of a second model call. Clear descriptions make clear forms.
- **Actionable errors**: Raise `ToolError("what is wrong and what to do")` for user-fixable errors.
- **Terminal interface**: an app with a `list_…` tool that has a `render` and no required arguments appears in `atomic --mode tui` on its own, with the buttons of its `View`. For more, add a lens to `atomic/tui/lenses.py`.

---

## 3. Frontend Rules (`panel.js`)

- **No module-level state**: Keep state inside `render(el, ctx)` or `ctx.state`.
- **Event & cleanup lifecycle**: Subscribe via `ctx.on(...)` (auto-cleaned) and register custom teardown with `ctx.onClose(...)`.
- **DOM & theming**: Build elements with `ctx.h`, icons with `ctx.icon(name, size)`, and themed dropdowns with `ctx.uiSelect(...)` instead of native `<select>`. Never insert untrusted text via `html:`.
- **Tool calls**: Call your app's own tools via `await ctx.call(toolName, args)`.
- **Live sync**: Listen to `server:app_data` (filtering by `m.app === ctx.app`) and `server:undone` so the panel stays in sync with agent actions and Undo.
- **Context integration**: Call `ctx.expose({ current, navigate, context })` so the agent knows what item is currently selected (`"this"` or `@` reference) and can open specific items. Add `refresh` to reload from the panel's `⋯` menu instead of a Refresh button.

---

### The look

Everything is one liquid glass material. Apps get it from the shared classes and tokens and need no glass code of their own.

- Surfaces are quiet and what you touch stands out. Use the tokens in `atomic/web/css/app.css`:
  - Panels and cards: `--surface` with a `--line` edge, no highlight and no shadow.
  - Fields, dropdowns, chosen rows and the tracks of strips are grooves: `--well` with `--rim-well`.
  - Buttons and pills are raised glass: `--sheen`, `--edge`, `--rim` and the shadow `--lift`.
  - `--tint` is the glowing accent. Keep it for the one main action (`class="primary"`), switches and ticks.
- Round buttons and one-line fields with `--radius-c`; in a toolbar they are 34px high.
- For a few choices side by side, use `<div class="segmented">` with buttons and mark the chosen one `active`. The glass
  pill, its slide and dragging come from `atomic/web/js/glass.js`, also when the panel redraws the strip.
- Do not put `backdrop-filter`, `filter`, `opacity` or `mask` on a box that has glass inside: it cuts that glass off from
  the page behind. A new kind of floating box is added to `LENSES` in `glass.js` and to "Floating glass" in `app.css`.
- While a list or view loads, show `ctx.skeleton("li")` (or `"div"`) instead of "Loading…". Rows in an `app-list` get
  shared spacing, hover and `sel` styles; do not restyle them per app.
- Only Chromium bends the light. Safari and Firefox get the same shapes with plain frosted glass.

## 4. Testing & Verification

```bash
# Run unit tests for your app
.venv/bin/python -m pytest tests/test_app_<id>.py -v

# Check JS syntax
node --check atomic/apps/<id>/panel.js

# Run headless Chrome smoke test across all panels
node scripts/smoke.mjs

# Run routing eval against local 4B model (requires Ollama)
.venv/bin/python evals/routing.py <id>
```

Restart the `atomic` server to load backend changes in `app.py`.
