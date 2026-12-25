// Today panel: what Atomic noticed for you, approvals waiting, the coming events, open to-dos, unread mail and a box
// to ask the assistant. It reads the other apps' tools as the owner and changes nothing except ticking off a to-do
// and answering a suggestion.

export function render(el, ctx) {
  const { h, api, icon } = ctx;

  const greeting = () => {
    const hour = new Date().getHours();
    return hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  };
  const title = h("h2", {});
  const date = h("div", { class: "meta" });
  const ask = h("input", { placeholder: "Ask Atomic anything…", "aria-label": "Ask Atomic" });
  const cards = h("div", { class: "today-cards" });
  el.append(h("div", { class: "today-view" },
    h("header", { class: "today-hero" }, title, date),
    h("form", { class: "today-ask", onsubmit: (e) => {
      e.preventDefault();
      const text = ask.value.trim();
      if (!text) return;
      ask.value = "";
      ctx.ask(text);
    } }, h("span", { class: "today-ask-icon", "aria-hidden": "true" }, icon("spark", 15)), ask, h("button", { type: "submit", class: "primary" }, "Ask")),
    cards));

  function card(name, app, glyph) {
    const body = h("div", { class: "today-body" }, ctx.skeleton("div", 3));
    const count = h("span", { class: "badge today-count", hidden: true });
    const box = h("section", { class: `today-card today-${app}` },
      h("div", { class: "today-head" }, icon(glyph, 15), h("h3", {}, name), count,
        h("button", { type: "button", class: "ghost", "aria-label": `Open ${name}`, onclick: () => ctx.open(app) }, "Open")),
      body);
    return { box, body, count };
  }
  const forYou = card("For you", "suggestions", "spark");
  const approvals = card("Waiting for you", "chat", "bell");
  const events = card("Coming up", "gcal", "calendar");
  const todos = card("To-dos", "reminders", "check");
  const mail = card("Unread mail", "gmail", "mail");
  approvals.box.hidden = true;
  forYou.box.hidden = true;
  forYou.box.classList.add("today-wide");
  cards.append(forYou.box, approvals.box, events.box, todos.box, mail.box);

  const note = (text) => h("div", { class: "today-note" }, text);
  const row = (main, meta, onclick, lead = null) => h("div", { class: "today-row" }, lead,
    h("button", { type: "button", class: "today-link", onclick },
      h("span", { class: "today-main" }, main), meta ? h("span", { class: "meta" }, meta) : null));
  const fill = (part, rows, empty, total = rows.length) => {
    part.count.textContent = String(total);
    part.count.hidden = !total;
    part.body.replaceChildren(...(rows.length ? rows : [note(empty)]));
  };

  const call = async (app, tool, args) => (await api.post(`/api/apps/${app}/call/${tool}`, { args })).result;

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
    if (!accounts.length) { events.count.hidden = true; return events.body.replaceChildren(signIn()); }
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const r = await call("gcal", "week", { start: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, days: 7, accounts });
    const ahead = (r.events || []).filter((e) => e.all_day || !e.end || new Date(e.end) > new Date());
    fill(events, ahead.slice(0, 6).map((e) => row(e.title, e.when,
      () => ctx.open("gcal", e.id ? { event: e.id, account: e.account, day: String(e.start || "").slice(0, 10) } : null))),
      "Nothing in the next 7 days.", ahead.length);
  });

  const loadMail = () => guard(mail, async () => {
    const accounts = await googleAccounts("gmail");
    if (!accounts.length) { mail.count.hidden = true; return mail.body.replaceChildren(signIn()); }
    const r = await call("gmail", "inbox", { query: "in:inbox is:unread", accounts });
    const msgs = r.messages || [];
    fill(mail, msgs.slice(0, 6).map((m) => row(m.subject, String(m.from || "").replace(/\s*<.*>$/, "").replace(/"/g, ""),
      () => ctx.open("gmail", m.thread_id ? { thread: m.thread_id, account: m.account } : null))),
      "No unread mail.", msgs.length);
  });

  const loadTodos = () => guard(todos, async () => {
    const items = await call("reminders", "list_todos", { show: "open" });
    fill(todos, items.slice(0, 6).map((t) => row(t.text, t.when ? `${t.overdue ? "overdue: " : ""}${t.when}` : "",
      () => ctx.open("reminders", { todo: t.id }),
      h("input", { type: "checkbox", class: "round-check", "aria-label": `Done: ${t.text}`, onchange: async () => {
        try { await call("reminders", "complete_todo", { todo: t.id }); } catch (e) { ctx.toast(e.message, true); }
        loadTodos();
      } }))), "Nothing to do.", items.length);
  });

  // Suggestions: hidden while they are off or nothing needs you.
  const loadSuggestions = () => guard(forYou, async () => {
    if (!(await api.get("/api/state")).apps.some((a) => a.id === "suggestions")) return;
    const list = await call("suggestions", "all_suggestions", {});
    forYou.box.hidden = !list.length;
    const answer = async (work) => { try { await work(); } catch (e) { ctx.toast(e.message, true); } loadSuggestions(); };
    const btn = (label, onclick, cls = "") => h("button", { type: "button", class: cls, onclick }, label);
    forYou.body.replaceChildren(...list.slice(0, 5).map((s) => h("div", { class: "today-sg" },
      h("button", { type: "button", class: "today-link", onclick: () => ctx.open("suggestions") },
        h("span", { class: "today-main today-sg-title" }, s.urgency === "urgent" ? h("span", { class: "sg-dot", title: "Urgent" }) : null, s.title),
        s.detail ? h("span", { class: "meta" }, s.detail) : null),
      h("div", { class: "sg-actions" },
        s.ask ? btn("Do it", () => answer(async () => {
          const r = await call("suggestions", "act", { id: s.id });
          ctx.command("chat.open", { id: r.conversation });
        }), "primary") : null,
        s.app ? btn("Open", () => ctx.open(s.app)) : null,
        btn("Later", () => answer(() => call("suggestions", "set_status", { id: s.id, status: "snoozed", minutes: 240 }))),
        btn("Not useful", () => answer(() => call("suggestions", "set_status", { id: s.id, status: "dismissed" })), "ghost")))));
  });

  const loadApprovals = () => guard(approvals, async () => {
    const waiting = ((await api.get("/api/state")).approvals || []).filter((c) => c.status === "waiting");
    approvals.box.hidden = !waiting.length;
    fill(approvals, waiting.map((c) => row(c.text, "needs your approval", () => ctx.openApproval(c))), "");
  });

  function load() {
    title.textContent = greeting();
    date.textContent = new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
    loadSuggestions();
    loadApprovals();
    loadEvents();
    loadTodos();
    loadMail();
  }

  ctx.on("server:app_data", (m) => { if (m.app === "reminders") loadTodos(); });
  ctx.on("server:timers", loadTodos);
  ctx.on("server:app_changed", (m) => { if (m.app === "gmail") loadMail(); else if (m.app === "gcal") loadEvents(); });
  ctx.on("server:undone", load);
  ctx.on("server:suggestions", loadSuggestions);
  ctx.on("server:approval", loadApprovals);
  ctx.on("server:approval_done", loadApprovals);
  ctx.expose({ refresh: load, navigate: load });
  load();
}
