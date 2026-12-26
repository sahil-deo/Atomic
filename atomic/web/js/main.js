// Boot: loads state, draws the shell (sidebar, workspace, status bar), registers the core commands.

import { api, setActor } from "./api.js";
import { cardContent } from "./cards.js";
import * as bar from "./commandbar.js";
import * as commands from "./commands.js";
import { closeMenus, h, clear, fill, icon, brandMark, trapFocus, timeAgo, uiPrompt, uiSelect } from "./dom.js";
import { install as installFx } from "./fx.js";
import { install as installGlass } from "./glass.js";
import * as keys from "./keys.js";
import * as layout from "./layout.js";
import * as panels from "./panels.js";
import * as settingsModal from "./settings.js";
import { canPlay, play } from "./sounds.js";
import { state, on, emit, connect, load as loadLocal, save as saveLocal } from "./store.js";
import { applyPrefs, watchSystem } from "./theme.js";
import { refitToolbars } from "./toolbar.js";
import { browseForProject, openProject, projects } from "./projects.js";
import { voice } from "./voice.js";
import { toggleVoice, voiceButton } from "./voice-ui.js";

const sidebar = h("aside", { class: "sidebar" });
const sidebarScrim = h("div", { class: "sidebar-scrim", "aria-hidden": "true", onclick: () => document.body.classList.remove("show-sidebar") });
const workspace = h("main", { class: "workspace" });
const statusbar = h("footer", { class: "statusbar" });
const stage = h("div", { class: "stage" }, workspace, statusbar);
const toasts = h("div", { class: "toasts", "aria-live": "polite" });
let conversations = [];
const deleting = new Map();   // conversation id -> timer; hidden, and deleted for good when the Undo toast is gone

document.body.append(h("div", { class: "shell" }, sidebar, sidebarScrim, stage), toasts);
layout.mountLayout(workspace);

// toasts

function toast({ text, action, error }) {
  let timer = null;
  const dismiss = () => {
    if (t.classList.contains("leaving")) return;
    clearTimeout(timer);
    t.classList.add("leaving");
    setTimeout(() => t.remove(), 220);
  };
  const t = h("div", {
    class: `toast${error ? " error" : ""}`,
    role: error ? "alert" : null,
    title: "Click to dismiss",
    onclick: (e) => {
      if (!e.target.closest("button")) dismiss();
    },
  },
  h("span", { class: "toast-text" }, text),
  action ? h("button", { type: "button", onclick: (e) => { e.stopPropagation(); action.run(); dismiss(); } }, action.label) : null,
  error ? h("button", { type: "button", class: "toast-close", "aria-label": "Dismiss", onclick: (e) => { e.stopPropagation(); dismiss(); } }, "×") : null);
  // The same error again replaces the one still showing.
  if (error) [...toasts.querySelectorAll(".toast.error")].filter((x) => x.firstChild.textContent === text).forEach((x) => x.remove());
  toasts.append(t);
  if (!error) timer = setTimeout(dismiss, action ? 8000 : 5000);
  return t;
}
on("toast", toast);

// notifications: the bell and its list

const bellCount = h("span", { class: "bell-count" });
const bell = h("button", { type: "button", class: "status-btn bell-btn", "aria-haspopup": "dialog", "aria-expanded": "false", onclick: () => toggleNotifications() }, icon("bell", 14), bellCount);
let notifPop = null;

const markNotifications = (op) => api.post("/api/notifications", { op }).catch((e) => toast({ text: e.message, error: true }));

function drawNotifications() {
  const unread = state.notifications.filter((n) => !n.read).length;
  const waiting = state.approvals.filter((c) => c.status === "waiting");
  // A waiting approval stays counted until it is answered, read or not.
  const count = unread + waiting.length;
  bellCount.textContent = count > 9 ? "9+" : String(count);
  bellCount.hidden = !count;
  bellCount.classList.toggle("wait", !!waiting.length);
  drawTitle();
  const label = ["Notifications", waiting.length ? `${waiting.length} waiting for approval` : "", unread ? `${unread} unread` : ""].filter(Boolean).join(", ");
  bell.title = label;
  bell.setAttribute("aria-label", label);
  if (!notifPop) return;
  const items = state.notifications;
  fill(notifPop.list, ...waiting.map(approvalItem), ...(items.length
    ? items.map((n) => h("div", { class: `notif-item${notifPop.fresh.has(n.id) ? " unread" : ""}` },
      h("div", { class: "notif-title" }, h("span", {}, n.title), h("span", { class: "notif-time" }, timeAgo(n.at))),
      n.text ? h("div", { class: "notif-text" }, n.text) : null))
    : waiting.length ? [] : [h("div", { class: "layout-empty" }, "No notifications.")]));
  notifPop.clear.hidden = !items.length;
  const permission = window.Notification?.permission;
  notifPop.allow.hidden = permission !== "default";
  notifPop.why.hidden = permission === "default" || permission === "granted";
  notifPop.why.textContent = permission === "denied"
    ? "Desktop notifications are blocked. Allow them for this site in your browser's settings."
    : "This browser cannot show desktop notifications.";
}

// Counts approvals waiting, and replies that finished while the tab was in the background.
let unseenRuns = 0;
function drawTitle() {
  const n = state.approvals.filter((c) => c.status === "waiting").length + unseenRuns;
  document.title = n ? `(${n}) Atomic` : "Atomic";
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) { unseenRuns = 0; drawTitle(); } });

