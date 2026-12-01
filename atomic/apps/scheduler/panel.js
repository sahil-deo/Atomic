// Scheduler panel: filter, create, edit, run, pause, delete jobs and inspect run output.

const PRESETS = [
  ["Every 30 min", "every 30 minutes"],
  ["Every hour", "every hour"],
  ["Daily 9am", "daily at 9am"],
  ["Weekdays 8am", "every weekday at 8am"],
  ["Tomorrow 9am", "tomorrow 9am"],
];

export function render(el, ctx) {
  const { h, icon } = ctx;
  let jobs = [];
  let selected = ctx.params.job || null;
  let filter = ctx.state.filter || "all";
  let form = null; // null | { mode: "new" | "edit", kind: "task" | "script", job?: object }

  const filterBar = h("div", { class: "cal-seg sched-filter", role: "group", "aria-label": "Job filter" });
  const list = h("ul", { class: "app-list sched-list" });
  const view = h("div", { class: "sched-view" });
  const mainBox = h("div", { class: "mail-main" }, list, view);
  const modalBox = h("div", { class: "cal-modal-wrap" });
  const root = h("div", { class: "sched" },
    h("div", { class: "app-toolbar sched-toolbar" },
      filterBar,
      h("span", { class: "grow" }),
      h("button", { type: "button", class: "sched-refresh-btn", onclick: () => load() }, "Refresh"),
      h("button", { type: "button", class: "sched-new-task", onclick: () => openNew("task") }, "+ New task"),
      h("button", { type: "button", class: "primary sched-new-script", onclick: () => openNew("script") }, "+ New script")),
    mainBox,
    modalBox);
  el.append(root);

  const visibleJobs = () => (filter === "all" ? jobs : jobs.filter((j) => j.kind === filter));

  function openNew(kind = "task") {
    form = { mode: "new", kind };
    drawModal();
  }

  function openEdit(j) {
    form = { mode: "edit", kind: j.kind, job: j };
    drawModal();
  }

  async function act(tool, args, msg, { clearSel = false } = {}) {
    try {
      await ctx.call(tool, args);
      if (clearSel) {
        selected = null;
        ctx.setParams({ job: "" });
      }
      ctx.toast(msg);
      await load();
    } catch (e) { ctx.toast(e.message); }
  }

  function drawFilters() {
    const counts = {
      all: jobs.length,
      task: jobs.filter((j) => j.kind === "task").length,
      script: jobs.filter((j) => j.kind === "script").length,
    };
    filterBar.replaceChildren(...[["all", "All"], ["task", "Tasks"], ["script", "Scripts"]].map(([k, lbl]) =>
      h("button", {
        type: "button",
        "data-filter": k,
        class: `cal-seg-btn${filter === k ? " active" : ""}`,
        onclick: () => { filter = k; ctx.state.filter = k; drawList(); },
      }, `${lbl}${counts[k] ? ` (${counts[k]})` : ""}`)));
  }

  function drawEmptyView() {
    mainBox.classList.remove("has-detail");
    view.replaceChildren(h("div", { class: "mail-empty-pane" },
      h("div", { class: "mail-empty-title" }, jobs.length ? "Select a job" : "No scheduled jobs yet"),
      h("div", {}, jobs.length
        ? "Choose a job from the list to run, pause, edit, or inspect output."
        : "Schedule an agent task or shell script to run automatically."),
      h("div", { class: "row", style: { justifyContent: "center", marginTop: "10px" } },
        h("button", { type: "button", class: "primary", onclick: () => openNew("task") }, "+ New task"),
        h("button", { type: "button", onclick: () => openNew("script") }, "+ New script"))));
  }

  function drawList() {
    drawFilters();
    const shown = visibleJobs();
    list.replaceChildren(...shown.map((j) => h("li", {
      class: `sched-item${j.id === selected ? " sel" : ""}`,
      onclick: () => show(j.id),
    },
    icon(j.kind === "task" ? "chat" : "terminal", 14),
    h("div", { class: "sched-item-main" },
      h("div", { class: "sched-item-name" }, j.name),
      h("div", { class: "meta" }, j.paused ? `${j.when} · paused` : `${j.when}${j.next ? ` · next ${j.next}` : ""}`)),
    h("div", { class: "sched-row-actions" },
      h("button", {
        type: "button", class: "sched-mini-btn", title: "Run now",
        onclick: (e) => { e.stopPropagation(); act("run_job_now", { job: j.id }, "Started."); },
      }, "Run"),
      h("button", {
        type: "button", class: "sched-mini-btn", title: j.paused ? "Resume" : "Pause",
        onclick: (e) => { e.stopPropagation(); act("pause_job", { job: j.id, resume: j.paused }, j.paused ? "Resumed." : "Paused."); },
      }, j.paused ? "Resume" : "Pause"),
      h("button", {
        type: "button", class: "icon-btn", title: "Delete",
        onclick: (e) => { e.stopPropagation(); act("delete_job", { job: j.id }, "Deleted.", { clearSel: selected === j.id }); },
      }, icon("x", 13))))));

    if (!shown.length) {
      list.append(h("li", { class: "app-empty", style: { flexDirection: "column", gap: "8px", display: "flex", alignItems: "flex-start" } },
        h("span", {}, jobs.length ? `No ${filter} jobs.` : "No jobs yet."),
        jobs.length
          ? h("button", { type: "button", onclick: () => { filter = "all"; ctx.state.filter = "all"; drawList(); } }, "Show all")
          : h("button", { type: "button", class: "primary", onclick: () => openNew("task") }, "+ New task")));
    }
  }

  async function load() {
    try { jobs = await ctx.call("list_jobs"); } catch (e) { ctx.toast(e.message); jobs = []; }
    if (selected && !jobs.some((j) => j.id === selected)) selected = null;
    drawList();
    if (selected) await show(selected);
    else drawEmptyView();
  }

  async function show(id) {
    selected = id;
    ctx.setParams({ job: id });
    const shown = visibleJobs();
    list.querySelectorAll("li.sched-item").forEach((li, i) => li.classList.toggle("sel", shown[i]?.id === id));
    const j = jobs.find((x) => x.id === id);
    if (!j) { drawEmptyView(); return; }
    mainBox.classList.add("has-detail");
    let runs = [];
    try { runs = (await ctx.call("job_runs", { job: id })).runs; } catch (e) { ctx.toast(e.message); }
    view.replaceChildren(h("div", { class: "app-pad" },
      h("div", { class: "sched-head" },
        h("button", { type: "button", class: "pane-back-btn", onclick: () => { selected = null; ctx.setParams({ job: "" }); drawList(); drawEmptyView(); } }, "← Jobs"),
        h("div", { style: { minWidth: "0", flex: "1" } },
          h("h3", { class: "sched-title" }, j.name),
          h("div", { class: "sched-meta" },
            h("span", { class: "badge" }, j.kind === "task" ? "Task" : "Script"),
            j.paused ? h("span", { class: "badge" }, "Paused") : null,
            h("span", { class: "meta" }, j.when + (!j.paused && j.next ? ` · next ${j.next}` : "")))),
        h("div", { class: "row", style: { margin: "0" } },
          h("button", { type: "button", class: "primary", onclick: () => act("run_job_now", { job: id }, "Started.") }, "Run now"),
          h("button", { type: "button", onclick: () => act("pause_job", { job: id, resume: j.paused }, j.paused ? "Resumed." : "Paused.") }, j.paused ? "Resume" : "Pause"),
          h("button", { type: "button", onclick: () => openEdit(j) }, "Edit"),
          h("button", { type: "button", class: "danger", onclick: () => act("delete_job", { job: id }, "Deleted.", { clearSel: true }) }, "Delete"))),
      h("pre", { class: "cmd" }, j.does),
      h("div", { class: "sched-runs-head" },
        h("h4", {}, "Runs"),
        h("button", { type: "button", class: "sched-mini-btn", onclick: () => show(id) }, "Refresh runs")),
      runs.length ? h("ul", { class: "app-list" }, ...runs.map((r) => h("li", { style: { display: "block" } },
        h("div", { class: "mail-row" }, h("span", {}, new Date(r.started * 1000).toLocaleString()), h("span", { class: r.status === "failed" ? "bad" : "meta" },
          r.status + (r.exit_code != null ? ` (exit ${r.exit_code})` : "") + (r.missed ? " · missed run" : ""))),
        r.conversation ? h("button", { type: "button", onclick: () => ctx.command("chat.open", { id: r.conversation }).catch(() => {}) }, "Open conversation") : null,
        r.output ? h("pre", { class: "tool-result" }, r.output) : null))) : h("p", { class: "meta" }, "It has not run yet.")));
  }

  function drawModal() {
    if (!form) { modalBox.replaceChildren(); return; }
    const isEdit = form.mode === "edit";
    const seed = form.job || {};
    let kind = form.kind || "task";
    let saving = false;

    const close = () => { form = null; modalBox.replaceChildren(); };
    const nameI = h("input", { value: seed.name || "", placeholder: "Optional name (defaults from prompt or command)" });
    const doesLabel = h("span", { class: "field-label" }, kind === "task" ? "Prompt" : "Command");
    const doesI = h("textarea", {
      rows: 3, required: true,
      placeholder: kind === "task" ? "What should Atomic do on schedule? e.g. Summarize my unread emails" : "Shell command or script, e.g. ~/bin/backup.sh",
    }, seed.does || "");
    const whenI = h("input", {
      value: seed.when || "", required: true,
      placeholder: "e.g. every weekday at 8am, daily at 2am, every 30 minutes",
    });
    const submitBtn = h("button", { type: "submit", class: "primary" }, isEdit ? "Save changes" : (kind === "task" ? "Schedule task" : "Schedule script"));
    const kindBtns = isEdit ? null : h("div", { class: "cal-seg" },
      ...[["task", "Task"], ["script", "Script"]].map(([k, lbl]) => h("button", {
        type: "button", class: `cal-seg-btn${kind === k ? " active" : ""}`,
        onclick: () => {
          kind = k;
          doesLabel.textContent = k === "task" ? "Prompt" : "Command";
          doesI.placeholder = k === "task"
            ? "What should Atomic do on schedule? e.g. Summarize my unread emails"
            : "Shell command or script, e.g. ~/bin/backup.sh";
          submitBtn.textContent = k === "task" ? "Schedule task" : "Schedule script";
          kindBtns.querySelectorAll(".cal-seg-btn").forEach((b, i) => b.classList.toggle("active", (i === 0 ? "task" : "script") === k));
        },
      }, lbl)));

    const field = (lbl, inp) => h("label", { class: "field" }, typeof lbl === "string" ? h("span", { class: "field-label" }, lbl) : lbl, inp);
    const modal = h("div", { class: "cal-detail sched-modal", role: "dialog", "aria-modal": "true" },
      h("div", { class: "cal-detail-head" },
        h("strong", { class: "cal-detail-title" }, isEdit ? "Edit scheduled job" : "New scheduled job"),
        kindBtns,
        h("button", { type: "button", class: "icon-btn", title: "Close", onclick: close }, "×")),
      h("form", { class: "cal-form sched-form", onsubmit: async (e) => {
        e.preventDefault();
        if (saving) return;
        const does = doesI.value.trim();
        const when = whenI.value.trim();
        if (!does || !when) return ctx.toast("Fill in both action and schedule.");
        saving = true;
        submitBtn.disabled = true;
        try {
          let res;
          if (isEdit) {
            res = await ctx.call("update_job", { job: seed.id, name: nameI.value.trim(), does, when });
            ctx.toast("Saved job.");
          } else if (kind === "task") {
            res = await ctx.call("schedule_task", { prompt: does, when, name: nameI.value.trim() });
            ctx.toast(`Scheduled "${res.name}".`);
          } else {
            res = await ctx.call("schedule_script", { command: does, when, name: nameI.value.trim() });
            ctx.toast(`Scheduled "${res.name}".`);
          }
          if (res?.id) selected = res.id;
          close();
          await load();
        } catch (err) {
          ctx.toast(err.message);
        } finally {
          saving = false;
          submitBtn.disabled = false;
        }
      } },
      field("Name", nameI),
      field(doesLabel, doesI),
      field("When", whenI),
      h("div", { class: "sched-presets" },
        ...PRESETS.map(([lbl, val]) => h("button", {
          type: "button", class: "sched-preset-btn",
          onclick: () => { whenI.value = val; },
        }, lbl))),
      h("div", { class: "cal-detail-actions" },
        submitBtn,
        h("button", { type: "button", onclick: close }, "Cancel"))));

    modalBox.replaceChildren(h("div", {
      class: "cal-backdrop",
      onclick: (e) => { if (e.target === e.currentTarget) close(); },
    }, modal));
    doesI.focus();
  }

  ctx.expose({
    current: () => { const j = jobs.find((x) => x.id === selected); return j ? `the job "${j.name}"` : ""; },
    context: () => { const j = jobs.find((x) => x.id === selected); return j ? { label: j.name, detail: `job_id=${j.id}, kind=${j.kind}, enabled=${j.enabled}` } : null; },
    navigate: (p) => p.job && show(p.job),
  });
  ctx.on("server:jobs", load);
  ctx.on("server:timers", load);
  load();
}
