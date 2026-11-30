// Calendar panel: day and week views of Google Calendar events.

export function render(el, ctx) {
  const { h, api } = ctx;
  let account = ctx.params.account || ctx.state.account || "";
  let mode = ctx.params.mode || ctx.state.mode || "week";
  let anchor = ctx.params.day ? new Date(ctx.params.day) : new Date();
  let events = [];
  let selected = null;

  const acctSel = h("select", { "aria-label": "Account", onchange: () => { account = acctSel.value; ctx.state.account = account; load(); } });
  const label = h("strong", { style: { flex: "1" } });
  const grid = h("div", { class: "cal-grid" });
  el.append(h("div", { class: "cal" },
    h("div", { class: "app-toolbar" }, acctSel,
      h("button", { onclick: () => step(-1), title: "Back" }, "‹"), h("button", { onclick: () => { anchor = new Date(); load(); } }, "Today"),
      h("button", { onclick: () => step(1), title: "Forward" }, "›"), label,
      ...["day", "week"].map((m) => h("button", { class: m === mode ? "primary" : "", onclick: (e) => { mode = m; ctx.state.mode = m; [...e.target.parentNode.querySelectorAll(".mode")].forEach((b) => b.classList.toggle("primary", b === e.target)); load(); }, "data-m": m }, m === "day" ? "Day" : "Week"))),
    grid));
  el.querySelectorAll("[data-m]").forEach((b) => b.classList.add("mode"));

  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  function startDay() {
    const d = new Date(anchor);
    d.setHours(0, 0, 0, 0);
    if (mode === "week") d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
    return d;
  }
  function step(n) { anchor.setDate(anchor.getDate() + n * (mode === "week" ? 7 : 1)); load(); }

  async function load() {
    try {
      const a = await api.get("/api/accounts");
      const emails = (a.google?.accounts || []).map((x) => x.email);
      acctSel.replaceChildren(...emails.map((e) => h("option", { value: e, selected: e === account }, e)));
      if (!emails.length) { grid.replaceChildren(h("div", { class: "app-empty" }, "No Google account is signed in. Add one in Settings, Accounts.")); return; }
      if (!emails.includes(account)) account = emails[0];
    } catch (e) { ctx.toast(e.message); return; }
    const s = startDay();
    const days = mode === "week" ? 7 : 1;
    ctx.setParams({ account, mode, day: iso(s) });
    label.textContent = s.toLocaleDateString(undefined, { month: "long", day: "numeric", year: "numeric" }) + (days > 1 ? " week" : "");
    try { events = (await ctx.call("week", { start: iso(s), days, account })).events; }
    catch (e) { grid.replaceChildren(h("div", { class: "app-empty" }, e.message)); return; }
    draw(s, days);
  }

  function draw(s, days) {
    grid.style.gridTemplateColumns = `repeat(${days}, minmax(0, 1fr))`;
    const cols = [];
    for (let i = 0; i < days; i++) {
      const d = new Date(s);
      d.setDate(s.getDate() + i);
      const key = iso(d);
      const today = key === iso(new Date());
      const dayEvents = events.filter((e) => (e.start || "").slice(0, 10) === key);
      cols.push(h("div", { class: `cal-day${today ? " today" : ""}` },
        h("div", { class: "cal-head" }, d.toLocaleDateString(undefined, { weekday: "short", day: "numeric" })),
        ...dayEvents.map((e) => h("div", { class: `cal-ev${e.id === selected?.id ? " sel" : ""}`, onclick: () => { selected = e; draw(s, days); } },
          h("div", { class: "meta" }, e.start.length > 10 ? new Date(e.start).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : "all day"),
          h("div", {}, e.title), e.where ? h("div", { class: "meta" }, e.where) : null)),
        dayEvents.length ? null : h("div", { class: "meta cal-none" }, "—")));
    }
    grid.replaceChildren(...cols);
  }

  ctx.expose({
    current: () => (selected ? `the event "${selected.title}" (${selected.when})` : `the calendar ${mode} of ${iso(startDay())}`),
    navigate: (p) => { if (p.day) anchor = new Date(p.day); if (p.mode) mode = p.mode; load(); },
  });
  ctx.on("server:accounts", load);
  load();
}
