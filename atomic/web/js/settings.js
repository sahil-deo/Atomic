// The settings panel: models, folders, approvals, memory, projects, MCP servers, accounts and app settings.

import { api } from "./api.js";
import * as commands from "./commands.js";
import { h, clear, icon, uiSelect } from "./dom.js";
import { LEADER, KEYS, LEADER_KEYS } from "./keymap-defaults.js";
import { keyName, currentLeader, effectiveKeys, effectiveLeaderKeys } from "./keys.js";
import { state, on, emit } from "./store.js";
import { applyPrefs } from "./theme.js";

const ACCENTS = [
  ["blue", "#3b6fe0"], ["teal", "#11867f"], ["green", "#2f8a3e"],
  ["amber", "#b7791f"], ["orange", "#d0602a"], ["red", "#c93c3c"],
  ["pink", "#c2417f"], ["purple", "#7a4fd0"], ["graphite", "#5b6270"],
];

const SECTIONS = [
  ["general", "General"], ["models", "Models"], ["projects", "Projects"], ["mcp", "MCP servers"], ["accounts", "Accounts"],
  ["approvals", "Approvals"], ["memory", "Memory"], ["keys", "Shortcuts"], ["apps", "Apps"],
];

export function render(el, ctx) {
  const nav = h("nav", { class: "set-nav" });
  const body = h("div", { class: "set-body" });
  el.append(h("div", { class: "settings" }, nav, body));
  let current = ctx.state.section || "general";
  let settings = null;

  const toast = (t) => emit("toast", { text: t });
  const field = (label, input, help) => h("label", { class: "field" }, h("span", { class: "field-label" }, label), input, help ? h("span", { class: "help" }, help) : null);
  const save = async (patch) => {
    try { settings = await api.put("/api/settings", patch); toast("Saved."); } catch (e) { toast(e.message); }
  };

  async function draw() {
    if (!DRAW[current]) current = "general";
    ctx.state.section = current;
    clear(nav).append(...SECTIONS.map(([id, name]) => h("button", { class: id === current ? "active" : "", onclick: () => { current = id; draw(); } }, name)));
    settings = await api.get("/api/settings");
    if (settings.prefs) state.prefs = settings.prefs;
    clear(body);
    try {
      await DRAW[current]();
    } catch (e) {
      body.append(h("p", { class: "error" }, e.message));
    }
  }

  function accountTogglesBlock(appId, label, emails) {
    if (!emails.length) return null;
    const saved = state.prefs?.app_accounts?.[appId];
    const enabled = new Set(Array.isArray(saved) ? saved.filter((e) => emails.includes(e)) : emails);
    if (!enabled.size) enabled.add(emails[0]);
    const box = h("div", { class: "set-app-accounts" }, h("span", { class: "field-label" }, label));
    const cbs = new Map();
    for (const email of emails) {
      const cb = h("input", {
        type: "checkbox",
        checked: enabled.has(email),
        "data-app-account": `${appId}:${email}`,
        onchange: async () => {
          const picked = emails.filter((e) => cbs.get(e)?.checked);
          if (!picked.length) {
            cb.checked = true;
            toast("Keep at least one account active.");
            return;
          }
          try {
            const p = await api.put("/api/prefs", { app_accounts: { [appId]: picked } });
            state.prefs = p;
            emit("prefs-changed");
            toast("Saved.");
          } catch (ex) {
            cb.checked = !cb.checked;
            toast(ex.message);
          }
        },
      });
      cbs.set(email, cb);
      box.append(h("label", { class: "check" }, cb, email));
    }
    return box;
  }

  const DRAW = {
    async general() {
      const t = (state.prefs && state.prefs.theme) || {};
      let curAccent = t.accent || "blue";
      const saveTheme = async (patch) => {
        try {
          const updated = await api.put("/api/prefs", { theme: patch });
          state.prefs = updated;
          applyPrefs(updated);
          emit("prefs-changed");
        } catch (e) { toast(e.message); }
      };
      const modeSel = uiSelect({
        options: ["auto", "light", "dark"],
        value: t.mode || "auto",
        ariaLabel: "Theme mode",
        onchange: ({ value }) => saveTheme({ mode: value }),
      });
      const glassSel = uiSelect({
        options: [
          { value: "subtle", label: "Subtle" },
          { value: "normal", label: "Normal" },
          { value: "frosted", label: "Frosted" },
        ],
        value: t.glass || "normal",
        ariaLabel: "Glass translucency",
        onchange: ({ value }) => saveTheme({ glass: value }),
      });
      const surfaceSel = uiSelect({
        options: [
          { value: "glass", label: "Neutral" },
          { value: "tinted", label: "Accent-tinted" },
        ],
        value: t.surface === "tinted" ? "tinted" : "glass",
        ariaLabel: "Surface tint",
        onchange: ({ value }) => saveTheme({ surface: value }),
      });
      const backdropSel = uiSelect({
        options: [
          { value: "flat", label: "Flat" },
          { value: "vignette", label: "Subtle vignette" },
          { value: "dots", label: "Dot grid" },
        ],
        value: t.backdrop || "vignette",
        ariaLabel: "Backdrop texture",
        onchange: ({ value }) => saveTheme({ backdrop: value }),
      });
      const gapSel = uiSelect({
        options: [
          { value: "flush", label: "Flush (0px)" },
          { value: "tight", label: "Tight (6px)" },
          { value: "airy", label: "Airy (10px)" },
        ],
        value: t.panel_gap || "tight",
        ariaLabel: "Panel gap",
        onchange: ({ value }) => saveTheme({ panel_gap: value }),
      });
      const sideSel = uiSelect({
        options: [
          { value: "compact", label: "Compact" },
          { value: "normal", label: "Normal" },
          { value: "wide", label: "Wide" },
        ],
        value: t.sidebar_width || "normal",
        ariaLabel: "Sidebar width",
        onchange: ({ value }) => saveTheme({ sidebar_width: value }),
      });
      const chromeSel = uiSelect({
        options: [
          { value: "full", label: "Show" },
          { value: "minimal", label: "Minimal" },
        ],
        value: t.chrome || "full",
        ariaLabel: "Panel headers",
        onchange: ({ value }) => saveTheme({ chrome: value }),
      });
      const fontSel = uiSelect({
        options: ["system", "serif", "mono", "rounded"],
        value: t.font || "system",
        ariaLabel: "Font",
        onchange: ({ value }) => saveTheme({ font: value }),
      });
      const densSel = uiSelect({
        options: ["compact", "normal", "comfortable"],
        value: t.density || "normal",
        ariaLabel: "Density",
        onchange: ({ value }) => saveTheme({ density: value }),
      });
      const fontSize = h("input", {
        type: "number",
        min: 11,
        max: 22,
        value: t.font_size || 14,
        onchange: () => saveTheme({ font_size: Math.max(11, Math.min(22, Number(fontSize.value) || 14)) }),
      });
      const radiusInp = h("input", {
        type: "number",
        min: 0,
        max: 16,
        value: t.radius ?? 8,
        onchange: () => saveTheme({ radius: Math.max(0, Math.min(16, Number(radiusInp.value) ?? 8)) }),
      });
      const hiddenSet = new Set((state.prefs && state.prefs.hidden) || []);
      const barChecks = h("div", { class: "checks" },
        ...[["sidebar", "Sidebar"], ["topbar", "Top bar"], ["statusbar", "Status bar"]].map(([part, lbl]) =>
          h("label", { class: "check" },
            h("input", {
              type: "checkbox",
              checked: !hiddenSet.has(part),
              onchange: async (e) => {
                if (e.target.checked) hiddenSet.delete(part);
                else hiddenSet.add(part);
                try {
                  const updated = await api.put("/api/prefs", { hidden: [...hiddenSet] });
                  state.prefs = updated;
                  applyPrefs(updated);
                  emit("prefs-changed");
                } catch (err) { toast(err.message); }
              },
            }),
            lbl)));
      const swatches = h("div", { class: "theme-swatches" });
      const accentHex = (v) => (/^#[0-9a-f]{6}$/i.test(v || "") ? v : (Object.fromEntries(ACCENTS)[v] || "#3b6fe0"));
      const drawSwatches = () => {
        const isCustom = /^#[0-9a-f]{6}$/i.test(curAccent);
        const picker = h("input", {
          type: "color",
          class: `theme-color-picker${isCustom ? " active" : ""}`,
          value: accentHex(curAccent),
          title: "Custom accent color",
          "aria-label": "Custom accent color",
          oninput: (e) => {
            document.documentElement.style.setProperty("--accent", e.target.value);
          },
          onchange: (e) => {
            curAccent = e.target.value.toLowerCase();
            drawSwatches();
            saveTheme({ accent: curAccent });
          },
        });
        swatches.replaceChildren(
          ...ACCENTS.map(([name, hex]) =>
            h("button", {
              type: "button",
              class: `theme-swatch${curAccent === name ? " active" : ""}`,
              title: name,
              "aria-label": `Accent ${name}`,
              style: { "--sw": hex },
              onclick: () => { curAccent = name; drawSwatches(); saveTheme({ accent: name }); },
            })),
          picker,
        );
      };
      drawSwatches();

      const folders = h("textarea", { rows: 4 }, (settings.folders || ["~/Documents"]).join("\n"));
      const host = h("input", { value: settings.server.host });
      const port = h("input", { type: "number", value: settings.server.port });
      body.append(
        h("h3", {}, "Appearance"),
        h("div", { class: "grid2" },
          field("Mode", modeSel),
          field("Glass effect", glassSel),
          field("Surface tint", surfaceSel),
          field("Backdrop", backdropSel),
          field("Panel gap", gapSel),
          field("Panel headers", chromeSel),
          field("Sidebar width", sideSel),
          field("Font", fontSel),
          field("Density", densSel),
          field("Font size (px)", fontSize),
          field("Corner radius (px)", radiusInp)),
        field("Accent color", swatches),
        field("Interface bars", barChecks),
        h("h3", {}, "Shared folders"),
        field("Folders Files, the terminal and the agent can reach outside projects (one per line)", folders),
        h("button", { onclick: () => save({ folders: folders.value.split("\n").map((s) => s.trim()).filter(Boolean) }) }, "Save folders"),
        h("h3", {}, "Server"),
        field("Address to listen on", host), field("Port", port, "Takes effect after a restart."),
        h("button", { onclick: () => save({ server: { ...settings.server, host: host.value.trim(), port: Number(port.value) } }) }, "Save server"),
        h("h3", {}, "Secrets"), h("p", { class: "help" }, settings.secrets.note));
    },

    async models() {
      const health = await api.get("/api/models/health").catch(() => ({}));
      const saved = settings.models.saved;
      const profiles = settings.profiles || {};
      const OVERRIDE_KEYS = [
        ["context", "Context tokens", "1"],
        ["max_tools", "Max tools", "1"],
        ["reply_tokens", "Reply tokens", "1"],
        ["desc_chars", "Description chars", "1"],
        ["temperature", "Temperature", "0.05"],
        ["top_p", "Top P", "0.05"],
        ["top_k", "Top K", "1"],
        ["repeat_penalty", "Repeat penalty", "0.05"],
      ];
      let editingId = null;
      const name = h("input", { placeholder: "a short name, like gpt-4o" });
      const provider = uiSelect({ options: ["ollama", "openai", "anthropic", "gemini"], value: "ollama", ariaLabel: "Provider" });
      const model = h("input", { placeholder: "model id, like qwen3:4b-instruct" });
      const endpoint = h("input", { placeholder: "base URL (Ollama or OpenAI-compatible)" });
      const profile = uiSelect({ options: ["small", "medium", "large"], value: "small", ariaLabel: "Profile" });
      const key = h("input", { type: "password", placeholder: "API key (kept in the credential store)" });
      const flags = h("input", { placeholder: "e.g. --thinking=false --keep-alive=10m" });
      const overrideInputs = {};
      const ovGrid = h("div", { class: "grid2" }, ...OVERRIDE_KEYS.map(([k, label, step]) => {
        const inp = h("input", { type: "number", step, "data-override": k });
        overrideInputs[k] = inp;
        return field(label, inp);
      }));
      const ovDetails = h("details", { class: "proj" }, h("summary", {}, "Profile overrides (optional)"),
        h("p", { class: "help" }, "Leave blank to inherit from the selected profile."), ovGrid);
      const formTitle = h("h3", {}, "Add a model");
      const saveBtn = h("button", { class: "primary" }, "Add model");
      const cancelBtn = h("button", { style: { display: "none" }, onclick: () => loadForm(null) }, "Cancel");

      function syncPlaceholders() {
        const base = profiles[profile.value] || {};
        for (const [k] of OVERRIDE_KEYS) overrideInputs[k].placeholder = base[k] != null ? String(base[k]) : "";
      }
      profile.onchange = syncPlaceholders;

      function loadForm(id) {
        editingId = id;
        const m = id ? saved[id] : null;
        formTitle.textContent = id ? `Edit ${id}` : "Add a model";
        saveBtn.textContent = id ? "Save model" : "Add model";
        cancelBtn.style.display = id ? "" : "none";
        name.value = id || "";
        name.disabled = !!id;
        provider.value = m?.provider || "ollama";
        model.value = m?.model || "";
        endpoint.value = m?.endpoint || "";
        profile.value = m?.profile || "small";
        key.value = "";
        key.placeholder = id ? "leave blank to keep existing key" : "API key (kept in the credential store)";
        flags.value = m?.flags || "";
        const ov = m?.overrides || {};
        for (const [k] of OVERRIDE_KEYS) overrideInputs[k].value = ov[k] != null ? String(ov[k]) : "";
        ovDetails.open = Object.keys(ov).length > 0;
        syncPlaceholders();
      }
      syncPlaceholders();

      saveBtn.onclick = async () => {
        const id = editingId || name.value.trim();
        if (!id) return toast("Give the model a name.");
        const cfg = { provider: provider.value, model: model.value.trim(), profile: profile.value };
        if (endpoint.value.trim()) cfg.endpoint = endpoint.value.trim();
        if (flags.value.trim()) cfg.flags = flags.value.trim();
        const ov = {};
        for (const [k, , step] of OVERRIDE_KEYS) {
          const raw = overrideInputs[k].value.trim();
          if (raw !== "") {
            const num = Number(raw);
            if (!Number.isFinite(num)) return toast(`Invalid number for ${k}.`);
            ov[k] = step === "1" ? Math.round(num) : num;
          }
        }
        if (Object.keys(ov).length) cfg.overrides = ov;
        if (key.value) await api.post("/api/secrets", { name: `model:${id}`, value: key.value });
        await save({ models: { ...settings.models, saved: { ...saved, [id]: cfg } } });
        draw();
      };

      const table = h("table", { class: "set-table" }, h("tr", {}, h("th", {}, "Name"), h("th", {}, "Provider"), h("th", {}, "Model"), h("th", {}, "Profile"), h("th", {}, "Status"), h("th", {})),
        ...Object.entries(saved).map(([id, m]) => {
          const hasOv = m.overrides && Object.keys(m.overrides).length > 0;
          return h("tr", {},
            h("td", {}, id, settings.models.default === id ? h("span", { class: "badge" }, "default") : null),
            h("td", {}, m.provider), h("td", {}, m.model || ""),
            h("td", {}, m.profile || "small", hasOv ? h("span", { class: "badge" }, "custom") : null),
            h("td", { class: health[id]?.ok ? "ok" : "bad" }, health[id] ? (health[id].ok ? "ready" : health[id].error) : "…"),
            h("td", {},
              h("button", { onclick: () => loadForm(id) }, "Edit"),
              h("button", { onclick: () => save({ models: { ...settings.models, default: id } }).then(draw) }, "Make default"),
              h("button", { class: "danger", onclick: () => { const s = { ...saved }; delete s[id]; save({ models: { ...settings.models, saved: s } }).then(draw); } }, "Remove")));
        }));
      body.append(h("h3", {}, "Saved models"), table, formTitle,
        h("div", { class: "grid2" }, field("Name", name), field("Provider", provider, "openai means any OpenAI-compatible server: OpenAI, Groq, OpenRouter, LM Studio, llama.cpp, vLLM"), field("Model", model), field("Endpoint", endpoint),
          field("Profile", profile, "small for 4B-class models, large for big cloud models"), field("API key", key),
          field("Flags", flags, "optional Ollama flags, e.g. --thinking=false")),
        ovDetails, h("div", { class: "row" }, saveBtn, cancelBtn));
    },

    async projects() {
      const list = await api.get("/api/projects");
      const apps = state.apps.map((a) => a.id);
      const models = Object.keys(settings.models.saved);
      const layouts = state.layouts.map((l) => l.name);
      const editor = (p) => {
        const name = h("input", { value: p.name || "" });
        const instr = h("textarea", { rows: 3 }, p.instructions || "");
        const folders = h("textarea", { rows: 2 }, (p.folders || []).join("\n"));
        const appBoxes = apps.map((a) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: p.apps == null || p.apps.includes(a), "data-app": a }), a));
        const toolsOff = h("input", { value: (p.tools_off || []).join(", "), placeholder: "tool names, like files_delete_file" });
        const model = uiSelect({ options: [{ value: "", label: "default" }, ...models.map((m) => ({ value: m, label: m }))], value: p.model || "", ariaLabel: "Model" });
        const lay = uiSelect({ options: [{ value: "", label: "none" }, ...layouts.map((m) => ({ value: m, label: m }))], value: p.layout || "", ariaLabel: "Default layout" });
        const localOnly = h("input", { type: "checkbox", checked: !!p.local_only });
        const atomicMd = h("div");
        if (p.id) api.get(`/api/projects/${p.id}`).then((d) => {
          if (!d.atomic_md) return;
          atomicMd.append(h("h4", {}, "ATOMIC.md in the project folder"), h("pre", { class: "md-file" }, d.atomic_md),
            d.atomic_md_accepted ? h("p", { class: "ok" }, "Accepted; used in every request.")
              : h("button", { onclick: async () => { await api.post(`/api/projects/${p.id}`); toast("Accepted ATOMIC.md."); draw(); } }, "Accept ATOMIC.md"));
        });
        return h("div", { class: "proj-edit" },
          field("Name", name), field("Instructions added to every request", instr), field("Folders (one per line; the terminal opens in the first)", folders),
          h("div", { class: "field" }, h("span", { class: "field-label" }, "Apps on"), h("div", { class: "checks" }, ...appBoxes)),
          field("Tools turned off", toolsOff), h("div", { class: "grid2" }, field("Model", model), field("Default layout", lay)),
          h("label", { class: "check" }, localOnly, "Local models only"), atomicMd,
          h("div", { class: "row" },
            h("button", { class: "primary", onclick: async () => {
              const on = appBoxes.map((b) => b.querySelector("input")).filter((i) => i.checked).map((i) => i.dataset.app);
              try {
                await api.post("/api/projects", { id: p.id, name: name.value, instructions: instr.value,
                  folders: folders.value.split("\n").map((s) => s.trim()).filter(Boolean), apps: on.length === apps.length ? null : on,
                  tools_off: toolsOff.value.split(",").map((s) => s.trim()).filter(Boolean), model: model.value || null, layout: lay.value || null,
                  local_only: localOnly.checked });
                toast("Saved the project."); draw();
              } catch (e) { toast(e.message); }
            } }, p.id ? "Save project" : "Create project"),
            p.id ? h("button", { class: "danger", onclick: async () => { await api.del(`/api/projects/${p.id}`); draw(); } }, "Delete") : null));
      };
      body.append(h("h3", {}, "Projects"), h("p", { class: "help" }, "A project narrows what is available: folders, apps, tools, MCP servers and model. The core enforces it on every call."));
      for (const p of list) body.append(h("details", { class: "proj" }, h("summary", {}, p.name), editor(p)));
      body.append(h("details", { class: "proj", open: !list.length }, h("summary", {}, "New project"), editor({})));
    },

    async mcp() {
      const servers = await api.get("/api/mcp").catch(() => null);
      if (!servers) return body.append(h("p", {}, "MCP support is not available."));
      body.append(h("h3", {}, "MCP servers"), h("p", { class: "help" },
        "Tools a server marks read-only run straight away; others ask first. Results count as content from outside. Turn off tools you do not need: small models choose better from fewer."));

      const serverForm = (existing = null, onCancel = null) => {
        const initialCmd = existing?.transport === "stdio"
          ? [existing.command, ...(existing.args || []).map((a) => (/\s/.test(a) ? `"${a}"` : a))].filter(Boolean).join(" ")
          : "";
        const name = h("input", { placeholder: "name, like github or notes", value: existing?.name || "" });
        const desc = h("input", { placeholder: "one line: what it is for", value: existing?.description || "" });
        const kw = h("input", { placeholder: "keywords, comma separated", value: (existing?.keywords || []).join(", ") });
        const transport = uiSelect({
          options: [{ value: "stdio", label: "command (stdio)" }, { value: "http", label: "URL (Streamable HTTP)" }],
          value: existing?.transport || "stdio",
          ariaLabel: "Type",
        });
        const cmd = h("input", { placeholder: "command and arguments, like npx -y @modelcontextprotocol/server-memory", value: initialCmd });
        const url = h("input", { placeholder: "https://example.com/mcp", value: existing?.url || "" });
        const oauth = h("input", { type: "checkbox", checked: !!existing?.oauth });
        const cid = h("input", { placeholder: "optional OAuth client ID (leave empty for dynamic registration)", value: existing?.client_id || "" });
        const csec = h("input", { type: "password", placeholder: existing ? "leave blank to keep existing secret" : "optional OAuth client secret" });
        const env = h("textarea", {
          rows: 2,
          placeholder: existing
            ? "leave blank to keep existing secrets, or enter NAME=value per line to replace"
            : "secret environment or headers, one NAME=value per line (kept in the credential store)",
        });
        const projects = h("input", { placeholder: "only in projects (ids, comma separated); empty for everywhere", value: (existing?.projects || []).join(", ") });

        return h("div", { style: existing ? { marginTop: "10px", paddingTop: "10px", borderTop: "1px solid var(--border)" } : undefined },
          h("div", { class: "grid2" }, field("Name", name), field("Description", desc), field("Keywords", kw), field("Type", transport)),
          field("Command", cmd), field("URL", url), h("label", { class: "check" }, oauth, "Use OAuth2 (for HTTP servers)"),
          h("div", { class: "grid2" }, field("OAuth Client ID (optional)", cid), field("OAuth Client Secret (optional)", csec)),
          field("Secrets", env), field("Projects", projects),
          h("div", { class: "row" },
            h("button", { class: "primary", onclick: async () => {
              const parts = cmd.value.trim().match(/(?:[^\s"]+|"[^"]*")+/g) || [];
              const payload = {
                name: name.value.trim(),
                description: desc.value.trim(),
                keywords: kw.value.split(",").map((s) => s.trim()).filter(Boolean),
                transport: transport.value,
                command: parts[0] || "",
                args: parts.slice(1).map((s) => s.replace(/^"|"$/g, "")),
                url: url.value.trim(),
                oauth: oauth.checked,
                client_id: cid.value.trim(),
                client_secret: csec.value,
                secrets: env.value,
                projects: projects.value.split(",").map((s) => s.trim()).filter(Boolean),
              };
              try {
                if (existing) {
                  await api.put(`/api/mcp/${existing.id}`, payload);
                  toast("Saved the server.");
                } else {
                  await api.post("/api/mcp", payload);
                  toast("Added the server.");
                }
                draw();
              } catch (e) { toast(e.message); }
            } }, existing ? "Save changes" : "Add server"),
            onCancel ? h("button", { onclick: onCancel }, "Cancel") : null));
      };

      for (const s of servers) {
        const tools = h("div", { class: "checks" }, ...(s.tools || []).map((t) => h("label", { class: "check", title: t.description },
          h("input", { type: "checkbox", checked: !t.off, onchange: (e) => api.post(`/api/mcp/${s.id}/tool`, { tool: t.name, on: e.target.checked }).catch((err) => toast(err.message)) }),
          t.name, t.read_only ? h("span", { class: "badge" }, "read-only") : null)));
        const editBox = h("div");
        const detailsEl = h("details", { class: "proj", open: s.state === "auth_needed" },
          h("summary", {}, s.name, h("span", { class: `state ${s.state}` }, s.state === "auth_needed" ? "sign in needed" : s.state), s.error ? h("span", { class: "bad" }, ` ${s.error}`) : null),
          h("p", { class: "help" }, s.description || ""), h("p", { class: "help" }, s.transport === "stdio" ? `Command: ${s.command} ${(s.args || []).join(" ")}` : `URL: ${s.url}${s.oauth ? " (OAuth)" : ""}`),
          tools,
          h("div", { class: "row" },
            s.auth_url ? h("button", { class: "primary", onclick: () => window.open(s.auth_url, "_blank") }, "Sign in")
              : s.transport === "http" ? h("button", { onclick: async () => {
                  try { const r = await api.post(`/api/mcp/${s.id}/oauth_start`, {}); if (r.auth_url) window.open(r.auth_url, "_blank"); draw(); }
                  catch (e) { toast(e.message); }
                } }, s.oauth ? "Reconnect OAuth" : "Use OAuth") : null,
            s.oauth_connected ? h("button", { onclick: () => api.post(`/api/mcp/${s.id}/oauth_signout`, {}).then(draw).catch((e) => toast(e.message)) }, "Sign out OAuth") : null,
            h("button", { onclick: () => {
              if (editBox.childElementCount) { editBox.replaceChildren(); return; }
              detailsEl.open = true;
              editBox.replaceChildren(serverForm(s, () => editBox.replaceChildren()));
            } }, "Edit config"),
            h("button", { onclick: () => api.post(`/api/mcp/${s.id}/restart`).then(draw).catch((e) => toast(e.message)) }, "Restart"),
            h("button", { onclick: () => api.post(`/api/mcp/${s.id}/enable`, { on: s.state === "off" }).then(draw).catch((e) => toast(e.message)) }, s.state === "off" ? "Turn on" : "Turn off"),
            h("button", { class: "danger", onclick: () => api.del(`/api/mcp/${s.id}`).then(draw).catch((e) => toast(e.message)) }, "Remove")),
          editBox);
        body.append(detailsEl);
      }
      body.append(h("h3", {}, "Add a server"), serverForm());
    },

    async accounts() {
      const acc = await api.get("/api/accounts").catch(() => null);
      if (!acc) return body.append(h("p", {}, "Accounts are not available."));
      body.append(h("h3", {}, "Google"), h("p", { class: "help", html: acc.google.help }));
      const cid = h("input", { placeholder: "OAuth client ID", value: acc.google.client_id || "" });
      const secret = h("input", { type: "password", placeholder: acc.google.has_secret ? "client secret saved" : "OAuth client secret" });
      body.append(h("div", { class: "grid2" }, field("Client ID", cid), field("Client secret", secret)),
        h("button", { onclick: async () => { await api.post("/api/accounts/google/client", { client_id: cid.value.trim(), client_secret: secret.value }); toast("Saved."); draw(); } }, "Save client"));
      body.append(h("ul", { class: "acct-list" }, ...acc.google.accounts.map((a) => h("li", {}, a.email, h("span", { class: "help" }, ` ${a.scopes.length} permissions`),
        h("button", { class: "danger", onclick: async () => { await api.del(`/api/accounts/google/${encodeURIComponent(a.email)}`); draw(); } }, "Sign out")))));
      body.append(h("button", { class: "primary", onclick: async () => {
        try { const r = await api.post("/api/accounts/google/start", { entries: [] }); window.open(r.url, "_blank"); } catch (e) { toast(e.message); }
      } }, "Add a Google account"));
      const emails = (acc.google.accounts || []).map((a) => a.email);
      if (emails.length > 1) {
        body.append(
          accountTogglesBlock("gmail", "Combined Gmail inbox", emails),
          accountTogglesBlock("gcal", "Combined Calendar events", emails),
        );
      }
      body.append(h("h3", {}, "GitHub"), h("p", { class: "help" }, "Create a fine-grained personal access token at github.com/settings/tokens with access to the repositories you want."));
      const tok = h("input", { type: "password", placeholder: acc.github.connected ? `signed in as ${acc.github.login}` : "personal access token" });
      body.append(field("Token", tok), h("div", { class: "row" },
        h("button", { onclick: async () => { try { await api.post("/api/accounts/github", { token: tok.value.trim() }); toast("Saved."); draw(); } catch (e) { toast(e.message); } } }, "Save token"),
        acc.github.connected ? h("button", { class: "danger", onclick: async () => { await api.post("/api/accounts/github", { token: "" }); draw(); } }, "Sign out") : null));
      body.append(h("h3", {}, "Other services"), h("p", { class: "help" }, "Services with an API key or OAuth2 are added by a coding agent as a connector entry; their credentials are kept here."));
      for (const s of acc.generic || []) {
        if (s.auth === "oauth2") {
          const gcid = h("input", { placeholder: "OAuth client ID", value: s.client_id || "", disabled: !!s.fixed_client });
          const gsec = h("input", { type: "password", placeholder: s.has_secret ? "client secret saved" : "OAuth client secret" });
          body.append(h("details", { class: "proj", open: true },
            h("summary", {}, s.name, h("span", { class: `state ${s.connected ? "running" : "off"}` }, s.connected ? "connected" : "not connected")),
            s.fixed_client ? null : h("div", { class: "grid2" }, field("Client ID", gcid), field("Client secret", gsec)),
            h("div", { class: "row" },
              s.fixed_client ? null : h("button", { onclick: async () => { await api.post(`/api/accounts/generic/${s.id}`, { client_id: gcid.value.trim(), client_secret: gsec.value }); toast("Saved."); draw(); } }, "Save client"),
              h("button", { class: "primary", onclick: async () => {
                try { const r = await api.post(`/api/accounts/generic/${s.id}/start`, {}); window.open(r.url, "_blank"); } catch (e) { toast(e.message); }
              } }, s.connected ? "Reconnect" : "Connect"),
              s.connected ? h("button", { class: "danger", onclick: async () => { await api.del(`/api/accounts/generic/${s.id}`); draw(); } }, "Sign out") : null)));
        } else {
          const k = h("input", { type: "password", placeholder: s.connected ? "key saved" : "API key" });
          body.append(field(s.name, k), h("div", { class: "row" },
            h("button", { onclick: async () => { await api.post(`/api/accounts/generic/${s.id}`, { key: k.value }); toast("Saved."); draw(); } }, "Save"),
            s.connected ? h("button", { class: "danger", onclick: async () => { await api.del(`/api/accounts/generic/${s.id}`); draw(); } }, "Remove") : null));
        }
      }
    },

    async approvals() {
      const allow = settings.always_allow || [];
      body.append(h("h3", {}, "Always allowed"),
        h("p", { class: "help" }, "These run without a card, unless the request has read content from outside (mail, web pages, MCP results, files). Then every change asks."),
        allow.length ? h("ul", { class: "allow-list" }, ...allow.map((t) => h("li", {}, h("code", {}, t),
          h("button", { onclick: () => save({ always_allow: allow.filter((x) => x !== t) }).then(draw) }, "Remove")))) : h("p", {}, "Nothing yet. Choose Always allow on a card to add a tool."));
    },

    async memory() {
      const facts = await api.get("/api/memory");
      const add = h("input", { placeholder: "a fact to remember" });
      body.append(h("h3", {}, "Remembered facts"),
        h("ul", { class: "mem-list" }, ...facts.map((f) => {
          const inp = h("input", { value: f.text });
          return h("li", {}, inp, h("span", { class: "help" }, `${f.project ? `project ${f.project} · ` : ""}${f.source}`),
            h("button", { onclick: () => api.put(`/api/memory/${f.id}`, { text: inp.value }).then(() => toast("Saved.")) }, "Save"),
            h("button", { class: "danger", onclick: () => api.del(`/api/memory/${f.id}`).then(draw) }, "Delete"));
        })),
        h("div", { class: "row" }, add, h("button", { onclick: () => api.post("/api/memory", { text: add.value, project: state.project }).then(draw) }, "Add")));
    },

    async keys() {
      const prefs = settings.prefs || state.prefs || {};
      if (prefs.leader !== undefined) state.prefs = { ...state.prefs, ...prefs };
      const curDirect = effectiveKeys();
      const curLeaderMap = effectiveLeaderKeys();
      const leaderInp = h("input", { value: currentLeader(), placeholder: LEADER, "data-key-capture": "1" });
      const captureBtn = (inp) => h("button", { type: "button", onclick: (e) => {
        const btn = e.target;
        btn.textContent = "Press key…";
        inp.setAttribute("data-key-capture", "1");
        inp.focus();
        const done = () => {
          btn.textContent = "Record";
          document.removeEventListener("keydown", onKey, true);
          inp.removeEventListener("blur", done);
        };
        const onKey = (ev) => {
          if (["Control", "Meta", "Alt", "Shift"].includes(ev.key)) return;
          ev.preventDefault();
          ev.stopPropagation();
          inp.value = keyName(ev);
          done();
        };
        document.addEventListener("keydown", onKey, true);
        inp.addEventListener("blur", done);
      } }, "Record");

      const cmds = commands.list();
      const directInputs = new Map();
      const leaderInputs = new Map();
      const findFor = (map, cid) => Object.entries(map).filter(([, v]) => v === cid).map(([k]) => k).join(", ");

      const table = h("table", { class: "set-table" },
        h("tr", {}, h("th", {}, "Command"), h("th", {}, "Direct shortcut"), h("th", {}, "Leader sequence")),
        ...cmds.map((c) => {
          const dInp = h("input", { value: findFor(curDirect, c.id), placeholder: "none (e.g. mod+k)", "data-key-capture": "1" });
          const lInp = h("input", { value: findFor(curLeaderMap, c.id), placeholder: "none (e.g. w c)" });
          directInputs.set(c.id, dInp);
          leaderInputs.set(c.id, lInp);
          return h("tr", {},
            h("td", {}, c.title, h("div", { class: "help" }, h("code", {}, c.id))),
            h("td", {}, h("div", { class: "row" }, dInp, captureBtn(dInp), h("button", { type: "button", onclick: () => { dInp.value = ""; } }, "Clear"))),
            h("td", {}, h("div", { class: "row" }, lInp, h("button", { type: "button", onclick: () => { lInp.value = ""; } }, "Clear"))));
        }));

      body.append(
        h("h3", {}, "Leader key"),
        h("p", { class: "help" }, "Press the leader key, then a short key sequence within 2.5 seconds. Use mod for Cmd (macOS) or Ctrl."),
        h("div", { class: "row" }, leaderInp, captureBtn(leaderInp), h("button", { type: "button", onclick: () => { leaderInp.value = LEADER; } }, "Default")),
        h("h3", {}, "Command shortcuts"),
        table,
        h("div", { class: "row" },
          h("button", { class: "primary", onclick: async () => {
            const wantDirect = {};
            const wantLeader = {};
            for (const c of cmds) {
              for (const k of directInputs.get(c.id).value.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean)) wantDirect[k] = c.id;
              for (const k of leaderInputs.get(c.id).value.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean)) wantLeader[k] = c.id;
            }
            const keysPatch = {};
            for (const k of new Set([...Object.keys(KEYS), ...Object.keys(wantDirect)])) {
              if (wantDirect[k] !== KEYS[k]) keysPatch[k] = wantDirect[k] || "";
            }
            const leaderPatch = {};
            for (const k of new Set([...Object.keys(LEADER_KEYS), ...Object.keys(wantLeader)])) {
              if (wantLeader[k] !== LEADER_KEYS[k]) leaderPatch[k] = wantLeader[k] || "";
            }
            const l = leaderInp.value.trim().toLowerCase();
            try {
              const p = await api.put("/api/prefs", { leader: l && l !== LEADER ? l : null, keys: keysPatch, leader_keys: leaderPatch });
              state.prefs = p;
              toast("Saved shortcuts.");
              draw();
            } catch (e) { toast(e.message); }
          } }, "Save shortcuts"),
          h("button", { type: "button", onclick: async () => {
            try {
              const p = await api.put("/api/prefs", { leader: null, keys: {}, leader_keys: {} });
              state.prefs = p;
              toast("Reset to defaults.");
              draw();
            } catch (e) { toast(e.message); }
          } }, "Reset all to defaults")));
    },

    async apps() {
      const acc = await api.get("/api/accounts").catch(() => null);
      const googleEmails = (acc?.google?.accounts || []).map((x) => x.email);
      for (const a of state.apps) {
        const vals = (settings.apps || {})[a.id] || {};
        const inputs = {};
        const fields = a.settings.map((s) => {
          let inp;
          if (s.kind === "bool") inp = h("input", { type: "checkbox", checked: !!(vals[s.key] ?? s.default) });
          else if (s.kind === "choice") inp = uiSelect({ options: s.choices, value: vals[s.key] ?? s.default ?? s.choices[0], ariaLabel: s.label });
          else if (s.kind === "secret") inp = h("input", { type: "password", placeholder: "kept in the credential store" });
          else inp = h("input", { type: s.kind === "number" ? "number" : "text", value: vals[s.key] ?? s.default ?? "" });
          inputs[s.key] = [s, inp];
          return field(s.label, inp, s.help);
        });
        const acctBlock = (a.id === "gmail" || a.id === "gcal")
          ? accountTogglesBlock(a.id, a.id === "gmail" ? "Combined inbox accounts" : "Combined calendar accounts", googleEmails)
          : null;
        const off = new Set(((settings.tools_off || {})[a.id]) || []);
        const toolBoxes = (a.tools || []).map((t) => {
          const cb = h("input", {
            type: "checkbox",
            checked: !off.has(t.name),
            onchange: async () => {
              cb.checked ? off.delete(t.name) : off.add(t.name);
              const next = { ...(settings.tools_off || {}) };
              if (off.size) next[a.id] = [...off];
              else delete next[a.id];
              await save({ tools_off: next });
            },
          });
          return h("label", { class: "check", title: t.description }, cb, t.name);
        });
        const toolsBlock = toolBoxes.length
          ? h("div", { class: "set-app-tools" }, h("span", { class: "field-label" }, "Tools"), h("div", { class: "checks" }, ...toolBoxes))
          : null;
        const localOnly = h("input", { type: "checkbox", checked: (settings.local_only_apps || []).includes(a.id) });
        body.append(h("details", { class: "proj" }, h("summary", {}, a.name, a.private ? h("span", { class: "badge" }, "private data") : null),
          h("p", { class: "help" }, a.description), acctBlock, ...fields, toolsBlock,
          h("label", { class: "check" }, localOnly, "Local models only"),
          h("button", { onclick: async () => {
            const out = {};
            for (const [k, [s, inp]] of Object.entries(inputs)) {
              if (s.kind === "secret") { if (inp.value) await api.post("/api/secrets", { name: `app:${a.id}:${k}`, value: inp.value }); continue; }
              out[k] = s.kind === "bool" ? inp.checked : s.kind === "number" ? Number(inp.value) : inp.value;
            }
            const lo = new Set(settings.local_only_apps || []);
            localOnly.checked ? lo.add(a.id) : lo.delete(a.id);
            await save({ apps: { ...(settings.apps || {}), [a.id]: out }, local_only_apps: [...lo] });
          } }, "Save")));
      }
    },
  };

  draw();
  ctx.on("server:mcp", () => { if (current === "mcp") draw(); });
  ctx.on("server:accounts", () => { if (current === "accounts" || current === "apps") draw(); });
}