// The browser only asks from a click. Reconnecting tells the server what this page can now do.
async function allowDesktop() {
  await Notification.requestPermission();
  if (Notification.permission === "granted") connect();
  drawNotifications();
}

// The tag is the same in every open page, so several of them still show one notification.
function showDesktop(m) {
  if (window.Notification?.permission !== "granted") return;
  // Our own sound replaces the system's; if this page may not play one yet, the system's is left on.
  const own = canPlay(m.sound);
  const n = new Notification(m.title, { body: m.text, tag: m.id, silent: own || m.sound === "none" });
  // Every open page gets this, so one of them takes the sound.
  if (own) navigator.locks.request(`sound-${m.id}`, { ifAvailable: true }, async (lock) => {
    if (!lock) return;
    play(m.sound);
    await new Promise((done) => setTimeout(done, 2000));
  });
  n.onclick = () => {
    window.focus();
    n.close();
    if (m.conversation) openApprovalPlace({ conversation: m.conversation });
    else if (state.panels[m.app]) openPanel(m.app);
  };
}

// Answered here with the same detail as in the chat. "Always allow" and the shortcuts stay with the chat card.
function approvalItem(card) {
  const answer = async (e, approved) => {
    const buttons = e.currentTarget.parentElement.querySelectorAll("button");
    buttons.forEach((b) => { b.disabled = true; });
    try { await api.post(`/api/approvals/${card.id}`, { approved }); }
    catch (err) { toast({ text: err.message, error: true }); buttons.forEach((b) => { b.disabled = false; }); }
  };
  return h("div", { class: "card waiting notif-card", "data-approval": card.id },
    ...cardContent(card),
    h("div", { class: "card-actions" },
      h("button", { type: "button", class: "primary", onclick: (e) => answer(e, true) }, "Approve"),
      h("button", { type: "button", onclick: (e) => answer(e, false) }, "Deny"),
      card.conversation && card.conversation !== "voice" ? h("button", { type: "button", class: "ghost", onclick: () => { closeNotifications(); openApprovalPlace(card); } }, "Open") : null));
}

function closeNotifications() {
  if (!notifPop) return;
  notifPop.cleanup();
  notifPop.el.remove();
  notifPop = null;
  bell.setAttribute("aria-expanded", "false");
}

function toggleNotifications() {
  if (notifPop) { closeNotifications(); return; }
  closeMenus(true);
  closeLayoutPop(true);
  const list = h("div", { class: "notif-list" });
  const clearBtn = h("button", { type: "button", onclick: () => markNotifications("clear") }, "Clear");
  const allowBtn = h("button", { type: "button", class: "ghost notif-allow", onclick: allowDesktop }, "Turn on desktop notifications");
  const why = h("div", { class: "notif-why" });
  const el = h("div", { class: "ui-menu layout-pop notif-pop up", role: "dialog", "aria-label": "Notifications" },
    h("div", { class: "layout-pop-head" }, "Notifications", clearBtn), list, allowBtn, why);
  document.body.append(el);
  const box = bell.getBoundingClientRect();
  el.style.bottom = `${window.innerHeight - box.top + 6}px`;
  el.style.right = `${Math.max(8, Math.min(window.innerWidth - box.right, window.innerWidth - el.offsetWidth - 8))}px`;
  const onDown = (e) => { if (!el.contains(e.target) && !bell.contains(e.target)) closeNotifications(); };
  const onKey = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      closeNotifications();
      bell.focus();
    } else trapFocus(el, e);
  };
  document.addEventListener("pointerdown", onDown, true);
  document.addEventListener("keydown", onKey, true);
  window.addEventListener("resize", closeNotifications);
  // "fresh" keeps what was unread highlighted while the list is open.
  notifPop = { el, list, clear: clearBtn, allow: allowBtn, why, fresh: new Set(state.notifications.filter((n) => !n.read).map((n) => n.id)), cleanup: () => {
    document.removeEventListener("pointerdown", onDown, true);
    document.removeEventListener("keydown", onKey, true);
    window.removeEventListener("resize", closeNotifications);
  } };
  bell.setAttribute("aria-expanded", "true");
  drawNotifications();
  if (notifPop.fresh.size) markNotifications("read");
}

const refreshBtn = h("button", {
  type: "button",
  class: "status-btn",
  title: "Refresh data",
  "aria-label": "Refresh data",
  onclick: async () => {
    refreshBtn.disabled = true;
    try { await refresh(); } catch (err) { toast({ text: err.message, error: true }); } finally { refreshBtn.disabled = false; }
  },
}, icon("refresh", 14));

// sidebar: conversations

async function loadConversations() {
  conversations = await api.get("/api/conversations").catch(() => []);
  drawSidebar();
}

const convFilter = h("input", { class: "conv-filter", type: "search", placeholder: "Search titles", "aria-label": "Search conversations", oninput: () => drawSidebar() });

async function renameConversation(c) {
  const title = (await uiPrompt({ title: "Rename conversation", value: c.title || "", confirmLabel: "Rename" }))?.trim();
  if (!title) return;
  try {
    await api.patch(`/api/conversations/${c.id}`, { title });
    await loadConversations();
    if (state.conversation === c.id) emit("conversation-changed", c.id);
  } catch (e) { toast({ text: e.message, error: true }); }
}

const SIDE_APPS = [
  ["today", "sun", "Today"],
  ["notes", "edit", "Notes"],
  ["gmail", "mail", "Mail"],
  ["gcal", "calendar", "Calendar"],
  ["reminders", "check", "To-dos"],
  ["code", "code", "Code"],
  ["automations", "layers", "Automations"],
];

