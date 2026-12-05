// Scripts: a shell command on a schedule. Creating or changing one asks for approval on the server side.

import { controls, scoped } from "./common.js";

const PRESETS = [
  ["Every 30 min", "every 30 minutes"],
  ["Every hour", "every hour"],
  ["Daily 9am", "daily at 9am"],
  ["Weekdays 8am", "every weekday at 8am"],
  ["Tomorrow 9am", "tomorrow 9am"],
];

export function scripts(base, host) {
  const ctx = scoped(base, "scheduler");
  const { h } = ctx;
  const { view } = host;
  let jobs = [];
  let selected = null;
  let edit = null;
  let showing = 0;

  const current = () => jobs.find((x) => x.id === selected);
  const button = (label, onclick, cls = "") => h("button", { type: "button", class: cls, onclick }, label);

  async function act(tool, args, done) {
    try { await ctx.call(tool, args); if (done) ctx.toast(done); await load(); } catch (e) { ctx.toast(e.message, true); }
  }

  function runCard(r, open) {
    const failed = r.status === "failed";
    const summary = [
      h("span", { class: `sched-dot${failed ? " failed" : r.status === "done" ? " ok" : ""}` }),
      h("span", { class: "grow" }, new Date(r.started * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })),
      h("span", { class: failed ? "bad" : "meta" },
        r.status + (r.exit_code != null ? ` (exit ${r.exit_code})` : "") + (r.missed ? " · missed run" : "")),
    ];
    if (!r.output) return h("div", { class: "sched-run" }, h("div", { class: "sched-run-sum" }, ...summary));
    return h("details", { class: "sched-run", ...(open ? { open: "" } : {}) },
      h("summary", { class: "sched-run-sum" }, ...summary),
      h("div", { class: "sched-run-body" }, h("pre", { class: "sched-output script" }, r.output)));
  }

  async function draw() {
    if (edit) return drawEditor();
    const mine = ++showing;
    const j = current();
    if (!j) return;
    let runs = [];
    try { runs = (await ctx.call("job_runs", { job: j.id })).runs; } catch (e) { ctx.toast(e.message, true); }
    if (mine !== showing || edit || j.id !== selected) return;
    view.replaceChildren(h("div", { class: "app-pad sched-detail" },
      button("← Automations", () => host.close(), "pane-back-btn"),
      h("h3", { class: "sched-title" }, j.name),
      h("div", { class: "meta" }, `Script · ${j.paused ? "Off" : "On"} · ${j.when}${!j.paused && j.next ? ` · next ${j.next}` : ""}`),
      controls(ctx, {
        on: !j.paused, name: j.name,
        toggle: () => act("pause_job", { job: j.id, resume: j.paused }),
        run: () => act("run_job_now", { job: j.id }, "Started."),
        edit: () => openEditor(j),
        remove: () => { selected = null; act("delete_job", { job: j.id }, "Deleted."); },
      }),
      h("div", { class: "sched-does script" }, j.does),
      h("h4", { class: "sched-label" }, "Runs"),
      runs.length ? h("div", { class: "sched-runs" }, ...runs.map((r, i) => runCard(r, i === 0))) : h("p", { class: "meta" }, "It has not run yet.")));
  }

  function openEditor(j) {
    edit = { id: j?.id || "", name: j?.name || "", does: j?.does || "", when: j?.when || "" };
    drawEditor();
    host.changed();
  }

  function drawEditor() {
    const field = (label, control) => h("label", { class: "field" }, h("span", { class: "field-label" }, label), control);
    const bind = (tag, key, attrs) => {
      const el = h(tag, { ...attrs, oninput: (e) => { edit[key] = e.target.value; } });
      el.value = edit[key];
      return el;
    };
    const when = bind("input", "when", { placeholder: "e.g. every weekday at 8am, daily at 2am, every 30 minutes" });
    view.replaceChildren(h("form", { class: "app-pad auto-form sched-form", onsubmit: (e) => { e.preventDefault(); save(); } },
      h("h3", { class: "sched-title" }, edit.id ? "Edit script" : "New script"),
      field("Name", bind("input", "name", { placeholder: "Optional name (defaults from the command)" })),
      field("Command", bind("textarea", "does", { rows: 3, placeholder: "Shell command or script, e.g. ~/bin/backup.sh" })),
      field("When", when),
      h("div", { class: "sched-presets" }, ...PRESETS.map(([label, value]) =>
        button(label, () => { edit.when = when.value = value; }, "sched-preset-btn"))),
      h("div", { class: "row" }, h("button", { type: "submit", class: "primary" }, "Save"), button("Cancel", () => { edit = null; if (current()) draw(); host.changed(); }))));
  }

  async function save() {
    const does = edit.does.trim();
    const when = edit.when.trim();
    if (!does || !when) return ctx.toast("Fill in both command and schedule.");
    try {
      const r = edit.id ? await ctx.call("update_job", { job: edit.id, name: edit.name.trim(), does, when })
        : await ctx.call("schedule_script", { command: does, when, name: edit.name.trim() });
      selected = r.id;
      edit = null;
      ctx.toast("Saved.");
      await load();
    } catch (e) { ctx.toast(e.message, true); }
  }

  async function load() {
    try { jobs = await ctx.call("list_jobs"); } catch (e) { ctx.toast(e.message, true); jobs = []; }
    if (selected && !current()) selected = null;
    host.changed();
    if (!edit) draw();
  }

  return {
    type: "script",
    load,
    rows: () => jobs.map((j) => ({ id: j.id, name: j.name, sub: j.when, icon: "terminal", badge: j.paused ? "Off" : "On" })),
    select(id) { selected = id; edit = null; showing += 1; if (id) draw(); },
    create: () => { selected = null; openEditor(null); },
    selected: () => (current() ? selected : null),
    editing: () => !!edit,
    name: () => current()?.name,
    async history() {
      const all = await Promise.all(jobs.map(async (j) => (await ctx.call("job_runs", { job: j.id })).runs
        .map((r) => ({ id: j.id, name: j.name, at: r.started, status: r.status, note: r.output }))));
      return all.flat();
    },
  };
}
