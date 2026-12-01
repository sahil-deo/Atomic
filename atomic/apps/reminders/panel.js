// Reminders panel: upcoming and past reminders, a quick-add box, snooze and delete.

export function render(el, ctx) {
  const { h, icon } = ctx;
  let show = ctx.params.show || ctx.state.show || "upcoming";
  let items = [];
  let selected = null;

  const text = h("input", { placeholder: "Remind me to…", "aria-label": "Reminder text", style: { flex: "2 1 140px", minWidth: "120px" } });
  const when = h("input", { placeholder: "when: in 20 min, at 4pm, every monday at 9", "aria-label": "When", style: { flex: "2 1 140px", minWidth: "120px" } });
  const tabs = h("div", { class: "row", style: { margin: "0" } });
  const list = h("ul", { class: "app-list" });
  el.append(
    h("form", { class: "app-toolbar", onsubmit: (e) => { e.preventDefault(); add(); } }, text, when, h("button", { class: "primary", type: "submit" }, "Add")),
    h("div", { class: "app-pad", style: { paddingBottom: "0" } }, tabs), list);

  async function add() {
    if (!text.value.trim() || !when.value.trim()) return ctx.toast("Fill in what and when.");
    try {
      const r = await ctx.call("add_reminder", { text: text.value, when: when.value });
      text.value = when.value = "";
      ctx.toast(`Reminder set for ${r.when}.`);
      load();
    } catch (e) { ctx.toast(e.message); }
  }

  function drawTabs() {
    tabs.replaceChildren(...["upcoming", "past", "all"].map((s) => h("button", { class: s === show ? "primary" : "", onclick: () => { show = s; ctx.state.show = s; ctx.setParams({ show: s }); load(); } }, s[0].toUpperCase() + s.slice(1))));
  }

  function draw() {
    drawTabs();
    list.replaceChildren(...items.map((r) => h("li", { class: r.id === selected ? "sel" : "", onclick: () => { selected = r.id; draw(); } },
      icon("bell", 14),
      h("div", { style: { flex: "1" } }, h("div", {}, r.text), h("div", { class: "meta" }, r.when, r.repeats ? ` · ${r.repeats}` : "", r.status === "done" ? " · done" : "")),
      r.status === "upcoming" ? h("button", { title: "Snooze 10 minutes", onclick: (e) => { e.stopPropagation(); act("snooze_reminder", { reminder: r.id, minutes: 10 }); } }, "Snooze") : null,
      h("button", { class: "icon-btn", title: "Delete", onclick: (e) => { e.stopPropagation(); act("delete_reminder", { reminder: r.id }); } }, icon("x", 14)))));
    if (!items.length) list.append(h("li", { class: "app-empty" }, show === "upcoming" ? "No upcoming reminders." : "Nothing here."));
  }

  async function act(tool, args) {
    try { await ctx.call(tool, args); load(); } catch (e) { ctx.toast(e.message); }
  }

  async function load() {
    try { items = await ctx.call("list_reminders", { show }); } catch (e) { ctx.toast(e.message); items = []; }
    if (!items.some((r) => r.id === selected)) selected = null;
    draw();
  }

  ctx.on("server:app_data", (m) => { if (m.app === "reminders") load(); });
  ctx.on("server:timers", load);
  ctx.on("server:undone", load);
  ctx.expose({
    current() {
      const r = items.find((x) => x.id === selected);
      return r ? `the reminder "${r.text}" (${r.when})` : "";
    },
    context() {
      const r = items.find((x) => x.id === selected);
      return r ? { label: r.text, detail: `reminder_id=${r.id}, when=${r.when}, status=${r.status}` } : null;
    },
    navigate(params) { show = params.show || "upcoming"; load(); },
  });
  load();
}