function drawSidebar() {
  const here = conversations.filter((c) => !deleting.has(c.id));
  const q = convFilter.value.trim().toLowerCase();
  const mine = here.filter((c) => !q || (c.title || "New conversation").toLowerCase().includes(q));
  const typing = document.activeElement === convFilter;
  const openApps = new Set(layout.leaves(state.layout || { root: { type: "split", children: [] }, floating: [] }).map((l) => l.app));
  const openSideApp = (app) => {
    document.body.classList.remove("show-sidebar");
    openPanel(app).catch((e) => toast({ text: e.message, error: true }));
  };
  const navApps = SIDE_APPS.filter(([id]) => id === "automations" || state.panels?.[id]);
  fill(sidebar,
    h("div", { class: "side-head" },
      h("span", { class: "brand-wrap" }, brandMark(16), h("span", { class: "brand" }, "Atomic")),
      h("span", { class: "grow" }),
      h("button", { type: "button", class: "icon-btn", title: "Hide sidebar", "aria-label": "Toggle sidebar", onclick: () => commands.run("sidebar.toggle") }, icon("sidebar", 15))),
    h("button", { type: "button", class: "side-cmd-btn", onclick: () => { document.body.classList.remove("show-sidebar"); bar.open(); } },
      icon("search", 13),
      h("span", { class: "side-cmd-label" }, "Search…"),
      h("kbd", {}, keys.describe("bar.open"))),
    h("nav", { class: "side-nav", "aria-label": "Workspace" },
      h("button", { type: "button", class: "side-row new-chat", onclick: () => commands.run("chat.new") },
        icon("plus", 14), h("span", { class: "side-row-label" }, "New thread")),
      ...navApps.map(([id, glyph, label]) => h("button", {
        type: "button",
        class: `side-row side-${id}${openApps.has(id) ? " active" : ""}`,
        title: `Open ${label}`,
        onclick: () => openSideApp(id),
      },
      icon(glyph, 14),
      h("span", { class: "side-row-label" }, label),
      openApps.has(id) ? h("span", { class: "side-open-dot", "aria-hidden": "true" }) : null))),
    h("div", { class: "side-label" }, h("span", {}, "Recents"), here.length ? h("span", { class: "side-count" }, String(here.length)) : null),
    here.length || q ? convFilter : null,
    h("ul", { class: "conv-list" }, ...mine.map((c) => {
      const run = state.running[c.id];
      const waiting = state.approvals.some((a) => a.conversation === c.id && a.status === "waiting");
      return h("li", { class: `${c.id === state.conversation ? "active" : ""}`, onclick: () => openConversation(c.id) },
        h("span", { class: "conv-title" }, c.title || "New conversation"),
        waiting ? h("span", { class: "badge wait", title: "Waiting for your approval" }, "approve") : run ? h("span", { class: "spinner", title: "Working" }) : h("span", { class: "conv-time" }, timeAgo(c.updated)),
        h("button", { class: "icon-btn conv-rename", title: "Rename conversation", onclick: (e) => { e.stopPropagation(); renameConversation(c); } }, icon("edit", 12)),
        h("button", { class: "icon-btn conv-del", title: "Delete conversation", onclick: (e) => { e.stopPropagation(); deleteConversation(c.id); } }, icon("x", 12)));
    })),
    mine.length ? null : h("p", { class: "side-empty" }, q ? "No matches." : "No threads yet."));
  if (typing) convFilter.focus();
}

function deleteConversation(id) {
  const wasOpen = state.conversation === id;
  const title = conversations.find((c) => c.id === id)?.title || "New conversation";
  deleting.set(id, setTimeout(async () => {
    try { await api.del(`/api/conversations/${id}`); } catch (e) { toast({ text: e.message, error: true }); }
    deleting.delete(id);
    await loadConversations();
  }, 8300));
  if (wasOpen) { state.conversation = null; saveLocal("conversation", null); emit("conversation-changed", null); }
  drawSidebar();
  toast({ text: `Deleted “${title}”.`, action: { label: "Undo", run: () => {
    clearTimeout(deleting.get(id));
    deleting.delete(id);
    if (wasOpen && !state.conversation) openConversation(id);
    else drawSidebar();
  } } });
}

// Closing the page ends the chance to undo, so finish what was asked.
window.addEventListener("pagehide", () => {
  for (const [id, timer] of deleting) { clearTimeout(timer); fetch(`/api/conversations/${id}`, { method: "DELETE", keepalive: true }); }
  deleting.clear();
});

function openConversation(id) {
  document.body.classList.remove("show-sidebar");
  state.conversation = id;
  saveLocal("conversation", id);
  emit("conversation-changed", id);
  drawSidebar();
  showChat();
}

/** Bring the chat into view, opening it if it was closed, and focus its message box. */
async function showChat() {
  try {
    await openPanel("chat");
    for (let i = 0; i < 40 && !document.querySelector(".chat-input"); i++) await new Promise((r) => setTimeout(r, 50));
    emit("chat-focus");
  } catch (e) { toast({ text: e.message, error: true }); }
}

let leaderHint = "";

async function openSavedLayout(name) {
  const l = await api.post("/api/layouts", { open: name });
  toast({ text: `Loaded layout ${l.name}.` });
}

let activeLayoutPop = null;

const editDone = h("button", { type: "button", class: "primary edit-done", onclick: () => setEditing(false) }, "Done editing layout");
function setEditing(on) {
  document.body.classList.toggle("edit-layout", on);
  saveLocal("editLayout", on);
  refitToolbars();
  if (on) document.body.append(editDone);
  else editDone.remove();
}

