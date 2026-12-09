// Adding or editing a model: used by Settings → Models and by the first-run screen in chat.
// Only service, key and model are asked for; the rest has defaults under Advanced.

import { api } from "./api.js";
import { h, uiSelect } from "./dom.js";

const GROQ_URL = "https://api.groq.com/openai/v1";

// provider is what is saved; endpoint is filled in for the owner.
const SERVICES = {
  ollama: { label: "Ollama (on this computer)", provider: "ollama", profile: "small" },
  groq: { label: "Groq", provider: "openai", endpoint: GROQ_URL, key: true, profile: "medium" },
  gemini: { label: "Google Gemini", provider: "gemini", key: true, profile: "medium" },
  openai: { label: "OpenAI", provider: "openai", key: true, profile: "medium" },
  anthropic: { label: "Anthropic", provider: "anthropic", key: true, profile: "medium" },
  "claude-code": { label: "Claude Code (your login on this computer)", provider: "claude-code", profile: "large" },
  compatible: { label: "Other (OpenAI-compatible)", provider: "openai", profile: "medium" },
};

const OVERRIDES = [
  ["context", "Context tokens", "1"], ["max_tools", "Max tools", "1"], ["reply_tokens", "Reply tokens", "1"],
  ["desc_chars", "Description chars", "1"], ["temperature", "Temperature", "0.05"], ["top_p", "Top P", "0.05"],
  ["top_k", "Top K", "1"], ["repeat_penalty", "Repeat penalty", "0.05"],
];

const SUGGESTED = ["qwen3:4b-instruct"];
const TYPE_IT = "\u0000type";

function serviceOf(m) {
  if (m.provider !== "openai") return m.provider;
  if (!m.endpoint) return "openai";
  return m.endpoint.startsWith("https://api.groq.com/") ? "groq" : "compatible";
}

const field = (label, input, help) => h("label", { class: "field" }, h("span", { class: "field-label" }, label), input, help ? h("span", { class: "help" }, help) : null);

