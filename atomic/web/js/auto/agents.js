// Agents: a chat with each one. Its task and extra actions sit in a menu; past runs have their own tab.

import { cardContent } from "/static/js/cards.js";
import { pickers, scoped } from "./common.js";
import { describeSteps, flowEditor, newFlow } from "./flow-editor.js";

const EXAMPLE = `Every day, ask me "Schedule today's standup?" If I say yes with a time, schedule a Google Meet then with sam@example.com and priya@example.com, post the time in the Slack channel standup, and watch for replies. Tell me if someone cannot make it. If everyone cannot, cancel the meet and tell me.`;

export function agents(base, host) {
  const ctx = scoped(base, "agents");
  const { h, icon, md, uiSelect } = ctx;
  const { view } = host;
  let items = [];
  let approvals = [];
  let apps = [];
  let models = [];
  let selected = null;
  let edit = null;     // the form's values, or null
  let showing = 0;     // drops the answer to an older request
  const drafts = {};   // half-typed messages, per agent
  const opened = new Set();   // expanded details, kept across redraws
  let chat = null;     // the open conversation's elements; built once so typing is never interrupted
  let tab = "chat";
  let showTask = false;
  const fields = pickers(base, () => { if (edit) drawEditor(); });   // made once, so the names it loaded stay

  const current = () => items.find((a) => a.id === selected);
  const button = (label, onclick, cls = "") => h("button", { type: "button", class: cls, onclick }, label);
  const status = (a) => (a.question ? "asks you" : a.waiting ? "approve" : a.running ? "Working" : a.watches.length || (a.flow && a.enabled) ? "Watching" : a.enabled ? "On" : "Off");

  async function act(tool, args, done) {
    try { await ctx.call(tool, args); if (done) ctx.toast(done); await load(); return true; } catch (e) { ctx.toast(e.message, true); return false; }
  }

  const when = (t) => new Date(t * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

  function details(key, cls, summary, ...body) {
    return h("details", { class: cls, open: opened.has(key), ontoggle: (e) => { if (e.target.open) opened.add(key); else opened.delete(key); } },
      h("summary", {}, ...summary), ...body);
  }

  // What a tool was given, field by field, so a drafted mail or a posted message reads as text, then what came back.
  function toolEl(r) {
    const d = r.data;
    if (!d) return h("div", { class: `notice${r.kind === "error" ? " bad" : ""}` }, r.text);
    const args = Object.entries(d.args || {});
    return details(r.id, `tool ${d.ok ? "ok" : "fail"} agent-tool`,
      [h("span", { class: "tool-dot" }), h("span", { class: "tool-name" }, d.tool.replace("_", ": ").replace(/_/g, " ")),
        h("span", { class: "tool-args" }, args.map(([, v]) => (typeof v === "string" ? v : JSON.stringify(v))).join(", ").slice(0, 80))],
      args.length ? h("dl", { class: "card-fields" }, ...args.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, typeof v === "string" ? v : JSON.stringify(v))])) : null,
      h("pre", { class: "tool-result" }, d.result));
  }

  function entryEl(r) {
    if (r.kind === "owner" || r.kind === "answer") return h("div", { class: "msg user agent-log" }, h("div", { class: "bubble" }, r.text));
    if (["said", "told", "question"].includes(r.kind)) return h("div", { class: "msg assistant agent-log" }, h("div", { class: "bubble md", html: md(r.text) }));
    if (r.kind === "tool" || r.kind === "read" || (r.kind === "error" && r.data)) return h("div", { class: "agent-log" }, toolEl(r));
    // What others wrote is shown as plain text.
    if (r.kind === "reply") return h("div", { class: "agent-log agent-news" }, h("pre", { class: "tool-result" }, r.text));
    return h("div", { class: `agent-log notice${r.kind === "error" ? " bad" : ""}` }, r.text);
  }

  const runHead = (r) => [h("span", {}, r.cause), h("span", { class: "meta" }, when(r.started)),
    h("span", { class: r.status === "failed" ? "bad" : "meta" }, r.status)];

  // Everything in order, with a line where each run began.
  function chatItems(a, entries, runs) {
    const started = new Map(runs.map((r) => [r.id, r]));
    const out = [];
    for (const r of [...entries].reverse()) {
      const run = started.get(r.run);
      if (run) { out.push(h("div", { class: "agent-divider" }, ...runHead(run))); started.delete(r.run); }
      out.push(entryEl(r));
    }
    for (const run of [...started.values()].reverse()) out.push(h("div", { class: "agent-divider" }, ...runHead(run)));
    return out;
  }

  function runItems(entries, runs) {
    return runs.map((run) => {
      const mine = entries.filter((r) => r.run === run.id).reverse();
      return details(`run:${run.id}`, "agent-run", runHead(run),
        ...(mine.length ? mine.map(entryEl) : [h("p", { class: "meta" }, "No output.")]));
    });
  }

  function questionCard(a) {
    if (!a.question) return null;
    return h("div", { class: "card agent-question" },
      h("div", { class: "card-title" }, a.question.text),
      a.question.options.length ? h("div", { class: "card-actions" }, ...a.question.options.map((o) => button(o, () => act("answer_agent", { agent: a.id, text: o })))) : null,
      h("div", { class: "meta" }, "Choose one, or type your answer below."));
  }

  function approvalCards(a) {
    return approvals.filter((c) => c.conversation === `agent:${a.id}`).map((c) => {
      const answer = (approved) => ctx.api.post(`/api/approvals/${c.id}`, { approved }).then(load).catch((e) => ctx.toast(e.message, true));
      return h("div", { class: "card waiting" }, ...cardContent(c),
        h("div", { class: "card-actions" }, button("Approve", () => answer(true), "primary"), button("Deny", () => answer(false))));
    });
  }

  function menu(a) {
    const choices = [
      { value: "task", label: showTask ? "Hide task" : "Show task", run: () => { showTask = !showTask; drawDetail(); } },
      { value: "edit", label: "Edit", run: () => openEditor(a) },
      a.enabled && !a.running ? { value: "run", label: "Run now", run: () => act("message_agent", { agent: a.id }, "Started.") } : null,
      { value: "toggle", label: a.enabled ? "Turn off" : "Turn on", run: () => act("enable_agent", { agent: a.id, enabled: !a.enabled }) },
      { value: "delete", label: "Delete", run: async () => {
        if (await ctx.uiConfirm({ title: `Delete ${a.name}?`, confirmLabel: "Delete", danger: true })) { selected = null; act("delete_agent", { agent: a.id }, "Deleted."); }
      } },
    ].filter(Boolean);
    return uiSelect({ class: "agent-menu", icon: "more", iconOnly: true, actionLabel: "Agent actions", title: "Agent actions",
      ariaLabel: "Agent actions", options: choices, onchange: ({ item }) => item.run() });
  }

  function buildChat(id) {
    const head = h("div", { class: "chat-header" });
    const task = h("div", { class: "agent-task" });
    const list = h("div", { class: "chat-list" });
    const fit = () => { input.style.height = "auto"; input.style.height = `${Math.min(input.scrollHeight, 220)}px`; };
    const input = h("textarea", { class: "chat-input", rows: 1, "aria-label": "Message this agent", oninput: () => { drafts[id] = input.value; fit(); } });
    input.value = drafts[id] || "";
    const send = async () => {
      const a = current();
      const text = input.value.trim();
      if (!a || !text) return;
      input.value = drafts[id] = "";
      fit();
      const ok = await act(a.question ? "answer_agent" : "message_agent", a.question ? { agent: id, text } : { agent: id, message: text });
      if (!ok) { input.value = drafts[id] = text; fit(); }
    };
    input.onkeydown = (e) => {
      if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;
      e.preventDefault();
      send();
    };
    const composer = h("div", { class: "composer" }, input,
      h("button", { type: "button", class: "send-btn", title: "Send (Enter)", "aria-label": "Send", onclick: send }, icon("send", 16)));
    return { id, head, task, list, input, composer, root: h("div", { class: "chat agent-chat" }, head, task, list, composer), drawn: "" };
  }

  async function drawDetail() {
    const mine = ++showing;
    let data = { entries: [], runs: [] };
    if (!selected) return;
    try { data = await ctx.call("agent_activity", { agent: selected }); } catch (e) { ctx.toast(e.message, true); }
    const a = current();
    if (mine !== showing || edit || !a) return;
    if (chat?.id !== a.id) chat = buildChat(a.id);
    if (chat.root.parentNode !== view) { view.replaceChildren(chat.root); chat.drawn = ""; }   // put back: show the latest again
    const tabButton = (id, label) => button(label, () => { tab = id; drawDetail(); }, `agent-tab${tab === id ? " sel" : ""}`);
    chat.head.replaceChildren(
      button("←", () => host.close(), "pane-back-btn"),
      h("span", { class: "chat-title" }, a.name),
      h("span", { class: `badge${a.question || a.waiting ? " wait" : ""}` }, status(a)),
      h("span", { class: "grow" }),
      tabButton("chat", "Chat"), tabButton("runs", `Runs (${data.runs.length})`),
      a.running || a.watches.length || a.question ? button("Stop", () => act("stop_agent", { agent: a.id })) : "",
      a.enabled ? button("Turn off", () => act("enable_agent", { agent: a.id, enabled: false }))
        : button("Turn on", () => act("enable_agent", { agent: a.id, enabled: true }), "primary"),
      menu(a));
    chat.task.replaceChildren(a.check_error ? h("div", { class: "bad" }, `Could not check: ${a.check_error}`) : "", ...(showTask ? [
      h("div", { class: "meta" }, `${a.enabled ? "On" : "Off"} · ${a.when} · uses ${a.apps.join(", ") || "no apps"}`),
      h("pre", { class: "cmd" }, a.flow ? describeSteps(a.flow) : a.task),
      a.watches.length ? h("div", { class: "meta" }, `Watching: ${a.watches.map((w) => `${w.what} ${w.target}`.trim()).join(", ")}`) : "",
      a.notes ? h("div", {}, h("div", { class: "meta" }, "Its notes"), h("pre", { class: "tool-result" }, a.notes)) : "",
    ] : []));
    const items = tab === "runs" ? runItems(data.entries, data.runs) : [
      ...chatItems(a, data.entries, data.runs), questionCard(a), ...approvalCards(a),
      a.running && !a.waiting ? h("div", { class: "thinking", role: "status", "aria-label": "Working" }, h("i"), h("i"), h("i")) : null,
    ].filter(Boolean);
    const empty = h("p", { class: "meta" }, tab === "runs" ? "It has not run yet." : !a.enabled ? "Turn it on to start it."
      : a.flow ? "It starts by itself when something new arrives. Run now, in the menu, looks straight away." : "Send it something, or choose Run now from the menu.");
    const list = chat.list;
    // Follow new messages, unless the reader has scrolled up.
    const follow = chat.drawn !== tab || list.scrollHeight - list.scrollTop - list.clientHeight < 160;
    list.replaceChildren(...(items.length ? items : [empty]));
    if (follow) list.scrollTop = tab === "runs" ? 0 : list.scrollHeight;
    chat.drawn = tab;
    chat.composer.hidden = tab === "runs" || !a.enabled || !!a.flow;   // it follows its steps
    chat.input.placeholder = a.question ? "Type your answer…" : "Message this agent…";
  }

  function openEditor(a) {
    edit = a ? { id: a.id, mode: a.flow ? "steps" : "task", name: a.name, task: a.task, schedule: a.schedule, apps: [...a.apps], allow: [...a.allow],
      model: a.model, report: !!a.report, flow: a.flow ? structuredClone({ when: a.flow.when, steps: a.flow.steps }) : newFlow() }
      : { id: "", mode: "task", name: "", task: "", schedule: "", apps: [], allow: [], model: "", report: true, flow: newFlow() };
    drawEditor();
    host.changed();
    loadChoices();
  }

  async function loadChoices() {
    try {
      const [found, state] = await Promise.all([ctx.call("choices"), ctx.api.get("/api/state")]);
      apps = found;
      models = Object.keys(state.models?.saved || {});
      if (edit) drawEditor();
    } catch (e) { ctx.toast(e.message, true); }
  }

  const input = (key, attrs = {}) => h("input", { ...attrs, "aria-label": attrs.label, value: edit[key], oninput: (e) => { edit[key] = e.target.value; } });
  const row = (label, control) => h("div", { class: "field" }, h("span", { class: "field-label" }, label), control);
  const check = (key, value, label, title, redraw) => h("label", { class: "agent-check", title },
    h("input", { type: "checkbox", checked: edit[key].includes(value), onchange: (e) => {
      edit[key] = e.target.checked ? [...edit[key], value] : edit[key].filter((x) => x !== value);
      if (redraw) drawEditor();
    } }), label);

  function taskFields() {
    const chosen = apps.filter((x) => edit.apps.includes(x.id));
    return [
      row("Task", h("textarea", { rows: 7, "aria-label": "Task", placeholder: EXAMPLE, oninput: (e) => { edit.task = e.target.value; } }, edit.task)),
      row("Starts (optional)", input("schedule", { label: "Starts", placeholder: "every weekday at 10am" })),
      row("Name (optional)", input("name", { label: "Name" })),
      h("label", { class: "agent-check" }, h("input", { type: "checkbox", checked: edit.report, onchange: (e) => { edit.report = e.target.checked; } }),
        "Notify me with the result when it runs"),
      row("Apps it may use (none ticked: the ones the task mentions)",
        h("div", { class: "agent-checks" }, ...apps.map((x) => check("apps", x.id, x.name, "", true)))),
      chosen.length ? h("details", { open: edit.allow.length > 0 },
        h("summary", {}, "Allow without asking"),
        h("p", { class: "meta" }, "Everything else that sends, deletes or changes something shows an approval card. Ticked tools run without one, even after the agent has read messages written by others."),
        h("div", { class: "agent-checks" }, ...chosen.flatMap((x) => x.tools.map((t) => check("allow", t.name, t.name, t.description))))) : null,
      models.length > 1 ? row("Model", uiSelect({
        ariaLabel: "Model", value: edit.model, options: [{ value: "", label: "Default model" }, ...models.map((m) => ({ value: m, label: m }))],
        onchange: ({ value }) => { edit.model = value; },
      })) : null,
    ];
  }

  function drawEditor() {
    const mode = (id, label) => button(label, () => { edit.mode = id; drawEditor(); }, `agent-tab${edit.mode === id ? " sel" : ""}`);
    view.replaceChildren(h("form", { class: "app-pad auto-form agent-form", onsubmit: (e) => { e.preventDefault(); save(); } },
      edit.id ? null : h("div", { class: "row" }, mode("task", "Describe a task"), mode("steps", "Build steps")),
      ...(edit.mode === "steps" ? [flowEditor(base, fields, edit, drawEditor), row("Name (optional)", input("name", { label: "Name" }))] : taskFields()),
      h("div", { class: "row" }, h("button", { type: "submit", class: "primary" }, "Save"), button("Cancel", () => { edit = null; view.replaceChildren(); chat = null; if (current()) drawDetail(); host.changed(); }))));
  }

  async function save() {
    const { id, mode, flow, ...rest } = edit;
    const definition = mode === "steps" ? { name: rest.name, allow: rest.allow, flow } : rest;
    try {
      const r = await ctx.call("save_agent", { definition, id });
      selected = r.id;
      edit = null;
      ctx.toast(r.enabled ? "Saved." : "Saved. Turn it on when you are ready.");
      view.replaceChildren();
      chat = null;
      await load();
    } catch (e) { ctx.toast(e.message, true); }
  }

  async function load() {
    try {
      [items, approvals] = await Promise.all([ctx.call("details"), ctx.api.get("/api/state").then((s) => s.approvals)]);
    } catch (e) { ctx.toast(e.message, true); }
    if (selected && !current()) selected = null;
    host.changed();
    if (!edit) drawDetail();   // never redraw over what is being typed
  }

  return {
    type: "agent",
    load,
    rows: () => items.map((a) => ({ id: a.id, name: a.name, sub: a.when, icon: "bot", badge: status(a), wait: !!(a.question || a.waiting) })),
    select(id) {
      if (id !== selected) { tab = "chat"; showTask = false; }
      selected = id;
      edit = null;
      showing += 1;
      chat = null;
      if (id) drawDetail();
    },
    create: () => { selected = null; openEditor(null); },
    selected: () => (current() ? selected : null),
    editing: () => !!edit,
    name: () => current()?.name,
    async history() {
      const all = await Promise.all(items.map(async (a) => {
        const { entries, runs } = await ctx.call("agent_activity", { agent: a.id });
        return runs.map((r) => ({ id: a.id, name: a.name, at: r.started, status: r.status,
          note: entries.find((e) => e.run === r.id && ["said", "told", "error", "question"].includes(e.kind))?.text }));
      }));
      return all.flat();
    },
  };
}