// Starting points for a screen. Once opened they are ordinary layouts: rearrange them and save under any name.
const row = (...parts) => ({ type: "split", dir: "row", sizes: parts.map((p) => p[0]), children: parts.map((p) => p[1]) });
const column = (...apps) => ({ type: "split", dir: "column", sizes: apps.map(() => 1 / apps.length), children: apps });
const PRESETS = {
  Today: { hint: "What needs you, and chat", build: (p) => row([0.62, p("today")], [0.38, p("chat")]) },
  Focus: { hint: "Chat only", build: (p) => row([1, p("chat")]) },
  Writing: { hint: "Notes beside chat", build: (p) => row([0.62, p("notes")], [0.38, p("chat")]) },
  Triage: { hint: "Mail, calendar, to-dos", build: (p) => row([0.4, p("gmail")], [0.3, column(p("gcal"), p("reminders"))], [0.3, p("chat")]) },
  Dashboard: { hint: "Your day at a glance", build: (p) => row([0.4, p("chat")], [0.3, column(p("gcal"), p("reminders"))], [0.3, column(p("notes"), p("automations"))]) },
};

async function openPreset(name) {
  const open = layout.leaves(state.layout);
  // Panels already on screen keep their id, so what they show carries over.
  const panel = (app) => open.find((l) => l.app === app) || { type: "panel", app };
  const r = await api.put("/api/layout", { layout: { root: PRESETS[name].build(panel), floating: [] }, label: `Opened the ${name} preset` });
  layout.applyLayout(r);
}

function closeLayoutPop(immediate = false) {
  if (!activeLayoutPop) return;
  const { pop, trigger, cleanup } = activeLayoutPop;
  activeLayoutPop = null;
  cleanup();
  trigger?.classList.remove("open");
  trigger?.setAttribute("aria-expanded", "false");
  if (immediate) { pop.remove(); return; }
  pop.classList.add("closing");
  setTimeout(() => pop.remove(), 150);
}

async function syncLayoutsList() {
  state.layouts = await api.get("/api/layouts");
  activeLayoutPop?.refresh();
  drawStatus();
}

function toggleLayoutPop(btn) {
  if (activeLayoutPop) { closeLayoutPop(); return; }
  closeMenus(true);
  closeNotifications();

  const listEl = h("div", { class: "layout-pop-list" });
  const countBadge = h("span", { class: "badge layout-pop-count" });
  const input = h("input", {
    class: "layout-save-input",
    type: "text",
    placeholder: "Layout name…",
    autocomplete: "off",
    "aria-label": "Layout name",
  });
  const saveBtn = h("button", { type: "submit", class: "primary layout-save-submit", title: "Save current layout" }, icon("save", 13), "Save");

  const renderList = () => {
    const saved = state.layouts || [];
    countBadge.textContent = String(saved.length);
    countBadge.style.display = saved.length ? "" : "none";
    if (!saved.length) {
      fill(listEl, h("div", { class: "layout-empty" }, "No saved layouts yet."));
      return;
    }
    fill(listEl, ...saved.map((l) => h("div", { class: "layout-row", "data-layout": l.name },
      h("button", {
        type: "button",
        class: "ui-menu-item layout-load-btn",
        title: `Load ${l.name}`,
        onclick: async () => {
          closeLayoutPop();
          try { await openSavedLayout(l.name); } catch (err) { toast({ text: err.message, error: true }); }
        },
      }, icon("layers", 13), h("span", { class: "ui-menu-text" }, l.name)),
      h("button", {
        type: "button",
        class: "icon-btn layout-del-btn",
        title: `Delete ${l.name}`,
        "aria-label": `Delete layout ${l.name}`,
        onclick: async (e) => {
          e.stopPropagation();
          try {
            await api.del("/api/layouts", { name: l.name });
            await syncLayoutsList();
            toast({ text: `Deleted layout ${l.name}.` });
          } catch (err) { toast({ text: err.message, error: true }); }
        },
      }, icon("trash", 13)))));
  };

  const form = h("form", {
    class: "layout-save-form",
    onsubmit: async (e) => {
      e.preventDefault();
      const name = input.value.trim();
      if (!name) { input.focus(); return; }
      saveBtn.disabled = true;
      try {
        await api.post("/api/layouts", { name });
        input.value = "";
        await syncLayoutsList();
        toast({ text: `Saved the layout as ${name}.` });
      } catch (err) {
        toast({ text: err.message, error: true });
      } finally {
        saveBtn.disabled = false;
      }
    },
  }, input, saveBtn);

  const pop = h("div", { class: "ui-menu up layout-pop", role: "dialog", "aria-label": "Layouts" },
    h("div", { class: "layout-pop-head" }, h("span", {}, "Layouts"), countBadge),
    form,
    listEl,
    h("button", { type: "button", class: "layout-edit-toggle", onclick: () => { closeLayoutPop(); commands.run("layout.edit"); } },
      icon("edit", 13), document.body.classList.contains("edit-layout") ? "Done editing layout" : "Edit layout"),
    h("div", { class: "layout-pop-head" }, h("span", {}, "Start from")),
    h("div", { class: "layout-presets" }, ...Object.entries(PRESETS).map(([name, p]) => h("button", {
      type: "button",
      class: "layout-preset",
      "data-preset": name,
      onclick: async () => {
        closeLayoutPop();
        try { await openPreset(name); } catch (err) { toast({ text: err.message, error: true }); }
      },
    }, h("strong", {}, name), h("span", {}, p.hint)))));

  renderList();
  document.body.append(pop);

  const tr = btn.getBoundingClientRect();
  const pr = pop.getBoundingClientRect();
  const width = Math.min(window.innerWidth - 16, Math.max(pr.width, 260));
  const left = Math.max(8, Math.min(tr.right - width, window.innerWidth - width - 8));
  pop.style.left = `${left}px`;
  pop.style.bottom = `${Math.max(8, window.innerHeight - tr.top + 6)}px`;
  pop.style.maxHeight = `${Math.max(160, tr.top - 14)}px`;

  btn.classList.add("open");
  btn.setAttribute("aria-expanded", "true");

  const onDown = (e) => {
    if (!pop.contains(e.target) && !e.target.closest?.(".status-layout-btn")) closeLayoutPop();
  };
  const onKey = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      const trigger = activeLayoutPop?.trigger;
      closeLayoutPop();
      trigger?.focus();
    } else trapFocus(pop, e);
  };
  const onResize = () => closeLayoutPop(true);

  document.addEventListener("pointerdown", onDown, true);
  document.addEventListener("keydown", onKey, true);
  window.addEventListener("resize", onResize);

  activeLayoutPop = {
    pop,
    trigger: btn,
    refresh: renderList,
    cleanup: () => {
      document.removeEventListener("pointerdown", onDown, true);
      document.removeEventListener("keydown", onKey, true);
      window.removeEventListener("resize", onResize);
    },
  };
  requestAnimationFrame(() => input.focus());
}

