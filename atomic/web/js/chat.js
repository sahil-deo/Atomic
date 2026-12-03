// The chat panel: the open conversation, live run progress, approval cards and the composer.

import { api } from "./api.js";
import { cardContent } from "./cards.js";
import * as commands from "./commands.js";
import * as keys from "./keys.js";
import { h, clear, icon, uiSelect } from "./dom.js";
import { md } from "./markdown.js";
import { modelForm } from "./model-form.js";
import * as panels from "./panels.js";
import { state, emit } from "./store.js";

// Offered in an empty conversation. Each only reads or rearranges, so one click is safe to send.
const STARTERS = [
  ["gcal", "calendar", "What's on my calendar today?"],
  ["reminders", "check", "List my open to-dos"],
  ["gmail", "mail", "Show my unread mail"],
  [null, "apps", "Open notes beside the chat"],
];

export function render(el, ctx) {
  let conv = null;        // the loaded conversation
  let live = null;        // {bubble, text, tools: Map} for the run being streamed
  const list = h("div", { class: "chat-list" });
  const title = h("span", { class: "chat-title" }, "New conversation");
  const modelSel = uiSelect({
    class: "chat-model",
    title: "Model for this conversation",
    ariaLabel: "Model for this conversation",
    placeholder: "Model",
    onchange: ({ value }) => setModel(value),
  });
  const where = h("span", { class: "chat-where" });
  const input = h("textarea", { class: "chat-input", rows: 1, placeholder: "Ask Atomic…", "aria-label": "Message" });
  const sendBtn = h("button", { class: "send-btn", title: "Send (Enter)", onclick: () => send() }, icon("send", 16));
  const stopBtn = h("button", { class: "stop-btn", title: "Stop (Esc)", onclick: () => stop() }, icon("stop", 14), "Stop");
  const header = h("div", { class: "chat-header" }, title, h("span", { class: "grow" }), where, modelSel,
    h("button", { class: "icon-btn chat-new-btn", title: "New conversation", "aria-label": "New conversation", onclick: () => commands.run("chat.new") }, icon("edit", 14)));
  const promptBar = h("div", { class: "prompt-bar" });
  const refBar = h("div", { class: "ref-bar" });
  const composer = h("div", { class: "composer" }, input, stopBtn, sendBtn);
  el.append(h("div", { class: "chat" }, header, list, promptBar, refBar, composer));

  function drawRefs() {
    const refs = panels.pinnedRefs();
    refBar.replaceChildren(
      ...refs.map((r) =>
        h("span", { class: "ref-chip", title: r.detail || r.label },
          icon(r.icon, 12),
          h("span", { class: "ref-chip-text" }, `${r.name}: ${r.label}`),
          h("button", { type: "button", class: "ref-chip-x", title: "Remove reference", onclick: () => panels.unpin(r.id) }, "×"),
        ),
      ),
    );
  }

  function resizeInput() {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 220)}px`;
  }

  let atPop = null;
  let atItems = [];
  let atHi = 0;
  let atRange = null;

  function closeAtMenu() {
    if (atPop) { atPop.remove(); atPop = null; }
    atItems = [];
    atHi = 0;
    atRange = null;
  }

  function pickAtItem(item) {
    if (!item || !atRange) return;
    if (item.skill) {
      input.value = `/${item.skill} ${input.value.slice(atRange.end).replace(/^\s*/, "")}`;
      input.setSelectionRange(item.skill.length + 2, item.skill.length + 2);
      resizeInput();
      closeAtMenu();
      input.focus();
      return;
    }
    const before = input.value.slice(0, atRange.start);
    const after = input.value.slice(atRange.end);
    input.value = (before + after.replace(/^\s*/, "")).replace(/\s{2,}/g, " ");
    const pos = Math.min(before.length, input.value.length);
    input.setSelectionRange(pos, pos);
    resizeInput();
    panels.pin(item.id);
    closeAtMenu();
    input.focus();
  }

  function updateAtMenu() {
    const pos = input.selectionStart ?? input.value.length;
    const before = input.value.slice(0, pos);
    const slash = before.match(/^\/([a-z0-9-]*)$/);
    const m = slash ? null : before.match(/(^|\s)@([^\s@]*)$/);
    if (!slash && !m) { closeAtMenu(); return; }
    const q = (slash ? slash[1] : m[2]).toLowerCase();
    const matches = slash
      ? (state.skills || []).filter((s) => s.name.startsWith(q))
        .map((s) => ({ skill: s.name, name: `/${s.name}`, label: s.description, icon: "box" }))
      : panels.openRefs().filter((r) =>
        !q || r.name.toLowerCase().includes(q) || r.app.toLowerCase().includes(q) || (r.label || "").toLowerCase().includes(q));
    if (!matches.length) { closeAtMenu(); return; }
    atItems = matches;
    atHi = Math.min(atHi, matches.length - 1);
    atRange = { start: slash ? 0 : pos - m[2].length - 1, end: pos };

    if (!atPop) {
      atPop = h("div", { class: "ui-menu up", role: "listbox" });
      document.body.append(atPop);
    }
    const r = composer.getBoundingClientRect();
    atPop.style.left = `${Math.max(8, r.left + 10)}px`;
    atPop.style.bottom = `${Math.max(8, window.innerHeight - r.top + 6)}px`;
    atPop.style.minWidth = "220px";
    atPop.style.maxWidth = "340px";
    atPop.replaceChildren(
      ...matches.map((item, idx) =>
        h("button", {
          type: "button",
          role: "option",
          class: `ui-menu-item${idx === atHi ? " active" : ""}`,
          onpointerenter: () => {
            atHi = idx;
            [...atPop.children].forEach((c, i) => c.classList.toggle("active", i === atHi));
          },
          onpointerdown: (e) => { e.preventDefault(); pickAtItem(item); },
        },
        icon(item.icon, 14),
        h("span", { class: "ui-menu-text" }, item.name),
        item.label && item.label !== item.name ? h("span", { class: "ui-menu-hint" }, item.label.slice(0, 28)) : null)),
    );
  }

  input.addEventListener("keydown", (e) => {
    if (atPop && atItems.length) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        atHi = (atHi + 1) % atItems.length;
        [...atPop.children].forEach((c, i) => c.classList.toggle("active", i === atHi));
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        atHi = (atHi - 1 + atItems.length) % atItems.length;
        [...atPop.children].forEach((c, i) => c.classList.toggle("active", i === atHi));
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault();
        pickAtItem(atItems[atHi]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        closeAtMenu();
        return;
      }
    }
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  input.addEventListener("input", () => { resizeInput(); updateAtMenu(); });
  input.addEventListener("blur", () => setTimeout(closeAtMenu, 120));
  ctx.onClose(closeAtMenu);

  function loadPrompt(p) {
    input.value = p.text;
    resizeInput();
    input.focus();
    const pos = input.value.length;
    input.setSelectionRange(pos, pos);
    input.classList.remove("loaded-flash");
    void input.offsetWidth;
    input.classList.add("loaded-flash");
  }

  async function savePrompts(next) {
    const updated = await api.put("/api/prefs", { prompts: next });
    state.prefs = updated;
    emit("prefs-changed");
  }

  function openPromptModal(existing = null) {
    const editing = !!existing;
    const prefill = existing ? existing.text : input.value.trim();
    const titleInp = h("input", { class: "prompt-modal-title", value: existing ? existing.title : "", placeholder: "Button label (optional, e.g. Today's mail)" });
    const textArea = h("textarea", { class: "prompt-modal-text", rows: 5, value: prefill, placeholder: "Prompt text to load into the message box…" });
    const err = h("div", { class: "prompt-modal-err" });
    const saveBtn = h("button", { type: "submit", class: "primary" }, editing ? "Save changes" : "Save prompt");
    let modalOverlay = null;
    const close = () => {
      if (modalOverlay && !modalOverlay.classList.contains("closing")) {
        modalOverlay.classList.add("closing");
        const ov = modalOverlay;
        setTimeout(() => ov.remove(), 170);
      }
      input.focus();
    };
    const submit = async (e) => {
      e?.preventDefault();
      const text = textArea.value.trim();
      if (!text) { err.textContent = "Enter prompt text."; textArea.focus(); return; }
      const title = titleInp.value.trim();
      const cur = state.prefs?.prompts || [];
      const next = editing ? cur.map((x) => (x.id === existing.id ? { ...x, title, text } : x)) : [...cur, { title, text }];
      saveBtn.disabled = true;
      err.textContent = "";
      try {
        await savePrompts(next);
        close();
      } catch (ex) {
        err.textContent = ex.message;
        saveBtn.disabled = false;
      }
    };
    const form = h("form", { class: "prompt-modal", onsubmit: submit },
      h("div", { class: "prompt-modal-head" },
        h("strong", {}, editing ? "Edit saved prompt" : "Save prompt"),
        h("button", { type: "button", class: "icon-btn", title: "Close", onclick: close }, icon("x", 14))),
      h("label", {}, "Label", titleInp),
      h("label", {}, "Prompt", textArea),
      err,
      h("div", { class: "prompt-modal-actions" },
        saveBtn,
        h("button", { type: "button", onclick: close }, "Cancel")));
    form.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
      else if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); submit(); }
    });
    document.querySelectorAll(".bar-overlay.closing").forEach((x) => x.remove());
    modalOverlay = h("div", { class: "bar-overlay", onpointerdown: (e) => { if (e.target === modalOverlay) close(); } }, form);
    document.body.append(modalOverlay);
    (prefill ? titleInp : textArea).focus();
  }

  function drawPrompts() {
    const saved = state.prefs?.prompts || [];
    clear(promptBar);
    for (const p of saved) {
      promptBar.append(
        h("span", { class: "prompt-chip", "data-prompt": p.id },
          h("button", { type: "button", class: "prompt-load", title: p.text, onclick: () => loadPrompt(p) }, p.title),
          h("button", { type: "button", class: "prompt-action prompt-edit", title: "Edit saved prompt", "aria-label": "Edit saved prompt",
            onclick: () => openPromptModal(p) }, icon("edit", 11)),
          h("button", { type: "button", class: "prompt-action prompt-del", title: "Remove saved prompt", "aria-label": "Remove saved prompt",
            onclick: () => savePrompts(saved.filter((x) => x.id !== p.id)).catch((e) => emit("toast", { text: e.message })) }, icon("x", 11))),
      );
    }
    promptBar.append(
      h("button", { type: "button", class: "prompt-add", title: "Save a prompt above the send box", onclick: () => openPromptModal() },
        icon("plus", 12), "Save prompt"),
    );
  }

  function running() {
    return !!(conv && state.running[conv.id]);
  }

  const thinking = h("div", { class: "thinking", role: "status", "aria-label": "Working" }, h("i"), h("i"), h("i"));

  function showThinking() {
    const last = list.lastElementChild;
    const busy = running() && !(last && last.matches(".msg.assistant, .tool.running, .card.waiting"));
    if (!busy) thinking.remove();
    else if (last !== thinking) list.append(thinking);
  }

  function setBusy() {
    composer.classList.toggle("busy", running());
    showThinking();
  }

  function scroll() {
    const near = list.scrollHeight - list.scrollTop - list.clientHeight < 160;
    if (near) list.scrollTop = list.scrollHeight;
  }

  let health = {};          // model id -> {ok}; a model not checked yet counts as active
  let checked = 0;

  // Draws with what is known, then asks again which models answer.
  function fillModels() {
    drawModels();
    const check = ++checked;
    api.get("/api/models/health").then((h) => { if (check === checked) { health = h; drawModels(); } }).catch(() => {});
  }

  function drawModels() {
    const saved = state.models.saved || {};
    const active = (id) => !!saved[id] && health[id]?.ok !== false;
    const chosen = conv?.effective_model || state.models.default || "";
    // While the chosen model is down, show the fallback that will answer instead. It stays chosen for later.
    const eff = active(chosen) ? chosen : (conv?.fallbacks || []).find(active) || chosen;
    modelSel.setOptions(
      Object.entries(saved).filter(([id]) => active(id) || id === eff).map(([id, m]) => ({
        value: id,
        label: id,
        hint: active(id) ? (m.local ? "local" : "cloud") : "not available",
      })),
      eff,
    );
    const cloud = conv && saved[eff] && !saved[eff].local;
    where.replaceChildren(cloud ? h("span", { class: "cloud-badge", title: "This conversation uses a cloud model or agent backend" }, icon("cloud", 13), "cloud") : "");
    const proj = state.projects.find((p) => p.id === (conv?.project ?? state.project));
    if (proj) where.append(h("button", { class: "proj-chip", title: "Switch project", onclick: () => commands.run("project.switch") }, proj.name));
  }

  async function setModel(id) {
    if (!conv) return;
    await api.patch(`/api/conversations/${conv.id}`, { model: id });
    await load(conv.id);
  }

  function msgEl(role, content) {
    if (role === "user") return h("div", { class: "msg user" }, h("div", { class: "bubble" }, content));
    return h("div", { class: "msg assistant" }, h("div", { class: "bubble md", html: md(content) }));
  }

  function toolChip(name, args, status) {
    return h("details", { class: `tool ${status}` },
      h("summary", { title: name }, h("span", { class: "tool-dot" }), h("span", { class: "tool-name" }, toolLabel(name)), h("span", { class: "tool-args" }, short(args))));
  }

  // "reminders_list_todos" reads as "To-dos: list todos". The raw name stays in the tooltip.
  function toolLabel(name) {
    const app = state.apps.find((a) => name.startsWith(`${a.id}_`));
    const rest = (app ? name.slice(app.id.length + 1) : name).replace(/_/g, " ");
    return app ? `${app.name}: ${rest}` : rest.charAt(0).toUpperCase() + rest.slice(1);
  }

  function short(args) {
    const s = Object.entries(args || {}).map(([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`).join(", ");
    return s.length > 90 ? s.slice(0, 89) + "…" : s;
  }

  function setToolResult(chip, ok, content, undo) {
    chip.classList.remove("running");
    chip.classList.add(ok ? "ok" : "fail");
    chip.append(h("pre", { class: "tool-result" }, content || ""));
    if (undo) chip.querySelector("summary").append(undoBtn(undo));
  }

  function undoBtn(id) {
    const b = h("button", { class: "undo-btn", title: "Undo", onclick: async (e) => {
      e.preventDefault();
      try { const r = await api.post("/api/undo", { id }); b.replaceWith(h("span", { class: "undone" }, "undone")); emit("toast", { text: `Undid: ${r.undone}` }); }
      catch (err) { emit("toast", { text: err.message }); }
    } }, icon("undo", 12), "Undo");
    return b;
  }

  function cardEl(card) {
    const d = card.detail || {};
    const done = card.status !== "waiting";
    const el = h("div", { class: `card ${card.status}`, "data-card": card.id },
      done ? null : h("div", { class: "card-kicker" }, icon("bell", 12), "Needs your approval"),
      ...cardContent(card),
      done ? h("div", { class: "card-status" }, card.status) : h("div", { class: "card-actions" },
        h("button", { class: "primary", onclick: () => resolve(card.id, true) }, "Approve ", h("kbd", {}, keys.describe("approval.approve"))),
        h("button", { onclick: () => resolve(card.id, false) }, "Deny"),
        card.untrusted?.length || d.once ? null : h("button", { class: "ghost", title: "Always allow this tool", onclick: () => resolve(card.id, true, true) }, "Always allow")));
    return el;
  }

  async function resolve(id, approved, always = false) {
    try { await api.post(`/api/approvals/${id}`, { approved, always }); } catch (e) { emit("toast", { text: e.message }); }
  }

  function renderMessages(msgs) {
    clear(list);
    const chips = new Map();
    for (const m of msgs) {
      const d = m.data || {};
      if (m.role === "user") list.append(msgEl("user", m.content));
      else if (m.role === "assistant" && d.tool_calls) {
        if (m.content) list.append(msgEl("assistant", m.content));
        for (const c of d.tool_calls) { const chip = toolChip(c.name, c.arguments, "done"); chips.set(c.id, chip); list.append(chip); }
      } else if (m.role === "tool") {
        const chip = chips.get(d.tool_call_id);
        if (chip) setToolResult(chip, d.ok !== false, m.content);
      } else if (m.role === "assistant") {
        if (m.content) list.append(msgEl("assistant", m.content));
        if (d.notice) list.append(h("div", { class: "notice" }, d.notice));
      }
    }
    if (!msgs.length) list.append(emptyEl());
  }

  const needsModel = () => !!state.models.saved && !Object.keys(state.models.saved).length;

  // What an empty conversation shows: the first-run model setup until there is a model.
  function emptyEl() {
    if (!needsModel()) return h("div", { class: "chat-empty" }, h("h2", {}, "What can I do for you?"),
      h("p", {}, "Ask about your to-dos, files, mail or calendar, or ask me to rearrange the screen."),
      h("div", { class: "starters" }, ...STARTERS.filter(([app]) => !app || state.panels?.[app]).map(([, glyph, text]) =>
        h("button", { type: "button", class: "starter", onclick: () => { input.value = text; send(); } }, icon(glyph, 15), h("span", {}, text)))));
    const holder = h("div");
    const toast = (text) => emit("toast", { text });
    api.get("/api/settings").then((settings) => holder.append(modelForm({ settings, onError: toast,
      onSaved: () => toast("Model added. You can start chatting.") }))).catch((e) => toast(e.message));
    return h("div", { class: "chat-empty setup" }, h("h2", {}, "Connect a model"),
      h("p", {}, "Atomic needs a model before it can answer. Use one on this computer, or a cloud service with your own key."), holder);
  }

  // Swap the setup screen in or out, without wiping a half-filled form.
  function refreshEmpty() {
    const empty = list.querySelector(".chat-empty");
    if (empty && empty.classList.contains("setup") !== needsModel()) empty.replaceWith(emptyEl());
  }

  function startLive() {
    const bubble = h("div", { class: "bubble md streaming" });
    const wrap = h("div", { class: "msg assistant" }, bubble);
    live = { bubble, wrap, text: "", tools: new Map(), attached: false };
  }

  function apply(ev) {
    if (!live) startLive();
    switch (ev.kind) {
      case "model_start":
      case "discard":
        live.text = "";
        live.bubble.innerHTML = "";
        if (ev.kind === "discard" && ev.reason === "repetition") list.append(h("div", { class: "notice subtle" }, "The model started repeating itself; retrying."));
        break;
      case "token":
        live.text += ev.text;
        if (!live.attached) { list.append(live.wrap); live.attached = true; }
        live.bubble.innerHTML = md(live.text);
        break;
      case "tool_start": {
        if (live.attached && live.text.trim()) { live.bubble.classList.remove("streaming"); startLive(); }
        else if (live.attached) { live.wrap.remove(); live.attached = false; live.text = ""; }
        const chip = toolChip(ev.name, ev.args, "running");
        live.tools.set(ev.id, chip);
        list.append(chip);
        break;
      }
      case "tool_end": {
        const chip = live.tools.get(ev.id);
        if (chip) setToolResult(chip, ev.ok, ev.content, ev.undo);
        break;
      }
      case "approval":
        list.append(cardEl(ev.card));
        break;
      case "untrusted":
        break;
      case "notice":
        list.append(h("div", { class: "notice" }, ev.text));
        break;
      case "done":
        if (live.attached) live.bubble.classList.remove("streaming");
        else if (ev.answer) list.append(msgEl("assistant", ev.answer));
        live = null;
        break;
    }
    showThinking();
    scroll();
  }

  async function load(id) {
    if (!id) {
      conv = null;
      title.textContent = "New conversation";
      renderMessages([]);
      fillModels();
      setBusy();
      return;
    }
    try {
      conv = await api.get(`/api/conversations/${id}`);
    } catch (e) {
      conv = null;
      state.conversation = null;
      return load(null);
    }
    title.textContent = conv.title || "New conversation";
    renderMessages(conv.messages);
    live = null;
    if (conv.run && conv.run.status === "running") {
      state.running[conv.id] = { run: conv.run.id };
      for (const ev of conv.run.events) apply(ev);
    }
    // Cards still waiting in this conversation (for example from a scheduled job).
    for (const card of state.approvals.filter((c) => c.conversation === conv.id && c.status === "waiting")) {
      if (!list.querySelector(`[data-card="${card.id}"]`)) list.append(cardEl(card));
    }
    fillModels();
    setBusy();
    list.scrollTop = list.scrollHeight;
  }

  async function send() {
    const text = input.value.trim();
    if (!text || running()) return;
    try {
      if (!state.conversation) {
        const c = await api.post("/api/conversations", { project: state.project });
        state.conversation = c.id;
        emit("conversation-changed", c.id);
        await load(c.id);
      }
      list.querySelector(".chat-empty")?.remove();
      list.append(msgEl("user", text));
      input.value = "";
      resizeInput();
      state.running[conv.id] = { run: null };
      setBusy();
      live = null;
      list.scrollTop = list.scrollHeight;
      const screen = panels.screen();
      panels.clearPins();
      await api.post(`/api/conversations/${conv.id}/send`, { text, screen });
    } catch (e) {
      delete state.running[conv?.id];
      setBusy();
      emit("toast", { text: e.message });
    }
  }

  async function stop() {
    if (conv) await api.post(`/api/conversations/${conv.id}/stop`).catch(() => {});
  }

  ctx.on("server:run", (m) => { if (conv && m.conversation === conv.id) apply(m.event); });
  ctx.on("server:run_done", (m) => {
    if (conv && m.conversation === conv.id) {
      setBusy();
      api.get(`/api/conversations/${conv.id}`).then((c) => { conv = c; title.textContent = c.title || "New conversation"; fillModels(); }).catch(() => {});
    }
  });
  ctx.on("running-changed", setBusy);
  ctx.on("server:approval_done", (m) => {
    const card = list.querySelector(`[data-card="${m.id}"]`);
    if (card) {
      card.className = `card ${m.status}`;
      card.querySelector(".card-kicker")?.remove();
      card.querySelector(".card-actions")?.replaceWith(h("div", { class: "card-status" }, m.status));
    }
  });
  ctx.on("server:approval", (m) => {
    if (conv && m.card.conversation === conv.id && !m.card.run && !list.querySelector(`[data-card="${m.card.id}"]`)) list.append(cardEl(m.card));
  });
  ctx.on("conversation-changed", (id) => load(id));
  ctx.on("models-changed", () => { fillModels(); refreshEmpty(); });
  ctx.on("prefs-changed", drawPrompts);
  ctx.on("refs-changed", drawRefs);
  ctx.on("server:prefs", (m) => { if (m?.prefs) state.prefs = m.prefs; drawPrompts(); });
  ctx.on("chat-focus", () => input.focus());
  ctx.on("chat-stop", () => stop());

  ctx.expose({
    refresh: () => load(state.conversation),
    current: () => "",
    sendText: (text) => { input.value = text; send(); },
  });

  drawPrompts();
  drawRefs();
  load(state.conversation);
  setTimeout(() => input.focus(), 50);
}

export function current() {
  return "";
}