export function current(ctx) {
  return `the ${ctx.state.section || "general"} settings`;
}

let activeModal = null;

export function open(opts = {}) {
  if (activeModal) {
    if (opts.section) activeModal.setSection(opts.section);
    return;
  }
  const closers = [];
  const localState = { section: opts.section || "general" };
  const modalBody = h("div", { class: "settings-modal-body" });
  const closeBtn = h("button", {
    type: "button",
    class: "icon-btn",
    title: "Close settings (Esc)",
    "aria-label": "Close settings",
    onclick: () => close(),
  }, icon("x", 15));
  const modal = h("div", { class: "settings-modal", role: "dialog", "aria-modal": "true", "aria-label": "Settings" },
    h("div", { class: "settings-modal-head" },
      h("strong", {}, "Settings"),
      closeBtn),
    modalBody);
  const overlay = h("div", {
    class: "bar-overlay settings-overlay",
    onpointerdown: (e) => { if (e.target === overlay) close(); },
  }, modal);

  function close() {
    if (!activeModal) return;
    activeModal = null;
    document.removeEventListener("keydown", onKey, true);
    for (const off of closers) { try { off(); } catch { /* ignore */ } }
    overlay.classList.add("closing");
    setTimeout(() => overlay.remove(), 170);
  }

  function onKey(e) {
    if (e.key !== "Escape") return;
    if (document.querySelector(".ui-menu")) return;
    const overlays = document.querySelectorAll(".bar-overlay");
    if (overlays[overlays.length - 1] !== overlay) return;
    e.preventDefault();
    e.stopPropagation();
    close();
  }

  document.addEventListener("keydown", onKey, true);
  document.body.append(overlay);

  const ctx = {
    state: localState,
    params: opts,
    on: (name, fn) => { const off = on(name, fn); closers.push(off); return off; },
    onClose: (fn) => closers.push(fn),
    setParams: () => {},
  };
  render(modalBody, ctx);
  activeModal = {
    close,
    setSection: (sec) => {
      localState.section = sec;
      const btn = modalBody.querySelector(`.set-nav button`);
      if (btn) {
        modalBody.replaceChildren();
        render(modalBody, ctx);
      }
    },
  };
}
