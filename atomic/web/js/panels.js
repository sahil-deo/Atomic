// Panel instances: loads a panel module, gives it a ctx, keeps it alive while the layout moves it around.

import { api } from "./api.js";
import * as commands from "./commands.js";
import { h, esc, icon, clear, uiSelect, uiConfirm, uiPrompt, skeleton } from "./dom.js";
import { md } from "./markdown.js";
import { addProject, openProject, projectChooser, projectOf } from "./projects.js";
import { state, on, emit, load, save } from "./store.js";
import { fitToolbars } from "./toolbar.js";

const BUILTIN = { chat: "/static/js/chat.js" };
const instances = new Map();
const pinned = new Set();

function syncPinButtons() {
  for (const btn of document.querySelectorAll(".ref-panel-btn[data-ref-panel]")) {
    const on = pinned.has(btn.dataset.refPanel);
    btn.classList.toggle("active", on);
    btn.title = on ? "Referenced in chat (click to remove)" : "Reference in chat";
  }
}

// The list beside a detail view can be dragged wider or folded away; both are remembered per app.
function collapsible(main, key) {
  const btn = h("button", { type: "button", class: "pane-toggle" });
  const set = (closed) => {
    main.classList.toggle("side-collapsed", closed);
    btn.title = closed ? "Show list" : "Drag to resize, click to hide";
    btn.setAttribute("aria-label", closed ? "Show list" : "Hide list");
    btn.setAttribute("aria-expanded", String(!closed));
    clear(btn).append(icon(closed ? "chevron_right" : "chevron_left", 12));
  };
  const list = main.firstElementChild;
  const resize = (width) => {
    const w = Math.round(Math.max(160, Math.min(width, main.clientWidth ? main.clientWidth - 240 : width)));
    main.style.setProperty("--list-w", `${w}px`);
    main.classList.add("side-sized");
    return w;
  };
  // A press that moves is a resize; one that stays put is the click that folds the list.
  let dragged = false;
  btn.onpointerdown = (e) => {
    dragged = false;
    if (e.button !== 0 || main.classList.contains("side-collapsed")) return;
    const x = e.clientX;
    const from = list.getBoundingClientRect().width;
    let w = from;
    btn.setPointerCapture(e.pointerId);
    btn.onpointermove = (m) => {
      if (!dragged && Math.abs(m.clientX - x) < 4) return;
      dragged = true;
      w = resize(from + m.clientX - x);
    };
    btn.onlostpointercapture = () => {
      btn.onpointermove = btn.onlostpointercapture = null;
      if (dragged) save(`${key}:width`, w);
    };
  };
  btn.onkeydown = (e) => {
    const step = { ArrowLeft: -24, ArrowRight: 24 }[e.key];
    if (!step || main.classList.contains("side-collapsed")) return;
    e.preventDefault();
    save(`${key}:width`, resize(list.getBoundingClientRect().width + step));
  };
  // The list is only display:none once it has finished sliding shut.
  let anim = null;
  let target = null;
  const slide = (closed) => {
    target = closed;
    const from = list.getBoundingClientRect().width;   // mid-slide too, so a second click turns it round
    anim?.cancel();
    anim = null;
    set(false);
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return set(closed);
    const at = (w, opacity) => ({ flex: `0 0 ${w}px`, width: `${w}px`, minWidth: 0, maxWidth: `${w}px`, overflow: "hidden", opacity });
    const shut = { ...at(0, 0), paddingLeft: 0, paddingRight: 0, borderRightWidth: 0 };
    const full = list.getBoundingClientRect().width;
    const part = from ? at(from, 1) : shut;
    anim = list.animate([part, closed ? shut : at(full, 1)], { duration: 200, easing: "ease" });
    anim.onfinish = () => { anim = null; set(closed); };
  };
  btn.onclick = (e) => {
    if (dragged && e.detail) return;
    const closed = !(anim ? target : main.classList.contains("side-collapsed"));
    save(key, closed);
    slide(closed);
  };
  list.after(btn);
  const saved = load(key + ":width", 0);
  // Not clamped yet: the row has no size until the panel is on screen, and the CSS keeps room for the detail.
  if (saved) { main.style.setProperty("--list-w", `${saved}px`); main.classList.add("side-sized"); }
  set(!!load(key, false));
}

export function isPinned(id) {
  return pinned.has(id);
}

export function pin(id) {
  if (!pinned.has(id)) {
    pinned.add(id);
    syncPinButtons();
    emit("refs-changed");
  }
}