function drawStatus() {
  const running = Object.keys(state.running).length;
  const saved = state.layouts || [];
  const panelsList = Object.entries(state.panels || {});
  const panelSel = uiSelect({
    class: "status-btn status-sel status-panel-sel",
    icon: "apps",
    iconOnly: true,
    title: "Open panel",
    ariaLabel: "Open panel",
    placement: "top",
    disabled: !panelsList.length,
    options: panelsList.map(([id, name]) => ({ value: id, label: name, icon: panels.appInfo(id).icon })),
    onchange: async ({ value }) => {
      if (!value) return;
      try { await openPanel(value); } catch (err) { toast({ text: err.message, error: true }); }
    },
  });

  const layoutTitle = saved.length ? `Layouts (${saved.length})` : "Layouts";
  const layoutBtn = h("button", {
    type: "button",
    class: `status-btn status-layout-btn${activeLayoutPop ? " open" : ""}`,
    title: layoutTitle,
    "aria-label": layoutTitle,
    "aria-haspopup": "dialog",
    "aria-expanded": activeLayoutPop ? "true" : "false",
    onclick: (e) => { e.stopPropagation(); toggleLayoutPop(layoutBtn); },
  }, icon("layers", 14));
  layoutBtn.dataset.count = String(saved.length);
  if (activeLayoutPop) activeLayoutPop.trigger = layoutBtn;

  const settingsBtn = h("button", {
    type: "button",
    class: "status-btn",
    title: "Settings",
    "aria-label": "Settings",
    onclick: () => commands.run("settings.open").catch((e) => toast({ text: e.message, error: true })),
  }, icon("gear", 14));

  const searchKey = keys.describe("bar.open");
  const searchBtn = h("button", {
    type: "button",
    class: "status-btn status-search-btn",
    title: searchKey ? `Search (${searchKey})` : "Search",
    "aria-label": "Search",
    onclick: () => bar.open(),
  }, icon("search", 14));

  fill(statusbar,
    h("div", { class: "status-left" },
      h("button", { type: "button", class: "status-btn status-side-btn", title: "Show sidebar", "aria-label": "Show sidebar", onclick: () => commands.run("sidebar.toggle") }, icon("sidebar", 14)),
      h("span", { class: "status-dot" + (state.connected ? " on" : ""), title: state.connected ? "Connected" : "Reconnecting…" }),
      h("span", { class: "status-conn" }, state.connected ? "Connected" : "Reconnecting…"),
      running ? h("span", { class: "status-run" }, ` · ${running} running`) : null,
      leaderHint ? h("span", { class: "leader-hint" }, leaderHint) : null),
    h("div", { class: "status-center" }, voiceButton()),
    h("div", { class: "status-right" },
      searchBtn,
      panelSel,
      layoutBtn,
      refreshBtn,
      bell,
      settingsBtn));
}
on("voice-changed", () => { const old = statusbar.querySelector(".voice-btn"); if (old && old.classList.contains("on") !== voice.on) old.replaceWith(voiceButton()); });
on("leader", (seq) => { leaderHint = seq === null ? "" : `Leader ${seq}…`; drawStatus(); });

// commands

function focusedPanel(args) {
  return args?.panel || state.focus;
}

