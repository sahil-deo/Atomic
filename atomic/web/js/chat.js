// The chat panel: the open conversation, live run progress, approval cards and the composer.

import { api } from "./api.js";
import * as commands from "./commands.js";
import { h, clear, icon } from "./dom.js";
import { md } from "./markdown.js";
import * as panels from "./panels.js";
import { state, emit } from "./store.js";

export function render(el, ctx) {
  let conv = null;        // the loaded conversation
  let live = null;        // {bubble, text, tools: Map} for the run being streamed
  const list = h("div", { class: "chat-list" });
  const title = h("span", { class: "chat-title" }, "New conversation");
  const modelSel = h("select", { class: "chat-model", title: "Model for this conversation", onchange: () => setModel(modelSel.value) });
  const where = h("span", { class: "chat-where" });
  const input = h("textarea", { class: "chat-input", rows: 1, placeholder: "Ask Atomic…", "aria-label": "Message" });
  const sendBtn = h("button", { class: "send-btn", title: "Send (Enter)", onclick: () => send() }, icon("send", 16));
  const stopBtn = h("button", { class: "stop-btn", title: "Stop (Esc)", onclick: () => stop() }, icon("stop", 14), "Stop");
  const header = h("div", { class: "chat-header" }, title, h("span", { class: "grow" }), where, modelSel,
    h("button", { class: "icon-btn", title: "New conversation", onclick: () => commands.run("chat.new") }, icon("plus", 16)));
  const composer = h("div", { class: "composer" }, input, stopBtn, sendBtn);
  el.append(h("div", { class: "chat" }, header, list, composer));

  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  input.addEventListener("input", () => { input.style.height = "auto"; input.style.height = `${Math.min(input.scrollHeight, 220)}px`; });

  function running() {
    return !!(conv && state.running[conv.id]);
  }

  function setBusy() {
    composer.classList.toggle("busy", running());
  }

  function scroll() {
    const near = list.scrollHeight - list.scrollTop - list.clientHeight < 160;
    if (near) list.scrollTop = list.scrollHeight;
  }

  function fillModels() {
    clear(modelSel);
    const saved = state.models.saved || {};
    const eff = conv?.effective_model;
    for (const [id, m] of Object.entries(saved)) {
      modelSel.append(h("option", { value: id, selected: id === eff }, `${id}${m.local ? "" : " (cloud)"}`));
    }
    const cloud = conv && !conv.local;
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
    const chip = h("details", { class: `tool ${status}` },
      h("summary", {}, h("span", { class: "tool-dot" }), h("code", {}, name), h("span", { class: "tool-args" }, short(args))));
    return chip;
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
      h("div", { class: "card-title" }, h("span", { class: `effect effect-${card.effect}` }, card.effect), card.text),
      d.diff ? h("pre", { class: "diff" }, ...d.diff.split("\n").map((l) => h("span", { class: l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "" }, l + "\n"))) : null,
      d.command ? h("pre", { class: "cmd" }, d.command) : null,
      d.warnings?.length ? h("ul", { class: "card-warn" }, ...d.warnings.map((w) => h("li", {}, w))) : null,
      d.body ? h("pre", { class: "card-body" }, d.body) : null,
      d.fields ? h("dl", { class: "card-fields" }, ...Object.entries(d.fields).flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, String(v))])) : null,
      card.untrusted?.length ? h("div", { class: "card-untrusted" }, "This request read content from outside: ",
        card.untrusted.map((u) => u.what).join("; ")) : null,
      done ? h("div", { class: "card-status" }, card.status) : h("div", { class: "card-actions" },
        h("button", { class: "primary", onclick: () => resolve(card.id, true) }, "Approve ", h("kbd", {}, "⌘↵")),
        h("button", { onclick: () => resolve(card.id, false) }, "Deny"),
        card.untrusted?.length ? null : h("button", { class: "ghost", title: "Always allow this tool", onclick: () => resolve(card.id, true, true) }, "Always allow")));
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
    if (!msgs.length) list.append(h("div", { class: "chat-empty" }, h("h2", {}, "What can I do for you?"),
      h("p", {}, "Ask about your reminders, files, mail or calendar, or ask me to rearrange the screen.")));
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
      input.style.height = "auto";
      state.running[conv.id] = { run: null };
      setBusy();
      live = null;
      list.scrollTop = list.scrollHeight;
      await api.post(`/api/conversations/${conv.id}/send`, { text, screen: panels.screen() });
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
      card.querySelector(".card-actions")?.replaceWith(h("div", { class: "card-status" }, m.status));
    }
  });
  ctx.on("server:approval", (m) => {
    if (conv && m.card.conversation === conv.id && !m.card.run && !list.querySelector(`[data-card="${m.card.id}"]`)) list.append(cardEl(m.card));
  });
  ctx.on("conversation-changed", (id) => load(id));
  ctx.on("models-changed", fillModels);
  ctx.on("chat-focus", () => input.focus());
  ctx.on("chat-stop", () => stop());

  load(state.conversation);
  setTimeout(() => input.focus(), 50);
}

export function current() {
  return "";
}