// settings: the /api/settings reply. id: the model being edited, or null to add one.
export function modelForm({ settings, id = null, onSaved, onError }) {
  const saved = settings.models.saved;
  const old = id ? saved[id] : null;
  let service = old ? serviceOf(old) : "ollama";
  let asked = 0;   // only the newest model list is shown

  const serviceSel = uiSelect({
    options: Object.entries(SERVICES).map(([value, s]) => ({ value, label: s.label })),
    value: service, ariaLabel: "Provider", onchange: ({ value }) => pickService(value),
  });
  const key = h("input", { type: "password", "aria-label": "API key", placeholder: old ? "leave blank to keep existing key" : "paste your key", onchange: () => discover() });
  const model = h("input", { "aria-label": "Model id", placeholder: "model id, as the provider names it", value: old?.model || "" });
  const list = uiSelect({
    ariaLabel: "Model", placeholder: "Choose a model",
    onchange: ({ value }) => {
      model.style.display = value === TYPE_IT ? "" : "none";
      model.value = value === TYPE_IT ? "" : value;
      if (value === TYPE_IT) model.focus();
    },
  });
  const status = h("span", { class: "help", role: "status" });
  // Shown when Ollama has nothing to list: a model to start from, and another look once it is running.
  const help = h("div", { class: "model-help" },
    ...SUGGESTED.map((m) => h("button", { type: "button", class: "model-suggest", title: `Use ${m}`, onclick: () => { model.value = m; } }, `Use ${m}`)),
    h("button", { type: "button", onclick: () => discover() }, "Retry"));
  const keyField = field("API key", key, "Kept in your system's credential store.");

  const name = h("input", { placeholder: "taken from the model id", value: id || "", disabled: !!id });
  const endpoint = h("input", { placeholder: "base URL", value: old?.endpoint || "", onchange: () => discover() });
  const profile = uiSelect({ options: ["small", "medium", "large"], value: old?.profile || "small", ariaLabel: "Profile", onchange: () => placeholders() });
  const flags = h("input", { placeholder: "e.g. --thinking=false --keep-alive=10m", value: old?.flags || "" });
  const overrides = {};
  const overrideGrid = h("div", { class: "grid2" }, ...OVERRIDES.map(([k, label, step]) => {
    overrides[k] = h("input", { type: "number", step, "data-override": k, value: old?.overrides?.[k] ?? "" });
    return field(label, overrides[k]);
  }));
  const advanced = h("details", { class: "proj", open: !!old?.overrides || service === "compatible" },
    h("summary", {}, "Advanced"),
    h("div", { class: "grid2" }, field("Name", name), field("Endpoint", endpoint),
      field("Profile", profile, "small for 4B-class models, large for big cloud models"),
      field("Flags", flags, "optional Ollama flags")),
    h("p", { class: "help" }, "Overrides: leave blank to inherit from the profile."), overrideGrid);

  function placeholders() {
    const base = settings.profiles?.[profile.value] || {};
    for (const [k] of OVERRIDES) overrides[k].placeholder = base[k] ?? "";
  }

  function pickService(value) {
    service = value;
    endpoint.value = SERVICES[value].endpoint || "";
    if (!id) profile.value = SERVICES[value].profile;
    model.value = "";
    key.value = "";
    if (value === "compatible") advanced.open = true;
    placeholders();
    discover();
  }

  async function discover() {
    const s = SERVICES[service];
    const mine = ++asked;
    keyField.style.display = service === "ollama" || service === "claude-code" ? "none" : "";
    list.style.display = "none";
    model.style.display = "";
    status.textContent = "";
    help.hidden = true;
    const url = endpoint.value.trim() || s.endpoint;
    if (service === "compatible" && !url) { status.textContent = "Enter the server's base URL under Advanced."; return; }
    if (s.key && !key.value.trim() && !old) { status.textContent = "Paste your API key to see the models."; return; }
    status.textContent = "Looking for models…";
    let found;
    try {
      found = await api.post("/api/models/discover", { provider: s.provider, endpoint: url, key: key.value.trim(), id });
    } catch (e) { found = { models: [], error: e.message }; }
    if (mine !== asked) return;
    if (!found.models.length) {
      help.hidden = service !== "ollama";
      status.textContent = found.error || (service === "ollama" ? "Ollama has no models yet. Run: ollama pull qwen3:4b-instruct" : "No models listed. Type the id.");
      return;
    }
    status.textContent = `${found.models.length} model${found.models.length === 1 ? "" : "s"} found.`;
    const current = model.value.trim();
    const known = found.models.includes(current);
    list.setOptions([...found.models.map((m) => ({ value: m, label: m })), { value: TYPE_IT, label: "Type an id…" }],
      known ? current : current ? TYPE_IT : "");
    list.style.display = "";
    model.style.display = current && !known ? "" : "none";
  }

  function freeName(base) {
    let n = base;
    for (let i = 2; saved[n]; i++) n = `${base}-${i}`;
    return n;
  }

  async function submit() {
    const s = SERVICES[service];
    const mid = model.value.trim();
    if (!mid) return onError("Choose a model.");
    if (s.key && !key.value.trim() && !old) return onError("Paste your API key.");
    const typed = name.value.trim();
    if (!id && typed && saved[typed]) return onError(`There is already a model called ${typed}.`);
    const newId = id || typed || freeName(mid);
    const cfg = { provider: s.provider, model: mid, profile: profile.value };
    const url = endpoint.value.trim() || s.endpoint;
    if (service === "compatible" && !url) return onError("Enter the server's base URL.");
    if (url) cfg.endpoint = url;
    if (flags.value.trim()) cfg.flags = flags.value.trim();
    const ov = {};
    for (const [k, , step] of OVERRIDES) {
      const raw = String(overrides[k].value).trim();
      if (raw === "") continue;
      const num = Number(raw);
      if (!Number.isFinite(num)) return onError(`Invalid number for ${k}.`);
      ov[k] = step === "1" ? Math.round(num) : num;
    }
    if (Object.keys(ov).length) cfg.overrides = ov;
    try {
      if (key.value.trim()) await api.post("/api/secrets", { name: `model:${newId}`, value: key.value.trim() });
      onSaved(await api.put("/api/settings", { models: { ...settings.models, saved: { ...saved, [newId]: cfg } } }));
    } catch (e) { onError(e.message); }
  }

  placeholders();
  discover();
  return h("div", { class: "model-form" },
    field("Provider", serviceSel), keyField,
    h("div", { class: "field" }, h("span", { class: "field-label" }, "Model"), list, model, status, help),
    advanced,
    h("div", { class: "row" }, h("button", { class: "primary", onclick: submit }, id ? "Save model" : "Add model")));
}