function registerCore() {
  const R = (id, title, run, extra = {}) => commands.register({ id, title, run, ...extra });
  R("bar.open", "Open the command bar", () => bar.open());
  R("help.shortcuts", "Show keyboard shortcuts", async () => {
    const items = commands.list().map((c) => ({ label: c.title, hint: keys.describe(c.id), value: c.id })).filter((c) => c.hint);
    const id = await bar.pick("Keyboard shortcuts", items);
    if (id) await commands.run(id);
  }, { when: (e) => !e || !e.target.closest?.("input, textarea, [contenteditable], .bar-overlay") });
  R("chat.new", "New conversation", () => { document.body.classList.remove("show-sidebar"); state.conversation = null; saveLocal("conversation", null); emit("conversation-changed", null); drawSidebar(); showChat(); });
  R("voice.toggle", "Start or end live voice", toggleVoice);
  R("chat.focus", "Focus the chat", showChat);
  R("chat.stop", "Stop the running request", () => emit("chat-stop"), { when: () => !!state.running[state.conversation] && !document.querySelector(".bar-overlay") });
  commands.register({ id: "chat.open", title: "Open a conversation", hidden: true, run: (args) => args?.id && openConversation(args.id) });
  R("chat.switch", "Switch conversation", async () => {
    const v = await bar.pick("Conversation", conversations.filter((c) => !deleting.has(c.id)).map((c) => ({ label: c.title || "New conversation", hint: timeAgo(c.updated), value: c.id })));
    if (v) openConversation(v);
  });
  R("approval.approve", "Approve the waiting card", () => answerCard(true), { when: canAnswerByKey });
  R("approval.deny", "Deny the waiting card", () => answerCard(false), { when: canAnswerByKey });
  R("edit.undo", "Undo the last change", async () => {
    const r = await api.post("/api/undo", {});
    toast({ text: `Undid: ${r.undone}` });
  }, { when: (e) => !e || !e.target.closest?.("input, textarea, [contenteditable], [data-own-undo]") });
  R("sidebar.toggle", "Show or hide the sidebar", () => {
    if (layout.isCompact()) { document.body.classList.toggle("show-sidebar"); return; }
    const hidden = new Set(state.prefs.hidden || []);
    hidden.has("sidebar") ? hidden.delete("sidebar") : hidden.add("sidebar");
    return api.put("/api/prefs", { hidden: [...hidden] });
  });
  R("theme.toggle", "Switch light and dark", () => {
    const dark = document.documentElement.dataset.theme === "dark";
    return api.put("/api/prefs", { theme: { mode: dark ? "light" : "dark" } });
  });
  R("settings.open", "Open settings", () => settingsModal.open());
  R("panel.open", "Open a panel", async () => {
    const v = await bar.pick("Panel to open", appItems());
    if (v) await openPanel(v);
  });
  R("panel.split_right", "Split panel horizontally (side by side)", (args) => splitPanel("right", args));
  R("panel.split_down", "Split panel vertically (top and bottom)", (args) => splitPanel("bottom", args));
  R("panel.split_tab", "Open panel as a tab", (args) => splitPanel("tab", args));
  const closed = [];   // what "Reopen" brings back, newest last
  const closePanel = async (id) => {
    if (!id) return;
    const leaf = layout.findLeaf(state.layout, id);
    const beside = layout.findTabGroup(state.layout.root, id)?.children.find((c) => c.id !== id)?.id;
    const r = await api.post("/api/layout/op", { op: "close", args: { panel: id } });
    if (leaf) closed.push({ app: leaf.app, params: leaf.params, beside });
    layout.applyLayout(r);
  };
  R("panel.close", "Close the focused panel", (args) => closePanel(focusedPanel(args)));
  R("panel.close_others", "Close the other tabs", async (args) => {
    const id = focusedPanel(args);
    const others = layout.findTabGroup(state.layout.root, id)?.children.map((c) => c.id).filter((x) => x !== id) || [];
    for (const other of others) await closePanel(other);
  });
  R("panel.reopen", "Reopen the last closed panel", async () => {
    const last = closed.pop();
    if (!last) return toast({ text: "No closed panel to reopen." });
    const place = last.beside && layout.findLeaf(state.layout, last.beside) ? { where: "tab", of: last.beside } : layout.placeForNew(last.app);
    const r = await api.post("/api/layout/op", { op: "open", args: { app: last.app, params: last.params, ...place } });
    layout.applyLayout(r);
  });
  R("panel.close_group", "Close the panel and all its tabs", async (args) => {
    const id = focusedPanel(args);
    if (!id) return;
    const r = await api.post("/api/layout/op", { op: "close_group", args: { panel: id } });
    layout.applyLayout(r);
  });
  R("panel.maximize", "Maximise or restore the focused panel", async (args) => {
    const id = focusedPanel(args);
    if (!id && !state.layout.maximized) return;
    const r = await api.post("/api/layout/op", { op: "maximize", args: { panel: state.layout.maximized ? null : id } });
    layout.applyLayout(r);
  });
  R("panel.move", "Move the focused panel", async () => {
    if (!state.focus) return;
    const where = await bar.pick("Move to", ["left", "right", "top", "bottom", "floating"].map((w) => ({ label: w, value: w })));
    if (where) await api.post("/api/layout/op", { op: "move", args: { panel: state.focus, where } });
  });
  R("layout.edit", "Edit layout: show panel handles and buttons", () => setEditing(!document.body.classList.contains("edit-layout")));
  R("layout.save", "Save the layout", async () => {
    const existing = (state.layouts || []).map((l) => ({ label: l.name, hint: "overwrite", value: { text: l.name } }));
    const name = await bar.pick("Name for this layout", existing, { allowText: true, textLabel: "Save layout" });
    if (name?.text) { await api.post("/api/layouts", { name: name.text }); toast({ text: `Saved the layout as ${name.text}.` }); }
  });
  R("layout.open", "Open a saved layout", async () => {
    const v = await bar.pick("Layout", state.layouts.map((l) => ({ label: l.name, value: l.name })));
    if (v) await openSavedLayout(v);
  });
  R("layout.delete", "Delete a saved layout", async () => {
    const v = await bar.pick("Layout to delete", state.layouts.map((l) => ({ label: l.name, value: l.name })));
    if (v) await api.del("/api/layouts", { name: v });
  });
  for (const name of Object.keys(PRESETS)) R(`layout.preset_${name.toLowerCase()}`, `Layout preset: ${name}`, () => openPreset(name));
  R("layout.reset", "Reset the layout", () => api.put("/api/layout", { layout: { root: { type: "split", dir: "row", children: [{ type: "panel", app: "chat" }] }, floating: [] }, label: "Reset the layout" }));
  R("project.switch", "Open or switch project", async () => {
    const v = await bar.pick("Open a project", [...projects().filter((p) => !p.missing).map((p) => ({ label: p.name, hint: p.path, value: p.id })),
      { label: "Open folder…", value: "__browse__" }, ...(state.project ? [{ label: "Close project", value: "__none__" }] : [])]);
    if (v === "__browse__") await browseForProject();
    else if (v) openProject(v === "__none__" ? null : v);
  });
}

