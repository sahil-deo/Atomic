// The settings panel: models, folders, approvals, memory, projects, MCP servers, accounts and app settings.

import { api } from "./api.js";
import { h, clear } from "./dom.js";
import { state, emit } from "./store.js";

const SECTIONS = [
  ["general", "General"], ["models", "Models"], ["projects", "Projects"], ["mcp", "MCP servers"], ["accounts", "Accounts"],
  ["approvals", "Approvals"], ["memory", "Memory"], ["apps", "Apps"],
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
    ctx.state.section = current;
    clear(nav).append(...SECTIONS.map(([id, name]) => h("button", { class: id === current ? "active" : "", onclick: () => { current = id; draw(); } }, name)));
    settings = await api.get("/api/settings");
    clear(body);
    try {
      await DRAW[current]();
    } catch (e) {
      body.append(h("p", { class: "error" }, e.message));
    }
  }

  const DRAW = {
    async general() {
      const folders = h("textarea", { rows: 4 }, (settings.folders || ["~/Documents"]).join("\n"));
      const host = h("input", { value: settings.server.host });
      const port = h("input", { type: "number", value: settings.server.port });
      const search = h("select", {}, ...["duckduckgo", "wikipedia", "searxng"].map((s) => h("option", { value: s, selected: settings.search.backend === s }, s)));
      const sx = h("input", { value: settings.search.searxng_url || "", placeholder: "https://searx.example.org" });
      body.append(
        h("h3", {}, "Shared folders"),
        field("Folders Files, the terminal and the agent can reach outside projects (one per line)", folders),
        h("button", { onclick: () => save({ folders: folders.value.split("\n").map((s) => s.trim()).filter(Boolean) }) }, "Save folders"),
        h("h3", {}, "Web search"),
        field("Search with", search, "DuckDuckGo and Wikipedia receive your search words. SearXNG is a server you run yourself."),
        field("SearXNG address (with its JSON format turned on)", sx),
        h("button", { onclick: () => save({ search: { backend: search.value, searxng_url: sx.value.trim() } }) }, "Save search"),
        h("h3", {}, "Server"),
        field("Address to listen on", host), field("Port", port, "Takes effect after a restart."),
        h("button", { onclick: () => save({ server: { ...settings.server, host: host.value.trim(), port: Number(port.value) } }) }, "Save server"),
        h("h3", {}, "Secrets"), h("p", { class: "help" }, settings.secrets.note));
    },

    async models() {
      const health = await api.get("/api/models/health").catch(() => ({}));
      const saved = settings.models.saved;
      const table = h("table", { class: "set-table" }, h("tr", {}, h("th", {}, "Name"), h("th", {}, "Provider"), h("th", {}, "Model"), h("th", {}, "Profile"), h("th", {}, "Status"), h("th", {})),
        ...Object.entries(saved).map(([id, m]) => h("tr", {},
          h("td", {}, id, settings.models.default === id ? h("span", { class: "badge" }, "default") : null),
          h("td", {}, m.provider), h("td", {}, m.model || ""), h("td", {}, m.profile || "small"),
          h("td", { class: health[id]?.ok ? "ok" : "bad" }, health[id] ? (health[id].ok ? "ready" : health[id].error) : "…"),
          h("td", {},
            h("button", { onclick: () => save({ models: { ...settings.models, default: id } }).then(draw) }, "Make default"),
            h("button", { class: "danger", onclick: () => { const s = { ...saved }; delete s[id]; save({ models: { ...settings.models, saved: s } }).then(draw); } }, "Remove")))));
      const name = h("input", { placeholder: "a short name, like gpt-4o" });
      const provider = h("select", {}, ...["ollama", "openai", "anthropic", "gemini"].map((p) => h("option", { value: p }, p)));
      const model = h("input", { placeholder: "model id, like qwen3:4b-instruct" });
      const endpoint = h("input", { placeholder: "base URL (Ollama or OpenAI-compatible)" });
      const profile = h("select", {}, ...["small", "medium", "large"].map((p) => h("option", { value: p }, p)));
      const key = h("input", { type: "password", placeholder: "API key (kept in the credential store)" });
      body.append(h("h3", {}, "Saved models"), table, h("h3", {}, "Add a model"),
        h("div", { class: "grid2" }, field("Name", name), field("Provider", provider, "openai means any OpenAI-compatible server: OpenAI, Groq, OpenRouter, LM Studio, llama.cpp, vLLM"), field("Model", model), field("Endpoint", endpoint),
          field("Profile", profile, "small for 4B-class models, large for big cloud models"), field("API key", key)),
        h("button", { class: "primary", onclick: async () => {
          const id = name.value.trim();
          if (!id) return toast("Give the model a name.");
          const cfg = { provider: provider.value, model: model.value.trim(), profile: profile.value };
          if (endpoint.value.trim()) cfg.endpoint = endpoint.value.trim();
          if (key.value) await api.post("/api/secrets", { name: `model:${id}`, value: key.value });
          await save({ models: { ...settings.models, saved: { ...saved, [id]: cfg } } });
          draw();
        } }, "Add model"));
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
        const model = h("select", {}, h("option", { value: "" }, "default"), ...models.map((m) => h("option", { value: m, selected: p.model === m }, m)));
        const lay = h("select", {}, h("option", { value: "" }, "none"), ...layouts.map((m) => h("option", { value: m, selected: p.layout === m }, m)));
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
      for (const s of servers) {
        const tools = h("div", { class: "checks" }, ...(s.tools || []).map((t) => h("label", { class: "check", title: t.description },
          h("input", { type: "checkbox", checked: !t.off, onchange: (e) => api.post(`/api/mcp/${s.id}/tool`, { tool: t.name, on: e.target.checked }).catch((err) => toast(err.message)) }),
          t.name, t.read_only ? h("span", { class: "badge" }, "read-only") : null)));
        body.append(h("details", { class: "proj" }, h("summary", {}, s.name, h("span", { class: `state ${s.state}` }, s.state), s.error ? h("span", { class: "bad" }, ` ${s.error}`) : null),
          h("p", { class: "help" }, s.description || ""), h("p", { class: "help" }, s.transport === "stdio" ? `Command: ${s.command} ${(s.args || []).join(" ")}` : `URL: ${s.url}`),
          tools,
          h("div", { class: "row" },
            h("button", { onclick: () => api.post(`/api/mcp/${s.id}/restart`).then(draw).catch((e) => toast(e.message)) }, "Restart"),
            h("button", { onclick: () => api.post(`/api/mcp/${s.id}/enable`, { on: s.state === "off" }).then(draw).catch((e) => toast(e.message)) }, s.state === "off" ? "Turn on" : "Turn off"),
            h("button", { class: "danger", onclick: () => api.del(`/api/mcp/${s.id}`).then(draw).catch((e) => toast(e.message)) }, "Remove"))));
      }
      const name = h("input", { placeholder: "name, like github or notes" });
      const desc = h("input", { placeholder: "one line: what it is for" });
      const kw = h("input", { placeholder: "keywords, comma separated" });
      const transport = h("select", {}, h("option", { value: "stdio" }, "command (stdio)"), h("option", { value: "http" }, "URL (Streamable HTTP)"));
      const cmd = h("input", { placeholder: "command and arguments, like npx -y @modelcontextprotocol/server-memory" });
      const url = h("input", { placeholder: "https://example.com/mcp" });
      const env = h("textarea", { rows: 2, placeholder: "secret environment or headers, one NAME=value per line (kept in the credential store)" });
      const projects = h("input", { placeholder: "only in projects (ids, comma separated); empty for everywhere" });
      body.append(h("h3", {}, "Add a server"), h("div", { class: "grid2" }, field("Name", name), field("Description", desc), field("Keywords", kw), field("Type", transport)),
        field("Command", cmd), field("URL", url), field("Secrets", env), field("Projects", projects),
        h("button", { class: "primary", onclick: async () => {
          const parts = cmd.value.trim().match(/(?:[^\s"]+|"[^"]*")+/g) || [];
          try {
            await api.post("/api/mcp", { name: name.value.trim(), description: desc.value.trim(), keywords: kw.value.split(",").map((s) => s.trim()).filter(Boolean),
              transport: transport.value, command: parts[0] || "", args: parts.slice(1).map((s) => s.replace(/^"|"$/g, "")), url: url.value.trim(),
              secrets: env.value, projects: projects.value.split(",").map((s) => s.trim()).filter(Boolean) });
            toast("Added the server."); draw();
          } catch (e) { toast(e.message); }
        } }, "Add server"));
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
      body.append(h("h3", {}, "GitHub"), h("p", { class: "help" }, "Create a fine-grained personal access token at github.com/settings/tokens with access to the repositories you want."));
      const tok = h("input", { type: "password", placeholder: acc.github.connected ? `signed in as ${acc.github.login}` : "personal access token" });
      body.append(field("Token", tok), h("div", { class: "row" },
        h("button", { onclick: async () => { try { await api.post("/api/accounts/github", { token: tok.value.trim() }); toast("Saved."); draw(); } catch (e) { toast(e.message); } } }, "Save token"),
        acc.github.connected ? h("button", { class: "danger", onclick: async () => { await api.post("/api/accounts/github", { token: "" }); draw(); } }, "Sign out") : null));
      body.append(h("h3", {}, "Other services"), h("p", { class: "help" }, "Services with an API key or OAuth2 are added by a coding agent as a connector entry; their keys are kept here."));
      for (const s of acc.generic || []) {
        const k = h("input", { type: "password", placeholder: s.connected ? "key saved" : "API key" });
        body.append(field(s.name, k), h("button", { onclick: async () => { await api.post(`/api/accounts/generic/${s.id}`, { key: k.value }); toast("Saved."); draw(); } }, "Save"));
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

    async apps() {
      for (const a of state.apps) {
        const vals = (settings.apps || {})[a.id] || {};
        const inputs = {};
        const fields = a.settings.map((s) => {
          let inp;
          if (s.kind === "bool") inp = h("input", { type: "checkbox", checked: !!(vals[s.key] ?? s.default) });
          else if (s.kind === "choice") inp = h("select", {}, ...s.choices.map((c) => h("option", { value: c, selected: (vals[s.key] ?? s.default) === c }, c)));
          else if (s.kind === "secret") inp = h("input", { type: "password", placeholder: "kept in the credential store" });
          else inp = h("input", { type: s.kind === "number" ? "number" : "text", value: vals[s.key] ?? s.default ?? "" });
          inputs[s.key] = [s, inp];
          return field(s.label, inp, s.help);
        });
        const localOnly = h("input", { type: "checkbox", checked: (settings.local_only_apps || []).includes(a.id) });
        body.append(h("details", { class: "proj" }, h("summary", {}, a.name, a.private ? h("span", { class: "badge" }, "private data") : null),
          h("p", { class: "help" }, a.description), ...fields,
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
  ctx.on("server:accounts", () => { if (current === "accounts") draw(); });
}

export function current(ctx) {
  return `the ${ctx.state.section || "general"} settings`;
}
