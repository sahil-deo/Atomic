// The chat panel: the open conversation, live run progress, approval cards and the composer.

import { api } from "./api.js";
import { cardContent } from "./cards.js";
import * as commands from "./commands.js";
import * as keys from "./keys.js";
import { h, clear, icon, trapFocus, uiSelect } from "./dom.js";
import { md } from "./markdown.js";
import { modelForm } from "./model-form.js";
import * as panels from "./panels.js";
import { state, emit, load as loadLocal, save as saveLocal } from "./store.js";
import { viewEl, formEl, choicesFrom, choicesEl, callKey } from "./views.js";

// Offered in an empty conversation. Each only reads or rearranges, so one click is safe to send.
const STARTERS = [
  ["gcal", "calendar", "What's on my calendar today?", "Today's schedule"],
  ["reminders", "check", "List my open to-dos", "Open to-dos"],
  ["gmail", "mail", "Show my unread mail", "Unread mail"],
  [null, "apps", "Open notes beside the chat", "Split with Notes"],
];

export function render(el, ctx) {
  let conv = null;        // the loaded conversation
  let live = null;        // {bubble, text, tools: Map} for the run being streamed
  const list = h("div", { class: "chat-list" });
  const title = h("span", {
    class: "chat-title",
    onclick: () => { if (conv?.id) emit("conversation-rename"); },
  }, "New conversation");
  const modelSel = uiSelect({
    class: "chat-model",
    title: "Model for this conversation",
    ariaLabel: "Model for this conversation",
    placeholder: "Model",
    onchange: ({ value }) => setModel(value),
  });
  const where = h("span", { class: "chat-where" });
  const input = h("textarea", { class: "chat-input", rows: 1, placeholder: "Ask Atomic…", "aria-label": "Message" });
  const sendBtn = h("button", { type: "button", class: "send-btn", title: "Send (Enter)", "aria-label": "Send", onclick: () => send() }, icon("arrow_up", 15));
  const stopBtn = h("button", { type: "button", class: "stop-btn", title: "Stop (Esc)", onclick: () => stop() }, icon("stop", 13), "Stop");
  const header = h("div", { class: "chat-header", hidden: true },
    title,
    h("span", { class: "grow" }),
    h("button", { type: "button", class: "icon-btn chat-new-btn", title: "New conversation", "aria-label": "New conversation", onclick: () => commands.run("chat.new") }, icon("edit", 14)));
  const promptBar = h("div", { class: "prompt-bar" });
  const refBar = h("div", { class: "ref-bar", hidden: true });
  const autoBtn = h("button", { type: "button", class: "auto-btn", "aria-pressed": "false", onclick: () => toggleAuto() },
    icon("zap", 13),
    h("span", { class: "auto-label" }, "Auto"));
  const composerBar = h("div", { class: "composer-bar" },
    promptBar,
    h("span", { class: "grow" }),
    h("div", { class: "composer-right" }, where, modelSel, autoBtn, stopBtn, sendBtn));
  const composer = h("div", { class: "composer chat-composer" }, refBar, input, composerBar);
  const startersBar = h("div", { class: "starters" });
  const jump = h("button", { type: "button", class: "jump-latest", hidden: true, onclick: () => toEnd() }, icon("chevron_down", 13), "Latest");
  const nearBottom = () => list.scrollHeight - list.scrollTop - list.clientHeight < 160;
  // Whether to follow new content. Only the owner scrolling up ends it: content that has just arrived, such as a tall
  // approval card, also leaves the list far from its end.
  let following = true;
  let lastTop = 0;
  list.addEventListener("scroll", () => {
    if (nearBottom()) following = true;
    else if (list.scrollTop < lastTop) following = false;
    lastTop = list.scrollTop;
    jump.hidden = following;
  });
  const chatFoot = h("div", { class: "chat-foot" }, composer, startersBar);
  const chatRoot = h("div", { class: "chat main-chat" }, header, list, h("div", { class: "jump-wrap" }, jump), chatFoot);
  el.append(chatRoot);
  // The panel or the message box changed size, or a hidden chat is shown again. The next frame has the new padding.
  const resized = new ResizeObserver(() => requestAnimationFrame(scroll));
  resized.observe(list);
  resized.observe(chatFoot);
  ctx.onClose(() => resized.disconnect());

  const needsModel = () => !!state.models.saved && !Object.keys(state.models.saved).length;

  function syncStage() {
    const emptyPrompt = !needsModel() && !!list.querySelector(".chat-empty:not(.setup)");
    chatRoot.classList.toggle("is-empty", emptyPrompt);
    header.hidden = !conv?.id || emptyPrompt;
    startersBar.hidden = !emptyPrompt;
  }

  function drawStarters() {
    if (needsModel()) {
      clear(startersBar);
      return;
    }
    const pills = STARTERS
      .filter(([app]) => !app || state.panels?.[app])
      .map(([, glyph, text, label]) =>
        h("button", { type: "button", class: "starter", title: text, onclick: () => send(text) },
          icon(glyph, 13),
          h("span", { class: "starter-title" }, label)));
    if (state.panels?.today && !document.querySelector(".panel-today")) {
      pills.push(
        h("button", { type: "button", class: "starter today-jump-btn", onclick: () => emit("open-app", "today") },
          icon("sun", 13),
          h("span", { class: "starter-title" }, "Today overview")),
      );
    }
    startersBar.replaceChildren(...pills);
  }

  function drawRefs() {
    const refs = panels.pinnedRefs();
    refBar.hidden = !refs.length;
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
    composer.classList.toggle("has-text", !!input.value.trim());
    saveDraft();
  }

  // Unsent text is kept per conversation, and across reloads.
  let draftKey = state.conversation || "new";
  function saveDraft() {
    const drafts = loadLocal("drafts", {});
    if (input.value) drafts[draftKey] = input.value;
    else delete drafts[draftKey];
    saveLocal("drafts", drafts);
  }
  function showDraft(id) {
    draftKey = id || "new";
    input.value = loadLocal("drafts", {})[draftKey] || "";
    closeAtMenu();
    resizeInput();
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
    // Up in an empty box brings back the last thing asked.
    if (e.key === "ArrowUp" && !input.value) {
      const last = lastAsked();
      if (last) { e.preventDefault(); fillInput(last); }
    }
  });
  input.addEventListener("input", () => { resizeInput(); updateAtMenu(); });
  input.addEventListener("blur", () => setTimeout(closeAtMenu, 120));
  ctx.onClose(closeAtMenu);

  function fillInput(text) {
    input.value = text;
    resizeInput();
    input.focus();
    input.setSelectionRange(text.length, text.length);
  }

  function loadPrompt(p) {
    fillInput(p.text);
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
      else if (e.key === "Tab") trapFocus(form, e);
    });
    document.querySelectorAll(".bar-overlay.closing").forEach((x) => x.remove());
    modalOverlay = h("div", { class: "bar-overlay", onpointerdown: (e) => { if (e.target === modalOverlay) close(); } }, form);
    document.body.append(modalOverlay);
    (prefill ? titleInp : textArea).focus();
  }

  function drawPrompts() {
    const saved = state.prefs?.prompts || [];
    clear(promptBar);
    promptBar.classList.toggle("is-empty", !saved.length);
    for (const p of saved) {
      promptBar.append(
        h("span", { class: "prompt-chip", "data-prompt": p.id },
          h("button", { type: "button", class: "prompt-load", title: p.text, onclick: () => loadPrompt(p) }, p.title),
          h("button", { type: "button", class: "prompt-action prompt-edit", title: "Edit saved prompt", "aria-label": "Edit saved prompt",
            onclick: () => openPromptModal(p) }, icon("edit", 11)),
          h("button", { type: "button", class: "prompt-action prompt-del", title: "Remove saved prompt", "aria-label": "Remove saved prompt",
            onclick: () => savePrompts(saved.filter((x) => x.id !== p.id)).catch((e) => emit("toast", { text: e.message, error: true })) }, icon("x", 11))),
      );
    }
    promptBar.append(
      h("button", { type: "button", class: "prompt-add", title: "Save a reusable prompt", onclick: () => openPromptModal() },
        icon("plus", 12), saved.length ? "Prompt" : "Save prompt"),
    );
    if (!saved.length) {
      promptBar.append(
        h("span", { class: "composer-hints", "aria-hidden": "true" },
          h("kbd", {}, "@"), " context · ", h("kbd", {}, "/"), " skills"),
      );
    }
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
    if (following) toEnd();
    else jump.hidden = nearBottom();
  }

  function toEnd() {
    following = true;
    list.scrollTop = list.scrollHeight;
    lastTop = list.scrollTop;
    jump.hidden = true;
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
    where.replaceChildren(cloud ? h("span", { class: "cloud-badge", title: "This conversation uses a cloud model or agent backend" }, icon("cloud", 12), "cloud") : "");
  }

  // Auto-approve: actions in this chat run without a card, even after reading mail, pages or files.
  let pendingAuto = false;   // chosen in a new chat, before it is saved
  function drawAuto() {
    const on = conv ? !!conv.auto_approve : pendingAuto;
    autoBtn.classList.toggle("on", on);
    autoBtn.setAttribute("aria-pressed", String(on));
    autoBtn.title = on ? "Auto-approve is on: actions in this chat run without asking, even after reading mail, pages or files. Click to turn off."
      : "Auto-approve is off: actions wait for your approval. Click to turn on.";
  }

  async function toggleAuto() {
    let on;
    if (!conv) { on = pendingAuto = !pendingAuto; }
    else {
      try {
        const c = await api.patch(`/api/conversations/${conv.id}`, { auto_approve: !conv.auto_approve });
        on = conv.auto_approve = c.auto_approve;
      } catch (e) { emit("toast", { text: e.message, error: true }); return; }
    }
    drawAuto();
    emit("toast", { text: on ? "Auto-approve on for this chat." : "Auto-approve off." });
  }

  async function setModel(id) {
    if (!conv) return;
    await api.patch(`/api/conversations/${conv.id}`, { model: id });
    await load(conv.id);
  }

  function copyBtn(text, cls) {
    return h("button", { type: "button", class: `icon-btn ${cls}`, title: "Copy", "aria-label": "Copy", onclick: async () => {
      try { await navigator.clipboard.writeText(text); emit("toast", { text: "Copied." }); }
      catch { emit("toast", { text: "This browser did not allow copying.", error: true }); }
    } }, icon("copy", 13));
  }

  // Copy buttons on a finished reply and on each of its code blocks.
  function addCopy(wrap, bubble, text) {
    for (const pre of bubble.querySelectorAll("pre")) pre.append(copyBtn(pre.textContent, "code-copy"));
    wrap.append(h("div", { class: "msg-actions" }, copyBtn(text, "msg-copy")));
    return wrap;
  }

  function msgEl(role, content, data) {
    if (role === "user") {
      const act = (title, glyph, run) => h("button", { type: "button", class: "icon-btn", title, "aria-label": title, onclick: run }, icon(glyph, 13));
      return h("div", { class: "msg user" }, h("div", { class: "bubble" }, content),
        h("div", { class: "msg-actions" }, act("Edit and send again", "edit", () => fillInput(content)), act("Ask again", "refresh", () => send(content))));
    }
    const bubble = data?.view ? h("div", { class: "bubble has-view" }, viewEl(data.view, ownerCall, data.ran)) : h("div", { class: "bubble md", html: md(content) });
    return addCopy(h("div", { class: "msg assistant", "data-text": content }, bubble), bubble, content);
  }

  // A button in a view, or a form: run the app tool as the owner and show it like any other tool call.
  async function ownerCall(tool, args, formMessage) {
    if (!conv || running()) {
      emit("toast", { text: "Wait for the current answer to finish.", error: true });
      throw new Error("busy");
    }
    let r;
    try { r = await api.post(`/api/conversations/${conv.id}/call`, { tool, args, form_message: formMessage || null }); }
    catch (e) { emit("toast", { text: e.message, error: true }); throw e; }
    clearChoices();
    const chip = toolChip(r.name, r.args, "done");
    setToolResult(chip, true, r.content, r.undo);
    list.append(chip);
    if (r.text) list.append(msgEl("assistant", r.text, { view: r.view }));
    syncStage();
    scroll();
    return r;
  }

  function formFor(form, message) {
    const ref = { message };
    const el = formEl(form, (tool, args) => ownerCall(tool, args, ref.message));
    el.ref = ref;
    return el;
  }

  // Replies offered under the last answer when it ends in a question with a short list of options.
  function clearChoices() { for (const c of list.querySelectorAll(".choices")) c.remove(); }
  function offerChoices() {
    clearChoices();
    const last = list.lastElementChild;
    if (running() || !last?.matches(".msg.assistant") || last.querySelector(".has-view")) return;
    const items = choicesFrom(last.dataset.text || "");
    if (items.length) last.append(choicesEl(items, (t) => send(t)));
  }

  function lastAsked() {
    return [...list.querySelectorAll(".msg.user .bubble")].pop()?.textContent || "";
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

  function setToolResult(chip, ok, content, undo, view, ran) {
    chip.classList.remove("running");
    chip.classList.add(ok ? "ok" : "fail");
    chip.append(view ? h("div", { class: "tool-view" }, viewEl(view, ownerCall, ran)) : h("pre", { class: "tool-result" }, content || ""));
    if (undo) chip.querySelector("summary").append(undoBtn(undo));
  }

  function undoBtn(id) {
    const b = h("button", { class: "undo-btn", title: "Undo", onclick: async (e) => {
      e.preventDefault();
      try { const r = await api.post("/api/undo", { id }); b.replaceWith(h("span", { class: "undone" }, "undone")); emit("toast", { text: `Undid: ${r.undone}` }); }
      catch (err) { emit("toast", { text: err.message, error: true }); }
    } }, icon("undo", 12), "Undo");
    return b;
  }

  function cardEl(card) {
    const d = card.detail || {};
    const done = card.status !== "waiting";
    const el = h("div", { class: `card ${card.status}`, "data-card": card.id },
      done ? null : h("div", { class: "card-kicker" }, icon("bell", 12), "Needs your approval"),
      ...cardContent(card),
      done ? h("div", { class: "card-status" }, card.auto ? "auto-approved" : card.status) : h("div", { class: "card-actions" },
        h("button", { class: "primary", onclick: () => resolve(card.id, true) }, "Approve ", h("kbd", {}, keys.describe("approval.approve"))),
        h("button", { onclick: () => resolve(card.id, false) }, "Deny"),
        card.untrusted?.length || d.once ? null : h("button", { class: "ghost", title: "Always allow this tool", onclick: () => resolve(card.id, true, true) }, "Always allow")));
    return el;
  }

  async function resolve(id, approved, always = false) {
    try { await api.post(`/api/approvals/${id}`, { approved, always }); } catch (e) { emit("toast", { text: e.message, error: true }); }
  }

  function renderMessages(msgs) {
    clear(list);
    const chips = new Map();
    // Buttons the owner pressed later in the conversation show as done.
    const pressed = msgs.flatMap((m, i) => (m.data?.by === "owner" ? m.data.tool_calls.map((c) => [i, callKey(c.name, c.arguments)]) : []));
    const ranAfter = (i) => (a) => pressed.some(([j, k]) => j > i && k === callKey(a.tool, a.args));
    for (const [i, m] of msgs.entries()) {
      const d = m.data || {};
      if (m.role === "user") list.append(msgEl("user", m.content));
      else if (m.role === "assistant" && d.tool_calls) {
        if (m.content) list.append(msgEl("assistant", m.content));
        for (const c of d.tool_calls) { const chip = toolChip(c.name, c.arguments, "done"); chips.set(c.id, chip); list.append(chip); }
      } else if (m.role === "tool") {
        const chip = chips.get(d.tool_call_id);
        if (chip) setToolResult(chip, d.ok !== false, m.content, null, d.view, ranAfter(i));
      } else if (m.role === "assistant") {
        if (m.content) list.append(msgEl("assistant", m.content, { ...d, ran: ranAfter(i) }));
        if (d.form) {
          const f = formFor(d.form, m.id);
          if (d.form_done) { f.classList.add("acted"); for (const x of f.querySelectorAll("input, button")) x.disabled = true; }
          list.append(f);
        }
        if (d.notice) list.append(h("div", { class: "notice" }, d.notice));
      }
    }
    if (!msgs.length) list.append(emptyEl());
    drawStarters();
    syncStage();
    offerChoices();
  }

  // What an empty conversation shows: the first-run model setup until there is a model.
  function emptyEl() {
    if (!needsModel()) {
      return h("div", { class: "chat-empty" },
        h("h2", {}, "What can I help with?"));
    }
    const holder = h("div");
    const toast = (text, error) => emit("toast", { text, error });
    api.get("/api/settings").then((settings) => holder.append(modelForm({ settings, onError: toast,
      onSaved: () => toast("Model added. You can start chatting.") }))).catch((e) => toast(e.message, true));
    return h("div", { class: "chat-empty setup" },
      h("h2", {}, "Connect a model"),
      h("p", {}, "Atomic needs a model before it can answer. Use one on this computer, or a cloud service with your own key."),
      holder);
  }

  // Swap the setup screen in or out, without wiping a half-filled form.
  function refreshEmpty() {
    const empty = list.querySelector(".chat-empty");
    if (empty && empty.classList.contains("setup") !== needsModel()) empty.replaceWith(emptyEl());
    drawStarters();
    syncComposer();
    syncStage();
  }

  // Nothing can be sent before a model is connected, so the box says so and the prompt row is hidden.
  function syncComposer() {
    const none = needsModel();
    input.disabled = none;
    sendBtn.disabled = none;
    input.placeholder = none ? "Connect a model above to start chatting" : "Ask Atomic…";
    promptBar.hidden = none;
    composer.classList.toggle("no-model", none);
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
        if (!live.attached) { list.querySelector(".chat-empty")?.remove(); list.append(live.wrap); live.attached = true; syncStage(); }
        live.bubble.innerHTML = md(live.text);
        break;
      case "tool_start": {
        list.querySelector(".chat-empty")?.remove();
        if (live.attached && live.text.trim()) { live.bubble.classList.remove("streaming"); startLive(); }
        else if (live.attached) { live.wrap.remove(); live.attached = false; live.text = ""; }
        const chip = toolChip(ev.name, ev.args, "running");
        live.tools.set(ev.id, chip);
        list.append(chip);
        syncStage();
        break;
      }
      case "tool_end": {
        const chip = live.tools.get(ev.id);
        if (chip) setToolResult(chip, ev.ok, ev.content, ev.undo, ev.view);
        break;
      }
      case "view":
        for (const chip of live.tools.values()) chip.querySelector(".tool-view")?.remove();   // it is the answer now
        live.bubble.className = "bubble has-view";
        live.bubble.replaceChildren(viewEl(ev.view, ownerCall));
        live.view = true;
        break;
      case "form":
        live.form = formFor(ev.form, null);
        break;
      case "approval":
        list.querySelector(".chat-empty")?.remove();
        list.append(cardEl(ev.card));
        syncStage();
        break;
      case "untrusted":
        break;
      case "notice":
        list.append(h("div", { class: "notice" }, ev.text));
        break;
      case "done":
        if (live.attached) { live.bubble.classList.remove("streaming"); addCopy(live.wrap, live.bubble, live.text); live.wrap.dataset.text = live.text; }
        else if (ev.answer) { list.querySelector(".chat-empty")?.remove(); list.append(msgEl("assistant", ev.answer, { view: ev.view })); }
        if (live.form) { live.form.ref.message = ev.message; list.append(live.form); }
        live = null;
        syncStage();
        break;
    }
    showThinking();
    scroll();
  }

  async function load(id) {
    if ((id || "new") !== draftKey) showDraft(id);
    if (!id) {
      conv = null;
      title.textContent = "New conversation";
      title.classList.remove("editable");
      title.removeAttribute("title");
      renderMessages([]);
      drawAuto();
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
    title.classList.add("editable");
    title.title = "Click to rename conversation";
    renderMessages(conv.messages);
    drawAuto();
    live = null;
    if (conv.run && conv.run.status === "running") {
      state.running[conv.id] = { run: conv.run.id };
      for (const ev of conv.run.events) apply(ev);
    }
    // Cards still waiting in this conversation (for example from a scheduled job).
    for (const card of state.approvals.filter((c) => c.conversation === conv.id && c.status === "waiting")) {
      if (!list.querySelector(`[data-card="${card.id}"]`)) {
        list.querySelector(".chat-empty")?.remove();
        list.append(cardEl(card));
      }
    }
    syncStage();
    fillModels();
    setBusy();
    toEnd();
  }

  // Sends what is typed, or `given` text, which leaves the message box alone.
  async function send(given) {
    const typed = given === undefined;
    const text = (typed ? input.value : given).trim();
    if (!text) return;
    if (running()) {
      if (!typed) {
        fillInput(input.value ? `${input.value}\n${text}` : text);
        emit("toast", { text: "Still working. Your question is in the message box." });
      }
      return;
    }
    const kept = typed ? "" : input.value;
    let bubble = null;
    let refs = [];
    try {
      if (!state.conversation) {
        const c = await api.post("/api/conversations", { project: state.project, auto_approve: pendingAuto });
        pendingAuto = false;
        state.conversation = c.id;
        if (typed) { input.value = ""; saveDraft(); }   // it moves out of the "new" draft
        emit("conversation-changed", c.id);
        await load(c.id);
        if (!typed && kept) fillInput(kept);
      }
      list.querySelector(".chat-empty")?.remove();
      clearChoices();
      bubble = msgEl("user", text);
      list.append(bubble);
      syncStage();
      if (typed) { input.value = ""; resizeInput(); }
      state.running[conv.id] = { run: null };
      setBusy();
      live = null;
      toEnd();
      const screen = panels.screen();
      refs = panels.pinnedRefs();
      panels.clearPins();
      await api.post(`/api/conversations/${conv.id}/send`, { text, screen, project: state.project });
    } catch (e) {
      delete state.running[conv?.id];
      setBusy();
      bubble?.remove();
      if (!list.children.length) list.append(emptyEl());
      syncStage();
      if (typed && !input.value) fillInput(text);
      for (const r of refs) panels.pin(r.id);
      emit("toast", { text: e.message, error: true });
    }
  }

  async function stop() {
    if (conv) await api.post(`/api/conversations/${conv.id}/stop`).catch(() => {});
  }

  ctx.on("server:run", (m) => { if (conv && m.conversation === conv.id) apply(m.event); });
  ctx.on("server:run_done", (m) => {
    if (conv && m.conversation === conv.id) {
      setBusy();
      api.get(`/api/conversations/${conv.id}`).then((c) => {
        conv = c;
        title.textContent = c.title || "New conversation";
        title.classList.add("editable");
        title.title = "Click to rename conversation";
        syncStage();
        fillModels();
        drawAuto();
      }).catch(() => {});
    }
  });
  ctx.on("running-changed", () => { setBusy(); offerChoices(); });
  ctx.on("server:approval_done", (m) => {
    const card = list.querySelector(`[data-card="${m.id}"]`);
    if (card) {
      card.className = `card ${m.status}`;
      card.querySelector(".card-kicker")?.remove();
      card.querySelector(".card-actions")?.replaceWith(h("div", { class: "card-status" }, m.status));
    }
  });
  ctx.on("server:approval", (m) => {
    if (conv && m.card.conversation === conv.id && !m.card.run && !list.querySelector(`[data-card="${m.card.id}"]`)) {
      list.querySelector(".chat-empty")?.remove();
      list.append(cardEl(m.card));
      syncStage();
      scroll();
    }
  });
  ctx.on("conversation-changed", (id) => load(id));
  ctx.on("models-changed", () => { fillModels(); refreshEmpty(); });
  syncComposer();
  ctx.on("prefs-changed", drawPrompts);
  ctx.on("refs-changed", drawRefs);
  ctx.on("server:prefs", (m) => { if (m?.prefs) state.prefs = m.prefs; drawPrompts(); });
  ctx.on("layout-rendered", () => drawStarters());
  ctx.on("chat-focus", () => input.focus());
  ctx.on("chat-stop", () => stop());

  ctx.expose({
    refresh: () => load(state.conversation),
    current: () => "",
    sendText: (text) => send(text),
  });

  drawPrompts();
  drawRefs();
  drawStarters();
  showDraft(state.conversation);
  load(state.conversation);
  setTimeout(() => input.focus(), 50);
}

export function current() {
  return "";
}
