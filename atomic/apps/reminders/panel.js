// To-dos panel: open and done to-dos, a quick-add box with an optional reminder, snooze and delete.

export function render(el, ctx) {
  const { h, icon, uiPrompt, uiConfirm } = ctx;
  // Layouts saved before to-dos may still say "upcoming" or "past".
  const view = (s) => ({ upcoming: "open", past: "done" })[s] || s || "open";
  let show = view(ctx.params.show || ctx.state.show);
  let items = [];
  let selected = ctx.params.todo || null;
  let reveal = !!selected;    // scroll to a to-do that was asked for

  const text = h("input", { placeholder: "Add a to-do…", "aria-label": "To-do text", style: { flex: "2 1 140px", minWidth: "120px" } });
  const when = h("input", { placeholder: "When? (optional)", title: "For example: at 4pm, every monday at 9", "aria-label": "Reminder time", style: { flex: "2 1 140px", minWidth: "120px" } });
  const tabs = h("div", { class: "segmented", role: "group", "aria-label": "Which to-dos" });
  const list = h("ul", { class: "app-list" });
  const clearBtn = h("button", { type: "button", hidden: true, onclick: () => clearDone() }, "Clear all");
  el.append(
    h("form", { class: "app-toolbar", onsubmit: (e) => { e.preventDefault(); add(); } }, text, when, h("button", { class: "primary", type: "submit" }, "Add")),
    h("div", { class: "app-pad", style: { paddingBottom: "0", display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" } }, tabs, clearBtn), list);

  // Optimistic: the row appears at once and is taken back if the tool refuses.
  async function add() {
    if (!text.value.trim()) return ctx.toast("Say what needs doing.");
    const args = { text: text.value, when: when.value };
    const ghost = { id: `pending-${Date.now()}`, text: text.value.trim(), when: "", status: "open", pending: true };
    const before = items;
    if (show !== "done") { items = [ghost, ...items]; draw(); }
    text.value = when.value = "";
    try {
      const r = await ctx.call("add_todo", args);
      ctx.toast(r.when ? `Added. Reminder ${r.when}.` : "Added.");
    } catch (e) {
      items = before; draw();
      text.value = args.text; when.value = args.when;
      ctx.toast(e.message, true);
    }
    load();
  }

  async function remind(r) {
    const value = await uiPrompt({ title: "Reminder", message: `When to remind you about "${r.text}"? Type "none" to remove it.`, placeholder: "in 20 min, at 4pm, every monday at 9", confirmLabel: "Set" });
    if (value && value.trim()) act("change_reminder", { todo: r.id, when: value });
  }

  async function edit(r) {
    const value = await uiPrompt({ title: "Edit to-do", value: r.text, confirmLabel: "Save" });
    if (value?.trim() && value.trim() !== r.text) act("edit_todo", { todo: r.id, text: value });
  }

  async function clearDone() {
    const n = items.filter((r) => r.status === "done").length;
    if (!await uiConfirm({ title: "Clear done to-dos", message: `Delete ${n} done to-do${n === 1 ? "" : "s"}?`, confirmLabel: "Clear", danger: true })) return;
    try { await ctx.call("clear_done", {}); } catch (e) { ctx.toast(e.message, true); }
    load();
  }

  function drawTabs() {
    tabs.replaceChildren(...["open", "done", "all"].map((s) => h("button", { class: s === show ? "active" : "", "aria-pressed": String(s === show), onclick: () => { show = s; ctx.state.show = s; ctx.setParams({ show: s }); load(); } }, s[0].toUpperCase() + s.slice(1))));
    clearBtn.hidden = !(show === "done" && items.length);
  }

  function draw() {
    drawTabs();
    const row = (r) => {
      const done = r.status === "done";
      const meta = [r.when && (r.overdue ? `overdue: ${r.when}` : r.when), r.repeats].filter(Boolean).join(" · ");
      const box = h("input", { type: "checkbox", class: "round-check", "aria-label": `Done: ${r.text}`, onclick: (e) => e.stopPropagation(), onchange: () => act(done ? "reopen_todo" : "complete_todo", { todo: r.id }) });
      box.checked = done;
      const button = (title, name, run) => h("button", { class: "icon-btn", title, "aria-label": title, onclick: (e) => { e.stopPropagation(); run(); } }, icon(name, 14));
      return h("li", { "data-id": r.id, class: `${r.id === selected ? "sel" : ""}${r.pending ? " pending" : ""}`, onclick: () => { selected = r.id; draw(); } },
        box,
        h("div", { style: { flex: "1", minWidth: "0" } },
          h("div", { style: done ? { textDecoration: "line-through", color: "var(--muted)" } : {} }, r.text),
          meta ? h("div", { class: "meta" }, meta) : null),
        r.when && !done ? button("Snooze 10 minutes", "clock", () => act("snooze_reminder", { todo: r.id, minutes: 10 })) : null,
        done ? null : button(r.when ? "Change reminder" : "Set reminder", "bell", () => remind(r)),
        button("Edit text", "edit", () => edit(r)),
        button("Delete", "x", () => act("delete_todo", { todo: r.id })));
    };
    // Open to-dos are grouped by when they are due; done and all stay one list.
    const groups = [["Overdue", (r) => r.overdue], ["Today", (r) => !r.overdue && /^today\b/i.test(r.when || "")],
      ["Later", (r) => !r.overdue && r.when && !/^today\b/i.test(r.when)], ["No date", (r) => !r.overdue && !r.when]];
    list.replaceChildren(...(show !== "open" ? items.map(row) : groups.flatMap(([name, wanted]) => {
      const mine = items.filter(wanted);
      return mine.length ? [h("li", { class: "app-section list-head" }, name), ...mine.map(row)] : [];
    })));
    if (!items.length) list.append(h("li", { class: "app-empty" }, show === "open" ? "Nothing to do." : "Nothing here."));
  }

  // Completing, reopening and deleting update the list first; a refusal puts it back.
  async function act(tool, args) {
    if (String(args.todo).startsWith("pending-")) return;
    const before = items;
    const gone = { complete_todo: show === "open", reopen_todo: show === "done", delete_todo: true }[tool];
    if (gone) {
      const row = list.querySelector(`li[data-id="${args.todo}"]`);
      row?.classList.add("leaving");
      await new Promise((r) => setTimeout(r, row ? 160 : 0));
      items = items.filter((r) => r.id !== args.todo);
      draw();
    }
    try { await ctx.call(tool, args); } catch (e) { items = before; draw(); ctx.toast(e.message, true); }
    load();
  }

  async function load() {
    try { items = await ctx.call("list_todos", { show }); } catch (e) { ctx.toast(e.message, true); items = []; }
    if (!items.some((r) => r.id === selected)) selected = null;
    draw();
    if (reveal) list.querySelector("li.sel")?.scrollIntoView({ block: "nearest" });
    reveal = false;
  }

  ctx.on("server:app_data", (m) => { if (m.app === "reminders") load(); });
  ctx.on("server:timers", load);
  ctx.on("server:undone", load);
  ctx.expose({
    refresh: () => load(),
    current() {
      const r = items.find((x) => x.id === selected);
      return r ? `the to-do "${r.text}"${r.when ? ` (reminder ${r.when})` : ""}` : "";
    },
    context() {
      const r = items.find((x) => x.id === selected);
      return r ? { label: r.text, detail: `todo_id=${r.id}, reminder=${r.when || "none"}, status=${r.status}` } : null;
    },
    navigate(params) {
      show = view(params.show);
      if (params.todo) { selected = params.todo; reveal = true; }
      load();
    },
  });
  load();
}
