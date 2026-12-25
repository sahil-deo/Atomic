// Telemetry panel: live latencies, tracing, tool & MCP access counts, and system stats.

export function render(el, ctx) {
  const { h, icon } = ctx;
  let data = null;
  let autoRefresh = ctx.state.autoRefresh ?? true;
  let traceFilter = ctx.state.traceFilter || "all";
  let timer = null;
  let model = ctx.state.model || "";

  const statusText = h("span", { class: "meta", style: { fontSize: "12px" } }, "Loading…");
  const autoBtn = h("button", {
    type: "button",
    class: autoRefresh ? "primary" : "",
    title: "Toggle 5s auto-refresh",
    onclick: () => {
      autoRefresh = !autoRefresh;
      ctx.state.autoRefresh = autoRefresh;
      syncAuto();
    },
  }, "Auto 5s");

  const modelSelect = ctx.uiSelect({
    options: [{ value: "", label: "All models" }],
    value: "",
    ariaLabel: "Model",
    title: "Show one model's telemetry",
    onchange: ({ value }) => pickModel(value),
  });

  const body = h("div", { class: "telem-body" });
  el.append(
    h("div", { class: "telem" },
      h("div", { class: "app-toolbar" },
        modelSelect,   // first, so a narrow panel tucks the status away and not the picker
        h("span", { class: "status-dot on" }),
        statusText,
        h("span", { class: "grow" }),
        autoBtn),
      body),
  );

  function fmtUptime(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    const d = Math.floor(s / 86400);
    const hr = Math.floor((s % 86400) / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    if (d) return `${d}d ${hr}h ${m}m`;
    if (hr) return `${hr}h ${m}m`;
    if (m) return `${m}m ${r}s`;
    return `${r}s`;
  }

  function fmtMs(ms) {
    const v = Number(ms || 0);
    if (v >= 1000) return `${(v / 1000).toFixed(2)}s`;
    return `${Math.round(v)}ms`;
  }

  const fmtSpan = (tr) => (tr.kind === "voice" ? fmtUptime(tr.duration_ms / 1000) : fmtMs(tr.duration_ms));

  function fmtTime(ts) {
    if (!ts) return "";
    return new Date(ts * 1000).toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }

  function kpi(label, value, sub, pct = null) {
    return h("div", { class: "telem-card" },
      h("div", { class: "telem-kpi-label" }, label),
      h("div", { class: "telem-kpi-val" }, value),
      h("div", { class: "telem-kpi-sub", title: sub }, sub),
      pct !== null
        ? h("div", { class: "telem-bar-track" }, h("div", { class: "telem-bar-fill", style: { width: `${Math.min(100, Math.max(0, pct))}%` } }))
        : null);
  }

  const isNum = (hd, idx) => idx > 0 && !["Kind", "Span", "Run", "Status"].includes(hd);   // as in the cells below them
  function statsTable(headers, rows, emptyText) {
    if (!rows.length) return h("div", { class: "meta", style: { fontSize: "12px", padding: "6px 0" } }, emptyText);
    return h("div", { class: "telem-table-wrap" },
      h("table", { class: "telem-table" },
        h("thead", {}, h("tr", {}, ...headers.map((hd, idx) => h("th", { class: isNum(hd, idx) ? "num" : "" }, hd)))),
        h("tbody", {}, ...rows)));
  }

  function draw() {
    if (!data) {
      body.replaceChildren(ctx.skeleton("div", 6));
      return;
    }
    const sys = data.system || {};
    const disk = sys.disk || {};
    const storage = data.storage || {};
    const act = data.activity || {};
    const jobs = act.jobs || {};
    const byRole = act.by_role || {};
    const daily = act.daily_7d || [];
    const appData = storage.app_data || {};
    const lat = data.latency || {};
    const mLat = lat.model || {};
    const tLat = lat.tool || {};
    const mcpLat = lat.mcp || {};
    const voice = data.voice || {};
    const byTool = data.by_tool || [];
    const byMcp = data.by_mcp || {};
    const mcpServers = byMcp.servers || [];
    const mcpTools = byMcp.tools || [];
    const byModel = data.by_model || [];
    const traces = data.traces || [];

    // Keep the chosen model listed even after its calls age out of the recent events.
    const names = [...new Set([...(data.models || []), ...(model ? [model] : [])])];
    modelSelect.setOptions([{ value: "", label: "All models" }, ...names.map((n) => ({ value: n, label: n }))], model);

    statusText.textContent = `${sys.os || "System"} · Python ${sys.python || "?"} · Uptime ${fmtUptime(sys.uptime_seconds)}`;

    // 1. 7-Day Message Activity
    const maxDay = Math.max(1, ...daily.map((d) => d.count || 0));
    const chart = h("div", { class: "telem-card" },
      h("div", { class: "telem-card-head" },
        h("span", { class: "telem-card-title" }, model ? "Model Calls (Last 7 Days)" : "Messages (Last 7 Days)"),
        h("span", { class: "meta", style: { fontSize: "12px" } }, `${daily.reduce((a, b) => a + (b.count || 0), 0)} total`)),
      h("div", { class: "telem-chart" },
        ...daily.map((d) => {
          const pct = d.count ? Math.max(8, Math.round((d.count / maxDay) * 100)) : 4;
          return h("div", { class: "telem-col", title: `${d.date}: ${d.count} ${model ? "calls" : "messages"}` },
            h("span", { class: "telem-col-num" }, d.count ? String(d.count) : ""),
            h("div", { class: `telem-col-bar${d.count ? "" : " zero"}`, style: { height: `${pct}%` } }),
            h("span", { class: "telem-col-lbl" }, d.label));
        })));

    // 2. Count & Latency by Tool
    const toolCard = h("div", { class: "telem-card" },
      h("div", { class: "telem-card-head" },
        h("span", { class: "telem-card-title" }, "Count & Latency by Tool"),
        h("span", { class: "meta", style: { fontSize: "12px" } }, `${tLat.count || 0} calls`)),
      statsTable(
        ["Tool", "Calls", "Err", "Avg", "P95", "Max"],
        byTool.map((t) =>
          h("tr", {},
            h("td", { class: "telem-mono" }, t.name),
            h("td", { class: "num" }, String(t.count)),
            h("td", { class: "num", style: t.errors ? { color: "var(--bad)" } : undefined }, String(t.errors)),
            h("td", { class: "num" }, fmtMs(t.avg_ms)),
            h("td", { class: "num" }, fmtMs(t.p95_ms)),
            h("td", { class: "num" }, fmtMs(t.max_ms)))),
        "No tool calls recorded yet."));

    // 3. Count & Latency by MCP Access
    const mcpCard = h("div", { class: "telem-card" },
      h("div", { class: "telem-card-head" },
        h("span", { class: "telem-card-title" }, "MCP Access & Latency"),
        h("span", { class: "meta", style: { fontSize: "12px" } }, `${mcpLat.count || 0} calls · ${mcpServers.length} servers`)),
      statsTable(
        ["MCP Server / Tool", "Calls", "Err", "Avg", "Max"],
        (mcpTools.length ? mcpTools : mcpServers).map((m) =>
          h("tr", {},
            h("td", { class: "telem-mono" }, m.name ? `${m.target} / ${m.name}` : m.target),
            h("td", { class: "num" }, String(m.count)),
            h("td", { class: "num", style: m.errors ? { color: "var(--bad)" } : undefined }, String(m.errors)),
            h("td", { class: "num" }, fmtMs(m.avg_ms)),
            h("td", { class: "num" }, fmtMs(m.max_ms)))),
        "No MCP tool calls recorded yet."));

    // 4. Model Latency Breakdown & App Storage
    const modelCard = h("div", { class: "telem-card" },
      h("div", { class: "telem-card-head" },
        h("span", { class: "telem-card-title" }, "Model Calls & Latency"),
        h("span", { class: "meta", style: { fontSize: "12px" } }, `${mLat.count || 0} calls`)),
      statsTable(
        ["Model", "Calls", "Err", "Avg", "P95"],
        byModel.map((m) =>
          h("tr", {},
            h("td", { class: "telem-mono" },
              h("button", { type: "button", class: "telem-model", title: `Show only ${m.name}`, onclick: () => pickModel(m.name) }, m.name)),
            h("td", { class: "num" }, String(m.count)),
            h("td", { class: "num", style: m.errors ? { color: "var(--bad)" } : undefined }, String(m.errors)),
            h("td", { class: "num" }, fmtMs(m.avg_ms)),
            h("td", { class: "num" }, fmtMs(m.p95_ms)))),
        "No model calls recorded yet."));

    const appEntries = Object.entries(appData);
    const maxApp = Math.max(1, ...appEntries.map(([, n]) => n));
    const appCard = h("div", { class: "telem-card" },
      h("div", { class: "telem-card-head" },
        h("span", { class: "telem-card-title" }, "App Storage & Runtime"),
        h("span", { class: "meta", style: { fontSize: "12px" } }, `${(data.apps || []).length} apps`)),
      appEntries.length
        ? h("div", { class: "telem-rows" },
            ...appEntries.map(([app, n]) =>
              h("div", { class: "telem-row" },
                h("div", { class: "telem-row-top" }, h("span", {}, app), h("span", { class: "meta" }, String(n))),
                h("div", { class: "telem-bar-track" }, h("div", { class: "telem-bar-fill", style: { width: `${Math.round((n / maxApp) * 100)}%` } })))))
        : h("div", { class: "meta", style: { fontSize: "12px", padding: "4px 0" } }, "No app items stored yet."),
      h("div", { style: { marginTop: "6px" } },
        h("div", { class: "telem-kv" }, h("span", {}, "CPU / Load"), h("span", {}, `${sys.cpu_count || 1} cores · ${(sys.load_avg || []).join(" / ") || "n/a"}`)),
        h("div", { class: "telem-kv" }, h("span", {}, "Messages"), h("span", {}, `user ${byRole.user || 0} · asst ${byRole.assistant || 0} · tool ${byRole.tool || 0}`)),
        h("div", { class: "telem-kv" }, h("span", {}, "Voice"), h("span", {}, `${voice.sessions || 0} sessions · ${fmtUptime(voice.total_seconds)} talking`)),
        h("div", { class: "telem-kv" }, h("span", {}, "Jobs / Timers"), h("span", {}, `${jobs.total || 0} runs (${jobs.ok || 0} ok, ${jobs.error || 0} err) · ${storage.timers || 0} timers`))));

    // 5. Recent Traces / Span Log
    const filters = [
      ["all", "All"],
      ["model", "Model"],
      ["voice", "Voice"],
      ["tool", "Tool"],
      ["mcp", "MCP"],
      ["err", "Errors"],
    ];
    const filteredTraces = traces.filter((tr) => {
      if (traceFilter === "all") return true;
      if (traceFilter === "err") return !tr.ok;
      return tr.kind === traceFilter;
    });
    const traceCard = h("div", { class: "telem-card" },
      h("div", { class: "telem-card-head" },
        h("span", { class: "telem-card-title" }, "Recent Traces"),
        h("div", { class: "telem-filters" },
          ...filters.map(([k, lbl]) =>
            h("button", {
              type: "button",
              class: traceFilter === k ? "active" : "",
              onclick: () => {
                traceFilter = k;
                ctx.state.traceFilter = k;
                draw();
              },
            }, lbl)))),
      statsTable(
        ["Time", "Kind", "Span", "Run", "Status", "Took"],
        filteredTraces.map((tr) =>
          h("tr", {},
            h("td", { class: "telem-mono meta" }, fmtTime(tr.ts)),
            h("td", {}, h("span", { class: `telem-pill ${tr.kind}` }, tr.kind)),
            h("td", {},
              h("div", { class: "telem-mono" }, tr.target && tr.kind === "mcp" ? `${tr.target} / ${tr.name}` : tr.name),
              tr.detail ? h("div", { class: `telem-trace-detail${tr.ok ? " ok" : ""}`, title: tr.detail }, tr.detail) : null),
            h("td", { class: "telem-mono meta" }, tr.run_id ? tr.run_id.slice(0, 6) : "—"),
            h("td", {}, h("span", { class: `telem-pill${tr.ok ? "" : " err"}` }, tr.ok ? "OK" : "ERR")),
            h("td", { class: "num telem-mono" }, fmtSpan(tr)))),
        "No matching traces yet."));

    const toolKpi = kpi("Tool Latency", fmtMs(tLat.avg_ms), `p95 ${fmtMs(tLat.p95_ms)} · ${tLat.count || 0} calls (${tLat.errors || 0} err)`);
    const mcpKpi = kpi("MCP Latency", fmtMs(mcpLat.avg_ms), `p95 ${fmtMs(mcpLat.p95_ms)} · ${mcpLat.count || 0} calls (${mcpLat.errors || 0} err)`);

    if (model) {
      body.replaceChildren(
        h("div", { class: "telem-kpis" },
          kpi("Model Calls", String(mLat.count || 0), `${mLat.errors || 0} errors`),
          kpi("Model Latency", fmtMs(mLat.avg_ms), `p95 ${fmtMs(mLat.p95_ms)} · max ${fmtMs(mLat.max_ms)}`),
          kpi("Tokens / sec", String(mLat.avg_tps || 0), `max ${mLat.max_tps || 0}`),
          kpi("Output Tokens", (mLat.total_tokens || 0).toLocaleString(), "In recent calls"),
          toolKpi,
          mcpKpi),
        chart,
        h("div", { class: "telem-grid2" }, toolCard, mcpCard),
        traceCard,
      );
      return;
    }

    body.replaceChildren(
      h("div", { class: "telem-kpis" },
        kpi("Process Memory", `${sys.memory_mb || 0} MB`, `In use now · ${sys.arch || ""}`),
        kpi("Model Latency", fmtMs(mLat.avg_ms), `p95 ${fmtMs(mLat.p95_ms)} · ${mLat.count || 0} calls`),
        toolKpi,
        mcpKpi,
        kpi("DB & Activity", `${storage.db_size_kb || 0} KB`, `${act.conversations || 0} convs · ${act.messages || 0} msgs`)),
      chart,
      h("div", { class: "telem-grid2" }, toolCard, mcpCard),
      h("div", { class: "telem-grid2" }, modelCard, appCard),
      traceCard,
    );
  }

  function pickModel(name) {
    model = name;
    ctx.state.model = name;
    modelSelect.value = name;
    load();
  }

  async function load() {
    const asked = model;
    try {
      const next = await ctx.call("get_stats", { model: asked });
      if (asked !== model) return;   // a slower reply for the previous choice
      data = next;
      draw();
    } catch (e) {
      ctx.toast(e.message, true);
    }
  }

  function syncAuto() {
    autoBtn.className = autoRefresh ? "primary" : "";
    if (timer) { clearInterval(timer); timer = null; }
    if (autoRefresh) timer = setInterval(load, 5000);
  }

  ctx.on("server:app_data", load);
  ctx.on("server:conversations", load);
  ctx.on("server:timers", load);
  ctx.onClose(() => { if (timer) clearInterval(timer); });
  ctx.expose({
    refresh: () => load(),
    current: () => (data ? `telemetry (${data.latency?.tool?.count || 0} tool calls, ${data.latency?.mcp?.count || 0} MCP calls, ${data.system?.memory_mb || 0} MB RSS)` : ""),
    context: () => (data ? { label: "Stats", detail: `memory_mb=${data.system?.memory_mb}, tool_calls=${data.latency?.tool?.count}, mcp_calls=${data.latency?.mcp?.count}` } : null),
  });

  syncAuto();
  load();
}
