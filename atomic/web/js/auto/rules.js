// Rules: when something new arrives, optionally ask the model, then do one thing.

import { cardContent } from "/static/js/cards.js";
import { controls, pickers, scoped } from "./common.js";

const WHEN = [["github_issue", "A new GitHub issue"], ["github_pr", "A new pull request"], ["email", "A new email"], ["slack_message", "A new Slack message"], ["telegram_message", "A new Telegram message"]];
const THEN = [["notify", "Notify me"], ["slack", "Post to Slack"], ["telegram", "Send on Telegram"], ["note", "Add to a note"]];

export function rules(base, host) {
  const ctx = scoped(base, "automations");
  const { h } = ctx;
  const { view } = host;
  let items = [];
  let approvals = [];
  let selected = null;
  let edit = null;     // the form's values, or null
  let showing = 0;     // drops the answer to an older request

  const { input, row, dropdown, pick, accountRow } = pickers(base, () => { if (edit) drawEditor(); });

  const current = () => items.find((a) => a.id === selected);
  const button = (label, onclick, cls = "") => h("button", { type: "button", class: cls, onclick }, label);

  async function act(tool, args, done) {
    try { await ctx.call(tool, args); if (done) ctx.toast(done); await load(); } catch (e) { ctx.toast(e.message, true); }
  }

  function approvalCards(a) {
    return approvals.filter((c) => c.conversation === `automation:${a.id}`).map((c) => {
      const answer = (approved) => ctx.api.post(`/api/approvals/${c.id}`, { approved }).then(load).catch((e) => ctx.toast(e.message, true));
      return h("div", { class: "card waiting" }, ...cardContent(c),
        h("div", { class: "card-actions" }, button("Approve", () => answer(true), "primary"), button("Deny", () => answer(false))));
    });
  }

  async function runNow(a) {
    try {
      const n = (await ctx.call("run_automation", { automation: a.id })).new_items;
      ctx.toast(n === undefined ? "Started." : n ? `${n} new: running.` : "Nothing new.");
      await load();
    } catch (e) { ctx.toast(e.message, true); }
  }

  async function draw() {
    if (edit) return drawEditor();
    const mine = ++showing;
    const a = current();
    if (!a) return;
    let runs = [];
    try { runs = await ctx.call("automation_runs", { automation: a.id }); } catch (e) { ctx.toast(e.message, true); }
    if (mine !== showing || edit || a.id !== selected) return;
    view.replaceChildren(h("div", { class: "app-pad" },
      button("←", () => host.close(), "pane-back-btn"),
      h("h3", { class: "sched-title" }, a.name),
      h("div", { class: "meta" }, `Rule · ${a.enabled ? "On" : "Off"} · ${a.summary}`),
      controls(ctx, {
        on: a.enabled, name: a.name,
        toggle: () => act("enable_automation", { automation: a.id, enabled: !a.enabled }),
        run: () => runNow(a),
        edit: () => openEditor(a),
        remove: () => { selected = null; act("delete_automation", { automation: a.id }, "Deleted."); },
        extra: [button("Test", () => act("test_automation", { automation: a.id }, "Testing on the latest one. Nothing is sent."))],
      }),
      a.check_error ? h("div", { class: "bad" }, `Could not check: ${a.check_error}`) : null,
      a.only_if ? h("div", {}, `Only if: ${a.only_if}`) : null,
      a.ask ? h("pre", { class: "cmd" }, a.ask) : null,
      ...approvalCards(a),
      h("h4", {}, "Runs"),
      runs.length ? h("ul", { class: "app-list" }, ...runs.map((r) => h("li", { class: "auto-run", style: { display: "block" } },
        h("div", {}, new Date(r.started * 1000).toLocaleString(), " ",
          h("span", { class: r.status === "failed" || r.status === "denied" ? "bad" : "meta" }, r.status + (r.test ? " · test" : ""))),
        r.error ? h("div", { class: "bad" }, r.error) : null,
        r.why ? h("div", { class: "meta" }, r.why) : null,
        r.output || r.item ? h("pre", { class: "tool-result" }, r.output || r.item) : null))) : h("p", { class: "meta" }, "It has not run yet.")));
  }

  function openEditor(a) {
    edit = a ? { id: a.id, when: { ...a.when }, ask: a.ask, only_if: a.only_if || "", then: { ...a.then } }
      : { id: "", when: { type: "github_issue" }, ask: "", only_if: "", then: { type: "notify" } };
    drawEditor();
    host.changed();
  }

  function drawEditor() {
    const { when, then } = edit;
    view.replaceChildren(h("form", { class: "app-pad auto-form", onsubmit: (e) => { e.preventDefault(); save(); } },
      h("h3", { class: "sched-title" }, edit.id ? "Edit rule" : "New rule"),
      row("When", dropdown("When", WHEN, when.type, (v) => { edit.when = { type: v }; drawEditor(); })),
      when.type.startsWith("github") ? pick("Repository", "repo", when, "repo", "Default repository") : null,
      when.type === "email" ? accountRow(when) : null,
      when.type === "email" ? row("From (optional)", input(when, "from", { placeholder: "anyone" })) : null,
      when.type === "slack_message" ? pick("Channel", "channel", when, "channel", "Choose a channel") : null,
      when.type === "telegram_message" ? pick("Chat", "tgchat", when, "channel", "Choose a chat") : null,
      row("Ask the model (optional)", h("textarea", { rows: 3, placeholder: "Summarize it and rate its importance", oninput: (e) => { edit.ask = e.target.value; } }, edit.ask)),
      row("Only if (optional)", h("textarea", { rows: 2, class: "auto-if", placeholder: "it is assigned to me, or it looks urgent", oninput: (e) => { edit.only_if = e.target.value; } }, edit.only_if)),
      row("Then", dropdown("Then", THEN, then.type, (v) => { edit.then = { type: v }; drawEditor(); })),
      then.type === "slack" ? pick("Post to", "channel", then, "channel", "Choose a channel") : null,
      then.type === "telegram" ? pick("Send to", "tgsend", then, "channel", "Choose a chat") : null,
      then.type === "note" ? pick("Note", "page", then, "page", "Choose a note") : null,
      h("div", { class: "row" }, h("button", { type: "submit", class: "primary" }, "Save"), button("Cancel", () => { edit = null; if (current()) draw(); host.changed(); }))));
  }

  async function save() {
    try {
      const r = await ctx.call("save_automation", { definition: { when: edit.when, ask: edit.ask, only_if: edit.only_if, then: edit.then }, id: edit.id });
      selected = r.id;
      edit = null;
      ctx.toast(r.enabled ? "Saved." : "Saved. Turn it on when you are ready.");
      await load();
    } catch (e) { ctx.toast(e.message, true); }
  }

  async function load() {
    try {
      [items, approvals] = await Promise.all([ctx.call("details"), ctx.api.get("/api/state").then((s) => s.approvals)]);
    } catch (e) { ctx.toast(e.message, true); }
    if (selected && !current()) selected = null;
    host.changed();
    if (!edit) draw();   // never redraw over what is being typed
  }

  return {
    type: "rule",
    load,
    rows: () => items.map((a) => ({ id: a.id, name: a.name, sub: a.summary, icon: "layers",
      badge: a.waiting ? "approve" : a.running ? "Running" : a.enabled ? "On" : "Off", wait: a.waiting })),
    select(id) { selected = id; edit = null; showing += 1; if (id) draw(); },
    create: () => { selected = null; openEditor(null); },
    selected: () => (current() ? selected : null),
    editing: () => !!edit,
    name: () => current()?.name,
    async history() {
      const all = await Promise.all(items.map(async (a) => (await ctx.call("automation_runs", { automation: a.id }))
        .map((r) => ({ id: a.id, name: a.name, at: r.started, status: r.status, note: r.error || r.output || r.item }))));
      return all.flat();
    },
  };
}
