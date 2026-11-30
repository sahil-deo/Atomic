// Boot: loads state, draws the shell (top bar, sidebar, workspace, status bar), registers the core commands.

import { api } from "./api.js";
import * as bar from "./commandbar.js";
import * as commands from "./commands.js";
import { h, clear, fill, icon, timeAgo } from "./dom.js";
import * as keys from "./keys.js";
import * as layout from "./layout.js";
import * as panels from "./panels.js";
import { state, on, emit, connect, load as loadLocal, save as saveLocal } from "./store.js";
import { applyPrefs, watchSystem } from "./theme.js";

const topbar = h("header", { class: "topbar" });
const sidebar = h("aside", { class: "sidebar" });
const workspace = h("main", { class: "workspace" });
const statusbar = h("footer", { class: "statusbar" });
const toasts = h("div", { class: "toasts", "aria-live": "polite" });
let conversations = [];

document.body.append(topbar, h("div", { class: "middle" }, sidebar, workspace), statusbar, toasts);
layout.mountLayout(workspace);

// toasts

function toast({ text, action }) {
  const t = h("div", { class: "toast" }, h("span", {}, text), action ? h("button", { onclick: () => { action.run(); t.remove(); } }, action.label) : null);
  toasts.append(t);
  setTimeout(() => t.remove(), action ? 8000 : 5000);
}
on("toast", toast);

// top bar

function drawTopbar() {
  const pins = (state.prefs?.pins || []).map((id) => commands.get(id)).filter(Boolean);
  const proj = state.projects.find((p) => p.id === state.project);
  fill(topbar,
    h("button", { class: "icon-btn", title: "Toggle sidebar", onclick: () => commands.run("sidebar.toggle") }, icon("menu", 16)),
    h("span", { class: "brand" }, "Atomic"),
    h("button", { class: "proj-switch", title: "Switch project", onclick: () => commands.run("project.switch") }, proj ? proj.name : "No project"),
    h("span", { class: "grow" }),
    ...pins.map((c) => h("button", { class: "pin", onclick: () => commands.run(c.id) }, c.title)),
    h("button", { class: "bar-btn", onclick: () => bar.open() }, icon("search", 14), "Commands", h("kbd", {}, keys.describe("bar.open"))),
    h("button", { class: "icon-btn", title: "Settings", onclick: () => commands.run("settings.open") }, icon("gear", 16)));
}

// sidebar: conversations of the current project

async function loadConversations() {
  conversations = await api.get("/api/conversations").catch(() => []);
  drawSidebar();
}

function drawSidebar() {
  const mine = conversations.filter((c) => (c.project || null) === (state.project || null));
  fill(sidebar,
    h("button", { class: "new-chat", onclick: () => commands.run("chat.new") }, icon("plus", 14), "New conversation"),
    h("div", { class: "side-label" }, "Conversations"),
    h("ul", { class: "conv-list" }, ...mine.map((c) => {
      const run = state.running[c.id];
      const waiting = state.approvals.some((a) => a.conversation === c.id && a.status === "waiting");
      return h("li", { class: `${c.id === state.conversation ? "active" : ""}`, onclick: () => openConversation(c.id) },
        h("span", { class: "conv-title" }, c.title || "New conversation"),
        waiting ? h("span", { class: "badge wait", title: "Waiting for your approval" }, "approve") : run ? h("span", { class: "spinner", title: "Working" }) : h("span", { class: "conv-time" }, timeAgo(c.updated)),
        h("button", { class: "icon-btn conv-del", title: "Delete conversation", onclick: (e) => { e.stopPropagation(); deleteConversation(c.id); } }, icon("x", 12)));
    })),
    mine.length ? null : h("p", { class: "side-empty" }, "No conversations yet."));
}

async function deleteConversation(id) {
  await api.del(`/api/conversations/${id}`);
  if (state.conversation === id) { state.conversation = null; emit("conversation-changed", null); }
}

function openConversation(id) {
  const c = conversations.find((x) => x.id === id);
  if (c && (c.project || null) !== (state.project || null)) setProject(c.project || null, { keepConversation: true });
  state.conversation = id;
  saveLocal("conversation", id);
  emit("conversation-changed", id);
  drawSidebar();
}