export function togglePin(id) {
  if (pinned.has(id)) pinned.delete(id);
  else pinned.add(id);
  syncPinButtons();
  emit("refs-changed");
  if (pinned.has(id)) emit("show-chat");
}

export function unpin(id) {
  if (!pinned.delete(id)) return;
  syncPinButtons();
  emit("refs-changed");
}

export function clearPins() {
  if (!pinned.size) return;
  pinned.clear();
  syncPinButtons();
  emit("refs-changed");
}

/** True when the panel shares a tab group with others. */
function tabbed(node, id) {
  if (!node || node.type === "panel") return false;
  if (node.type === "tabs" && node.children.some((c) => c.id === id)) return node.children.length > 1;
  return node.children.some((c) => tabbed(c, id));
}

export function moreMenu(id, app) {
  const run = (cmd) => commands.run(cmd, { panel: id });
  const choices = [
    // A shell has nothing to reload, and restarting it would lose the session.
    app === "terminal" ? null : { value: "refresh", label: "Refresh", icon: "refresh", run: () => instances.get(id)?.exposed?.refresh?.() },
    app === "chat" ? null : { value: "ref", label: "Reference in chat", icon: "at", run: () => togglePin(id) },
    { value: "right", label: "Split right", icon: "split_right", run: () => run("panel.split_right") },
    { value: "down", label: "Split down", icon: "split_down", run: () => run("panel.split_down") },
    { value: "max", label: "Maximise or restore", icon: "max", run: () => run("panel.maximize") },
    { value: "edit", label: "Edit layout", icon: "edit", run: () => run("layout.edit") },
    tabbed(state.layout?.root, id) ? { value: "others", label: "Close other tabs", icon: "x", run: () => run("panel.close_others") } : null,
    { value: "close", label: "Close", icon: "x", run: () => run("panel.close") },
  ].filter(Boolean);
  return uiSelect({
    class: "panel-more", icon: "more", iconOnly: true, actionLabel: "Panel actions", title: "Panel actions", ariaLabel: "Panel actions",
    options: choices,
    onchange: ({ item }) => Promise.resolve(item.run()).catch((e) => emit("toast", { text: e.message, error: true })),
  });
}

function describeInstance(id, inst) {
  const info = appInfo(inst.app);
  let ctxObj = null;
  try { ctxObj = inst.exposed?.context ? inst.exposed.context() : null; } catch { /* ignore */ }
  let curText = "";
  if (!ctxObj) {
    try { curText = (inst.exposed?.current ? inst.exposed.current() : inst.mod?.current?.(inst.ctx)) || ""; } catch { /* ignore */ }
  }
  const label = ctxObj?.label || curText || info.name;
  const detail = ctxObj?.detail || (ctxObj?.label && curText ? curText : "");
  return { id, app: inst.app, name: info.name, icon: info.icon, label, detail };
}

export function openRefs() {
  const out = [];
  for (const [id, inst] of instances) {
    if (!inst.el.isConnected || inst.app === "chat") continue;
    out.push(describeInstance(id, inst));
  }
  return out;
}

export function pinnedRefs() {
  const out = [];
  for (const id of pinned) {
    const inst = instances.get(id);
    if (!inst || !inst.el.isConnected) continue;
    out.push(describeInstance(id, inst));
  }
  return out;
}   // panel id -> {el, body, app, ctx, mod, closers}

export function appInfo(appId) {
  if (appId === "chat") return { id: "chat", name: "Chat", icon: "chat", category: "Assistant" };
  return state.apps.find((a) => a.id === appId) || { id: appId, name: appId, icon: "box" };
}

