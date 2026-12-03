// To-dos panel: open and done to-dos, a quick-add box with an optional reminder, snooze and delete.

export function render(el, ctx) {
  const { h, icon, uiPrompt } = ctx;
  // Layouts saved before to-dos may still say "upcoming" or "past".
  const view = (s) => ({ upcoming: "open", past: "done" })[s] || s || "open";
  let show = view(ctx.params.show || ctx.state.show);
  let items = [];
  let selected = null;

  const text = h("input", { placeholder: "Add a to-do…", "aria-label": "To-do text", style: { flex: "2 1 140px", minWidth: "120px" } });
  const when = h("input", { placeholder: "When? (optional)", title: "For example: at 4pm, every monday at 9", "aria-label": "Reminder time", style: { flex: "2 1 140px", minWidth: "120px" } });
  const tabs = h("div", { class: "segmented", role: "group", "aria-label": "Which to-dos" });
  const list = h("ul", { class: "app-list" });
  el.append(
    h("form", { class: "app-toolbar", onsubmit: (e) => { e.preventDefault(); add(); } }, text, when, h("button", { class: "primary", type: "submit" }, "Add")),
    h("div", { class: "app-pad", style: { paddingBottom: "0" } }, tabs), list);

  async function add() {
    if (!text.value.trim()) return ctx.toast("Say what needs doing.");
    try {
      const r = await ctx.call("add_todo", { text: text.value, when: when.value });
      text.value = when.value = "";
      ctx.toast(r.when ? `Added. Reminder ${r.when}.` : "Added.");
      load();
    } catch (e) { ctx.toast(e.message); }
  }

  async function remind(r) {
    const value = await uiPrompt({ title: "Reminder", message: `When to remind you about "${r.text}"? Type "none" to remove it.`, placeholder: "in 20 min, at 4pm, every monday at 9", confirmLabel: "Set" });
    if (value && value.trim()) act("change_reminder", { todo: r.id, when: value });
  }

  function drawTabs() {
    tabs.replaceChildren(...["open", "done", "all"].map((s) => h("button", { class: s === show ? "active" : "", "aria-pressed": String(s === show), onclick: () => { show = s; ctx.state.show = s; ctx.setParams({ show: s }); load(); } }, s[0].toUpperCase() + s.slice(1))));
  }

  function draw() {
    drawTabs();
    const row = (r) => {
      const done = r.status === "done";
      const meta = [r.when && (r.overdue ? `overdue: ${r.when}` : r.when), r.repeats].filter(Boolean).join(" · ");
      const box = h("input", { type: "checkbox", class: "round-check", "aria-label": `Done: ${r.text}`, onclick: (e) => e.stopPropagation(), onchange: () => act(done ? "reopen_todo" : "complete_todo", { todo: r.id }) });
      box.checked = done;
      const button = (title, name, run) => h("button", { class: "icon-btn", title, "aria-label": title, onclick: (e) => { e.stopPropagation(); run(); } }, icon(name, 14));
      return h("li", { class: r.id === selected ? "sel" : "", onclick: () => { selected = r.id; draw(); } },
        box,
        h("div", { style: { flex: "1", minWidth: "0" } },
          h("div", { style: done ? { textDecoration: "line-through", color: "var(--muted)" } : {} }, r.text),
          meta ? h("div", { class: "meta" }, meta) : null),
        r.when && !done ? button("Snooze 10 minutes", "clock", () => act("snooze_reminder", { todo: r.id, minutes: 10 })) : null,
        done ? null : button(r.when ? "Change reminder" : "Set reminder", "bell", () => remind(r)),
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

  async function act(tool, args) {
    try { await ctx.call(tool, args); load(); } catch (e) { ctx.toast(e.message); }
  }

  async function load() {
    try { items = await ctx.call("list_todos", { show }); } catch (e) { ctx.toast(e.message); items = []; }
    if (!items.some((r) => r.id === selected)) selected = null;
    draw();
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
    navigate(params) { show = view(params.show); load(); },
  });
  load();
}
