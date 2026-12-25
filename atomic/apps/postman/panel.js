// Postman panel: saved requests beside an editor that sends a request and shows its response. Edits that are not
// saved, and the last response, are kept per request while the panel is open.

const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"];
const NEW = "";

const size = (n) => (n < 1024 ? `${n} B` : n < 1024 * 1024 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`);
const headerText = (headers) => Object.entries(headers || {}).map(([k, v]) => `${k}: ${v}`).join("\n");

function parseHeaders(text) {
  const out = {};
  for (const line of text.split("\n").filter((l) => l.trim())) {
    const at = line.indexOf(":");
    if (at < 1) throw new Error(`Write each header as "Name: value". This one is not: ${line.trim()}`);
    out[line.slice(0, at).trim()] = line.slice(at + 1).trim();
  }
  return out;
}

/** Indents JSON by its text, not its parsed value, so long numbers are shown exactly as they were sent. */
function pretty(text) {
  try { JSON.parse(text); } catch { return text; }
  let depth = 0;
  const line = () => `\n${"  ".repeat(depth)}`;
  return text.replace(/"(?:[^"\\]|\\.)*"|[[{]\s*[\]}]|[[\]{},:]|\s+/g, (t) => {
    if (t[0] === '"') return t;
    if (!t.trim()) return "";
    if (t.length > 1) return t[0] + t.at(-1);
    if (t === "{" || t === "[") { depth++; return t + line(); }
    if (t === "}" || t === "]") { depth--; return line() + t; }
    return t === "," ? t + line() : ": ";
  });
}

export function render(el, ctx) {
  const { h, icon, uiConfirm } = ctx;
  let saved = [];
  let open = ctx.params.request || NEW;
  let part = "body";        // which part of the request, and of the response, is shown
  let resPart = "body";
  const drafts = new Map();
  const results = new Map();   // request id -> { busy } | { error } | the response

  const list = h("ul", { class: "app-list mail-list" });
  const method = ctx.uiSelect({ options: METHODS, ariaLabel: "Method", onchange: edited });
  const url = h("input", { class: "pm-url", placeholder: "https://api.example.com/users", "aria-label": "URL", spellcheck: "false", autocomplete: "off", oninput: edited });
  const sendBtn = h("button", { class: "primary" }, "Send");
  const name = h("input", { class: "pm-url", placeholder: "Name, to save it", "aria-label": "Request name", autocomplete: "off", oninput: edited });
  const delBtn = h("button", { type: "button", class: "icon-btn", title: "Delete request", onclick: remove }, icon("trash", 14));
  const body = h("textarea", { class: "pm-text", rows: 7, placeholder: '{"name": "Sam"}', "aria-label": "Body", spellcheck: "false", oninput: edited });
  const headers = h("textarea", { class: "pm-text", rows: 7, placeholder: "Authorization: Bearer …\nAccept: application/json", "aria-label": "Headers, one per line", spellcheck: "false", oninput: edited });
  const partTabs = h("div", { class: "segmented" });
  const backBtn = h("button", { type: "button", class: "pane-back-btn", title: "Back", "aria-label": "Back", onclick: () => main.classList.remove("has-detail") }, "←");
  const response = h("div", { class: "pm-response", "aria-live": "polite" });

  const form = h("form", { class: "pm-form", onsubmit: (e) => { e.preventDefault(); send(); },
    onkeydown: (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); send(); } } },
  h("div", { class: "pm-row" }, backBtn, method, url, sendBtn),
  h("div", { class: "pm-row" }, partTabs, name, h("button", { type: "button", onclick: save }, "Save"), delBtn),
  body, headers);
  const main = h("div", { class: "mail-main has-detail" }, list, h("div", { class: "mail-view" }, form, response));
  ctx.collapsible(main);
  el.append(h("div", { class: "mail" }, main));

  const fields = () => ({ name: name.value, method: method.value, url: url.value, headers: headers.value, body: body.value });

  function edited() { drafts.set(open, fields()); }

  function tabs(box, current, pick) {
    box.replaceChildren(...["body", "headers"].map((p) => h("button", { type: "button", class: p === current ? "active" : "",
      "aria-pressed": String(p === current), onclick: () => pick(p) }, p === "body" ? "Body" : "Headers")));
    return box;
  }

  function show(id) {
    open = id;
    main.classList.add("has-detail");
    ctx.setParams(id ? { request: id } : {});
    drawAll();
  }

  function drawList() {
    list.replaceChildren(
      h("li", {}, h("button", { type: "button", onclick: () => { show(NEW); url.focus(); } }, icon("plus", 13), "New request")),
      ...saved.map((r) => h("li", { class: `pm-item${r.id === open ? " sel" : ""}`, tabindex: "0", title: r.url, onclick: () => show(r.id),
        onkeydown: (e) => { if (e.key === "Enter") show(r.id); } },
      h("span", { class: "pm-method" }, r.method), h("span", { class: "pm-name" }, r.name))));
  }

  function drawForm() {
    const s = saved.find((r) => r.id === open);
    const f = drafts.get(open) || { name: "", method: "GET", url: "", body: "", ...s, headers: headerText(s?.headers) };
    // Only what differs, so a reload does not move the cursor.
    for (const [box, v] of [[name, f.name], [method, f.method], [url, f.url], [headers, f.headers], [body, f.body]]) if (box.value !== v) box.value = v;
    delBtn.hidden = !s;
    tabs(partTabs, part, (p) => { part = p; drawForm(); });
    body.hidden = part !== "body";
    headers.hidden = part !== "headers";
  }

  function drawResponse() {
    const r = results.get(open);
    sendBtn.disabled = !!r?.busy;
    sendBtn.textContent = r?.busy ? "Sending…" : "Send";
    if (!r || r.busy) return response.replaceChildren(h("div", { class: "app-empty" }, r ? "Waiting for the response…" : "Send a request to see the response."));
    if (r.error) return response.replaceChildren(h("div", { class: "pm-error", role: "alert" }, r.error));
    const text = resPart === "headers" ? headerText(r.headers) : r.binary ? `Binary data (${r.type || "unknown type"}), not shown.` : r.text || "The response has no body.";
    response.replaceChildren(
      h("div", { class: "pm-row" },
        h("span", { class: `pm-status ${r.status < 300 ? "ok" : r.status < 400 ? "warn" : "bad"}` }, `${r.status} ${r.reason}`.trim()),
        h("span", { class: "pm-meta" }, `${r.ms} ms · ${size(r.size)}${r.truncated ? " (cut short)" : ""}`),
        tabs(h("div", { class: "segmented" }), resPart, (p) => { resPart = p; drawResponse(); }),
        h("button", { type: "button", class: "icon-btn", title: "Copy", onclick: () => navigator.clipboard.writeText(text).then(() => ctx.toast("Copied"), () => ctx.toast("Could not copy.", true)) }, icon("copy", 14))),
      h("pre", { class: "pm-out", tabindex: "0" }, text));
  }

  function drawAll() { drawList(); drawForm(); drawResponse(); }

  async function send() {
    const id = open;
    if (results.get(id)?.busy) return;
    results.set(id, { busy: true });
    drawResponse();
    try {
      const f = fields();
      const r = await ctx.call("send_request", { url: f.url, method: f.method, headers: parseHeaders(f.headers), body: f.body });
      results.set(id, { ...r, text: pretty(r.body) });
    } catch (e) { results.set(id, { error: e.message }); }
    if (id === open) drawResponse();
  }

  async function save() {
    const id = open;
    if (!name.value.trim()) { name.focus(); return ctx.toast("Give the request a name to save it.", true); }
    try {
      const f = fields();
      const r = await ctx.call("save_request", { ...f, headers: parseHeaders(f.headers), id });
      drafts.delete(id);
      if (id !== r.id && results.has(id)) { results.set(r.id, results.get(id)); results.delete(id); }
      saved = await ctx.call("details");
      if (open === id) show(r.id); else drawList();
    } catch (e) { ctx.toast(e.message, true); }
  }

  async function remove() {
    const r = saved.find((x) => x.id === open);
    if (!r || !await uiConfirm({ title: "Delete request", message: `Delete ${r.name}?`, confirmLabel: "Delete", danger: true })) return;
    try { await ctx.call("delete_request", { id: r.id }); drafts.delete(r.id); show(NEW); } catch (e) { ctx.toast(e.message, true); }
  }

  async function load() {
    try { saved = await ctx.call("details"); } catch (e) { return ctx.toast(e.message, true); }
    if (open && !saved.some((r) => r.id === open)) open = NEW;
    drawAll();
  }

  ctx.on("server:app_data", (m) => { if (m.app === ctx.app) load(); });
  ctx.on("server:undone", load);
  ctx.expose({
    refresh: () => load(),
    current: () => (url.value ? `the API request ${method.value} ${url.value}` : ""),
    navigate: (params) => show(params.request || NEW),
  });
  drawAll();
  load();
}