function makeCtx(leaf, inst) {
  const key = `panelstate:${leaf.id}`;
  const stored = load(key, {});
  const st = new Proxy(stored, {
    set(t, k, v) { t[k] = v; save(key, t); return true; },
    deleteProperty(t, k) { delete t[k]; save(key, t); return true; },
  });
  const ctx = {
    id: leaf.id,
    app: leaf.app,
    get params() { return inst.params || {}; },
    state: st,
    h, esc, md, icon, api, uiSelect, uiConfirm, uiPrompt, skeleton,
    /** Record what the panel shows, so saved layouts can restore it. */
    setParams(params) {
      if (inst._navigating) return;
      const next = JSON.stringify(params || {});
      if (JSON.stringify(inst.params || {}) === next) return;
      inst.params = params;
      inst.echoes.add(next);
      api.post("/api/layout/op", { op: "params", args: { panel: leaf.id, params } }).catch(() => {});
    },
    /** Call one of this app's tools as the owner. */
    async call(tool, args = {}) { return this.callApp(leaf.app, tool, args); },
    /** Call another app's tool as the owner, for a panel that shows more than one app. */
    async callApp(app, tool, args = {}) {
      const r = await api.post(`/api/apps/${app}/call/${tool}`, { args, ...(app === "code" ? { project: state.project } : {}) });
      if (r.undo) emit("undo-available", { id: r.undo });
      return r.result;
    },
    on(name, fn) { const off = on(name, fn); inst.closers.push(off); return off; },
    onClose(fn) { inst.closers.push(fn); },
    command: (id, args) => commands.run(id, args),
    /** Open or focus another app's panel, optionally pointing it at an item. */
    open: (app, params) => emit("open-app", params ? { app, params } : app),
    /** Go to where an approval card is answered. */
    openApproval: (card) => emit("open-approval", card),
    /** Send a request to the assistant in the chat panel. */
    ask: (text) => emit("ask-in-chat", text),
    toast: (text, error) => emit("toast", { text, error }),
    get project() { return state.project; },
    /** Projects are folders (projects.js): the saved ones, opening one by id or folder, and the "Which project?" screen. */
    get projects() { return state.projects; },
    openProject, addProject, projectOf, projectChooser,
    focus() { emit("panel-focus", leaf.id); },
    /** Pin this panel as a chat reference and focus chat. */
    reference() { pin(leaf.id); emit("show-chat"); },
    /** Per-instance hooks: current() says what "this" is; navigate(params) opens an item; refresh() reloads. */
    expose(hooks) { inst.exposed = hooks; },
    // Call with a list-and-detail row once both are in it: adds the strip that resizes and hides the list.
    // A second row in the same app passes a name, so each remembers its own width.
    collapsible(main, name = "") { collapsible(main, `sidebar-collapsed:${leaf.app}${name && `:${name}`}`); },
  };
  return ctx;
}

async function mount(inst, leaf) {
  const url = BUILTIN[leaf.app] || `/apps/${leaf.app}/panel.js`;
  try {
    inst.mod = await import(url);
    await inst.mod.render(inst.body, inst.ctx);
  } catch (e) {
    console.error(e);
    clear(inst.body).append(h("div", { class: "panel-error" }, `This panel could not open: ${e.message}`));
  }
}

function applyParams(inst, params) {
  inst._navigating = true;
  try {
    if (inst.exposed?.navigate) inst.exposed.navigate(params);
    else inst.mod?.navigate?.(params, inst.ctx);
  } finally {
    inst._navigating = false;
  }
}

/** Show an item again in a panel whose params already name it. */
export function navigate(id, params) {
  const inst = instances.get(id);
  if (inst) applyParams(inst, { ...inst.params, ...params });
}

