// Automations panel: everything Atomic does by itself, in one list. A rule does one thing when something new arrives,
// an agent works on a task, a script runs a command on a schedule.

import { agents } from "/static/js/auto/agents.js";
import { rules } from "/static/js/auto/rules.js";
import { scripts } from "/static/js/auto/scripts.js";

const TYPES = [["agent", "Agent", "A task in plain words"], ["rule", "Rule", "When something arrives, do one thing"], ["script", "Script", "A command on a schedule"]];

export function render(el, ctx) {
  const { h, icon, uiSelect } = ctx;
  let filter = ctx.state.filter || "all";
  let history = null;   // runs of everything, newest first, while History is open

  const list = h("ul", { class: "app-list sched-list" });
  const view = h("div", { class: "sched-view" });
  const empty = h("div", { class: "mail-empty-pane" });
  const itemView = h("div", { class: "auto-item" });
  view.append(empty, itemView);
  const main = h("div", { class: "mail-main" }, list, view);
  ctx.collapsible(main);
  const filters = h("div", { class: "cal-seg", role: "group", "aria-label": "Type" });
  const historyButton = h("button", { type: "button", class: "auto-history", onclick: () => toggleHistory() }, "History");
  const add = uiSelect({ class: "primary auto-new", actionLabel: "+ New", ariaLabel: "New automation",
    options: TYPES.map(([value, label, hint]) => ({ value, label, hint })), onchange: ({ value }) => create(value) });
  el.append(h("div", { class: "sched" },
    h("div", { class: "app-toolbar sched-toolbar" }, filters, h("span", { class: "grow" }), historyButton, add), main));

  // Each view draws into its own box, so one that answers late cannot draw over another.
  const hosts = Object.fromEntries(TYPES.map(([type]) => [type, { view: h("div", { class: "sched-view auto-body" }), changed: () => draw(), close: () => open(null) }]));
  const views = { agent: agents(ctx, hosts.agent), rule: rules(ctx, hosts.rule), script: scripts(ctx, hosts.script) };
  let active = null;    // the type that is open or being created

  const all = () => Object.values(views).flatMap((v) => v.rows().map((r) => ({ ...r, type: v.type })));

  function show(type) {
    active = type;
    for (const v of Object.values(views)) if (v.type !== type) v.select(null);
    if (type) itemView.replaceChildren(hosts[type].view);
  }

  function open(type, id) {
    history = null;
    show(type);
    if (type) {
      hosts[type].view.replaceChildren();
      views[type].select(id);
    }
    ctx.setParams(type ? { [type === "rule" ? "automation" : type === "script" ? "job" : "agent"]: id } : {});
    draw();
  }

  function create(type) {
    history = null;
    show(type);
    hosts[type].view.replaceChildren();
    views[type].create();
    draw();
  }

  async function toggleHistory() {
    if (history) { history = null; return draw(); }
    show(null);
    try {
      history = (await Promise.all(Object.values(views).map(async (v) => (await v.history()).map((r) => ({ ...r, type: v.type })))))
        .flat().sort((a, b) => b.at - a.at).slice(0, 100);
    } catch (e) { return ctx.toast(e.message, true); }
    draw();
  }

  function drawHistory() {
    return h("div", { class: "app-pad auto-history-list" },
      h("h3", { class: "sched-title" }, "History"),
      history.length ? h("ul", { class: "app-list" }, ...history.map((r) => h("li", { class: "auto-past", onclick: () => open(r.type, r.id) },
        h("div", { class: "sched-item-main" },
          h("div", { class: "sched-item-name" }, r.name),
          h("div", { class: "meta" }, `${new Date(r.at * 1000).toLocaleString()} · ${r.status}`),
          r.note ? h("div", { class: "meta auto-note" }, String(r.note).slice(0, 200)) : null)))) : h("p", { class: "meta" }, "Nothing has run yet."));
  }

  function draw() {
    const v = active && views[active];
    const selected = v?.selected();
    const openNow = !!v && (v.editing() || !!selected);
    const rows = all();
    filters.replaceChildren(...[["all", "All"], ...TYPES.map(([k, l]) => [k, `${l}s`])].map(([k, label]) =>
      h("button", { type: "button", "data-filter": k, class: `cal-seg-btn${filter === k ? " active" : ""}`,
        onclick: () => { filter = k; ctx.state.filter = k; draw(); } }, label)));
    const shown = rows.filter((r) => filter === "all" || r.type === filter);
    list.replaceChildren(...shown.map((r) => h("li", { class: `sched-item${r.type === active && r.id === selected ? " sel" : ""}`, "data-type": r.type, onclick: () => open(r.type, r.id) },
      icon(r.icon, 14),
      h("div", { class: "sched-item-main" }, h("div", { class: "sched-item-name" }, r.name), h("div", { class: "meta" }, r.sub)),
      h("span", { class: `badge${r.wait ? " wait" : ""}` }, r.badge))));
    if (!shown.length) list.append(h("li", { class: "app-empty" }, "Nothing here yet.",
      h("div", { class: "empty-actions" }, ...TYPES.filter(([t]) => filter === "all" || t === filter).map(([t, label]) =>
        h("button", { type: "button", onclick: () => create(t) }, `New ${label.toLowerCase()}`)))));
    historyButton.classList.toggle("active", !!history);
    main.classList.toggle("has-detail", openNow || !!history);
    itemView.hidden = !openNow;
    empty.hidden = openNow;
    view.classList.toggle("agent-view", openNow && active === "agent" && !v.editing());
    empty.classList.toggle("mail-empty-pane", !history);
    empty.replaceChildren(history ? drawHistory()
      : h("div", { class: "mail-empty-title" }, rows.length ? "Select one" : "Nothing automated yet"));
  }

  const load = () => Promise.all(Object.values(views).map((v) => v.load()));
  const navigate = (p) => {
    if (p.agent) open("agent", p.agent);
    else if (p.automation) open("rule", p.automation);
    else if (p.job) open("script", p.job);
  };

  ctx.expose({
    refresh: load,
    current: () => (active && views[active].selected() ? `the ${active === "rule" ? "automation" : active === "script" ? "job" : "agent"} "${views[active].name()}"` : ""),
    navigate,
  });
  for (const name of ["server:automations", "server:agents"]) {
    ctx.on(name, () => views[name === "server:agents" ? "agent" : "rule"].load());
  }
  for (const name of ["server:jobs", "server:timers"]) ctx.on(name, () => views.script.load());
  for (const name of ["server:approval", "server:approval_done"]) ctx.on(name, () => { views.rule.load(); views.agent.load(); });
  ctx.on("server:undone", load);
  load().then(() => navigate(ctx.params));
}
