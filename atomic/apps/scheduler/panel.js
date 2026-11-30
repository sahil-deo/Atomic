// Scheduler panel: the list of jobs and, for the selected one, its runs with output.

export function render(el, ctx) {
  const { h, icon } = ctx;
  let jobs = [];
  let selected = ctx.params.job || null;

  const list = h("ul", { class: "app-list sched-list" });
  const view = h("div", { class: "sched-view" });
  el.append(h("div", { class: "mail-main", style: { height: "100%" } }, list, view));

  async function load() {
    try { jobs = await ctx.call("list_jobs"); } catch (e) { ctx.toast(e.message); jobs = []; }
    list.replaceChildren(...jobs.map((j) => h("li", { class: j.id === selected ? "sel" : "", onclick: () => show(j.id) },
      icon(j.kind === "task" ? "chat" : "terminal", 14),
      h("div", { style: { flex: "1", minWidth: "0" } }, h("div", {}, j.name), h("div", { class: "meta" }, j.paused ? `${j.when} · paused` : `${j.when}${j.next ? ` · next ${j.next}` : ""}`)))));
    if (!jobs.length) list.append(h("li", { class: "app-empty" }, "No jobs yet. Ask Atomic, for example: every weekday at 8, summarise my unread mail."));
    if (selected) show(selected);
  }

  async function show(id) {
    selected = id;
    ctx.setParams({ job: id });
    list.querySelectorAll("li").forEach((li, i) => li.classList.toggle("sel", jobs[i]?.id === id));
    const j = jobs.find((x) => x.id === id);
    if (!j) { view.replaceChildren(); return; }
    let runs = [];
    try { runs = (await ctx.call("job_runs", { job: id })).runs; } catch (e) { ctx.toast(e.message); }
    const act = (tool, args, msg) => ctx.call(tool, args).then(() => { ctx.toast(msg); load(); }).catch((e) => ctx.toast(e.message));
    view.replaceChildren(h("div", { class: "app-pad" },
      h("h3", {}, j.name), h("div", { class: "meta" }, `${j.kind} · ${j.when}`), h("pre", { class: "cmd" }, j.does),
      h("div", { class: "row" },
        h("button", { onclick: () => act("run_job_now", { job: id }, "Started.") }, "Run now"),
        h("button", { onclick: () => act("pause_job", { job: id, resume: j.paused }, j.paused ? "Resumed." : "Paused.") }, j.paused ? "Resume" : "Pause"),
        h("button", { class: "danger", onclick: () => act("delete_job", { job: id }, "Deleted.") }, "Delete")),
      h("h4", {}, "Runs"),
      runs.length ? h("ul", { class: "app-list" }, ...runs.map((r) => h("li", { style: { display: "block" } },
        h("div", { class: "mail-row" }, h("span", {}, new Date(r.started * 1000).toLocaleString()), h("span", { class: r.status === "failed" ? "bad" : "meta" },
          r.status + (r.exit_code != null ? ` (exit ${r.exit_code})` : "") + (r.missed ? " · missed run" : ""))),
        r.conversation ? h("button", { onclick: () => ctx.command("chat.open", { id: r.conversation }).catch(() => {}) }, "Open conversation") : null,
        r.output ? h("pre", { class: "tool-result" }, r.output) : null))) : h("p", { class: "meta" }, "It has not run yet.")));
  }

  ctx.expose({ current: () => { const j = jobs.find((x) => x.id === selected); return j ? `the job "${j.name}"` : ""; },
    navigate: (p) => p.job && show(p.job) });
  ctx.on("server:jobs", load);
  ctx.on("server:timers", load);
  load();
}