function drawStatus(text) {
  const running = Object.keys(state.running).length;
  fill(statusbar,
    h("span", { class: "status-dot" + (state.connected ? " on" : "") }), h("span", {}, state.connected ? "Connected" : "Reconnecting…"),
    running ? h("span", {}, ` · ${running} running`) : null, h("span", { class: "grow" }),
    h("span", { class: "leader-hint" }, text || ""));
}
on("leader", (seq) => drawStatus(seq === null ? "" : `Leader ${seq}…`));

// projects

async function setProject(pid, { keepConversation = false } = {}) {
  state.project = pid;
  saveLocal("project", pid);
  if (!keepConversation) { state.conversation = null; emit("conversation-changed", null); }
  drawTopbar();
  drawSidebar();
  const proj = state.projects.find((p) => p.id === pid);
  if (proj?.layout && !keepConversation) {
    await api.post("/api/layouts", { open: proj.layout }).catch((e) => toast({ text: e.message }));
  }
}

// commands

function focusedPanel(args) {
  return args?.panel || state.focus;
}

function registerCore() {
  const R = (id, title, run, extra = {}) => commands.register({ id, title, run, ...extra });
  R("bar.open", "Open the command bar", () => bar.open());
  R("chat.new", "New conversation", () => { state.conversation = null; saveLocal("conversation", null); emit("conversation-changed", null); drawSidebar(); emit("chat-focus"); });
  R("chat.focus", "Focus the chat", () => emit("chat-focus"));
  R("chat.stop", "Stop the running request", () => emit("chat-stop"), { when: () => !!state.running[state.conversation] && !document.querySelector(".bar-overlay") });
  commands.register({ id: "chat.open", title: "Open a conversation", hidden: true, run: (args) => args?.id && openConversation(args.id) });
  R("chat.switch", "Switch conversation", async () => {
    const v = await bar.pick("Conversation", conversations.map((c) => ({ label: c.title || "New conversation", hint: timeAgo(c.updated), value: c.id })));
    if (v) openConversation(v);
  });
  R("approval.approve", "Approve the waiting card", () => answerCard(true), { when: () => !!waitingCard() });
  R("approval.deny", "Deny the waiting card", () => answerCard(false), { when: () => !!waitingCard() });
  R("edit.undo", "Undo the last change", async () => {
    const r = await api.post("/api/undo", {});
    toast({ text: `Undid: ${r.undone}` });
  }, { when: (e) => !e || !e.target.closest?.("input, textarea, [contenteditable]") });
  R("sidebar.toggle", "Show or hide the sidebar", () => {
    const hidden = new Set(state.prefs.hidden || []);
    hidden.has("sidebar") ? hidden.delete("sidebar") : hidden.add("sidebar");
    return api.put("/api/prefs", { hidden: [...hidden] });
  });
  R("theme.toggle", "Switch light and dark", () => {
    const dark = document.documentElement.dataset.theme === "dark";
    return api.put("/api/prefs", { theme: { mode: dark ? "light" : "dark" } });
  });
  R("settings.open", "Open settings", () => openPanel("settings"));
  R("panel.open", "Open a panel", async () => {
    const items = Object.entries(state.panels).map(([id, name]) => ({ label: name, value: id }));
    const v = await bar.pick("Panel to open", items);
    if (v) await openPanel(v);
  });
  R("panel.close", "Close the focused panel", (args) => api.post("/api/layout/op", { op: "close", args: { panel: focusedPanel(args) } }));
  R("panel.maximize", "Maximise or restore the focused panel", (args) => {
    const id = focusedPanel(args);
    return api.post("/api/layout/op", { op: "maximize", args: { panel: state.layout.maximized ? null : id } });
  });
  R("panel.move", "Move the focused panel", async () => {
    const where = await bar.pick("Move to", ["left", "right", "top", "bottom", "floating"].map((w) => ({ label: w, value: w })));
    if (where) await api.post("/api/layout/op", { op: "move", args: { panel: state.focus, where } });
  });
  R("layout.save", "Save the layout", async () => {
    const name = await bar.pick("Name for this layout", [], { allowText: true });
    if (name?.text) { await api.post("/api/layouts", { name: name.text, project: state.project, conversation: state.conversation }); toast({ text: `Saved the layout as ${name.text}.` }); }
  });
  R("layout.open", "Open a saved layout", async () => {
    const v = await bar.pick("Layout", state.layouts.map((l) => ({ label: l.name, value: l.name })));
    if (v) {
      const l = await api.post("/api/layouts", { open: v });
      if (l.conversation) openConversation(l.conversation);
    }
  });
  R("layout.delete", "Delete a saved layout", async () => {
    const v = await bar.pick("Layout to delete", state.layouts.map((l) => ({ label: l.name, value: l.name })));
    if (v) await api.del("/api/layouts", { name: v });
  });
  R("layout.reset", "Reset the layout", () => api.put("/api/layout", { layout: { root: { type: "split", dir: "row", children: [{ type: "panel", app: "chat" }] }, floating: [] }, label: "Reset the layout" }));
  R("project.switch", "Switch project", async () => {
    const items = [{ label: "No project", value: "__none__" }, ...state.projects.map((p) => ({ label: p.name, value: p.id }))];
    const v = await bar.pick("Project", items);
    if (v) await setProject(v === "__none__" ? null : v);
  });
}

