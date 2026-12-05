// Today panel: approvals waiting, the coming events, open to-dos, unread mail and a box to ask the assistant.
// It reads the other apps' tools as the owner and changes nothing except ticking off a to-do.

export function render(el, ctx) {
  const { h, api, icon } = ctx;

  const greeting = () => {
    const hour = new Date().getHours();
    return hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  };
  const title = h("h2", {});
  const date = h("div", { class: "meta" });
  const ask = h("input", { placeholder: "Ask Atomic…", "aria-label": "Ask Atomic" });
  const cards = h("div", { class: "today-cards" });
  el.append(h("div", { class: "today-view" },
    h("header", {}, title, date),
    h("form", { class: "today-ask", onsubmit: (e) => {
      e.preventDefault();
      const text = ask.value.trim();
      if (!text) return;
      ask.value = "";
      ctx.ask(text);
    } }, ask, h("button", { type: "submit", class: "primary" }, "Ask")),
    cards));

  function card(name, app, glyph) {
    const body = h("div", { class: "today-body" }, ctx.skeleton("div", 3));
    const box = h("section", { class: `today-card today-${app}` },
      h("div", { class: "today-head" }, icon(glyph, 15), h("h3", {}, name),
        h("button", { type: "button", class: "ghost", "aria-label": `Open ${name}`, onclick: () => ctx.open(app) }, "Open")),
      body);
    return { box, body };
  }
  const approvals = card("Waiting for you", "chat", "bell");
  const events = card("Coming up", "gcal", "calendar");
  const todos = card("To-dos", "reminders", "check");
  const mail = card("Unread mail", "gmail", "mail");
  approvals.box.hidden = true;
  cards.append(approvals.box, events.box, todos.box, mail.box);

  const note = (text) => h("div", { class: "today-note" }, text);
  const row = (main, meta, onclick, lead = null) => h("div", { class: "today-row" }, lead,
    h("button", { type: "button", class: "today-link", onclick },
      h("span", { class: "today-main" }, main), meta ? h("span", { class: "meta" }, meta) : null));
  const fill = (part, rows, empty) => part.body.replaceChildren(...(rows.length ? rows : [note(empty)]));

  const call = async (app, tool, args) => (await api.post(`/api/apps/${app}/call/${tool}`, { args, project: ctx.project })).result;

  async function googleAccounts(app) {
    const [a, p] = await Promise.all([api.get("/api/accounts"), api.get("/api/prefs")]);
    const all = (a.google?.accounts || []).map((x) => x.email);
    const chosen = all.filter((e) => p.app_accounts?.[app]?.includes(e));
    return chosen.length ? chosen : all;
  }

  const signIn = () => h("div", { class: "today-note" }, "No Google account is signed in. ",
    h("button", { type: "button", onclick: () => ctx.command("settings.open") }, "Open Settings"));

  // Each card loads on its own, so one failing account does not blank the others.
  async function guard(part, work) {
    try { await work(); } catch (e) { part.body.replaceChildren(note(e.message)); }
  }

  const loadEvents = () => guard(events, async () => {
    const accounts = await googleAccounts("gcal");
    if (!accounts.length) return events.body.replaceChildren(signIn());
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const r = await call("gcal", "week", { start: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, days: 7, accounts });
    const ahead = (r.events || []).filter((e) => e.all_day || !e.end || new Date(e.end) > new Date());
    fill(events, ahead.slice(0, 6).map((e) => row(e.title, e.when, () => ctx.open("gcal"))), "Nothing in the next 7 days.");
  });

  const loadMail = () => guard(mail, async () => {
    const accounts = await googleAccounts("gmail");
    if (!accounts.length) return mail.body.replaceChildren(signIn());
    const r = await call("gmail", "inbox", { query: "in:inbox is:unread", accounts });
    fill(mail, (r.messages || []).slice(0, 6).map((m) => row(m.subject, String(m.from || "").replace(/\s*<.*>$/, "").replace(/"/g, ""), () => ctx.open("gmail"))), "No unread mail.");
  });

  const loadTodos = () => guard(todos, async () => {
    const items = await call("reminders", "list_todos", { show: "open" });
    fill(todos, items.slice(0, 6).map((t) => row(t.text, t.when ? `${t.overdue ? "overdue: " : ""}${t.when}` : "", () => ctx.open("reminders"),
      h("input", { type: "checkbox", class: "round-check", "aria-label": `Done: ${t.text}`, onchange: async () => {
        try { await call("reminders", "complete_todo", { todo: t.id }); } catch (e) { ctx.toast(e.message, true); }
        loadTodos();
      } }))), "Nothing to do.");
  });

  const loadApprovals = () => guard(approvals, async () => {
    const waiting = ((await api.get("/api/state")).approvals || []).filter((c) => c.status === "waiting");
    approvals.box.hidden = !waiting.length;
    fill(approvals, waiting.map((c) => row(c.text, "needs your approval", () => ctx.openApproval(c))), "");
  });

  function load() {
    title.textContent = greeting();
    date.textContent = new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
    loadApprovals();
    loadEvents();
    loadTodos();
    loadMail();
  }

  ctx.on("server:app_data", (m) => { if (m.app === "reminders") loadTodos(); });
  ctx.on("server:timers", loadTodos);
  ctx.on("server:undone", load);
  ctx.on("server:approval", loadApprovals);
  ctx.on("server:approval_done", loadApprovals);
  ctx.expose({ refresh: load, navigate: load });
  load();
}
