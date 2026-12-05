// The settings panel: models, folders, skills, memory, approvals, projects, MCP servers, accounts and app settings.

import { api } from "./api.js";
import * as commands from "./commands.js";
import { h, clear, icon, uiSelect } from "./dom.js";
import { SOUNDS, play } from "./sounds.js";
import { googleSetup } from "./google-setup.js";
import { LEADER, KEYS, LEADER_KEYS } from "./keymap-defaults.js";
import { keyName, currentLeader, effectiveKeys, effectiveLeaderKeys } from "./keys.js";
import { modelForm } from "./model-form.js";
import { state, on, emit, load, save as store } from "./store.js";
import { applyPrefs } from "./theme.js";

const ACCENTS = [
  ["atomic", "#5a5cf0"], ["blue", "#3b6fe0"], ["teal", "#11867f"], ["green", "#2f8a3e"],
  ["amber", "#b7791f"], ["orange", "#d0602a"], ["red", "#c93c3c"],
  ["pink", "#c2417f"], ["purple", "#7a4fd0"], ["graphite", "#5b6270"],
];

const SECTIONS = [
  ["general", "General"], ["models", "Models"], ["personalize", "Personalize"], ["projects", "Projects"], ["mcp", "MCP servers"], ["accounts", "Accounts"],
  ["notifications", "Notifications"],
  ["keys", "Shortcuts"], ["apps", "Apps"],
];

// Deleted facts stay on the server until their Undo toast is gone.
const forgetting = new Map();
function forget(id, redraw) {
  forgetting.set(id, setTimeout(async () => {
    try { await api.del(`/api/memory/${id}`); } catch (e) { emit("toast", { text: e.message, error: true }); }
    forgetting.delete(id);
  }, 8300));
  emit("toast", { text: "Deleted a fact.", action: { label: "Undo", run: () => { clearTimeout(forgetting.get(id)); forgetting.delete(id); redraw(); } } });
}
window.addEventListener("pagehide", () => {
  for (const [id, timer] of forgetting) { clearTimeout(timer); fetch(`/api/memory/${id}`, { method: "DELETE", keepalive: true }); }
  forgetting.clear();
});