async function openPanel(app) {
  const existing = layout.leaves(state.layout).find((l) => l.app === app);
  if (existing) { state.focus = existing.id; return; }
  await api.post("/api/layout/op", { op: "open", args: { app, where: "right" } });
}

function waitingCard() {
  return state.approvals.find((c) => c.status === "waiting" && c.conversation === state.conversation) || state.approvals.find((c) => c.status === "waiting");
}

async function answerCard(approved) {
  const c = waitingCard();
  if (c) await api.post(`/api/approvals/${c.id}`, { approved });
}

// server events

function wireEvents() {
  on("connected", async () => { state.connected = true; drawStatus(); await refresh(); });
  on("disconnected", () => { state.connected = false; drawStatus(); });
  on("server:layout", (m) => { state.layout = m.layout; layout.render(m.layout); });
  on("server:layouts", async () => { state.layouts = await api.get("/api/layouts"); });
  on("server:prefs", (m) => { state.prefs = m.prefs; applyPrefs(m.prefs); drawTopbar(); });
  on("server:conversations", loadConversations);
  on("server:projects", async () => { state.projects = await api.get("/api/projects"); drawTopbar(); });
  on("server:settings", async () => { const s = await api.get("/api/state"); state.models = s.models; emit("models-changed"); });
  on("server:run_started", (m) => { state.running[m.conversation] = { run: m.run }; emit("running-changed"); drawSidebar(); drawStatus(); });
  on("server:run_done", (m) => { delete state.running[m.conversation]; emit("running-changed"); loadConversations(); drawStatus(); });
  on("server:approval", (m) => { state.approvals.push(m.card); drawSidebar(); if (m.card.conversation !== state.conversation) toast({ text: `Waiting for approval: ${m.card.text}`, action: { label: "Open", run: () => openConversation(m.card.conversation) } }); });
  on("server:approval_done", (m) => { state.approvals = state.approvals.filter((c) => c.id !== m.id); drawSidebar(); });
  on("server:notification", (m) => toast({ text: m.text ? `${m.title}: ${m.text}` : m.title }));
  on("server:undone", (m) => toast({ text: `Undid: ${m.label}` }));
  on("panel-focus", (id) => { state.focus = id; for (const [pid, inst] of panels.all()) inst.el.classList.toggle("focused", pid === id); });
  on("ask", async (text) => {
    emit("chat-focus");
    const input = document.querySelector(".chat-input");
    if (input) { input.value = text; input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); }
  });
  on("open-conversation", openConversation);
  on("conversation-changed", () => { drawSidebar(); loadConversations(); });
}

async function refresh() {
  const s = await api.get("/api/state");
  Object.assign(state, { apps: s.apps, panels: s.panels, layout: s.layout, layouts: s.layouts, prefs: s.prefs, projects: s.projects,
    models: s.models, approvals: s.approvals, running: s.running });
  if (state.project && !state.projects.some((p) => p.id === state.project)) state.project = null;
  applyPrefs(state.prefs);
  drawTopbar();
  layout.render(state.layout);
  await loadConversations();
  emit("models-changed");
  drawStatus();
}

async function boot() {
  state.project = loadLocal("project", null);
  state.conversation = loadLocal("conversation", null);
  registerCore();
  keys.install();
  wireEvents();
  watchSystem(() => state.prefs);
  await refresh().catch((e) => toast({ text: e.message }));
  api.post("/api/ui/commands", { ids: commands.ids() }).catch(() => {});
  connect();
  window.atomic = { state, commands, emit };   // for the smoke check and debugging
}

boot();