export function get(leaf) {
  let inst = instances.get(leaf.id);
  if (inst) {
    const cur = JSON.stringify(inst.params || {});
    const next = JSON.stringify(leaf.params || {});
    if (cur === next) {
      inst.echoes.delete(next);
    } else if (!inst.echoes.delete(next)) {
      inst.params = leaf.params;
      applyParams(inst, leaf.params || {});
    }
    return inst;
  }
  const info = appInfo(leaf.app);
  const body = h("div", { class: "panel-body" });
  const head = h("div", { class: "panel-head" },
    h("span", { class: "panel-grip", title: `Drag ${info.name} panel` }, icon("grip", 13)),
    h("span", { class: "tab active" }, icon(info.icon, 14), info.name,
      h("span", {
        class: "tab-x",
        role: "button",
        title: `Close ${info.name} tab`,
        onpointerdown: (e) => e.stopPropagation(),
        onclick: (e) => { e.stopPropagation(); commands.run("panel.close", { panel: leaf.id }).catch((err) => emit("toast", { text: err.message, error: true })); },
      }, icon("x", 11))),
    h("button", { class: "icon-btn split-tab-btn", title: "New tab", onclick: () => commands.run("panel.split_tab", { panel: leaf.id }).catch((e) => emit("toast", { text: e.message, error: true })) }, icon("plus", 14)),
    h("span", { class: "grow" }),
    moreMenu(leaf.id, leaf.app),
    leaf.app === "chat" ? null : h("button", {
      class: `icon-btn ref-panel-btn${pinned.has(leaf.id) ? " active" : ""}`,
      "data-ref-panel": leaf.id,
      title: pinned.has(leaf.id) ? "Referenced in chat (click to remove)" : "Reference in chat",
      "aria-label": "Reference in chat",
      onclick: () => togglePin(leaf.id),
    }, icon("at", 14)),
    h("button", { class: "icon-btn split-right-btn", title: "Split horizontally (open right)", onclick: () => commands.run("panel.split_right", { panel: leaf.id }).catch((e) => emit("toast", { text: e.message, error: true })) }, icon("split_right", 14)),
    h("button", { class: "icon-btn split-down-btn", title: "Split vertically (open below)", onclick: () => commands.run("panel.split_down", { panel: leaf.id }).catch((e) => emit("toast", { text: e.message, error: true })) }, icon("split_down", 14)),
    h("button", { class: "icon-btn dock-btn", title: "Dock panel", onclick: () => api.post("/api/layout/op", { op: "move", args: { panel: leaf.id, where: "right" } }) }, icon("dock", 14)),
    h("button", { class: "icon-btn", title: "Maximise", onclick: () => commands.run("panel.maximize", { panel: leaf.id }) }, icon("max", 14)),
    h("button", { class: "icon-btn panel-close-btn", title: "Close", onclick: () => commands.run("panel.close", { panel: leaf.id }) }, icon("x", 14)));
  const el = h("section", { class: `panel panel-${leaf.app}`, "data-panel": leaf.id }, head, body);
  el.addEventListener("pointerdown", () => emit("panel-focus", leaf.id), true);
  inst = { el, body, app: leaf.app, params: leaf.params || {}, echoes: new Set(), closers: [], mod: null };
  inst.ctx = makeCtx(leaf, inst);
  instances.set(leaf.id, inst);
  inst.closers.push(fitToolbars(body, head));
  mount(inst, leaf);
  return inst;
}

export function close(id) {
  const inst = instances.get(id);
  if (!inst) return;
  if (pinned.delete(id)) emit("refs-changed");
  for (const fn of inst.closers) { try { fn(); } catch (e) { console.error(e); } }
  inst.el.remove();
  instances.delete(id);
  try { localStorage.removeItem(`panelstate:${id}`); } catch { /* ignore */ }
}

export function all() {
  return instances;
}

// The assistant changed something in an app: its open panels load it again. A panel's own changes it shows itself.
// While the owner is typing in the panel it waits, so a half-written comment is not redrawn away.
const stale = new Map();   // panel id -> timer
function reloadSoon(id, inst) {
  clearTimeout(stale.get(id));
  stale.set(id, setTimeout(() => {
    if (instances.get(id) !== inst) { stale.delete(id); return; }
    const field = document.activeElement;
    if (inst.el.contains(field) && field.matches("input, textarea, [contenteditable]") && (field.value ?? field.innerText)) { reloadSoon(id, inst); return; }
    stale.delete(id);
    inst.exposed?.refresh?.();
  }, 300));
}
on("server:app_changed", (m) => {
  if (m.origin === "owner" || m.origin === "voice") return;
  for (const [id, inst] of instances) if (inst.app === m.app) reloadSoon(id, inst);
});

/** What is on screen, for the agent: visible apps and what "this" refers to in the focused panel. */
export function screen() {
  const apps = [];
  let current = "";
  for (const [id, inst] of instances) {
    if (!inst.el.isConnected || inst.el.closest(".tab-hidden")) continue;
    if (!apps.includes(inst.app)) apps.push(inst.app);
    if (id === state.focus) {
      try { current = (inst.exposed?.current ? inst.exposed.current() : inst.mod?.current?.(inst.ctx)) || ""; } catch { /* ignore */ }
    }
  }
  const refs = pinnedRefs();
  for (const r of refs) if (!apps.includes(r.app)) apps.push(r.app);
  const names = apps.map((a) => appInfo(a).name).join(", ");
  const focus = state.focus && instances.get(state.focus);
  let describe = names ? `panels ${names}` : "";
  if (focus && focus.app !== "chat") describe += `; focused ${appInfo(focus.app).name}`;
  if (current) describe += `; "this" is ${current}`;
  if (refs.length) {
    describe += "; referenced: " + refs.map((r) => `${r.name} "${r.label}"${r.detail ? ` (${r.detail})` : ""}`).join("; ");
  }
  return { apps, focus: focus?.app || null, focus_id: state.focus || null, refs, describe };
}