export function render(el, ctx) {
  const nav = h("nav", { class: "set-nav" });
  const body = h("div", { class: "set-body" });
  el.append(h("div", { class: "settings" }, nav, body));
  let current = ctx.state.section || "general";
  let settings = null;

  const toast = (t, error) => emit("toast", { text: t, error });
  const field = (label, input, help) => h("label", { class: "field" }, h("span", { class: "field-label" }, label), input, help ? h("span", { class: "help" }, help) : null);
  // A <label> would forward clicks to its first button, so groups of buttons use a div.
  const group = (label, content) => h("div", { class: "field" }, h("span", { class: "field-label" }, label), content);
  const save = async (patch) => {
    try { settings = await api.put("/api/settings", patch); toast("Saved."); } catch (e) { toast(e.message, true); }
  };

  // One redraw at a time: two together (a click and a live update) would both append to the page.
  let drawing = Promise.resolve();
  const show = () => (drawing = drawing.then(drawNow, drawNow));

  // A page with typed, unsaved text is set aside as it is when the owner moves away, and put back on return.
  const kept = new Map();
  let dirty = false;
  body.addEventListener("input", () => { dirty = true; });
  const view = () => `${current}/${ctx.state[`tab_${current}`] || ""}`;
  const go = (change) => {
    if (dirty) kept.set(view(), [...body.childNodes]);
    dirty = false;
    change();
    show();
  };
  // A redraw after a save or an update starts the page afresh.
  const draw = () => { kept.delete(view()); return show(); };
  const drawNav = () => clear(nav).append(...SECTIONS.map(([id, name]) => h("button", { class: id === current ? "active" : "", onclick: () => go(() => { current = id; }) }, name)));

  async function drawNow() {
    if (!DRAW[current]) current = "general";
    ctx.state.section = current;
    drawNav();
    const back = kept.get(view());
    if (back) {
      body.replaceChildren(...back);
      dirty = true;
      return;
    }
    dirty = false;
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
            toast(ex.message, true);
          }
        },
      });
      cbs.set(email, cb);
      box.append(h("label", { class: "check" }, cb, email));
    }
    return box;
  }

  /** Telegram signs in in steps: app keys and phone, the code, then the two-step password if there is one. */
  function telegramAccount(tg) {
    body.append(h("h3", {}, "Telegram"));
    const signOut = (label) => h("button", { type: "button", class: "danger", onclick: async () => { try { await api.del("/api/accounts/telegram"); draw(); } catch (e) { toast(e.message, true); } } }, label);
    // A form, so Enter submits; the button is off while Telegram answers so a code is not sent twice.
    const step = (label, fields, path, values, extra) => {
      const button = h("button", { class: "primary" }, label);
      body.append(h("form", {
        class: "tg-login",
        onsubmit: async (e) => {
          e.preventDefault();
          button.disabled = true;
          try {
            const r = await api.post(path, values());
            if (r.step === "done") toast("Telegram connected.");
            draw();
          } catch (ex) { toast(ex.message, true); button.disabled = false; }
        },
      }, ...fields, h("div", { class: "row" }, button, extra)));
    };
    if (tg.connected) {
      body.append(h("p", {}, `Signed in as ${tg.login || "your account"}.`),
        h("p", { class: "help" }, "Atomic can read your chats. Every message it sends asks you first. Signing out also ends this session in Telegram."),
        h("div", { class: "row" }, signOut("Sign out")));
    } else if (tg.pending === "code") {
      const code = h("input", { inputmode: "numeric", autocomplete: "one-time-code", "aria-label": "Login code" });
      body.append(h("p", { class: "help" }, "Step 2: Telegram sent a login code to your Telegram app (or by SMS). Enter it here."));
      step("Verify", [field("Login code", code)], "/api/accounts/telegram/verify", () => ({ code: code.value }), signOut("Start again"));
    } else if (tg.pending === "password") {
      const password = h("input", { type: "password", autocomplete: "current-password" });
      body.append(h("p", { class: "help" }, "Step 3: your account has two-step verification. The password is sent to Telegram and not stored."));
      step("Sign in", [field("Two-step verification password", password)], "/api/accounts/telegram/verify", () => ({ password: password.value }), signOut("Start again"));
    } else {
      body.append(h("p", { class: "help" }, "Sign in as yourself. At my.telegram.org open “API development tools”, create an app (any name), and copy its api_id and api_hash. The hash and the session are kept in your computer's credential store."));
      const apiId = h("input", { inputmode: "numeric", value: tg.api_id || "", autocomplete: "off" });
      const apiHash = h("input", { type: "password", placeholder: tg.has_hash ? "saved" : "", autocomplete: "off" });
      const phone = h("input", { type: "tel", placeholder: "+91 98765 43210", autocomplete: "tel" });
      step("Send code", [h("div", { class: "grid2" }, field("API ID", apiId), field("API hash", apiHash)), field("Phone number, with country code", phone)],
        "/api/accounts/telegram/code", () => ({ api_id: apiId.value, api_hash: apiHash.value, phone: phone.value.replace(/[\s()-]/g, "") }));
    }
  }

  /** A row of tabs at the top of a section. Returns the chosen id, the first by default. */
  const tabs = (section, list) => {
    const key = `tab_${section}`;
    const tab = list.some(([id]) => id === ctx.state[key]) ? ctx.state[key] : list[0][0];
    body.append(h("div", { class: "segmented set-tabs" }, ...list.map(([id, name]) =>
      h("button", { class: id === tab ? "active" : "", "aria-pressed": String(id === tab), onclick: () => go(() => { ctx.state[key] = id; }) }, name))));
    return tab;
  };

  const DRAW = {
    async personalize() {
      await DRAW[tabs("personalize", [["skills", "Skills"], ["memory", "Memory"], ["approvals", "Approvals"]])]();
    },

    async general() {
      const t = (state.prefs && state.prefs.theme) || {};
      let curAccent = t.accent || "atomic";
      const saveTheme = async (patch) => {
        try {
          const updated = await api.put("/api/prefs", { theme: patch });
          state.prefs = updated;
          applyPrefs(updated);
          emit("prefs-changed");
        } catch (e) { toast(e.message, true); }
      };
      const modeSel = uiSelect({
        options: [{ value: "auto", label: "Auto" }, { value: "light", label: "Light" }, { value: "dark", label: "Dark" }],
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
        options: [{ value: "inter", label: "Inter" }, { value: "system", label: "System" }, { value: "serif", label: "Serif" }, { value: "mono", label: "Mono" }, { value: "rounded", label: "Rounded" }],
        value: t.font || "inter",
        ariaLabel: "Font",
        onchange: ({ value }) => saveTheme({ font: value }),
      });
      const densSel = uiSelect({
        options: [{ value: "compact", label: "Compact" }, { value: "normal", label: "Normal" }, { value: "comfortable", label: "Comfortable" }],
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
                } catch (err) { toast(err.message, true); }
              },
            }),
            lbl)));
      const swatches = h("div", { class: "theme-swatches" });
      const accentHex = (v) => (/^#[0-9a-f]{6}$/i.test(v || "") ? v : (Object.fromEntries(ACCENTS)[v] || "#5a5cf0"));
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
      const parts = {
        appearance: () => [
          h("h3", {}, "Appearance"),
          h("div", { class: "grid2" },
            field("Mode", modeSel),
            field("Density", densSel),
            field("Font size (px)", fontSize),
            field("Font", fontSel)),
          group("Accent color", swatches),
          h("details", { class: "proj set-advanced" },
            h("summary", {}, "Advanced appearance"),
            h("div", { class: "grid2" },
              field("Glass effect", glassSel),
              field("Surface tint", surfaceSel),
              field("Backdrop", backdropSel),
              field("Panel gap", gapSel),
              field("Panel headers", chromeSel),
              field("Sidebar width", sideSel),
              field("Corner radius (px)", radiusInp)),
            field("Interface bars", barChecks))],
        folders: () => [
          h("h3", {}, "Shared folders"),
          field("Folders Files, the terminal and the agent can reach outside projects (one per line)", folders),
          h("button", { onclick: () => save({ folders: folders.value.split("\n").map((s) => s.trim()).filter(Boolean) }) }, "Save folders")],
        server: () => [
          h("h3", {}, "Server"),
          field("Address to listen on", host), field("Port", port, "Takes effect after a restart."),
          h("button", { onclick: () => save({ server: { ...settings.server, host: host.value.trim(), port: Number(port.value) } }) }, "Save server"),
          h("h3", {}, "Secrets"), h("p", { class: "help" }, settings.secrets.note)],
      };
      body.append(...parts[tabs("general", [["appearance", "Appearance"], ["folders", "Shared folders"], ["server", "Server"]])]());
    },

    async models() {
      const health = await api.get("/api/models/health").catch(() => ({}));
      const saved = settings.models.saved;
      const holder = h("div");
      const formTitle = h("h3", {}, "Add a model");
      function loadForm(id) {
        formTitle.textContent = id ? `Edit ${id}` : "Add a model";
        holder.replaceChildren(modelForm({ settings, id, onError: toast, onSaved: () => { toast("Saved."); draw(); } }),
          ...(id ? [h("button", { onclick: () => loadForm(null) }, "Cancel")] : []));
      }
      loadForm(null);

      const fallbacks = (settings.models.fallbacks || []).filter((id) => saved[id]);
      const setFallbacks = (list) => save({ models: { ...settings.models, fallbacks: list } }).then(draw);
      // One block per model: a table of these columns does not fit the dialog.
      const list = h("ul", { class: "model-list" },
        ...Object.entries(saved).map(([id, m]) => {
          const hasOv = m.overrides && Object.keys(m.overrides).length > 0;
          const isDefault = settings.models.default === id;
          return h("li", {},
            h("div", { class: "model-head" }, h("strong", {}, id), isDefault ? h("span", { class: "badge" }, "default") : null,
              fallbacks.includes(id) ? h("span", { class: "badge" }, `fallback ${fallbacks.indexOf(id) + 1}`) : null,
              hasOv ? h("span", { class: "badge" }, "custom") : null),
            h("div", { class: "help" }, [m.provider, m.model, `${m.profile || "small"} profile`].filter(Boolean).join(" · ")),
            h("div", { class: `model-status ${health[id] ? (health[id].ok ? "ok" : "bad") : "help"}`, title: health[id]?.error || "" },
              !health[id] ? "…" : health[id].ok ? "ready" : /^cannot reach/i.test(health[id].error) ? "Offline" : health[id].error),
            h("div", { class: "model-actions" },
              h("button", { onclick: () => loadForm(id) }, "Edit"),
              isDefault ? null : h("button", { onclick: () => save({ models: { ...settings.models, default: id } }).then(draw) }, "Make default"),
              fallbacks.includes(id)
                ? h("button", { onclick: () => setFallbacks(fallbacks.filter((x) => x !== id)) }, "Remove fallback")
                : h("button", { onclick: () => setFallbacks([...fallbacks, id]) }, "Use as fallback"),
              h("button", { class: "danger", onclick: async () => {
                const before = settings.models;
                const s = { ...saved };
                delete s[id];
                await save({ models: { ...before, saved: s } });
                draw();
                emit("toast", { text: `Removed ${id}.`, action: { label: "Undo", run: async () => {
                  const now = (await api.get("/api/settings")).models;
                  await save({ models: { ...now, saved: { ...now.saved, [id]: m }, default: before.default === id ? id : now.default,
                    fallbacks: before.fallbacks || [] } });
                  draw();
                } } });
              } }, "Remove")));
        }));
      const none = Object.keys(saved).length ? null : h("p", { class: "help" }, "No models yet. Add one below to start chatting.");
      const fallbackHelp = h("p", { class: "help" }, "If a model cannot be reached or returns an error, the fallbacks are tried in the numbered order. A local model only falls back to local ones while any app is set to local models only, and so do local-only projects.");
      body.append(h("h3", {}, "Saved models"), none || list, Object.keys(saved).some((id) => health[id] && !health[id].ok) ? h("button", { onclick: draw }, "Retry connections") : "", none ? "" : fallbackHelp, formTitle, holder);
    },

    async skills() {
      const saved = settings.skills || {};
      const editor = (old) => {
        const s = old ? saved[old] : {};
        const name = h("input", { value: old || "", placeholder: "like standup", "aria-label": "Skill name" });
        const desc = h("input", { value: s.description || "", placeholder: "one line, shown in the / menu", "aria-label": "Skill description" });
        const body = h("textarea", { rows: 6, placeholder: "What the agent should do when you type /name", "aria-label": "Skill instructions" }, s.instructions || "");
        // Apply to what is saved now, not when the page was drawn: the agent may have changed skills since.
        const put = async (change) => {
          try { await api.put("/api/settings", { skills: change((await api.get("/api/settings")).skills || {}) }); toast("Saved."); draw(); } catch (e) { toast(e.message, true); }
        };
        const rest = (all) => Object.fromEntries(Object.entries(all).filter(([n]) => n !== old));
        return h("div", { class: "proj-edit" },
          field("Name", name, "lower-case letters, digits and dashes"), field("Description", desc), field("Instructions", body),
          h("div", { class: "row" },
            h("button", { class: "primary", onclick: () => {
              const n = name.value.trim().replace(/^\//, "");
              if (!n) return toast("Give the skill a name.");
              if (n !== old && saved[n]) return toast(`There is already a skill called ${n}.`);
              put((all) => ({ ...rest(all), [n]: { description: desc.value, instructions: body.value } }));
            } }, old ? "Save skill" : "Create skill"),
            old ? h("button", { class: "danger", onclick: () => put(rest) }, "Delete") : null));
      };
      body.append(h("h3", {}, "Skills"), h("p", { class: "help" },
        "Instructions you use often. Type / in chat to pick one; anything after the name is added to the request."));
      for (const n of Object.keys(saved).sort()) body.append(h("details", { class: "proj" }, h("summary", {}, `/${n}`), editor(n)));
      body.append(h("details", { class: "proj", open: !Object.keys(saved).length }, h("summary", {}, "New skill"), editor(null)));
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
              } catch (e) { toast(e.message, true); }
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
              } catch (e) { toast(e.message, true); }
            } }, existing ? "Save changes" : "Add server"),
            onCancel ? h("button", { onclick: onCancel }, "Cancel") : null));
      };

      for (const s of servers) {
        const tools = h("div", { class: "checks" }, ...(s.tools || []).map((t) => h("label", { class: "check", title: t.description },
          h("input", { type: "checkbox", checked: !t.off, onchange: (e) => api.post(`/api/mcp/${s.id}/tool`, { tool: t.name, on: e.target.checked }).catch((err) => toast(err.message, true)) }),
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
                  catch (e) { toast(e.message, true); }
                } }, s.oauth ? "Reconnect OAuth" : "Use OAuth") : null,
            s.oauth_connected ? h("button", { onclick: () => api.post(`/api/mcp/${s.id}/oauth_signout`, {}).then(draw).catch((e) => toast(e.message, true)) }, "Sign out OAuth") : null,
            h("button", { onclick: () => {
              if (editBox.childElementCount) { editBox.replaceChildren(); return; }
              detailsEl.open = true;
              editBox.replaceChildren(serverForm(s, () => editBox.replaceChildren()));
            } }, "Edit config"),
            h("button", { onclick: () => api.post(`/api/mcp/${s.id}/restart`).then(draw).catch((e) => toast(e.message, true)) }, "Restart"),
            h("button", { onclick: () => api.post(`/api/mcp/${s.id}/enable`, { on: s.state === "off" }).then(draw).catch((e) => toast(e.message, true)) }, s.state === "off" ? "Turn on" : "Turn off"),
            h("button", { class: "danger", onclick: () => api.del(`/api/mcp/${s.id}`).then(draw).catch((e) => toast(e.message, true)) }, "Remove")),
          editBox);
        body.append(detailsEl);
      }
      body.append(h("h3", {}, "Add a server"), serverForm());
    },

    async accounts() {
      const acc = await api.get("/api/accounts").catch(() => null);
      if (!acc) return body.append(h("p", {}, "Accounts are not available."));
      const tab = tabs("accounts", [["google", "Google"], ["github", "GitHub"], ["slack", "Slack"], ["telegram", "Telegram"], ["other", "Other services"]]);
      const ready = !!(acc.google.client_id && acc.google.has_secret);
      if (tab === "google") {
        body.append(h("h3", {}, "Google"), googleSetup({ done: ready, onSaved: draw, toast }));
        body.append(h("ul", { class: "acct-list" }, ...acc.google.accounts.map((a) => h("li", {}, a.email, h("span", { class: "help" }, ` ${a.scopes.length} permissions`),
          h("button", { class: "danger", onclick: async () => { await api.del(`/api/accounts/google/${encodeURIComponent(a.email)}`); draw(); } }, "Sign out")))));
        body.append(h("button", { class: "primary", disabled: !acc.google.client_id, onclick: async () => {
          try { const r = await api.post("/api/accounts/google/start", { entries: [] }); window.open(r.url, "_blank"); } catch (e) { toast(e.message, true); }
        } }, "Add a Google account"));
        const emails = (acc.google.accounts || []).map((a) => a.email);
        if (emails.length > 1) {
          body.append(
            accountTogglesBlock("gmail", "Combined Gmail inbox", emails),
            accountTogglesBlock("gcal", "Combined Calendar events", emails),
          );
        }
      }
      if (tab === "github") {
        body.append(h("h3", {}, "GitHub"), h("p", { class: "help" }, "Create a fine-grained personal access token at github.com/settings/tokens with access to the repositories you want."));
        const tok = h("input", { type: "password", placeholder: acc.github.connected ? `signed in as ${acc.github.login}` : "personal access token" });
        body.append(field("Token", tok), h("div", { class: "row" },
          h("button", { onclick: async () => { try { await api.post("/api/accounts/github", { token: tok.value.trim() }); toast("Saved."); draw(); } catch (e) { toast(e.message, true); } } }, "Save token"),
          acc.github.connected ? h("button", { class: "danger", onclick: async () => { await api.post("/api/accounts/github", { token: "" }); draw(); } }, "Sign out") : null));
      }
      if (tab === "slack") {
        const slackAcc = acc.slack || {};
        body.append(h("h3", {}, "Slack"), h("p", { class: "help" }, "Create an app at api.slack.com/apps, add these User Token Scopes: channels:read, channels:history, groups:read, groups:history, im:read, im:history, mpim:read, mpim:history, users:read, search:read, chat:write. Install it to your workspace and paste the User OAuth Token."));
        const slackTok = h("input", { type: "password", placeholder: slackAcc.connected ? `signed in as ${slackAcc.login}` : "xoxp-…" });
        body.append(field("Token", slackTok), h("div", { class: "row" },
          h("button", { onclick: async () => { try { await api.post("/api/accounts/slack", { token: slackTok.value.trim() }); toast("Saved."); draw(); } catch (e) { toast(e.message, true); } } }, "Save token"),
          slackAcc.connected ? h("button", { class: "danger", onclick: async () => { await api.post("/api/accounts/slack", { token: "" }); draw(); } }, "Sign out") : null));
      }
      if (tab === "telegram") telegramAccount(acc.telegram || {});
      if (tab === "other") {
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
                  try { const r = await api.post(`/api/accounts/generic/${s.id}/start`, {}); window.open(r.url, "_blank"); } catch (e) { toast(e.message, true); }
                } }, s.connected ? "Reconnect" : "Connect"),
                s.connected ? h("button", { class: "danger", onclick: async () => { await api.del(`/api/accounts/generic/${s.id}`); draw(); } }, "Sign out") : null)));
          } else {
            const k = h("input", { type: "password", placeholder: s.connected ? "key saved" : "API key" });
            body.append(field(s.name, k), h("div", { class: "row" },
              h("button", { onclick: async () => { await api.post(`/api/accounts/generic/${s.id}`, { key: k.value }); toast("Saved."); draw(); } }, "Save"),
              s.connected ? h("button", { class: "danger", onclick: async () => { await api.del(`/api/accounts/generic/${s.id}`); draw(); } }, "Remove") : null));
          }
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
      const facts = (await api.get("/api/memory")).filter((f) => !forgetting.has(f.id));
      const add = h("input", { placeholder: "a fact to remember" });
      body.append(h("h3", {}, "Remembered facts"),
        h("ul", { class: "mem-list" }, ...facts.map((f) => {
          const inp = h("input", { value: f.text });
          return h("li", {}, inp, h("span", { class: "help" }, `${f.project ? `project ${f.project} · ` : ""}${f.source}`),
            h("button", { onclick: () => api.put(`/api/memory/${f.id}`, { text: inp.value }).then(() => toast("Saved.")) }, "Save"),
            h("button", { class: "danger", onclick: () => { forget(f.id, draw); draw(); } }, "Delete"));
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
          saveKeys();
        };
        document.addEventListener("keydown", onKey, true);
        inp.addEventListener("blur", done);
      } }, "Record");

      const cmds = commands.list();
      const directInputs = new Map();
      const leaderInputs = new Map();
      const findFor = (map, cid) => Object.entries(map).filter(([, v]) => v === cid).map(([k]) => k).join(", ");

      const table = h("table", { class: "set-table" },
        h("tr", {}, h("th", {}, "Command"), h("th", {}, "Shortcuts")),
        ...cmds.map((c) => {
          const dInp = h("input", { value: findFor(curDirect, c.id), placeholder: "none (e.g. mod+k)", "data-key-capture": "1" });
          const lInp = h("input", { value: findFor(curLeaderMap, c.id), placeholder: "none (e.g. w c)" });
          directInputs.set(c.id, dInp);
          leaderInputs.set(c.id, lInp);
          return h("tr", {},
            h("td", {}, c.title, h("div", { class: "help" }, h("code", {}, c.id))),
            h("td", {},
              h("div", { class: "key-row" }, h("span", { class: "help" }, "Direct"), dInp, captureBtn(dInp), h("button", { type: "button", onclick: () => { dInp.value = ""; saveKeys(); } }, "Clear")),
              h("div", { class: "key-row" }, h("span", { class: "help" }, "Leader"), lInp, h("button", { type: "button", onclick: () => { lInp.value = ""; saveKeys(); } }, "Clear"))));
        }));

      const split = (inp) => inp.value.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);
      async function saveKeys() {
        const wantDirect = {};
        const wantLeader = {};
        for (const [inputs, want] of [[directInputs, wantDirect], [leaderInputs, wantLeader]]) {
          for (const c of cmds) {
            for (const k of split(inputs.get(c.id))) {
              if (want[k] && want[k] !== c.id) return toast(`Not saved: ${k} is used by both “${cmds.find((x) => x.id === want[k]).title}” and “${c.title}”.`);
              want[k] = c.id;
            }
          }
        }
        const patch = (defaults, want) => Object.fromEntries([...new Set([...Object.keys(defaults), ...Object.keys(want)])]
          .filter((k) => want[k] !== defaults[k]).map((k) => [k, want[k] || ""]));
        const l = leaderInp.value.trim().toLowerCase();
        try {
          state.prefs = await api.put("/api/prefs", { leader: l && l !== LEADER ? l : null, keys: patch(KEYS, wantDirect), leader_keys: patch(LEADER_KEYS, wantLeader) });
          toast("Saved shortcuts.");
        } catch (e) { toast(e.message, true); }
      }
      for (const inp of [leaderInp, ...directInputs.values(), ...leaderInputs.values()]) inp.addEventListener("change", saveKeys);

      body.append(
        h("h3", {}, "Leader key"),
        h("p", { class: "help" }, "Press the leader key, then a short key sequence within 2.5 seconds. Use mod for Cmd (macOS) or Ctrl."),
        h("div", { class: "row" }, leaderInp, captureBtn(leaderInp), h("button", { type: "button", onclick: () => { leaderInp.value = LEADER; saveKeys(); } }, "Default")),
        h("h3", {}, "Command shortcuts"),
        table,
        h("div", { class: "row" },
          h("button", { type: "button", onclick: async () => {
            try {
              const p = await api.put("/api/prefs", { leader: null, keys: {}, leader_keys: {} });
              state.prefs = p;
              toast("Reset to defaults.");
              draw();
            } catch (e) { toast(e.message, true); }
          } }, "Reset all to defaults")));
    },

    async notifications() {
      const chosen = { desktop: true, apps: {}, ...(settings.notifications || {}) };
      const put = (patch) => { Object.assign(chosen, patch); return save({ notifications: chosen }); };
      const popups = h("input", { type: "checkbox", checked: chosen.desktop !== false, onchange: () => put({ desktop: popups.checked }) });
      const names = { automations: "Rules, agents and scripts" };
      const rows = state.apps.filter((a) => a.notifies).map((a) => h("li", { class: "notify-row", "data-app": a.id },
        icon(a.icon, 16), h("span", { class: "notify-name" }, names[a.id] || a.name),
        uiSelect({
          ariaLabel: `Notifications from ${names[a.id] || a.name}`, value: chosen.apps[a.id] || "all",
          options: [{ value: "all", label: "Pop-up and bell" }, { value: "bell", label: "Bell only" }, { value: "off", label: "Off" }],
          onchange: ({ value }) => put({ apps: { ...chosen.apps, [a.id]: value } }),
        })));
      body.append(h("h3", {}, "Notifications"),
        h("label", { class: "check" }, popups, "Show desktop pop-ups"),
        h("p", { class: "help" }, "Turn this off to collect everything quietly under the bell."),
        h("div", { class: "notify-list notify-row", "data-sound": "" }, icon("bell", 16), h("span", { class: "notify-name" }, "Sound"),
          uiSelect({
            ariaLabel: "Notification sound", value: chosen.sound || "default",
            options: SOUNDS.map(([value, label]) => ({ value, label })),
            onchange: ({ value }) => { play(value); put({ sound: value }); },
          })),
        h("ul", { class: "notify-list" }, ...rows),
        h("p", { class: "help" }, "Approval requests and agents’ questions always reach you, because something is waiting for your answer. Which Slack or Telegram messages count is set under Apps."));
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
  const localState = { ...load("settings:where", { section: "general" }) };
  if (opts.section) localState.section = opts.section;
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
    store("settings:where", localState);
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
