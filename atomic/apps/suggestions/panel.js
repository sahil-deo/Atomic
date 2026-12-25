// Suggestions panel: what Atomic noticed by itself, what it did with past ones, its settings and its recent looks.
// Everything is the owner acting, so no approval cards; "Do it" starts a normal chat where actions still ask.

export function render(el, ctx) {
  const { h, icon, uiSelect, uiPrompt } = ctx;
  let tab = ctx.state.tab || "open";
  let st = null;          // settings, model, calls today, passes, notes
  let items = [];
  let models = [];

  const head = h("div", { class: "sg-head" });
  const body = h("div", { class: "sg-body" });
  el.append(h("div", { class: "sg-view" }, head, body));

  const when = (t) => new Date(t * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const button = (label, onclick, cls = "") => h("button", { type: "button", class: cls, onclick }, label);

  async function act(work, done) {
    try { await work(); if (done) ctx.toast(done); } catch (e) { ctx.toast(e.message, true); }
    load();
  }

  const setStatus = (s, status, extra = {}) => act(() => ctx.call("set_status", { id: s.id, status, ...extra }));

  async function notUseful(s) {
    const reason = await uiPrompt({ title: "Not useful", message: "Why not? Atomic learns from this. (optional)", placeholder: "such as: newsletters from this sender" });
    if (reason === null) return;
    setStatus(s, "dismissed", { reason: reason || "" });
  }

  async function doIt(s) {
    try {
      const r = await ctx.call("act", { id: s.id });
      ctx.command("chat.open", { id: r.conversation });
    } catch (e) { ctx.toast(e.message, true); }
    load();
  }

  function card(s) {
    const snooze = uiSelect({
      actionLabel: "Snooze", ariaLabel: "Snooze", options: [{ value: "60", label: "1 hour" }, { value: "240", label: "4 hours" }, { value: "1440", label: "Tomorrow" }],
      onchange: ({ value }) => setStatus(s, "snoozed", { minutes: Number(value) }),
    });
    return h("article", { class: `sg-card sg-${s.urgency}` },
      h("div", { class: "sg-title" }, s.urgency === "urgent" ? h("span", { class: "sg-dot", title: "Urgent" }) : null, h("strong", {}, s.title)),
      s.detail ? h("p", {}, s.detail) : null,
      s.why ? h("p", { class: "meta" }, s.why) : null,
      s.ask ? h("blockquote", { class: "sg-ask", title: "What Atomic will be asked to do" }, s.ask) : null,
      h("div", { class: "sg-actions" },
        s.ask ? button("Do it", () => doIt(s), "primary") : null,
        s.app ? button("Open", () => ctx.open(s.app)) : null,
        snooze,
        button("Done", () => setStatus(s, "done")),
        button("Not useful", () => notUseful(s), "ghost")));
  }

  function openTab() {
    if (!st.settings.enabled) {
      return [h("div", { class: "app-empty-action" },
        h("p", {}, "Atomic can look at new mail, meetings and GitHub by itself and suggest what needs you. It only reads; you decide what happens."),
        button("Turn on suggestions", () => act(() => ctx.call("configure", { settings: { enabled: true } }), "Suggestions are on."), "primary"))];
    }
    if (!items.length) return [h("div", { class: "today-note" }, "Nothing needs you right now.")];
    return items.map(card);
  }

  function historyTab() {
    if (!items.length) return [h("div", { class: "today-note" }, "No suggestions yet.")];
    return items.map((s) => h("div", { class: "sg-line" },
      h("span", { class: "sg-line-main" }, s.title),
      h("span", { class: "meta" }, `${s.status}${s.reason ? `: ${s.reason}` : ""} · ${when(s.created)}`),
      s.status !== "open" ? button("Reopen", () => setStatus(s, "open"), "ghost") : null));
  }

  function looksTab() {
    if (!st.passes.length) return [h("div", { class: "today-note" }, "It has not looked yet.")];
    return st.passes.map((p) => h("div", { class: "sg-line" },
      h("span", { class: "sg-line-main" }, `${p.cause}${p.items ? ` (${p.items} new)` : ""}`),
      h("span", { class: p.status === "failed" ? "bad" : "meta" },
        `${p.status} · ${p.made} suggested · ${p.model_calls} model call${p.model_calls === 1 ? "" : "s"} · ${when(p.started)}`),
      p.note ? h("div", { class: "meta sg-note" }, p.note) : null));
  }

  function settingsTab() {
    const s = { ...st.settings };
    const field = (label, control, help) => h("div", { class: "field" }, h("span", { class: "field-label" }, label), control,
      help ? h("span", { class: "meta" }, help) : null);
    const modelSelect = (key, first) => uiSelect({
      ariaLabel: key, value: s[key] || "", options: [{ value: "", label: first }, ...models.map((m) => ({ value: m, label: m }))],
      onchange: ({ value }) => { s[key] = value; },
    });
    const input = (key, attrs = {}) => h("input", { value: s[key] ?? "", ...attrs, oninput: (e) => { s[key] = attrs.type === "number" ? Number(e.target.value) : e.target.value; } });
    const notes = h("textarea", { rows: 6, value: st.notes, placeholder: "People who matter, what to ignore, how you like to work…" });
    return [
      h("label", { class: "sg-toggle" }, h("input", { type: "checkbox", checked: !!s.enabled, onchange: (e) => { s.enabled = e.target.checked; } }), "Look for suggestions by itself"),
      field("Model", modelSelect("model", "Default model"), "A capable model judges best. Cloud models are fine."),
      field("Quick first look", modelSelect("triage_model", "None"), "Optional: a cheaper model sorts out what is new first, so quiet checks cost little."),
      field("Look over the day at", input("morning", { type: "time" })),
      field("Model calls a day, at most", input("daily_model_calls", { type: "number", min: 1 }), `${st.calls_today} used today.`),
      field("Quiet hours", h("div", { class: "sg-pair" }, input("quiet_from", { type: "time" }), h("span", {}, "to"), input("quiet_to", { type: "time" })),
        "No pop-ups then; suggestions still wait for you here."),
      field("Pop-ups an hour, at most", input("max_alerts_per_hour", { type: "number", min: 0 }), "Only urgent suggestions pop up, and never while you are chatting."),
      h("div", { class: "sg-actions" }, button("Save", () => act(() => ctx.call("configure", { settings: s }), "Saved."), "primary")),
      field("What Atomic knows about you", notes, "It keeps these notes itself and reads them every time. Change anything."),
      h("div", { class: "sg-actions" }, button("Save notes", () => act(() => ctx.call("save_notes", { notes: notes.value }), "Saved."))),
    ];
  }

  function draw() {
    const tabs = [["open", "For you"], ["history", "History"], ["looks", "Looks"], ["settings", "Settings"]];
    const on = st.settings.enabled;
    head.replaceChildren(
      h("div", { class: "sg-tabs" }, ...tabs.map(([id, label]) => h("button", {
        type: "button", class: `tab${tab === id ? " active" : ""}`, onclick: () => { tab = id; ctx.state.tab = id; load(); },
      }, label, id === "open" && on && items.length && tab === "open" ? h("span", { class: "badge" }, String(items.length)) : null))),
      h("span", { class: "meta sg-status" }, on ? (st.running ? "Looking…" : `${st.model || "no model"} · ${st.calls_today}/${st.settings.daily_model_calls} today`) : "Off"),
      on ? h("button", { type: "button", class: "ghost", disabled: st.running, onclick: () => act(() => ctx.call("run_now"), "Looking now."), "aria-label": "Look now" },
        icon("refresh", 14), " Look now") : "");
    const parts = { open: openTab, history: historyTab, looks: looksTab, settings: settingsTab }[tab]();
    body.replaceChildren(...parts);
  }

  async function load() {
    try {
      const [s, list, app] = await Promise.all([ctx.call("state"), ctx.call("all_suggestions", { everything: tab === "history" }), ctx.api.get("/api/state")]);
      st = s;
      items = list;
      models = Object.keys(app.models?.saved || {});
      draw();
    } catch (e) { ctx.toast(e.message, true); }
  }

  ctx.on("server:suggestions", () => { if (tab !== "settings") load(); });
  ctx.on("server:undone", load);
  ctx.expose({
    refresh: load,
    current: () => (tab === "open" && items.length ? `the suggestions: ${items.map((s) => s.title).join("; ")}` : ""),
    navigate: (params) => { if (params?.tab) { tab = params.tab; ctx.state.tab = tab; } load(); },
  });
  load();
}