async function openPanel(app, params = null) {
  const existing = layout.leaves(state.layout).find((l) => l.app === app);
  if (existing && layout.isCompact()) {
    if (params) await api.post("/api/layout/op", { op: "focus", args: { panel: existing.id, params } }).then((r) => layout.applyLayout(r));
    emit("panel-focus", existing.id);
    return;
  }
  if (existing) {
    if (state.layout.maximized && state.layout.maximized !== existing.id) {
      const maxGroup = layout.findTabGroup(state.layout.root, state.layout.maximized);
      const inSameGroup = !!maxGroup?.children.some((c) => c.id === existing.id);
      if (!inSameGroup) {
        const r = await api.post("/api/layout/op", { op: "maximize", args: { panel: null } });
        layout.applyLayout(r);
      }
    }
    if (params) {
      const r = await api.post("/api/layout/op", { op: "focus", args: { panel: existing.id, params } });
      layout.applyLayout(r);
    } else if (panels.all().get(existing.id)?.el.classList.contains("tab-hidden")) {
      const r = await api.post("/api/layout/op", { op: "tab", args: { panel: existing.id } });
      layout.applyLayout(r);
    }
    emit("panel-focus", existing.id);
    return;
  }
  const r = await api.post("/api/layout/op", { op: "open", args: { app, ...(params ? { params } : {}), ...layout.placeForNew(app) } });
  layout.applyLayout(r);
}

/** The apps to pick from, by category; a category not named here comes last. */
const CATEGORIES = ["Assistant", "Productivity", "Communication", "Developer"];
function appItems() {
  const rank = (it) => (CATEGORIES.includes(it.group) ? CATEGORIES.indexOf(it.group) : CATEGORIES.length);
  return Object.entries(state.panels || {})
    .map(([id, name]) => { const info = panels.appInfo(id); return { label: name, value: id, icon: info.icon, group: info.category || "Other" }; })
    .sort((a, b) => rank(a) - rank(b) || a.group.localeCompare(b.group) || a.label.localeCompare(b.label));
}

async function splitPanel(where, args) {
  const target = focusedPanel(args);
  const title = where === "tab" ? "Open panel as a tab" : where === "right" ? "Open panel in horizontal split" : "Open panel in vertical split";
  const app = await bar.pick(title, appItems());
  if (!app) return;
  const r = await api.post("/api/layout/op", { op: "open", args: { app, where, of: target } });
  layout.applyLayout(r);
}

// An automation's or agent's card is answered in its own panel; every other card in its conversation.
async function openApprovalPlace(card) {
  const [kind, id] = String(card.conversation || "").split(":");
  if (kind === "voice") return;   // it is on the orb, already in view
  if (kind !== "automation" && kind !== "agent") return openConversation(card.conversation);
  const app = "automations";
  const there = layout.leaves(state.layout).find((l) => l.app === app);
  const r = await api.post("/api/layout/op", there
    ? { op: "focus", args: { panel: there.id, params: { [kind]: id } } }
    : { op: "open", args: { app, where: "right", params: { [kind]: id } } });
  layout.applyLayout(r);
  if (there) emit("panel-focus", there.id);
}

on("open-approval", openApprovalPlace);

// A card can only be answered while the owner can see it: in the open conversation, on screen, nothing over it.
function visibleCard() {
  const onOrb = state.approvals.find((c) => c.status === "waiting" && document.querySelector(`.voice-cards [data-card="${c.id}"]`));
  if (onOrb) return onOrb;
  if (document.querySelector(".bar-overlay:not(.closing)")) return null;
  return state.approvals.find((c) => {
    if (c.status !== "waiting" || c.conversation !== state.conversation) return false;
    return [...document.querySelectorAll(`.chat-list [data-card="${c.id}"]`)].some((el) => {
      const r = el.getBoundingClientRect();
      const list = el.closest(".chat-list").getBoundingClientRect();
      return r.height > 0 && r.bottom > list.top && r.top < list.bottom && r.right > 0 && r.left < window.innerWidth;
    });
  }) || null;
}

// Keys must not steal from typing (⌘⌫ deletes a line). An empty message box is the one field that allows them.
function canAnswerByKey(e) {
  const field = e?.target.closest?.("input, textarea, [contenteditable]");
  if (field && !(field.matches(".chat-input") && !field.value)) return false;
  return !e?.repeat && !!visibleCard();
}

async function answerCard(approved) {
  const c = visibleCard();
  if (!c) { toast({ text: "Open the conversation and bring its waiting card into view first." }); return; }
  await api.post(`/api/approvals/${c.id}`, { approved });
  if (c.conversation === "voice") setActor(true);   // what was waiting goes on as voice's
}

// server events

function wireEvents() {
  on("connected", async () => { state.connected = true; drawStatus(); await refresh(); });
  on("disconnected", () => { state.connected = false; drawStatus(); });
  on("server:layout", layout.applyLayout);
  on("server:navigate", (m) => panels.navigate(m.panel, m.params));
  on("server:focus", (m) => { if (m?.panel) { settingsModal.close({ asked: true }); emit("panel-focus", m.panel); } });
  on("server:settings_dialog", (m) => (m.open ? settingsModal.open({ section: m.section, asked: true }) : settingsModal.close()));
  let layoutToast = null;
  on("server:layout_undo", (m) => {
    layoutToast?.remove();
    layoutToast = toast({ text: `${m.label}.`, action: { label: "Undo", run: () => api.post("/api/undo", { id: m.id }).catch((e) => toast({ text: e.message, error: true })) } });
  });
  on("server:layouts", async () => { await syncLayoutsList(); });
  on("server:prefs", (m) => { state.prefs = m.prefs; applyPrefs(m.prefs); closeNotifications(); drawStatus(); drawSidebar(); emit("prefs-changed"); });
  on("server:conversations", loadConversations);
  on("server:projects", async () => { state.projects = await api.get("/api/projects"); if (state.project && !state.projects.some((p) => p.id === state.project)) openProject(null); emit("projects-changed"); });
  on("server:open_project", (m) => openProject(m.id));
  on("server:settings", async () => { const s = await api.get("/api/state"); state.models = s.models; state.skills = s.skills; emit("models-changed"); });
  on("server:run_started", (m) => { state.running[m.conversation] = { run: m.run }; emit("running-changed"); drawSidebar(); drawStatus(); });
  on("server:run_done", (m) => { if (document.hidden) { unseenRuns++; drawTitle(); } delete state.running[m.conversation]; emit("running-changed"); loadConversations(); drawStatus(); });
  on("server:approval", (m) => { state.approvals.push(m.card); drawSidebar(); drawNotifications(); if (m.card.surface !== "tui" && ![state.conversation, "voice"].includes(m.card.conversation)) toast({ text: `Waiting for approval: ${m.card.text}`, action: { label: "Open", run: () => openApprovalPlace(m.card) } }); });
  on("server:approval_done", (m) => { state.approvals = state.approvals.filter((c) => c.id !== m.id); drawSidebar(); drawNotifications(); });
  on("server:notification", (m) => {
    toast({ text: m.text ? `${m.title}: ${m.text}` : m.title });
    state.notifications = [m, ...state.notifications].slice(0, 50);
    // With the list open it is seen at once.
    if (notifPop) { notifPop.fresh.add(m.id); markNotifications("read"); }
    drawNotifications();
  });
  on("server:desktop", showDesktop);
  on("server:notifications", (m) => { state.notifications = m.items; drawNotifications(); });
  on("server:undone", (m) => toast({ text: `Undid: ${m.label}` }));
  on("panel-focus", (id) => { state.focus = id; for (const [pid, inst] of panels.all()) inst.el.classList.toggle("focused", pid === id); });
  on("ask", async (text) => {
    const chat = () => [...panels.all().values()].find((i) => i.app === "chat" && i.exposed?.sendText);
    await showChat();
    chat()?.exposed.sendText(text);
  });
  on("layout-rendered", drawSidebar);
  on("conversation-rename", () => {
    const cur = conversations.find((c) => c.id === state.conversation);
    if (cur) renameConversation(cur);
  });
  on("open-conversation", openConversation);
  on("open-app", (arg) => {
    const [app, params] = typeof arg === "object" && arg ? [arg.app, arg.params] : [arg, null];
    openPanel(app, params).catch((e) => toast({ text: e.message, error: true }));
  });
  on("show-chat", showChat);
  on("ask-in-chat", (text) => showChat().then(() => emit("ask", text)));
  on("conversation-changed", () => { drawSidebar(); loadConversations(); });
}

async function refresh() {
  const s = await api.get("/api/state");
  Object.assign(state, { apps: s.apps, panels: s.panels, layout: s.layout, layout_rev: s.layout_rev, layouts: s.layouts, prefs: s.prefs, projects: s.projects,
    models: s.models, skills: s.skills, approvals: s.approvals, running: s.running, notifications: s.notifications });
  if (state.project && !state.projects.some((p) => p.id === state.project)) state.project = null;
  applyPrefs(state.prefs);
  drawNotifications();
  layout.render(state.layout);
  await loadConversations();
  emit("models-changed");
  drawStatus();
}

async function boot() {
  state.project = loadLocal("project", null);
  state.conversation = loadLocal("conversation", null);
  registerCore();
  setEditing(!!loadLocal("editLayout", false));
  keys.install();
  installFx();
  installGlass();
  wireEvents();
  watchSystem(() => state.prefs);
  await refresh().catch((e) => toast({ text: e.message, error: true }));
  api.post("/api/ui/commands", { ids: commands.ids() }).catch(() => {});
  connect();
  // Allowed or blocked later in the browser's own settings.
  navigator.permissions?.query({ name: "notifications" }).then((p) => { p.onchange = () => { connect(); drawNotifications(); }; }).catch(() => {});
  window.atomic = { state, commands, emit };   // for the smoke check and debugging
}

boot();
